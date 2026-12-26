# -*- coding: utf-8 -*-
"""Generic click target locator chain: UIA -> template/OCR -> button_map.

Old click specs (button name, [x,y], {"button": ...}, {"relative": ...},
{"absolute": ...}) remain supported.  New target specs:

  {"by": "uia", "name": "3 + 5", "control_type": "Button"}
  {"by": "ocr", "text": "3 + 5", "roi": [0, 60, 440, 200]}
  {"by": "template", "path": "templates/btn_3_5.png",
   "roi": [0, 60, 440, 200], "threshold": 0.8}
  {"try": [ {"by": "uia", ...}, {"by": "ocr", ...},
            {"by": "button", "name": "btn_3_5"} ]}

UIA uses the optional `uiautomation` package; OCR uses optional RapidOCR;
template matching uses NumPy + Pillow.  Missing optional backend raises a
clear error and the chain can fall back to the next locator.
"""
import json
import time
from pathlib import Path

from workflow_utils import resolve_click


class LocatorUnavailable(RuntimeError):
    pass


class LocatorError(RuntimeError):
    def __init__(self, message, attempts=None):
        super().__init__(message)
        self.attempts = attempts or []


def _rect(value):
    if value is None:
        return None
    if isinstance(value, str):
        value = json.loads(value)
    if isinstance(value, dict):
        return (int(value["x"]), int(value["y"]),
                int(value["w"]), int(value["h"]))
    if isinstance(value, (list, tuple)) and len(value) == 4:
        return tuple(int(v) for v in value)
    raise ValueError("roi 必须是 [x,y,w,h]：%r" % (value,))


def _normalize(entry):
    """Return (kind, payload): kind='chain' or 'single'."""
    if isinstance(entry, dict):
        if isinstance(entry.get("try"), (list, tuple)):
            return "chain", list(entry["try"])
        if isinstance(entry.get("target"), dict):
            return "single", entry["target"]
    return "single", entry


def _coords_result(x, y, method, **extra):
    out = {"x": int(x), "y": int(y), "method": method}
    out.update(extra)
    return out


def _uia_matches(ctrl, spec):
    try:
        name = str(ctrl.Name or "")
        aid = str(ctrl.AutomationId or "")
        ctype = str(ctrl.ControlTypeName or "")
    except Exception:
        return False
    if spec.get("name") is not None and name.casefold() != str(spec["name"]).casefold():
        return False
    if spec.get("name_contains") is not None \
            and str(spec["name_contains"]).casefold() not in name.casefold():
        return False
    if spec.get("automation_id") is not None \
            and aid.casefold() != str(spec["automation_id"]).casefold():
        return False
    if spec.get("control_type") is not None:
        wanted = str(spec["control_type"]).casefold()
        if wanted and wanted not in ctype.casefold():
            return False
    if not any(k in spec for k in ("name", "name_contains", "automation_id",
                                   "control_type")):
        return False
    return True


def _uia_bounds(ctrl):
    r = ctrl.BoundingRectangle
    for attr in ("left", "top", "right", "bottom"):
        if not hasattr(r, attr):
            r = None
            break
    if r is not None:
        left, top, right, bottom = int(r.left), int(r.top), int(r.right), int(r.bottom)
        if right > left and bottom > top:
            return left, top, right, bottom
    try:
        x, y, ok = ctrl.GetClickablePoint()
        if ok:
            return int(x), int(y), int(x), int(y)
    except Exception:
        pass
    raise ValueError("UIA 控件没有有效矩形/可点击点")


def _uia_locate(hwnd, spec, module=None, sleep=time.sleep):
    if module is None:
        try:
            import uiautomation as module  # type: ignore
        except Exception:
            raise LocatorUnavailable(
                "UIA 后端不可用：请 pip install -r requirements-locator.txt（uiautomation）")
    if hwnd is None:
        raise LocatorError("UIA 定位需要 app 窗口 hwnd")
    root = module.ControlFromHandle(int(hwnd))
    if root is None:
        raise LocatorError("UIA ControlFromHandle 返回空（hwnd=%s）" % hwnd)
    deadline = time.monotonic() + float(spec.get("timeout", 1.5))
    max_depth = int(spec.get("max_depth", 12))
    max_nodes = int(spec.get("max_nodes", 4000))
    last_error = None
    while True:
        queue = [(root, 0)]
        seen = 0
        while queue and seen < max_nodes:
            ctrl, depth = queue.pop(0)
            seen += 1
            if depth > 0 and _uia_matches(ctrl, spec):
                try:
                    left, top, right, bottom = _uia_bounds(ctrl)
                    # Prefer bounding-rect center over UIA clickable point
                    # (some providers return edge points).
                    x = (left + right) // 2
                    y = (top + bottom) // 2
                    return _coords_result(
                        x, y, "uia",
                        detail={"name": str(ctrl.Name or ""),
                                "automation_id": str(ctrl.AutomationId or ""),
                                "control_type": str(ctrl.ControlTypeName or ""),
                                "screen_bbox": [left, top, right - left, bottom - top]},
                        confidence=1.0)
                except Exception as exc:
                    last_error = str(exc)
            if depth < max_depth:
                try:
                    children = ctrl.GetChildren() or []
                except Exception:
                    children = []
                for child in children:
                    queue.append((child, depth + 1))
        if time.monotonic() >= deadline:
            break
        sleep(0.15)
    raise LocatorError("UIA 未找到目标控件 %r（%.1fs，%d nodes）%s" % (
        spec, float(spec.get("timeout", 1.5)), max_nodes,
        ("；" + last_error) if last_error else ""))


def _ocr_engine(engine=None):
    if engine is not None:
        return engine
    try:
        from rapidocr_onnxruntime import RapidOCR  # type: ignore
    except Exception:
        raise LocatorUnavailable(
            "OCR 后端不可用：请 pip install -r requirements-locator.txt（rapidocr-onnxruntime）"
            "，或改用 template / button_map")
    return RapidOCR()


def _ocr_lines(engine, image_path):
    raw = engine(str(image_path))
    if isinstance(raw, tuple):
        raw = raw[0]
    lines = []
    for item in raw or []:
        try:
            box, text, score = item[0], item[1], item[2]
        except Exception:
            continue
        if not text:
            continue
        try:
            score = float(score)
        except Exception:
            score = 0.0
        try:
            xs = [float(p[0]) for p in box]
            ys = [float(p[1]) for p in box]
            bbox = [min(xs), min(ys), max(xs) - min(xs), max(ys) - min(ys)]
            center = [int(sum(xs) / len(xs)), int(sum(ys) / len(ys))]
        except Exception:
            continue
        lines.append({"text": str(text), "score": score,
                      "bbox": [int(v) for v in bbox], "center": center})
    return lines


def _ocr_locate(image_path, spec, engine=None):
    if not image_path or not Path(image_path).is_file():
        raise LocatorError("OCR 定位需要当前 app 截图路径")
    roi = _rect(spec.get("roi")) if spec.get("roi") is not None else None
    wanted = str(spec.get("text", "")).strip()
    if not wanted:
        raise LocatorError("OCR target 缺少 text")
    mode = str(spec.get("match_mode", "contains"))
    min_conf = float(spec.get("min_confidence", 0.6))
    engine = _ocr_engine(engine)
    lines = _ocr_lines(engine, image_path)

    def normalize(s):
        return "".join(str(s).split()).casefold()

    candidates = []
    for line in lines:
        if line["score"] < min_conf:
            continue
        if roi:
            cx, cy = line["center"]
            if not (roi[0] <= cx <= roi[0] + roi[2]
                    and roi[1] <= cy <= roi[1] + roi[3]):
                continue
        a, b = normalize(line["text"]), normalize(wanted)
        ok = (a == b) if mode == "exact" else (b in a)
        if ok:
            candidates.append(line)
    if not candidates:
        raise LocatorError("OCR 未找到文本 %r（min_confidence=%.2f，roi=%s，读到 %d 行）"
                          % (wanted, min_conf, roi, len(lines)))
    best = max(candidates, key=lambda x: x["score"])
    return _coords_result(
        best["center"][0], best["center"][1], "ocr",
        detail={"text": best["text"], "score": best["score"],
                "bbox": best["bbox"], "roi": roi},
        confidence=best["score"])


def _template_locate(image_path, spec):
    if not image_path or not Path(image_path).is_file():
        raise LocatorError("template 定位需要当前 app 截图路径")
    if not spec.get("path"):
        raise LocatorError("template target 缺少 path")
    tp = Path(spec["path"])
    if not tp.is_file():
        raise LocatorError("模板文件不存在：%s" % tp)
    import template_match
    res = template_match.match(
        image_path, tp, roi=spec.get("roi"),
        threshold=float(spec.get("threshold", 0.8)))
    res.update({"method": "template", "detail": res.copy()})
    return res


def _locate_one(entry, rect, button_map, app_image=None, hwnd=None,
                uia_module=None, ocr_engine=None):
    # Legacy string/list/relative/absolute/button forms.
    if isinstance(entry, str) or isinstance(entry, (list, tuple)):
        x, y = resolve_click(entry, rect, button_map)
        return _coords_result(
            x, y, "button_map" if isinstance(entry, str) else "coordinates",
            detail={"spec": entry})
    if not isinstance(entry, dict):
        raise LocatorError("无法解析点击目标：%r" % (entry,))
    if "try" in entry:
        return locate(entry, rect, button_map, app_image=app_image, hwnd=hwnd,
                      uia_module=uia_module, ocr_engine=ocr_engine)
    if "target" in entry and isinstance(entry["target"], dict):
        return locate(entry["target"], rect, button_map, app_image=app_image,
                      hwnd=hwnd, uia_module=uia_module, ocr_engine=ocr_engine)
    # Old dict forms: {"button": name} / {"relative":...} / {"absolute":...}
    if any(k in entry for k in ("button", "relative", "absolute")) \
            and "by" not in entry:
        x, y = resolve_click(entry, rect, button_map)
        if "button" in entry or "relative" in entry:
            method = "button_map"
        else:
            method = "coordinates"
        return _coords_result(x, y, method, detail={"spec": entry})

    by = str(entry.get("by") or "").lower()
    if by in ("button", "button_map"):
        name = entry.get("name") or entry.get("button")
        if name is None:
            raise LocatorError("button target 缺少 name")
        x, y = resolve_click(name, rect, button_map)
        return _coords_result(x, y, "button_map", detail={"name": name})
    if by in ("coordinate", "coords", "absolute"):
        xy = entry.get("xy") or entry.get("point") or entry.get("absolute")
        if not xy or len(xy) != 2:
            raise LocatorError("coordinate target 缺 [x,y]")
        return _coords_result(xy[0], xy[1], "coordinates", detail={"xy": xy})
    if by == "relative":
        off = entry.get("offset") or entry.get("relative")
        return _coords_result(rect[0] + off[0], rect[1] + off[1], "relative",
                              detail={"offset": off})

    if by == "uia":
        res = _uia_locate(hwnd, entry, module=uia_module)
        return res
    if by == "ocr":
        res = _ocr_locate(app_image, entry, engine=ocr_engine)
        x = rect[0] + res["x"]
        y = rect[1] + res["y"]
        detail = res.get("detail", {})
        detail["image_xy"] = [res["x"], res["y"]]
        return _coords_result(x, y, "ocr", detail=detail,
                              confidence=res.get("confidence"))
    if by == "template":
        res = _template_locate(app_image, entry)
        cx, cy = res["center"]
        detail = res.get("detail", {})
        detail["image_xy"] = [cx, cy]
        return _coords_result(rect[0] + cx, rect[1] + cy, "template",
                              detail=detail, confidence=res.get("score"))
    raise LocatorError("未知定位方式 by=%r（可用 uia/ocr/template/button/coordinate/relative）" % by)


def locate(entry, rect, button_map, app_image=None, hwnd=None,
           uia_module=None, ocr_engine=None):
    """Resolve one click spec (or a {"try": [...]} chain) to screen coords."""
    kind, payload = _normalize(entry)
    if kind == "single":
        res = _locate_one(payload, rect, button_map, app_image=app_image,
                          hwnd=hwnd, uia_module=uia_module, ocr_engine=ocr_engine)
        res.setdefault("attempts", [{"method": res.get("method"), "ok": True}])
        return res
    attempts = []
    last_error = None
    for item in payload:
        by = item.get("by") if isinstance(item, dict) else (
            "button_map" if isinstance(item, str) else "coordinates")
        try:
            res = _locate_one(item, rect, button_map, app_image=app_image,
                              hwnd=hwnd, uia_module=uia_module,
                              ocr_engine=ocr_engine)
            attempts.append({"by": by, "ok": True, "method": res.get("method")})
            res["attempts"] = attempts
            return res
        except Exception as exc:
            last_error = exc
            attempts.append({"by": by, "ok": False, "error": str(exc)})
    raise LocatorError(
        "所有定位方式都失败（%d 次）：%s" % (len(attempts), last_error),
        attempts=attempts)
