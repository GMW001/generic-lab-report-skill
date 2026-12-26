#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Run the current file in the configured IDE and capture raw evidence windows.

What it can do automatically (driven by an IDE profile/recipe):
  * launch/attach to a dedicated project window;
  * open a file via Go to File (safe popup detection);
  * send Shift+F10, wait for a real app window (Tkinter etc.), capture raw PNGs;
  * capture-only mode for subsequent GUI states after real CUA interactions.

It cannot click arbitrary Tk buttons, read the IDE exit code, or decide whether
a GUI state is correct.  Those remain CUA/Agent evidence steps.
"""
import argparse
import datetime
import hashlib
import json
from pathlib import Path
import shutil
import sys
import time
import uuid

sys.path.insert(0, str(Path(__file__).resolve().parent))
import win_ui  # noqa: E402
from open_file import (  # noqa: E402
    _area, _default_ide_exe, launch_project, open_file_via_cli,
    open_file_via_goto,
)
from next_actions import actions_for_error  # noqa: E402
import ide_profile  # noqa: E402
import image_diff  # noqa: E402
import overlap_capture  # noqa: E402


def _sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def _sha256(path):
    return _sha256_file(path)


def _now():
    return datetime.datetime.now().astimezone().isoformat(timespec="seconds")


def _load_recipe(path):
    if not path:
        return {}
    obj = json.loads(Path(path).read_text(encoding="utf-8-sig"))
    return obj if isinstance(obj, dict) else {}


def merge_capture_state(existing_run, result, capture_path=None):
    """Append one capture-only state to the canonical run.json (no manual merge)."""
    seen = {(c.get("path"), c.get("sha256"))
            for c in existing_run.get("captures", [])}
    for cap in result.get("captures", []):
        key = (cap.get("path"), cap.get("sha256"))
        if key not in seen:
            existing_run.setdefault("captures", []).append(cap)
            seen.add(key)
    comp_seen = {c.get("path") for c in existing_run.get("composites", [])}
    for comp in result.get("composites", []):
        if comp.get("path") not in comp_seen:
            existing_run.setdefault("composites", []).append(comp)
            comp_seen.add(comp.get("path"))
    first_comp = (result.get("composites") or [{}])[0]
    existing_run.setdefault("states", []).append({
        "shot_name": result.get("shot_name"),
        "recorded_at": result.get("recorded_at"),
        "captures": result.get("captures", []),
        "app": result.get("app"),
        "ide": result.get("ide"),
        "sha_unchanged_from_prev_shot": result.get("sha_unchanged_from_prev_shot"),
        "change_detection": result.get("change_detection"),
        "stability": result.get("stability"),
        "overlap": result.get("overlap"),
        "overlap_confirmed": result.get("overlap_confirmed"),
        "composite": first_comp.get("path"),
    })
    existing_run["sha_unchanged_from_prev_shot"] = result.get(
        "sha_unchanged_from_prev_shot")
    existing_run["change_detection"] = result.get("change_detection")
    existing_run["stability"] = result.get("stability")
    existing_run["overlap"] = result.get("overlap")
    existing_run["overlap_confirmed"] = bool(
        existing_run.get("overlap_confirmed") or result.get("overlap_confirmed"))
    if capture_path:
        existing_run.setdefault("capture_files", []).append(Path(capture_path).name)
    return existing_run


def _find_app_window(app_titles, before_hwnds, ide_hwnd, new_window=False):
    """Find a visible non-IDE app window matching title list or newly appeared."""
    wins = win_ui.list_windows()
    for w in wins:
        if int(w["hwnd"]) == int(ide_hwnd):
            continue
        if app_titles:
            if any(t.lower() in w["title"].lower() for t in app_titles):
                return w
        elif new_window and int(w["hwnd"]) not in before_hwnds:
            return w
    return None


def _capture(role, hwnd, out_dir, shot_name):
    path = out_dir / ("raw_%s_%s.png" % (role, shot_name))
    info = win_ui.capture_window(hwnd, path)
    info["role"] = role
    info["sha256"] = _sha256(path)
    return info


def main(argv=None):
    ap = argparse.ArgumentParser(
        description="IDE profile 驱动运行 + 原始窗口截图（Windows 实机辅助；GUI 交互仍需 CUA）")
    ap.add_argument("--recipe", help="recipes/*.json")
    ap.add_argument("--project", help="专用项目目录（建议绝对路径）")
    ap.add_argument("--ide-title", help="主窗口标题片段；默认用项目目录名")
    ap.add_argument("--ide-exe", help="IDE 可执行文件（profile.ide_exe 的覆盖；--launch 时使用）")
    ap.add_argument("--file", help="要打开的 .py 文件名")
    ap.add_argument("--out-dir", required=True, help="证据目录（raw PNG / run.json）")
    ap.add_argument("--shot-name", default="run", help="截图/证据短名，如 canvas")
    ap.add_argument("--launch", action="store_true", help="没有项目窗口时启动专用项目")
    ap.add_argument("--no-open-file", action="store_true", help="不要执行 Go to File")
    ap.add_argument("--run-hotkey", help="默认 shift+f10")
    ap.add_argument("--wait-after-run", type=float, help="等待运行/窗口出现秒数")
    ap.add_argument("--wait-app-timeout", type=float, default=12.0)
    ap.add_argument("--settle", type=float, help="截图前额外等待秒数")
    ap.add_argument("--wait-stable", action="store_true",
                    help="截图前等连续两帧稳定（替代固定 settle）；需 Pillow")
    ap.add_argument("--stable-timeout", type=float, default=4.0)
    ap.add_argument("--stable-interval", type=float, default=0.15)
    ap.add_argument("--stable-initial-delay", type=float, default=0.15,
                    help="稳定等待前的最小等待（避免抓到尚未绘制的空白第一帧）")
    ap.add_argument("--stable-threshold", type=float, default=0.12,
                    help="稳定判定：单像素最大通道差阈值（0-1）")
    ap.add_argument("--stable-max-diff-pixels", type=int, default=120)
    ap.add_argument("--stable-max-diff-ratio", type=float, default=0.0015)
    ap.add_argument("--diff-roi", help="变化判定 ROI [x,y,w,h]（相对 app 窗口图）")
    ap.add_argument("--diff-ignore", action="append", default=[],
                    help="变化判定忽略区域 [x,y,w,h]（可重复）")
    ap.add_argument("--diff-threshold", type=float, default=0.1)
    ap.add_argument("--diff-max-pixels", type=int, default=0)
    ap.add_argument("--diff-max-ratio", type=float, default=0.0)
    ap.add_argument("--diff-out", help="把 before/after 差异图写到该 PNG")
    ap.add_argument("--allow-no-overlap", action="store_true",
                    help="GUI 也允许没有单帧重叠证据（仅旧流程/调试；ide_plus_gui 验收不接受）")
    ap.add_argument("--overlap-min-ratio", type=float, default=None,
                    help="app 面积中必须落在 IDE 内的比例（默认 0.5）")
    ap.add_argument("--overlap-placement", default=None,
                    choices=["auto", "preserve", "center", "top-left", "bottom-right"])
    ap.add_argument("--overlap-ignore-title", action="append", default=[])
    ap.add_argument("--overlap-ignore-class", action="append", default=[])
    ap.add_argument("--app-title", action="append", help="期望的独立 GUI 窗口标题片段（可重复）")
    ap.add_argument("--wait-new-window", action="store_true",
                    help="没有指定 app-title 时，等待运行后新出现的非 IDE 窗口")
    ap.add_argument("--capture-only", action="store_true",
                    help="不运行：只截当前 IDE/指定 app 窗口（用于交互后的后续状态）")
    ap.add_argument("--no-ide-capture", action="store_true")
    ap.add_argument("--no-app-capture", action="store_true")
    ap.add_argument("--dry-run", action="store_true", help="只打印计划，不发送任何输入")
    args = ap.parse_args(argv)

    try:
        recipe = _load_recipe(args.recipe)
        kind = recipe.get("kind") or ("gui" if recipe.get("app_titles") else "console")
        recipe_project = args.project
        ide_label = str(recipe.get("ide_label") or recipe.get("ide_kind") or "IDE")
        ide_title_hints = ide_profile.title_hints(
            recipe, recipe_project, args.file, override=args.ide_title)
        app_titles = (args.app_title if args.app_title is not None
                      else [str(x) for x in recipe.get("app_titles", [])])
        wait_new_window = bool(args.wait_new_window or recipe.get("wait_new_window"))
        wait_after = (args.wait_after_run if args.wait_after_run is not None
                      else float(recipe.get("wait_after_run_s", 3.0)))
        settle = (args.settle if args.settle is not None
                  else float(recipe.get("settle_s", 0.8)))
        run_hotkey = args.run_hotkey or recipe.get("run_hotkey")
        if not run_hotkey:
            raise ValueError(
                "profile/recipe 缺少 run_hotkey：必须声明如何在该 IDE 里 Run 当前文件"
                "（PyCharm 示例 [\"shift\",\"f10\"]；VS Code 示例 [\"ctrl\",\"f5\"]）")
        capture_cfg = recipe.get("capture") or {}
        capture_ide = (not args.no_ide_capture) and capture_cfg.get("ide", True)
        capture_app = (not args.no_app_capture) and capture_cfg.get("app", kind == "gui")
        open_file = (bool(args.file) and not args.no_open_file
                     and not args.capture_only
                     and (recipe.get("open_file", True) if args.file else False))
        out_dir = Path(args.out_dir)
        out_dir.mkdir(parents=True, exist_ok=True)
        existing_run = {}
        if args.capture_only and (out_dir / "run.json").is_file():
            try:
                existing_run = json.loads((out_dir / "run.json").read_text(encoding="utf-8-sig"))
            except Exception:
                existing_run = {}
        run_id = existing_run.get("run_id") or (
            datetime.datetime.now().strftime("%Y%m%d-%H%M%S") + "-" + uuid.uuid4().hex[:6])
        layout = recipe.get("layout") or ("ide_plus_gui" if kind == "gui" else "single_window")
        overlap_cfg = dict(recipe.get("overlap") or {})
        if args.overlap_min_ratio is not None:
            overlap_cfg["min_ratio"] = args.overlap_min_ratio
        if args.overlap_placement is not None:
            overlap_cfg["placement"] = args.overlap_placement
        overlap_cfg["ignore_titles"] = (
            list(overlap_cfg.get("ignore_titles") or []) + list(args.overlap_ignore_title))
        overlap_cfg["ignore_classes"] = (
            list(overlap_cfg.get("ignore_classes") or []) + list(args.overlap_ignore_class))
        require_overlap = bool(
            kind == "gui" and layout == "ide_plus_gui"
            and not args.allow_no_overlap)
        plan = {
            "kind": kind, "project": recipe_project, "ide_title_hints": ide_title_hints,
            "ide_label": ide_label,
            "file": args.file, "open_file": open_file,
            "run_hotkey": run_hotkey, "app_titles": app_titles,
            "wait_new_window": wait_new_window,
            "capture_only": bool(args.capture_only),
            "capture_ide": bool(capture_ide), "capture_app": bool(capture_app),
            "wait_stable": bool(args.wait_stable),
            "stable_timeout": args.stable_timeout,
            "stable_initial_delay": args.stable_initial_delay,
            "diff_roi": args.diff_roi,
            "diff_ignore": args.diff_ignore,
            "diff_threshold": args.diff_threshold,
            "diff_max_pixels": args.diff_max_pixels,
            "diff_max_ratio": args.diff_max_ratio,
            "require_overlap": require_overlap,
            "overlap": overlap_cfg,
        }
        if args.dry_run:
            print(json.dumps({"dry_run": True, "plan": plan}, ensure_ascii=False, indent=2))
            return 0

        if args.project and not Path(args.project).is_dir():
            raise FileNotFoundError("项目目录不存在：%s" % args.project)
        ide = None
        try:
            ide = ide_profile.find_ide_window(recipe, args.project, args.file,
                                              override=args.ide_title)
        except LookupError:
            if not args.launch:
                raise
        if ide is None:
            exe = args.ide_exe or recipe.get("ide_exe") or _default_ide_exe()
            launched = launch_project(exe, args.project,
                                      (ide_title_hints or [Path(args.project).name])[0])
            ide = max(launched["windows"], key=_area)
        ide_hwnd = int(ide["hwnd"])

        open_info = None
        if open_file:
            if ide_profile.open_method(recipe) == "goto_file":
                open_info = open_file_via_goto(ide, args.file)
            else:
                exe = args.ide_exe or recipe.get("ide_exe") or _default_ide_exe()
                open_info = open_file_via_cli(
                    exe, args.project, args.file, profile=recipe,
                    timeout=min(30.0, max(10.0, args.wait_app_timeout)))
            refreshed = win_ui.get_window(ide_hwnd)
            if refreshed:
                ide = refreshed

        before_run = win_ui.list_windows()
        before_hwnds = {int(w["hwnd"]) for w in before_run}
        started_at = _now()
        app = None
        run_meta = {
            "hotkey": run_hotkey if not args.capture_only else None,
            "started_at": started_at,
            "capture_only": bool(args.capture_only),
            "exit_code": None,
            "exit_code_observed": False,
        }
        if not args.capture_only:
            if not win_ui.focus_window(ide_hwnd):
                raise RuntimeError("无法聚焦 IDE（可能锁屏/权限不同）；未发送运行热键")
            win_ui.send_hotkey(run_hotkey)
            want_app = bool(app_titles) or wait_new_window or kind == "gui"
            if want_app and not args.no_app_capture:
                def _look():
                    return _find_app_window(app_titles, before_hwnds, ide_hwnd,
                                            new_window=wait_new_window or not app_titles)
                app = win_ui.wait_for_condition(_look, timeout=args.wait_app_timeout)
                if app is None:
                    # Save a diagnostic screenshot of the IDE, but do not claim success.
                    diagnostic = []
                    try:
                        if capture_ide:
                            diagnostic.append(_capture("ide", ide_hwnd, out_dir,
                                                       args.shot_name))
                    except Exception:
                        pass
                    visible = [{"hwnd": w["hwnd"], "title": w["title"]}
                               for w in win_ui.list_windows()[:30]]
                    err = {
                        "schema_version": 1, "kind": kind, "shot_name": args.shot_name,
                        "ok": False,
                        "error_code": "gui_window_not_found",
                        "error": "运行后 %.1fs 内未找到期望的 GUI 窗口（%s）" %
                                 (args.wait_app_timeout, app_titles or "new window"),
                        "visible_windows": visible,
                        "captures": diagnostic,
                        "next_actions": [
                            {"action": "check_run_panel",
                             "hint": "先看 %s Run 面板：若 exit code 5 / Permission denied / "
                                     "无输出，是受限工具链启动 IDE 的权限链问题；用 CUA open_app "
                                     "在独立桌面会话重启 IDE，不要从受限 agent shell 启动。"
                                     % ide_label},
                            {"action": "focus_restore",
                             "hint": "窗口可能最小化/失焦：python scripts/focus_window.py --list；"
                                     "再用 focus_window.py --hwnd <hwnd>。CUA 看不到最小化窗口时"
                                     "不要连续点击。"},
                            {"action": "check_app_title",
                             "hint": "确认 --app-title/recipe.app_titles 与真实窗口标题一致，"
                                     "或使用 --wait-new-window。"},
                        ],
                    }
                    (out_dir / "run.json").write_text(
                        json.dumps(err, ensure_ascii=False, indent=2) + "\n",
                        encoding="utf-8")
                    print(json.dumps(err, ensure_ascii=False, indent=2), file=sys.stderr)
                    return 2
            else:
                time.sleep(wait_after)
            if app is not None and not args.wait_stable:
                time.sleep(settle)
        else:
            # Subsequent state capture.  --no-app-capture allows an IDE-only
            # screenshot (e.g. final Run-panel exit code after the GUI closed).
            if args.no_app_capture:
                app = None
            elif app_titles:
                app = _find_app_window(app_titles, before_hwnds, ide_hwnd,
                                       new_window=wait_new_window)
                if app is None:
                    raise LookupError("当前没有匹配的 app 窗口：%s" % app_titles)
            elif wait_new_window:
                app = _find_app_window([], before_hwnds, ide_hwnd, new_window=True)
                if app is None:
                    raise LookupError("当前没有新的非 IDE 窗口")
            else:
                app = None

        # Frame-stability wait (Playwright-style: two consecutive stable
        # frames).  This replaces the fixed settle sleep when enabled and
        # reuses the last stable probe as the raw_app evidence image.
        stable_info = None
        stability = None
        probe_paths = []
        if args.wait_stable and app is not None and capture_app \
                and not args.no_app_capture:
            try:
                time.sleep(max(0.0, min(args.stable_initial_delay,
                                        args.stable_timeout)))
                probe_paths = [out_dir / "_stable_probe_a.png",
                               out_dir / "_stable_probe_b.png"]

                def _probe(index):
                    p = probe_paths[index % 2]
                    info = win_ui.capture_window(int(app["hwnd"]), str(p))
                    return {"path": str(p), "info": info}

                st = image_diff.wait_for_stable(
                    _probe, timeout=args.stable_timeout,
                    interval=args.stable_interval,
                    threshold=args.stable_threshold,
                    max_diff_pixels=args.stable_max_diff_pixels,
                    max_diff_ratio=args.stable_max_diff_ratio)
                stability = {k: v for k, v in st.items()
                             if k not in ("path", "info")}
                src = st.get("path")
                if src and Path(src).is_file():
                    final_app = out_dir / ("raw_app_%s.png" % args.shot_name)
                    shutil.copyfile(src, final_app)
                    info = dict((st.get("info") or {}).get("info") or {})
                    info.update({
                        "path": str(final_app.resolve()), "role": "app",
                        "sha256": _sha256_file(final_app),
                        "stability_reused": True,
                    })
                    stable_info = info
                    stability["output"] = str(final_app.resolve())
                else:
                    stability["stable"] = False
                    stability["error"] = "稳定等待未返回可用截图"
            except Exception as exc:
                stability = {"stable": False, "error": str(exc)}
            finally:
                for p in probe_paths:
                    try:
                        p.unlink()
                    except OSError:
                        pass

        captures = []
        if capture_ide:
            captures.append(_capture("ide", ide_hwnd, out_dir, args.shot_name))
        if app is not None and capture_app:
            if stable_info is not None:
                captures.append(stable_info)
            else:
                captures.append(_capture("app", int(app["hwnd"]), out_dir,
                                         args.shot_name))

        unchanged = None
        change_detection = None
        if args.capture_only:
            prev_apps = [c for c in existing_run.get("captures", [])
                         if c.get("role") == "app" and c.get("sha256")]
            new_apps = [c for c in captures
                        if c.get("role") == "app" and c.get("sha256")]
            if prev_apps and new_apps:
                unchanged = new_apps[-1]["sha256"] == prev_apps[-1]["sha256"]
                sha_changed = not unchanged
                change_detection = {"method": "sha256", "changed": sha_changed,
                                    "sha_changed": sha_changed}
                prev_path = prev_apps[-1].get("path")
                new_path = new_apps[-1].get("path")
                if prev_path and new_path and Path(prev_path).is_file() \
                        and Path(new_path).is_file():
                    try:
                        diff = image_diff.compare_files(
                            prev_path, new_path, roi=args.diff_roi,
                            ignore=args.diff_ignore,
                            threshold=args.diff_threshold,
                            max_diff_pixels=args.diff_max_pixels,
                            max_diff_ratio=args.diff_max_ratio,
                            diff_out=args.diff_out)
                        change_detection = {
                            "method": "roi_tolerance",
                            "changed": bool(diff["changed"]),
                            "sha_changed": sha_changed,
                            "roi": diff["roi"],
                            "ignore": diff["ignore"],
                            "diff": diff,
                        }
                    except Exception as exc:
                        change_detection["error"] = str(exc)

        source_files = []
        if args.project and args.file:
            src = Path(args.project) / args.file
            if src.is_file():
                source_files.append({"path": str(src.resolve()),
                                     "sha256": _sha256_file(src)})

        # Automatic single-frame overlap capture (generic Windows geometry +
        # Z-order; independent of the Agent remembering not to switch windows).
        overlap_public = None
        composites_out = []
        if require_overlap and app is not None and capture_app \
                and not args.no_app_capture:
            try:
                ov = overlap_capture.capture_overlap(
                    ide_hwnd, int(app["hwnd"]), out_dir, args.shot_name,
                    config=overlap_cfg)
                inputs = []
                for cap in captures:
                    if cap.get("role") in ("ide", "app"):
                        inputs.append({
                            "role": cap["role"], "path": cap["path"],
                            "sha256": cap.get("sha256"),
                            "label": ("IDE 代码+运行面板（实拍）"
                                      if cap["role"] == "ide"
                                      else "真实 GUI 运行窗口（实拍）")})
                comp_record = {
                    "path": ov["figure_path"],
                    "sha256": ov["figure_sha256"],
                    "width": ov["width"], "height": ov["height"],
                    "layout": layout,
                    "composite": False,
                    "single_frame": True,
                    "overlap_confirmed": True,
                    "auto_verified": True,
                    "overlap": ov["overlap"],
                    "crop": ov["crop"],
                    "source_frame": ov["source_frame"],
                    "source_frame_sha256": ov["source_frame_sha256"],
                    "inputs": inputs,
                    "shot": args.shot_name,
                    "note": ("单帧整屏抓取后按 IDE 窗口可见范围裁剪；"
                             "程序窗口叠在 IDE 之上；不是横向拼接、不是二次合成。"),
                }
                composites_out.append(comp_record)
                overlap_public = {
                    "ok": True, "auto_verified": True, "single_frame": True,
                    "confirmed": True, "figure": ov["figure_path"],
                    "source_frame": ov["source_frame"],
                    "crop": ov["crop"],
                    "overlap_ratio": ov["overlap"].get("overlap_ratio"),
                    "app_above_ide": ov["overlap"].get("app_above_ide"),
                    "obstructions": ov["overlap"].get("obstructions", []),
                    "moved": ov.get("moved"),
                    "band_used": ov.get("band_used"),
                }
            except Exception as exc:
                detail = getattr(exc, "detail", {}) or {}
                err = {
                    "ok": False,
                    "error_code": "overlap_capture_failed",
                    "error": "自动单帧重叠截图失败：%s" % exc,
                    "overlap_detail": detail,
                    "shot_name": args.shot_name,
                    "captures": captures,
                    "ide": {k: ide.get(k) for k in ("hwnd", "title", "rect")},
                    "app": {k: app.get(k) for k in ("hwnd", "title", "rect")},
                    "next_actions": [
                        {"action": "fix_overlap_capture",
                         "hint": "不要继续写报告。看 overlap_detail：若 overlap_ratio 低，"
                                 "把程序窗口保持在 IDE 上（工具默认自动移入）；若 obstruction，"
                                 "关闭/最小化无关窗口后重试，或 profile.overlap.placement="
                                 "\"auto\"；最小化/全屏/第二屏窗口可能无法重叠。"
                                 "禁止用横向拼接冒充 ide_plus_gui。"},
                        {"action": "retry_overlap_only",
                         "hint": "修正窗口后重跑 gui-workflow；工具会自动重做 z-order "
                                 "（IDE 在后、app 在前）并再截单帧。"},
                    ],
                }
                (out_dir / ("overlap_error_%s.json" % args.shot_name)).write_text(
                    json.dumps(err, ensure_ascii=False, indent=2) + "\n",
                    encoding="utf-8")
                print(json.dumps(err, ensure_ascii=False, indent=2), file=sys.stderr)
                return 2
        elif kind == "gui" and app is not None and capture_app \
                and args.allow_no_overlap:
            overlap_public = {"ok": False, "auto_verified": False,
                              "single_frame": False, "confirmed": False,
                              "reason": "allow_no_overlap"}

        result = {
            "schema_version": 1,
            "tool": "ide-run-capture/run_and_capture.py",
            "kind": kind,
            "run_id": run_id,
            "layout": layout,
            "shot_name": args.shot_name,
            "recorded_at": _now(),
            "recipe": {"path": str(Path(args.recipe).resolve()) if args.recipe else None,
                       "name": recipe.get("name")},
            "project": str(Path(args.project).resolve()) if args.project else None,
            "file": args.file,
            "ide": {k: ide.get(k) for k in ("hwnd", "title", "pid", "rect")},
            "open_file": open_info,
            "app": ({k: app.get(k) for k in ("hwnd", "title", "pid", "rect")}
                    if app else None),
            "run": run_meta,
            "captures": captures,
            "source_files": source_files,
            "composites": composites_out,
            "interactions": [],
            "cleanup": {},
            "capture_ok": True,
            "final_verification_required": True,
            "visual_review": {"reviewed": False, "code_visible": False,
                              "gui_visible": False},
            "sha_unchanged_from_prev_shot": unchanged,
            "change_detection": change_detection,
            "stability": stability,
            "overlap": overlap_public,
            "overlap_confirmed": bool(composites_out),
        }
        if args.capture_only:
            effective_changed = None
            if change_detection is not None and "changed" in change_detection:
                effective_changed = bool(change_detection.get("changed"))
            elif unchanged is not None:
                effective_changed = not bool(unchanged)
            if effective_changed is False:
                result["warnings"] = [
                    "app 截图与上一状态相比没有超过容差的变化：交互可能未生效"
                    "（键盘焦点/坐标/定位错误）。"]
                result["next_actions"] = [{
                    "action": "verify_interaction_effect",
                    "hint": "先做单字符/单次点击探针并立即截图；键盘到不了 Tk Entry 时改真实鼠标 "
                            "click；用 uia/ocr/template 定位或按物理像素校准 button_map；"
                            "检查 diff_<shot>.png 的变化区域；不要连发整串输入后才截图。",
                }]
            else:
                result["next_actions"] = [{
                    "action": "visual_review_and_continue",
                    "hint": "核对新截图中的显示内容；继续下一状态或收尾。",
                }]
            if stability and not stability.get("stable"):
                result.setdefault("warnings", []).append(
                    "截图在 %.2fs 内未达到稳定阈值（frames=%s）；已使用最后一帧，"
                    "请检查动画/倒计时/光标闪烁或调大 --stable-timeout。"
                    % (args.stable_timeout, stability.get("frames")))
            # Keep capture_<shot>.json for traceability, and merge into the
            # canonical run.json so the Agent no longer hand-merges 4 captures.
            capture_path = out_dir / ("capture_%s.json" % args.shot_name)
            capture_path.write_text(
                json.dumps(result, ensure_ascii=False, indent=2) + "\n",
                encoding="utf-8")
            if existing_run:
                merge_capture_state(existing_run, result, capture_path)
                (out_dir / "run.json").write_text(
                    json.dumps(existing_run, ensure_ascii=False, indent=2) + "\n",
                    encoding="utf-8")
        else:
            result["states"] = [{
                "shot_name": args.shot_name,
                "recorded_at": result["recorded_at"],
                "captures": captures,
                "app": result.get("app"),
                "ide": result.get("ide"),
                "sha_unchanged_from_prev_shot": None,
                "overlap": result.get("overlap"),
                "overlap_confirmed": result.get("overlap_confirmed"),
                "composite": (composites_out[0]["path"] if composites_out else None),
            }]
            result["required_human_fields"] = [
                "run.exit_code（看 raw_ide_final_exit 的 Run 面板，不猜）",
                "run.exit_code_observed=true",
                "interactions[]（step/expected/actual/pass/evidence）",
                "visual_review（reviewed/code_visible/gui_visible；overlap_confirmed 由自动重叠校验写入）",
                "cleanup（temp_files_removed/user_files_restored）",
            ]
            result["next_actions"] = [
                {"action": "interact_and_capture",
                 "hint": "用 CUA/鼠标完成真实 GUI 操作；每次状态变化后执行 "
                         "run_and_capture.py --capture-only --app-title ... --shot-name <state>；"
                         "工具会自动重排 z-order 并抓单帧重叠图；ROI diff 未变化即交互未生效。"},
                {"action": "close_and_capture_exit",
                 "hint": "close_window.py 关闭 GUI 窗口；再用 --capture-only --no-app-capture "
                         "--shot-name final_exit 抓 %s Run 面板退出码。" % ide_label},
                {"action": "fill_human_fields",
                 "hint": "看真实截图后补 run.json 的 exit_code/observed、interactions、"
                         "visual_review、cleanup；其余 metadata 已自动填好，严禁编造。"},
            ]
            (out_dir / "run.json").write_text(
                json.dumps(result, ensure_ascii=False, indent=2) + "\n",
                encoding="utf-8")
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0
    except Exception as exc:
        err = {"ok": False, "error": str(exc), "script": "run_and_capture.py",
               "next_actions": actions_for_error(exc)}
        print(json.dumps(err, ensure_ascii=False, indent=2), file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
