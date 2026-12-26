# -*- coding: utf-8 -*-
"""Automatic single-frame IDE+GUI overlap capture (generic Windows).

The old ``ide_plus_gui`` path captured IDE and app separately and composed
them side by side.  That relied on an Agent remembering never to switch
windows, and ``compose_evidence`` silently fell back to horizontal strips.
This module removes that dependence:

  * enumerate top-level windows in real Z order (GetTopWindow/GW_HWNDNEXT);
  * use DWM extended frame bounds (fall back to GetWindowRect);
  * focus IDE then app (AttachThreadInput) and, if needed, use the verified
    HWND_TOPMOST band trick to put app directly above IDE;
  * verify geometry/z-order/absence of obstructing windows *before* the
    screenshot, then capture the screen region (a single frame);
  * fail loudly with geometry diagnostics instead of silently composing.

This is window-manager-level logic, independent of PyCharm/Tk.  A third-party
window (e.g. Notepad) that an Agent put in front is pushed below the
IDE→app pair during the capture or reported as an obstruction.
"""
import ctypes
from ctypes import wintypes
from pathlib import Path
import time

import win_ui
import win_capture

GW_HWNDNEXT = 2
GW_OWNER = 4
GWL_EXSTYLE = -20
WS_EX_TOPMOST = 0x8
SWP_NOSIZE = 0x1
SWP_NOMOVE = 0x2
SWP_NOACTIVATE = 0x10
SWP_NOZORDER = 0x4
FLAGS_NO_MOVE_SIZE = SWP_NOSIZE | SWP_NOMOVE | SWP_NOACTIVATE
HWND_TOPMOST = -1
HWND_NOTOPMOST = -2
DWMWA_EXTENDED_FRAME_BOUNDS = 9
DWMWA_CLOAKED = 14

DEFAULT_IGNORE_CLASSES = {
    "Progman", "WorkerW", "Shell_TrayWnd", "Shell_SecondaryTrayWnd",
    "Windows.UI.Core.CoreWindow", "SysShadow",
}
DEFAULT_IGNORE_TITLES = {"Program Manager", "Windows Input Experience"}


class OverlapError(RuntimeError):
    def __init__(self, message, detail=None):
        super().__init__(message)
        self.detail = detail or {}


def _u():
    return win_ui._user32()


def _title(hwnd):
    u = _u()
    n = u.GetWindowTextLengthW(wintypes.HWND(int(hwnd)))
    if n <= 0:
        return ""
    buf = ctypes.create_unicode_buffer(n + 1)
    u.GetWindowTextW(wintypes.HWND(int(hwnd)), buf, n + 1)
    return buf.value


def _class_name(hwnd):
    buf = ctypes.create_unicode_buffer(256)
    try:
        _u().GetClassNameW(wintypes.HWND(int(hwnd)), buf, 256)
    except Exception:
        pass
    return buf.value


def _is_cloaked(hwnd):
    try:
        cloaked = ctypes.c_int(0)
        hr = ctypes.windll.dwmapi.DwmGetWindowAttribute(
            wintypes.HWND(int(hwnd)), ctypes.c_uint(DWMWA_CLOAKED),
            ctypes.byref(cloaked), ctypes.sizeof(cloaked))
        return hr == 0 and bool(cloaked.value)
    except Exception:
        return False


def _is_topmost(hwnd):
    try:
        return bool(ctypes.windll.user32.GetWindowLongW(
            wintypes.HWND(int(hwnd)), GWL_EXSTYLE) & WS_EX_TOPMOST)
    except Exception:
        return False


def _visual_bounds(hwnd):
    """DWM visible frame bounds (excludes invisible resize margin), [l,t,r,b]."""
    rect = wintypes.RECT()
    try:
        hr = ctypes.windll.dwmapi.DwmGetWindowAttribute(
            wintypes.HWND(int(hwnd)), ctypes.c_uint(DWMWA_EXTENDED_FRAME_BOUNDS),
            ctypes.byref(rect), ctypes.sizeof(rect))
        if hr == 0 and rect.right > rect.left and rect.bottom > rect.top:
            return [int(rect.left), int(rect.top), int(rect.right), int(rect.bottom)]
    except Exception:
        pass
    r = wintypes.RECT()
    if not _u().GetWindowRect(wintypes.HWND(int(hwnd)), ctypes.byref(r)):
        return None
    return [int(r.left), int(r.top), int(r.right), int(r.bottom)]


def _virtual_screen():
    u = _u()
    try:
        return [int(u.GetSystemMetrics(76)), int(u.GetSystemMetrics(77)),
                int(u.GetSystemMetrics(78)), int(u.GetSystemMetrics(79))]
    except Exception:
        return [0, 0, int(u.GetSystemMetrics(0)), int(u.GetSystemMetrics(1))]


def _zorder_windows():
    """Visible, non-cloaked top-level windows in Z order (top first)."""
    u = _u()
    out = []
    h = u.GetTopWindow(0)
    guard = 0
    while h and guard < 4000:
        guard += 1
        try:
            if u.IsWindowVisible(wintypes.HWND(int(h))) and not _is_cloaked(h):
                bounds = _visual_bounds(h)
                if bounds:
                    out.append({
                        "hwnd": int(h), "title": _title(h),
                        "class_name": _class_name(h),
                        "rect": bounds, "topmost": _is_topmost(h),
                    })
        finally:
            h = u.GetWindow(h, GW_HWNDNEXT)
    return out


def _intersect(a, b):
    """[l,t,r,b] × [l,t,r,b] → [x,y,w,h] or None."""
    x1, y1 = max(a[0], b[0]), max(a[1], b[1])
    x2, y2 = min(a[2], b[2]), min(a[3], b[3])
    if x2 <= x1 or y2 <= y1:
        return None
    return [int(x1), int(y1), int(x2 - x1), int(y2 - y1)]


def _area_ltrb(rect):
    if not rect:
        return 0
    return max(0, int(rect[2] - rect[0])) * max(0, int(rect[3] - rect[1]))


def _area_xywh(rect):
    if not rect:
        return 0
    return max(0, int(rect[2])) * max(0, int(rect[3]))


def _contains(outer, inner):
    return (inner[0] >= outer[0] and inner[1] >= outer[1]
            and inner[2] <= outer[2] and inner[3] <= outer[3])


def _union(a, b):
    return [min(a[0], b[0]), min(a[1], b[1]),
            max(a[2], b[2]), max(a[3], b[3])]


def _clip_ltrb(rect, clip):
    x = max(rect[0], clip[0])
    y = max(rect[1], clip[1])
    r = min(rect[2], clip[2])
    b = min(rect[3], clip[3])
    return [int(x), int(y), int(r), int(b)] if r > x and b > y else None


def _ignored(win, ignore_titles, ignore_classes):
    return (win.get("title", "") in ignore_titles
            or win.get("class_name", "") in ignore_classes)


def evaluate_overlap(ide_hwnd, app_hwnd, windows=None, crop=None,
                     min_ratio=0.5, ignore_titles=None, ignore_classes=None):
    """Pure geometry/Z-order check used before and after capture.

    Returns ``ok`` plus enough diagnostics to explain a failure.  ``crop`` is
    the screen region we will save: IDE frame when the app fits inside it,
    otherwise union(IDE, app), clipped to the virtual screen.
    """
    ignore_titles = set(DEFAULT_IGNORE_TITLES) | set(ignore_titles or [])
    ignore_classes = set(DEFAULT_IGNORE_CLASSES) | set(ignore_classes or [])
    wins = list(windows) if windows is not None else _zorder_windows()
    by_hwnd = {int(w["hwnd"]): w for w in wins}
    ide_hwnd, app_hwnd = int(ide_hwnd), int(app_hwnd)
    ide = by_hwnd.get(ide_hwnd)
    app = by_hwnd.get(app_hwnd)
    out = {
        "auto_verified": False, "single_frame": True,
        "overlap_ratio": 0.0, "app_above_ide": False,
        "min_ratio": float(min_ratio), "crop": list(crop) if crop else None,
        "ide_rect": ide.get("rect") if ide else None,
        "app_rect": app.get("rect") if app else None,
        "intersection": None, "obstructions": [], "reason": None,
        "z_index_ide": None, "z_index_app": None,
        "ignore_titles": sorted(ignore_titles),
        "ignore_classes": sorted(ignore_classes),
    }
    if not ide or not app:
        out["reason"] = "missing_window"
        return out
    idx = {int(w["hwnd"]): i for i, w in enumerate(wins)}
    out["z_index_ide"], out["z_index_app"] = idx.get(ide_hwnd), idx.get(app_hwnd)
    out["app_above_ide"] = out["z_index_app"] < out["z_index_ide"]
    inter = _intersect(ide["rect"], app["rect"])
    out["intersection"] = inter
    app_area = _area_ltrb(app["rect"])
    out["overlap_ratio"] = (round(_area_xywh(inter) / float(app_area), 4)
                            if app_area else 0.0)
    if crop is None:
        if inter and _contains(ide["rect"], app["rect"]):
            crop = [ide["rect"][0], ide["rect"][1],
                    ide["rect"][2] - ide["rect"][0],
                    ide["rect"][3] - ide["rect"][1]]
        else:
            union = _clip_ltrb(_union(ide["rect"], app["rect"]), _virtual_screen())
            crop = ([union[0], union[1], union[2] - union[0], union[3] - union[1]]
                    if union else None)
    out["crop"] = list(crop) if crop else None
    if not out["crop"]:
        out["reason"] = "empty_crop"
        return out
    # Anything visible above the IDE (other than the app) inside the crop is
    # an obstruction: the background would not be the IDE.
    ide_index = out["z_index_ide"]
    for i, w in enumerate(wins):
        if i >= ide_index:
            break
        if int(w["hwnd"]) in (ide_hwnd, app_hwnd):
            continue
        if _ignored(w, ignore_titles, ignore_classes):
            continue
        if _intersect(w["rect"], [crop[0], crop[1], crop[2] + crop[0], crop[3] + crop[1]]):
            out["obstructions"].append({
                "hwnd": int(w["hwnd"]), "title": w.get("title", ""),
                "class_name": w.get("class_name", ""), "rect": w.get("rect"),
                "z_index": i, "topmost": bool(w.get("topmost")),
            })
    if not out["app_above_ide"]:
        out["reason"] = "app_not_above_ide"
    elif out["overlap_ratio"] < float(min_ratio):
        out["reason"] = "overlap_ratio_too_low"
    elif out["obstructions"]:
        out["reason"] = "obstruction_above_ide"
    else:
        out["auto_verified"] = True
        out["ok"] = True
        out["reason"] = "ok"
        return out
    out["ok"] = False
    return out


def _topmost_band(ide_hwnd, app_hwnd):
    """Briefly place IDE→app in the topmost band, pushing other topmost aside."""
    u = _u()
    pushed = []
    u.SetWindowPos(wintypes.HWND(int(app_hwnd)), HWND_TOPMOST, 0, 0, 0, 0,
                   FLAGS_NO_MOVE_SIZE)
    u.SetWindowPos(wintypes.HWND(int(ide_hwnd)), HWND_TOPMOST, 0, 0, 0, 0,
                   FLAGS_NO_MOVE_SIZE)
    # hWndInsertAfter=app → IDE immediately below app.
    u.SetWindowPos(wintypes.HWND(int(ide_hwnd)), wintypes.HWND(int(app_hwnd)),
                   0, 0, 0, 0, FLAGS_NO_MOVE_SIZE)
    # Other always-on-top windows in the region are pushed below the IDE.
    h = u.GetTopWindow(0)
    guard = 0
    while h and guard < 4000:
        guard += 1
        nxt = u.GetWindow(h, GW_HWNDNEXT)
        if int(h) not in (int(ide_hwnd), int(app_hwnd)) and _is_topmost(h):
            if not _ignored({"title": _title(h), "class_name": _class_name(h)},
                            DEFAULT_IGNORE_TITLES, DEFAULT_IGNORE_CLASSES):
                if u.SetWindowPos(h, wintypes.HWND(int(ide_hwnd)), 0, 0, 0, 0,
                                  FLAGS_NO_MOVE_SIZE):
                    pushed.append(int(h))
        h = nxt
    return pushed


def _place_app_inside(ide_rect, app_rect, placement="auto", margin=24):
    """Move (not resize) app so it overlaps the IDE; returns original rect."""
    u = _u()
    iw, ih = ide_rect[2] - ide_rect[0], ide_rect[3] - ide_rect[1]
    aw, ah = app_rect[2] - app_rect[0], app_rect[3] - app_rect[1]
    margin = max(8, int(margin))
    if placement == "center":
        x = ide_rect[0] + max(0, (iw - aw) // 2)
        y = ide_rect[1] + max(0, (ih - ah) // 2)
    elif placement in ("bottom-right", "bottom_right"):
        x = ide_rect[2] - aw - margin
        y = ide_rect[3] - ah - margin
    elif placement in ("top-left", "top_left"):
        x = ide_rect[0] + margin
        y = ide_rect[1] + margin
    else:  # auto: leave the right/bottom portion (Run/output area) exposed
        x = ide_rect[0] + min(max(margin, iw // 12), max(0, iw - aw))
        y = ide_rect[1] + min(max(margin, ih // 10), max(0, ih - ah))
    if aw <= iw:
        x = max(ide_rect[0] + margin, min(x, ide_rect[2] - aw - margin))
    if ah <= ih:
        y = max(ide_rect[1] + margin, min(y, ide_rect[3] - ah - margin))
    return [x, y]


def _move_window(hwnd, rect):
    u = _u()
    x, y = int(rect[0]), int(rect[1])
    return bool(u.SetWindowPos(wintypes.HWND(int(hwnd)), 0, x, y, 0, 0,
                               SWP_NOSIZE | SWP_NOZORDER | SWP_NOACTIVATE))


def _move_app(hwnd, ide_rect, app_rect, placement="auto", margin=24):
    xy = _place_app_inside(ide_rect, app_rect, placement, margin)
    _move_window(hwnd, xy)
    return [xy[0], xy[1], app_rect[2] - app_rect[0], app_rect[3] - app_rect[1]]


def _focus_pair(ide_hwnd, app_hwnd):
    win_ui.focus_window(int(ide_hwnd))
    time.sleep(0.1)
    win_ui.focus_window(int(app_hwnd))
    time.sleep(0.22)


def prepare_overlap(ide_hwnd, app_hwnd, config=None):
    """Normalize IDE/app stacking; return capture state with restore data."""
    cfg = dict(config or {})
    min_ratio = float(cfg.get("min_ratio", 0.5))
    placement = str(cfg.get("placement", "auto"))
    margin = int(cfg.get("margin", 24))
    ignore_titles = set(cfg.get("ignore_titles") or [])
    ignore_classes = set(cfg.get("ignore_classes") or [])
    use_topmost = bool(cfg.get("use_topmost", True))
    ide_hwnd, app_hwnd = int(ide_hwnd), int(app_hwnd)
    orig_topmost = {ide_hwnd: _is_topmost(ide_hwnd), app_hwnd: _is_topmost(app_hwnd)}
    orig_app_rect = None
    moved = None
    pushed = []
    band_used = False
    _focus_pair(ide_hwnd, app_hwnd)
    ev = evaluate_overlap(ide_hwnd, app_hwnd, min_ratio=min_ratio,
                          ignore_titles=ignore_titles,
                          ignore_classes=ignore_classes)
    state = {"orig_topmost": orig_topmost, "pushed": pushed, "moved": None,
             "band_used": False, "evaluation": ev, "config": cfg,
             "app_hwnd": app_hwnd, "ide_hwnd": ide_hwnd}
    try:
        # 1. If app is not over the IDE, move it (never resize it).
        if not ev.get("ok") and ev.get("reason") in (
                "overlap_ratio_too_low", "app_not_above_ide", "obstruction_above_ide"):
            if placement != "preserve" and ev.get("app_rect") and ev.get("ide_rect"):
                if ev.get("reason") == "overlap_ratio_too_low" \
                        or not ev.get("app_above_ide"):
                    orig_app_rect = list(ev["app_rect"])
                    moved = _move_app(app_hwnd, ev["ide_rect"],
                                      ev["app_rect"], placement, margin)
                    state["moved"] = {"original_rect": orig_app_rect,
                                      "moved_rect": moved}
                    _focus_pair(ide_hwnd, app_hwnd)
                    ev = evaluate_overlap(ide_hwnd, app_hwnd, min_ratio=min_ratio,
                                          ignore_titles=ignore_titles,
                                          ignore_classes=ignore_classes)
                    state["evaluation"] = ev
            # 2. If another window is in front / topmost, use the topmost band.
            if not ev.get("ok") and use_topmost:
                crop = ev.get("crop")
                band_used = True
                pushed = _topmost_band(ide_hwnd, app_hwnd)
                state["pushed"], state["band_used"] = pushed, True
                _focus_pair(ide_hwnd, app_hwnd)
                ev = evaluate_overlap(ide_hwnd, app_hwnd, crop=crop,
                                      min_ratio=min_ratio,
                                      ignore_titles=ignore_titles,
                                      ignore_classes=ignore_classes)
                state["evaluation"] = ev
        if not ev.get("ok"):
            raise OverlapError(
                "无法得到单帧重叠：reason=%s，overlap_ratio=%.2f，"
                "obstructions=%s" % (
                    ev.get("reason"), ev.get("overlap_ratio", 0),
                    [x.get("title") for x in ev.get("obstructions", [])]),
                detail=ev)
        return state
    except Exception:
        restore_overlap(state)
        raise


def restore_overlap(state):
    """Undo the temporary z-order/app-position changes made by prepare_overlap."""
    if not state:
        return
    u = _u()
    for h in state.get("pushed", []):
        try:
            u.SetWindowPos(wintypes.HWND(int(h)), HWND_TOPMOST, 0, 0, 0, 0,
                           FLAGS_NO_MOVE_SIZE)
        except Exception:
            pass
    for h, was_top in (state.get("orig_topmost") or {}).items():
        try:
            u.SetWindowPos(wintypes.HWND(int(h)),
                           HWND_TOPMOST if was_top else HWND_NOTOPMOST,
                           0, 0, 0, 0, FLAGS_NO_MOVE_SIZE)
        except Exception:
            pass
    moved = state.get("moved")
    if moved and moved.get("original_rect"):
        r = moved["original_rect"]
        try:
            u.SetWindowPos(wintypes.HWND(int(state.get("app_hwnd", 0)))
                           if state.get("app_hwnd") else 0,
                           0, int(r[0]), int(r[1]), 0, 0,
                           SWP_NOSIZE | SWP_NOZORDER | SWP_NOACTIVATE)
        except Exception:
            pass


def capture_overlap(ide_hwnd, app_hwnd, out_dir, shot_name="overlap", config=None):
    """Capture a real single-frame IDE(app overlay) screenshot.

    Returns metadata; raises OverlapError if overlap cannot be guaranteed.
    Files: raw_overlap_<shot>.png (the screen crop) and fig_<shot>.png (same
    bytes, the primary figure used by evidence).  No panels, no compositing.
    """
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    state = prepare_overlap(ide_hwnd, app_hwnd, config=config)
    state["app_hwnd"] = int(app_hwnd)
    state["ide_hwnd"] = int(ide_hwnd)
    try:
        ev = state["evaluation"]
        # Re-check immediately before the screen grab; another window may pop.
        fresh = evaluate_overlap(
            ide_hwnd, app_hwnd, crop=ev.get("crop"),
            min_ratio=float((config or {}).get("min_ratio", 0.5)),
            ignore_titles=(config or {}).get("ignore_titles"),
            ignore_classes=(config or {}).get("ignore_classes"))
        if not fresh.get("ok"):
            raise OverlapError(
                "截图前重叠校验失败：reason=%s，obstructions=%s" % (
                    fresh.get("reason"),
                    [x.get("title") for x in fresh.get("obstructions", [])]),
                detail=fresh)
        crop = fresh["crop"]
        data, w, h = win_capture.grab(crop[0], crop[1], crop[2], crop[3])
        if not data or len(data) < w * h * 4 or w < 200 or h < 150:
            raise OverlapError("重叠截图尺寸无效或为空：%dx%d" % (w, h),
                               detail=fresh)
        raw = out_dir / ("raw_overlap_%s.png" % shot_name)
        fig = out_dir / ("fig_%s.png" % shot_name)
        win_capture.save_png(data, w, h, str(raw))
        fig.write_bytes(raw.read_bytes())
        import hashlib
        sha = hashlib.sha256(fig.read_bytes()).hexdigest()
        fresh = dict(fresh)
        fresh.update({"auto_verified": True, "single_frame": True,
                      "ok": True, "shot": shot_name})
        return {
            "ok": True, "figure_path": str(fig.resolve()),
            "figure_sha256": sha, "source_frame": str(raw.resolve()),
            "source_frame_sha256": sha, "width": int(w), "height": int(h),
            "crop": crop, "overlap": fresh,
            "moved": state.get("moved"), "band_used": bool(state.get("band_used")),
            "pushed_topmost": state.get("pushed", []),
        }
    finally:
        restore_overlap(state)
