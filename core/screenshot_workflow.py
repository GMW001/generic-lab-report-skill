# -*- coding: utf-8 -*-
"""Opt-in Windows recipe runner. Evidence is observed, not supplied by JSON."""
from collections.abc import Mapping
import hashlib
import json
import os
from pathlib import Path
import subprocess
import tempfile
import sys
import time

from . import screenshots
from .screenshot_declarative import (
    DeclarativeRecipeError, _now_iso, _snapshot_hashes, _resolve_source_entries,
)

_SCRIPTS = Path(__file__).resolve().parents[1] / "integrations" / "ide-run-capture" / "scripts"
_ACTIONS = {"focus", "hotkey", "text", "click"}


def _fail(code, message, hint):
    raise DeclarativeRecipeError(
        code, message, next_actions=[{"action": code, "hint": hint}])


def validate_workflow(recipe, layout):
    flow = recipe["workflow"]
    if not isinstance(flow, Mapping):
        raise ValueError("recipe.workflow 必须是对象")
    unknown = set(flow) - {"command", "cwd", "steps"}
    if unknown:
        raise ValueError("未知 workflow 字段：%s" % sorted(unknown))
    if set(recipe) - {"workflow", "windows", "layout"}:
        raise ValueError("workflow recipe 只接受 workflow、windows 和可选 layout")
    mode = recipe.get("layout")
    allowed = {"single_window": (None, "single_window"),
               "overlay": (None, "overlay"),
               "side_by_side": (None, "horizontal", "vertical"),
               "ide_plus_gui": (None, "ide_plus_gui")}
    if mode not in allowed[layout]:
        raise ValueError("recipe.layout 与适配器布局不一致")
    command = flow.get("command")
    if (not isinstance(command, list) or not command
            or any(not isinstance(v, str) or not v.strip() for v in command)
            or not Path(command[0]).is_absolute()
            or Path(command[0]).suffix.lower() != ".exe"):
        raise ValueError("workflow.command 必须是 [绝对路径.exe, 参数...]；不支持 shell/脚本包装器")
    if "cwd" in flow and (not isinstance(flow["cwd"], str) or not Path(flow["cwd"]).is_absolute()):
        raise ValueError("workflow.cwd 必须是绝对路径")
    windows = recipe.get("windows")
    count = 1 if layout == "single_window" else 2
    if (not isinstance(windows, list) or len(windows) != count
            or any(not isinstance(w, dict) or set(w) != {"title_contains"}
                   or not isinstance(w["title_contains"], str) or not w["title_contains"].strip()
                   for w in windows)):
        raise ValueError("该布局需要 %d 个只含非空 title_contains 的窗口选择器，目标程序写在最后" % count)
    steps = flow.get("steps")
    if not isinstance(steps, list) or (count == 2 and not steps):
        raise ValueError("workflow.steps 必须为数组；双窗证据至少需要一个带变化核验的交互")
    for step in steps:
        if not isinstance(step, dict) or step.get("action") not in _ACTIONS:
            raise ValueError("步骤只支持 focus / hotkey / text / click")
        act = step["action"]
        field = {"hotkey": "keys", "text": "text", "click": "target"}.get(act)
        options = {"action", "label", "roi"} | ({field} if field else set())
        if set(step) - options or (field and field not in step):
            raise ValueError("步骤字段不适用或缺少 %s" % field)
        if act == "hotkey":
            keys = step["keys"]
            parts = keys.split("+") if isinstance(keys, str) else keys
            if (not isinstance(parts, list) or not parts
                    or any(not isinstance(k, str) or not k.strip() for k in parts)):
                raise ValueError("hotkey.keys 必须是非空按键字符串或数组")
            normalized = {k.lower().strip() for k in parts}
            if normalized & {"win", "windows", "lwin", "rwin"} or (
                    normalized & {"alt"} and normalized & {"tab", "escape", "esc", "space"}):
                raise ValueError("不支持会接管桌面的系统热键；配置目标窗口内的按键")
        if act == "text" and not isinstance(step["text"], str):
            raise ValueError("text 必须是字符串")
        if act == "click" and not isinstance(step["target"], (dict, list)):
            raise ValueError("click.target 需要相对坐标 [x,y] 或定位器对象")
        roi = step.get("roi")
        if roi is not None and (not isinstance(roi, list) or len(roi) != 4
                or any(type(v) is not int for v in roi)
                or min(roi[:2]) < 0 or min(roi[2:]) <= 0):
            raise ValueError("step.roi 须为 [x,y,w,h]，起点非负、宽高为正")
        if "label" in step and not isinstance(step["label"], str):
            raise ValueError("step.label 须为文本")
    if count == 2 and all(step["action"] == "focus" for step in steps):
        raise ValueError("双窗需要至少一个可验证的输入动作，不能只聚焦")


def _shared_tools():
    # Use the same Win32/DWM and locator utilities as the script adapters.
    if str(_SCRIPTS) not in sys.path:
        sys.path.insert(0, str(_SCRIPTS))
    import win_ui
    import overlap_capture
    import target_locator
    import image_diff
    return win_ui, overlap_capture, target_locator, image_diff


def _resolve_window(win_ui, spec, pid=None):
    title = spec["title_contains"]
    rows = [w for w in win_ui.list_windows(title)
            if pid is None or w["pid"] == pid]
    if len(rows) > 1:
        _fail("window_ambiguous", "多个窗口匹配 %r" % title,
              "用 screenshot-list 查看标题/PID，收紧 windows[].title_contains 后重跑。")
    return rows[0] if rows else None


def _hash(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def _record(path, role, info=None):
    row = {k: v for k, v in (info or {}).items()
           if k in ("width", "height", "content_coverage", "fallback_reason", "capture_warning")}
    return {**row, "role": role, "path": str(path), "sha256": _hash(path),
            "method": (info or {}).get("method_used", "auto")}


def _check_screen_window(win_ui, overlap_capture, hwnd):
    rows = overlap_capture._zorder_windows()
    target = next((row for row in rows if row["hwnd"] == hwnd), None)
    if target is None or win_ui.get_foreground_window() != hwnd:
        _fail("capture_obstructed", "无法确认屏幕回退捕获的是目标窗口",
              "解锁桌面，把目标窗口完整置于可见前台，然后重跑。")
    for row in rows:
        if row["hwnd"] == hwnd:
            break
        if overlap_capture._intersect(row["rect"], target["rect"]):
            _fail("capture_obstructed", "目标窗口上方仍有遮挡",
                  "关闭或移开置顶/浮动窗口，不要把其他窗口画面当证据。")


def _review(layout, captures, composite):
    """Objective pixel precheck; the user still reviews content and formatting."""
    from PIL import Image, ImageStat

    def nonblank(image, threshold):
        gray = image.convert("L")
        lo, hi = gray.getextrema()
        return gray.width >= 80 and gray.height >= 60 and hi - lo >= 24             and ImageStat.Stat(gray).stddev[0] >= threshold

    checks = {}
    for cap in captures:
        with Image.open(cap["path"]) as image:
            checks[cap["role"]] = nonblank(image, 8 if cap["role"] == "app" else 6)
    if layout == "overlay":
        # Validate the base pixels that are actually visible around the top
        # layer. Raw-window review alone would accept a fully covered base.
        with Image.open(composite["path"]) as image:
            x, y, w, h = composite["overlay_rect"]
            bands = [(0, 0, image.width, y), (0, y+h, image.width, image.height),
                     (0, y, x, y+h), (x+w, y, image.width, y+h)]
            exposed = image.width * image.height - w * h
            checks["ide"] &= (exposed >= 0.12 * image.width * image.height
                              and any(nonblank(image.crop(b), 6) for b in bands
                                      if b[2] > b[0] and b[3] > b[1]))
    if layout == "ide_plus_gui":
        ov = composite["overlap"]
        cx, cy, cw, ch = ov["crop"]
        x0, y0, x1, y1 = ov["app_rect"]
        x, y = max(0, x0-cx), max(0, y0-cy)
        r, b = min(cw, x1-cx), min(ch, y1-cy)
        with Image.open(composite["path"]) as image:
            checks["app"] &= r > x and b > y and nonblank(image.crop((x, y, r, b)), 8)
            bands = [(0, 0, cw, y), (0, b, cw, ch), (0, y, x, b), (r, y, cw, b)]
            exposed = cw * ch - max(0, r-x) * max(0, b-y)
            checks["ide"] &= (exposed >= 0.12 * cw * ch
                              and any(nonblank(image.crop(b), 6) for b in bands
                                      if b[2] > b[0] and b[3] > b[1]))
    if not all(checks.values()):
        _fail("visual_review_failed", "原始窗口或成品可见区域不足",
              "打开可读内容，检查遮挡、窗口大小和显示比例后重跑。")
    return {"reviewed": True, "code_visible": checks["ide"],
            "gui_visible": checks.get("app", False),
            "overlap_confirmed": layout == "ide_plus_gui",
            "human_reviewed": False, "review_type": "automatic_pixel_check"}


def execute_workflow(adapter, request, plan, deadline):
    if os.name != "nt":
        _fail("desktop_unavailable", "声明式工作流需要 Windows 交互桌面",
              "在目标软件所在 Windows 桌面、同等完整性普通终端运行。")
    recipe, layout = plan["workflow_recipe"], plan["layout"]
    flow = recipe["workflow"]
    req, ctx = request["requirement"], request["context"]
    start, started = time.monotonic(), _now_iso()
    deadline = deadline if deadline is not None else start + 120
    out = Path(plan["out_dir"])
    # Exclusive subdirectory prevents old or concurrent evidence reuse.
    run_dir = Path(tempfile.mkdtemp(prefix="workflow-", dir=out))
    win_ui, overlap_capture, locator, image_diff = _shared_tools()
    if layout != "single_window" or any(s["action"] != "focus" for s in flow["steps"]):
        try:
            from PIL import Image  # noqa: F401
        except ImportError:
            _fail("dependency_missing", "交互差异与双窗像素检查需要 Pillow",
                  "改用已安装 Pillow 的解释器，不关闭证据门禁。")
    for step in flow["steps"]:
        if step["action"] == "hotkey":
            try:
                win_ui.parse_hotkey(step["keys"])
            except ValueError as exc:
                _fail("recipe_invalid", str(exc), "用目标窗口能识别的按键组合，例如 ctrl+a。")
    sources = _resolve_source_entries(ctx.get("source_files"), ctx)
    hashes = _snapshot_hashes(sources)
    if any(str(path.resolve()) not in hashes for path in sources):
        _fail("source_missing", "本次源码路径不可读", "更正 context.source_files 后重跑。")
    if time.monotonic() >= deadline:
        _fail("adapter_timeout", "启动前已超过时限", "调大 timeout_s，检查启动条件。")

    def remaining():
        return max(0.0, deadline - time.monotonic())

    try:
        proc = subprocess.Popen(flow["command"], cwd=flow.get("cwd"), shell=False)
    except OSError as exc:
        _fail("launch_failed", str(exc), "核对 workflow.command 的 exe、参数、工作目录和权限。")
    app = None
    prior_foreground = win_ui.get_foreground_window()
    try:
        while remaining():
            if proc.poll() is not None:
                _fail("run_process_exited", "启动进程过早退出：%s" % proc.returncode,
                      "使用真正拥有目标窗口的独立 exe；不接受转交已有实例的启动器。")
            app = _resolve_window(win_ui, recipe["windows"][-1], proc.pid)
            if app:
                break
            time.sleep(min(0.15, remaining()))
        if app is None:
            _fail("window_not_found", "未找到由本次启动进程拥有的窗口",
                  "用 screenshot-list 核对 PID/标题，检查重定向到后台实例、权限或启动超时。")
        hwnd = app["hwnd"]
        if not win_ui.focus_window(hwnd):
            _fail("focus_failed", "无法确认目标窗口在前台",
                  "解锁交互桌面并检查完整性/遮挡；本次未向其他窗口发键。")
        def probe(path):
            _check_screen_window(win_ui, overlap_capture, hwnd)
            info = win_ui.capture_window(hwnd, path, allow_screen_fallback=False)
            if info.get("fallback_reason"):
                unguarded = {"hwnd": hwnd, "method": "screen"}
                info = screenshots._capture_recipe_impl(
                    {"windows": [unguarded]}, path,
                    screen_guard=lambda h: _check_screen_window(win_ui, overlap_capture, h)
                )["windows"][0]
            if info.get("capture_warning"):
                _fail("capture_failed", "交互证据疑似 DPI 裁切", "核对 DPI、窗口大小后重跑。")
            _check_screen_window(win_ui, overlap_capture, hwnd)

        interactions = []
        for i, step in enumerate(flow["steps"]):
            if not remaining():
                _fail("adapter_timeout", "交互到达超时", "调整 timeout_s 或减少步骤。")
            if (win_ui.get_window(hwnd) or {}).get("pid") != proc.pid:
                _fail("window_changed", "本次进程的原始目标窗口已变化",
                      "该工作流只向一个受跟踪窗口输入；不要配置跨窗口交互。")
            if not win_ui.focus_window(hwnd):
                _fail("focus_failed", "交互前无法确认目标在前台", "处理遮挡或权限问题后重试。")
            action = step["action"]
            if action == "focus":
                continue
            before = run_dir / ("step_%02d_before.png" % i)
            after = run_dir / ("step_%02d_after.png" % i)
            probe(before)
            if win_ui.get_foreground_window() != hwnd or proc.poll() is not None:
                _fail("focus_failed", "输入前目标失去焦点或进程结束", "检查弹窗和桌面权限后重试。")
            if action == "click":
                rect = screenshots._window_rect(hwnd)
                try:
                    target = locator.locate(step["target"], rect, {}, hwnd=hwnd, app_image=str(before))
                except locator.LocatorError as exc:
                    _fail("target_invalid", str(exc), "检查定位器依赖、控件条件或相对坐标。")
                x, y = target["x"], target["y"]
                if not (rect[0] <= x < rect[2] and rect[1] <= y < rect[3]) or win_ui.get_foreground_window() != hwnd:
                    _fail("target_invalid", "点击目标越过窗口边界或失去前台", "重新校准窗口坐标/DPI。")
                win_ui.click_screen(x, y)
            elif action == "hotkey":
                win_ui.send_hotkey(step["keys"])
            else:
                win_ui.paste_text(step["text"])
            cap = None
            step_deadline = min(deadline, time.monotonic() + 5.0)
            while time.monotonic() < step_deadline:
                if win_ui.get_foreground_window() != hwnd or proc.poll() is not None:
                    _fail("focus_failed", "交互后目标窗口被替换、失焦或已退出", "检查窗口弹出和退出时序。")
                probe(after)
                cap = image_diff.compare_files(str(before), str(after), roi=step.get("roi"))
                if cap["changed"] and not cap.get("size_mismatch"):
                    break
                time.sleep(min(0.15, remaining()))
            if not cap or not cap["changed"] or cap.get("size_mismatch"):
                _fail("interaction_no_effect", "步骤 %d 没有观察到有效像素变化" % (i+1),
                      "核对目标控件和 ROI；对动画区域用固定 ROI，禁止填假交互。")
            interactions.append({"step": step.get("label") or action, "pass": True,
                                 "actual": "真实交互后观察到 ROI 像素变化",
                                 "evidence": str(after), "before": str(before),
                                 "change_detection": cap})

        # Pin exact HWNDs after resolving once. Inputs are never sent to the base.
        base = None if layout == "single_window" else _resolve_window(win_ui, recipe["windows"][0])
        if layout != "single_window" and (base is None or base["hwnd"] == hwnd):
            _fail("window_not_found", "双窗需要可定位且不同的底图窗口",
                  "先打开包含报告所需源码/参考内容的窗口，使用唯一标题。")
        figure = run_dir / "fig_result.png"
        raw_specs = [{"hwnd": hwnd}] if base is None else [{"hwnd": base["hwnd"]}, {"hwnd": hwnd}]
        def before_screen_grab(target):
            _check_screen_window(win_ui, overlap_capture, target)

        def raw_capture(spec, path, raw_dir=None):
            try:
                return screenshots._capture_recipe_impl(
                    spec, path, raw_dir=raw_dir, screen_guard=before_screen_grab)
            except (OSError, LookupError) as exc:
                _fail("capture_failed", str(exc), "检查焦点、遮挡和目标窗口是否仍在；拒绝交付。")

        if layout == "ide_plus_gui":
            captures = []
            for role, spec in zip(("ide", "app"), raw_specs):
                path = run_dir / ("raw_%s.png" % role)
                raw = raw_capture({"windows": [spec]}, path)["windows"][0]
                captures.append(_record(path, role, raw))
            try:
                ov = overlap_capture.capture_overlap(base["hwnd"], hwnd, run_dir, "result")
            except overlap_capture.OverlapError as exc:
                _fail("overlap_failed", str(exc), "调整窗口尺寸/位置或关闭遮挡。不会改用拼接。")
            composite = {"source_frame": ov["source_frame"], "source_frame_sha256": ov["source_frame_sha256"],
                         "overlap": ov["overlap"], "single_frame": True, "composite": False,
                         "overlap_confirmed": True, "auto_verified": True}
        else:
            capture = raw_capture(
                {"windows": raw_specs, "layout": ("overlay" if layout == "overlay"
                                                 else recipe.get("layout") or "horizontal")
                 if base is not None else "horizontal"}, figure,
                raw_dir=run_dir if base is not None else None)
            captures = [_record(c.get("raw_path") or figure, role, c)
                        for role, c in zip(("ide", "app"), capture["windows"])]
            composite = {"single_frame": base is None, "composite": base is not None,
                         "overlap_confirmed": False}
            if layout == "overlay":
                meta = capture["overlay"]
                composite["overlay_rect"] = [meta[k] for k in ("x", "y", "width", "height")]
        composite.update(path=str(figure), sha256=_hash(figure), layout=layout,
                         slot=req.get("slot"), shot="result",
                         inputs=[{**c, "label": "实拍"} for c in captures])
        review = _review(layout, captures, composite) if base is not None else None
        if (win_ui.get_window(hwnd) or {}).get("pid") != proc.pid:
            _fail("window_changed", "抓图后目标窗口身份已变化", "核对本次启动路径和窗口生命周期。")
        if not remaining():
            _fail("adapter_timeout", "抓图已超时，无法完成退出观察", "检查窗口与 DPI 或增大超时。")
        if proc.poll() is None:
            win_ui.close_window(hwnd, timeout=min(4.0, remaining()))
        try:
            rc = proc.wait(timeout=min(8.0, remaining()))
        except subprocess.TimeoutExpired:
            _fail("exit_unobserved", "关闭窗口后目标进程未退出",
                  "处理保存对话框或后台常驻；无法观察实际退出则不交付。")
        if rc != 0:
            _fail("run_exit_nonzero", "本次目标进程退出码 %d" % rc, "修复软件运行错误后重跑。")
    finally:
        if proc.poll() is None:
            # Never force-kill and treat that exit as evidence. Request close
            # only for our own verified window; a dialog may still need user action.
            if app:
                try:
                    current = win_ui.get_window(app["hwnd"])
                    if current and current["pid"] == proc.pid:
                        win_ui.close_window(app["hwnd"], timeout=0.25)
                except (OSError, DeclarativeRecipeError):
                    pass
        if prior_foreground and (win_ui.get_window(prior_foreground) is not None):
            win_ui.focus_window(prior_foreground, allow_alt_trick=False)

    if _snapshot_hashes(sources) != hashes:
        _fail("source_changed", "本次运行修改了所声明源码", "核对改动并在独立项目副本中重跑。")
    manifest = {
        "schema_version": 1, "kind": "gui" if layout == "ide_plus_gui" else "console",
        "layout": layout, "tool": "declarative_workflow",
        "run_id": "decl-" + str(request["request_id"]), "part_id": req.get("part_id"),
        "captures": captures, "composites": [composite] if base is not None else [],
        "interactions": interactions, "source_files": [{"path": str(p), "sha256": digest}
                                                        for p, digest in hashes.items()],
        "run": {"started_at": started, "capture_only": False, "pid": proc.pid,
                "exit_code": rc, "exit_code_observed": True,
                "exit_code_source": "windows_spawned_process_wait"},
        "cleanup": {"temp_files_removed": True, "user_files_restored": True,
                    "notes": "受跟踪进程已退出，声明的源码哈希未变化；证据保留。"},
        "visual_review": review, "workflow": {"primary_shot": "result"},
    }
    if base is None:
        captures[0].update(slot=req.get("slot"), layout=layout, shot="result",
                           single_frame=True, composite=False, overlap_confirmed=False)
    run_path = out / "run.json"
    run_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    result = {"ok": True, "status": "success", "adapter_id": adapter["adapter_id"],
              "adapter_kind": "declarative_recipe", "software_id": req["software_id"],
              "scene": req["scene"], "layout": layout, "slot": req.get("slot"),
              "part_id": req.get("part_id"), "request_id": request["request_id"],
              "error": None, "error_code": None, "next_actions": [],
              "evidence": {"run_json": "run.json", "figures": [{k: composite[k] for k in
                           ("path", "sha256", "slot", "layout", "shot", "single_frame",
                            "composite", "overlap_confirmed")}]},
              "timings": {"total_ms": round((time.monotonic()-start)*1000), "stages": {}}}
    return {"returncode": 0, "result": result}
