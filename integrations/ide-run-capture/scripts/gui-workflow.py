#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""One-command GUI evidence workflow (preflight → run → clicks → final capture).

It removes the 15-command manual chain from the 2026-12-26 execution log:
  - preflight Python permission chain (avoid exit code 5);
  - require an existing IDE window (do NOT launch from a restricted shell);
  - open project+file via the profile's `open_args` (PyCharm example:
    `pycharm64.exe <project> <file>`);
  - run_and_capture initial state;
  - resolve clicks via UIA / OCR / template / button_map fallback;
  - wait for two consecutive stable frames (instead of fixed sleep), capture,
    and compare an ROI/ignore-aware tolerance diff (raw SHA is kept for evidence);
  - close the GUI window, capture the IDE final exit-code screenshot;
  - auto-merge captures/states into run.json, auto-compose state composites,
    auto-fill interactions from observed SHA changes;
  - STOP at honest human review fields: exit_code, visual_review, cleanup.

The finalize phase is explicit:
  gui-workflow.py --finalize --out-dir evidence/calc --exit-code 0 \
    --code-visible --gui-visible --cleanup-ok
Only pass those after looking at the real screenshots / Run panel.

It does not OCR the exit code, hide human visual review, or fake interaction
effects.  CUA remains the primary way to perform UI actions when available;
this script is the local deterministic accelerator/fallback.
"""
import argparse
import json
from pathlib import Path
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
import win_ui  # noqa: E402
from open_file import _default_ide_exe, open_file_via_cli  # noqa: E402
from probe_env import _probe_permission  # noqa: E402
from next_actions import actions_for_error  # noqa: E402
import ide_profile  # noqa: E402
import target_locator  # noqa: E402


def _json_arg(value, label):
    if value is None:
        return None
    p = Path(value)
    if p.is_file():
        return json.loads(p.read_text(encoding="utf-8-sig"))
    try:
        return json.loads(value)
    except Exception as exc:
        raise ValueError("%s 既不是文件也不是有效 JSON：%s" % (label, exc))


def _call(script, args, timeout=180):
    """Run one bundled script; return (returncode, parsed JSON-ish, stdout/stderr)."""
    proc = subprocess.run(
        [sys.executable, str(ROOT / script)] + [str(a) for a in args],
        capture_output=True, text=True, encoding="utf-8", errors="replace",
        timeout=timeout)
    data = None
    for stream in (proc.stdout, proc.stderr):
        text = (stream or "").strip()
        if not text:
            continue
        try:
            data = json.loads(text)
        except Exception:
            # stderr may have an error JSON; stdout may have warnings before it
            for start in (text.find("{"), text.find("[")):
                if start >= 0:
                    try:
                        data = json.loads(text[start:])
                        break
                    except Exception:
                        pass
    return proc.returncode, data, proc.stdout, proc.stderr


def _run_json(out_dir):
    path = Path(out_dir) / "run.json"
    if not path.is_file():
        return None
    return json.loads(path.read_text(encoding="utf-8-sig"))


def _write_run(out_dir, data):
    path = Path(out_dir) / "run.json"
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n",
                    encoding="utf-8")
    return path


def _app_window(app_titles):
    for w in win_ui.list_windows():
        if any(t and t.lower() in w["title"].lower() for t in app_titles):
            return w
    return None


def _stability_args(args):
    if getattr(args, "no_wait_stable", False):
        return []
    return [
        "--wait-stable",
        "--stable-timeout", str(args.stable_timeout),
        "--stable-interval", str(args.stable_interval),
        "--stable-threshold", str(args.stable_threshold),
        "--stable-max-diff-pixels", str(args.stable_max_diff_pixels),
        "--stable-max-diff-ratio", str(args.stable_max_diff_ratio),
    ]


def _latest_app_image(run):
    for cap in reversed((run or {}).get("captures", [])):
        if cap.get("role") == "app" and cap.get("path") \
                and Path(cap["path"]).is_file():
            return cap["path"]
    return None


def _preflight_python(exe):
    probe = _probe_permission(exe)
    return probe


def run_workflow(args):
    profile_path = args.profile or args.recipe
    recipe = ide_profile.load(profile_path)
    perr, pwar = ide_profile.validate_profile(recipe)
    if perr:
        return 2, {"ok": False, "error_code": "invalid_profile",
                   "error": "IDE profile 无效：" + "；".join(perr),
                   "next_actions": actions_for_error("; ".join(perr))}
    ide_label = str(recipe.get("ide_label") or recipe.get("ide_kind") or "IDE")
    app_titles = args.app_title if args.app_title is not None else [
        str(x) for x in recipe.get("app_titles", [])]
    button_map = dict(recipe.get("button_map") or {})
    extra_map = _json_arg(args.button_map, "--button-map")
    if isinstance(extra_map, dict):
        button_map.update(extra_map)
    interactions = _json_arg(args.interactions, "--interactions") or []
    if isinstance(interactions, dict):
        interactions = interactions.get("interactions") or []
    if not isinstance(interactions, list):
        raise ValueError("--interactions 必须是步骤数组或 {interactions:[...]}")
    out_dir = Path(args.out_dir).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    project = Path(args.project).resolve()
    ide_exe = args.ide_exe or recipe.get("ide_exe")
    if not ide_exe and str(recipe.get("ide_kind", "")).lower() == "pycharm":
        ide_exe = _default_ide_exe()
    ide_title = args.ide_title
    plan = {
        "project": str(project), "file": args.file, "ide_exe": ide_exe,
        "ide_kind": recipe.get("ide_kind"), "ide_label": ide_label,
        "ide_title_hints": ide_profile.title_hints(recipe, project, args.file,
                                                   override=args.ide_title),
        "app_titles": app_titles,
        "interactions": interactions, "button_map": button_map,
        "out_dir": str(out_dir),
        "wait_stable": not args.no_wait_stable,
        "stable": {"timeout": args.stable_timeout,
                   "interval": args.stable_interval,
                   "threshold": args.stable_threshold,
                   "max_diff_pixels": args.stable_max_diff_pixels,
                   "max_diff_ratio": args.stable_max_diff_ratio},
        "target_modes": ["uia", "ocr", "template", "button_map"],
        "profile_verified": recipe.get("verified") is True,
        "profile_warnings": pwar,
    }
    if args.dry_run:
        return 0, {"ok": True, "dry_run": True, "plan": plan}

    # 1. preflight: permission chain + IDE window (never shell-launch by default)
    probe = _preflight_python(args.python or sys.executable)
    if not probe.get("ok"):
        return 2, {
            "ok": False, "error_code": "permission_chain",
            "error": "当前工具链启动 python -V 失败：%s" % probe.get("output"),
            "next_actions": [
                {"action": "relaunch_ide_via_cua",
                 "hint": "用 CUA open_app 从独立桌面会话启动/重启 %s；"
                         "不要从受限 agent shell 启动，否则 Run 可能 exit code 5 无输出。"
                         % ide_label},
                {"action": "view_ide_log",
                 "hint": "查看 %s 日志/控制台：若出现 `python.exe -V → Permission denied` "
                         "即权限链问题。" % ide_label},
            ],
        }
    try:
        ide = ide_profile.find_ide_window(recipe, project, args.file,
                                          override=args.ide_title)
    except LookupError as exc:
        return 2, {
            "ok": False, "error_code": "ide_window_missing",
            "error": str(exc),
            "next_actions": [
                {"action": "open_ide_via_cua",
                 "hint": "用 CUA open_app 在独立桌面会话打开 %s 和专用项目 %s；"
                         "如果从当前 shell 启动，可能继承受限令牌导致 Run exit code 5。"
                         % (ide_label, project)},
                {"action": "retry_after_ide_open",
                 "hint": "IDE 窗口出现、项目已打开后重跑 gui-workflow；不需要 --launch。"},
            ],
        }
    if not ide_exe or not Path(ide_exe).is_file():
        return 2, {"ok": False, "error_code": "ide_exe_missing",
                   "error": "找不到 IDE exe：%r；请传 --ide-exe 或修正 profile.ide_exe" % ide_exe,
                   "next_actions": actions_for_error("ide exe missing")}

    # 2. open project+file directly (verified faster than Go to File on 2023.2.1)
    try:
        if ide_profile.open_method(recipe) == "goto_file":
            from open_file import open_file_via_goto
            opened = open_file_via_goto(ide, args.file)
        else:
            opened = open_file_via_cli(ide_exe, project, args.file,
                                       timeout=args.open_timeout, profile=recipe)
    except Exception as exc:
        return 2, {"ok": False, "error_code": "open_file_failed",
                   "error": str(exc), "next_actions": actions_for_error(exc)}
    ide = opened.get("ide") or ide

    # 3. initial run + raw_ide/raw_app
    init_args = [
        "--project", project, "--file", args.file,
        "--out-dir", out_dir, "--shot-name", args.shot_name,
        "--recipe", profile_path,
        "--no-open-file", "--ide-exe", ide_exe,
        "--wait-app-timeout", args.wait_app_timeout,
    ] + _stability_args(args)
    if args.ide_title:
        init_args += ["--ide-title", args.ide_title]
    if args.app_title is not None:
        for t in app_titles:
            init_args += ["--app-title", t]
    rc, data, _out, err = _call("run_and_capture.py", init_args)
    if rc != 0:
        return 2, {
            "ok": False, "error_code": "initial_run_failed",
            "error": (data or {}).get("error") or err[-800:],
            "next_actions": (data or {}).get("next_actions") or actions_for_error(err),
            "run_json": str(out_dir / "run.json"),
        }
    run = _run_json(out_dir) or data
    app = _app_window(app_titles) if app_titles else None
    if app is None:
        app = run.get("app")
    if app and not app_titles:
        app_titles = [app.get("title") or ""]
        app_titles = [x for x in app_titles if x]
    if app is None:
        return 2, {"ok": False, "error_code": "app_window_not_found",
                   "error": "初始运行后找不到 app 窗口：%s" % app_titles,
                   "next_actions": actions_for_error("app window not found")}

    # 4. interactions: locate targets (UIA/OCR/template/button_map), click,
    #    wait for stable frames, then compare an ROI/tolerance diff.
    auto_interactions = []
    warnings = []
    app_image = _latest_app_image(run)
    for idx, step in enumerate(interactions, 1):
        if not isinstance(step, dict):
            return 2, {"ok": False, "error": "interactions[%d] 必须是对象" % idx}
        clicks = step.get("clicks") or step.get("targets") or []
        label = str(step.get("label") or step.get("shot") or ("step%d" % idx))
        shot = str(step.get("shot") or ("step%d" % idx))
        if not clicks:
            warnings.append("interactions[%d] 没有 clicks/targets，跳过" % idx)
            continue
        app = _app_window(app_titles) or app
        rect = app.get("rect") or [0, 0, 1, 1]
        if not win_ui.focus_window(int(app["hwnd"])):
            return 2, {"ok": False, "error_code": "focus_failed",
                       "error": "无法聚焦 GUI 窗口：%s" % app.get("title"),
                       "next_actions": actions_for_error("focus failed")}
        click_records = []
        for c in clicks:
            try:
                tg = target_locator.locate(
                    c, rect, button_map, app_image=app_image,
                    hwnd=int(app["hwnd"]))
            except Exception as exc:
                return 2, {
                    "ok": False, "error_code": "target_not_found",
                    "error": "步骤 %r 目标定位失败：%s" % (label, exc),
                    "attempts": getattr(exc, "attempts", []),
                    "next_actions": [
                        {"action": "locate_target",
                         "hint": "检查 target 的 by/name/text/roi；UIA/OCR 后端未安装时先 "
                                 "pip install -r requirements-locator.txt；"
                                 "template 需与当前 DPI 的 app 截图同尺度；"
                                 "保留 button_map 作为最后回退。"},
                        {"action": "view_current_app_image",
                         "hint": "查看最新 raw_app_*.png，必要时先 --no-wait-stable 或单步探针。"},
                    ],
                    "interactions_so_far": auto_interactions,
                    "shot": shot,
                }
            click_records.append({
                "method": tg.get("method"), "x": tg.get("x"), "y": tg.get("y"),
                "confidence": tg.get("confidence"),
                "detail": tg.get("detail"), "attempts": tg.get("attempts"),
            })
            win_ui.click_screen(tg["x"], tg["y"])
        if step.get("sleep") is not None:
            time.sleep(float(step["sleep"]))
        elif args.no_wait_stable:
            time.sleep(args.settle)
        cap_args = [
            "--project", project, "--file", args.file,
            "--out-dir", out_dir, "--recipe", profile_path,
            "--capture-only", "--shot-name", shot,
            "--ide-exe", ide_exe, "--wait-app-timeout", args.wait_app_timeout,
        ] + _stability_args(args)
        if step.get("roi") is not None:
            cap_args += ["--diff-roi", json.dumps(step["roi"], ensure_ascii=False)]
        for ignored in (step.get("ignore") or []):
            cap_args += ["--diff-ignore", json.dumps(ignored, ensure_ascii=False)]
        cap_args += [
            "--diff-threshold", str(step.get("diff_threshold", 0.1)),
            "--diff-max-pixels", str(step.get("max_diff_pixels", 80)),
            "--diff-max-ratio", str(step.get("max_diff_ratio", 0.0005)),
            "--diff-out", str(out_dir / ("diff_%s.png" % shot)),
        ]
        if args.ide_title:
            cap_args += ["--ide-title", args.ide_title]
        if app_titles:
            for t in app_titles:
                cap_args += ["--app-title", t]
        rc, cdata, _out2, err2 = _call("run_and_capture.py", cap_args)
        if rc != 0:
            return 2, {
                "ok": False, "error_code": "interaction_capture_failed",
                "error": (cdata or {}).get("error") or err2[-800:],
                "next_actions": (cdata or {}).get("next_actions") or actions_for_error(err2),
                "interactions_so_far": auto_interactions,
            }
        cd = (cdata or {}).get("change_detection") or {}
        if "changed" in cd:
            changed = bool(cd["changed"])
        else:
            changed = not bool((cdata or {}).get("sha_unchanged_from_prev_shot"))
        sha_changed = cd.get("sha_changed")
        if sha_changed is None:
            sha_changed = not bool((cdata or {}).get("sha_unchanged_from_prev_shot"))
        expect = step.get("expect_change", True)
        new_apps = [c for c in (cdata or {}).get("captures", [])
                    if c.get("role") == "app"]
        ev = new_apps[-1].get("path") if new_apps else None
        overlap_comp = ((cdata or {}).get("composites") or [{}])[0]
        overlap_fig = overlap_comp.get("path")
        if ev:
            app_image = ev
        change_method = cd.get("method") or "sha256"
        diff_meta = cd.get("diff") or {}
        record = {
            "step": label, "shot": shot,
            "expected": step.get("expected") or ("画面发生变化" if expect else "画面可保持不变"),
            "actual": (
                "点击后画面发生变化（%s；changed_pixels=%s），见真实截图；语义正确性待 visual_review 复核"
                % (change_method, diff_meta.get("changed_pixels"))
                if changed else
                "点击后画面没有超过容差的变化（%s；roi=%s）；交互可能未生效"
                % (change_method, diff_meta.get("roi"))),
            "pass": bool(changed or not expect),
            "evidence": ev,
            "figure": overlap_fig,
            "sha_changed": sha_changed,
            "changed": changed,
            "change_detection": cd,
            "targets": click_records,
            "needs_visual_review": True,
        }
        auto_interactions.append(record)
        if expect and not changed:
            # Leave window open for the Agent's one-shot probe/calibration; do
            # not pretend the interaction succeeded.
            run = _run_json(out_dir) or run
            run["interactions"] = auto_interactions
            _write_run(out_dir, run)
            return 2, {
                "ok": False, "error_code": "interaction_no_effect",
                "error": "步骤 %r 点击后 ROI/容差 diff 未检测到变化，交互可能未生效" % label,
                "change_detection": cd,
                "targets": click_records,
                "next_actions": [
                    {"action": "verify_interaction_effect",
                     "hint": "看 diff_<shot>.png 与 targets；先检查定位方式/坐标，"
                             "用单次点击或单字符探针，点后立即截图比对 ROI diff；"
                             "若按钮已经点到但 ROI 不含变化区，调整 roi/ignore；"
                             "不要连发整串后才发现失效。"},
                    {"action": "focus_restore",
                     "hint": "确认 app 已到前台；可先运行 focus_window.py --title <title>。"},
                ],
                "interactions_so_far": auto_interactions,
                "shot": shot,
            }

    # 5. close GUI, then capture the IDE Run panel final exit screenshot.
    app = _app_window(app_titles) or app
    closed = None
    if not args.keep_open and app:
        closed = win_ui.close_window(int(app["hwnd"]), timeout=5.0)
        time.sleep(0.6)
    if args.keep_open:
        warnings.append("--keep-open：未关闭 GUI 窗口，未抓 final_exit；exit_code 不可确认")
    else:
        cap_args = [
            "--project", project, "--file", args.file,
            "--out-dir", out_dir, "--recipe", profile_path,
            "--capture-only", "--no-app-capture", "--shot-name", "final_exit",
            "--ide-exe", ide_exe,
        ]
        if args.ide_title:
            cap_args += ["--ide-title", args.ide_title]
        rc, cdata, _out3, err3 = _call("run_and_capture.py", cap_args)
        if rc != 0:
            warnings.append("final_exit 抓图失败：%s" % ((cdata or {}).get("error") or err3[-400:]))

    run = _run_json(out_dir) or run
    if auto_interactions:
        run["interactions"] = auto_interactions
    run.setdefault("visual_review", {})  # keep false; human fills after viewing
    run["workflow"] = {
        "status": "needs_review",
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "button_map": button_map,
        "app_titles": app_titles,
        "closed": closed,
        "warnings": warnings,
    }
    if closed and closed.get("closed") is not True:
        warnings.append("close_window 未能确认 GUI 窗口关闭；请检查再做 final_exit")
    run["required_human_fields"] = [
        "run.exit_code（查看 raw_ide_final_exit.png 的 Run 面板；不猜）",
        "run.exit_code_observed=true",
        "visual_review（reviewed/code_visible/gui_visible；overlap_confirmed 由自动重叠校验写入）",
        "cleanup（temp_files_removed/user_files_restored）",
    ]
    run["next_actions"] = [
        {"action": "visual_review",
         "hint": "打开 fig_*.png（单帧重叠：程序窗口叠在 IDE 上）与 raw_ide_final_exit.png 核对真实结果；"
                 "确认无误后运行 --finalize（见下）。"},
        {"action": "finalize",
         "hint": "python scripts/gui-workflow.py --finalize --out-dir <out-dir> "
                 "--exit-code 0 --code-visible --gui-visible --cleanup-ok"},
        {"action": "report_evidence",
         "hint": "finalize 通过后写 report_spec.json → bundle_evidence.py → 报告 embed-figures / "
                 "completion-check --evidence。"},
    ]
    _write_run(out_dir, run)

    # 6. Single-frame overlap figures are created by run_and_capture; never
    #    fall back to horizontal side-by-side composition for ide_plus_gui.
    #    Map each state to its overlap figure and expose diagnostics.
    composed = []
    by_shot = {}
    for comp in run.get("composites", []):
        if comp.get("single_frame") and comp.get("overlap_confirmed"):
            by_shot[comp.get("shot")] = comp
    for st in run.get("states", []):
        comp = by_shot.get(st.get("shot_name"))
        if comp:
            st["composite"] = comp.get("path")
            st["overlap"] = comp.get("overlap")
            st["overlap_confirmed"] = True
            composed.append(comp.get("path"))
        caps = {c.get("role") for c in st.get("captures", [])}
        if "app" in caps and not comp:
            warnings.append("状态 %r 缺少单帧重叠图；ide_plus_gui 不允许横向拼接"
                            % st.get("shot_name"))
    run["workflow"] = run.get("workflow", {})
    run["workflow"]["overlap_figures"] = composed
    run["workflow"]["auto_composed"] = []
    run["workflow"]["warnings"] = warnings
    run["overlap_confirmed"] = bool(
        composed and all(c.get("overlap_confirmed") for c in run.get("composites", [])
                         if c.get("single_frame")))
    _write_run(out_dir, run)

    return 0, {
        "ok": True, "status": "needs_review", "run_json": str(out_dir / "run.json"),
        "states": [s.get("shot_name") for s in run.get("states", [])],
        "overlap_figures": composed, "composites": composed,
        "overlap_confirmed": run.get("overlap_confirmed"),
        "interactions": auto_interactions,
        "warnings": warnings,
        "next_actions": run.get("next_actions", []),
    }


def finalize(args):
    out_dir = Path(args.out_dir).resolve()
    run = _run_json(out_dir)
    if not run:
        return 2, {"ok": False, "error": "run.json 不存在：%s" % out_dir}
    if args.exit_code is None:
        return 2, {"ok": False, "error": "finalize 需要 --exit-code（来自 raw_ide_final_exit.png 的 Run 面板）",
                   "next_actions": [{"action": "read_exit_code",
                                     "hint": "看 raw_ide_final_exit.png 的真实 Run 面板，不能猜。"}]}
    run.setdefault("run", {})["exit_code"] = int(args.exit_code)
    run["run"]["exit_code_observed"] = True
    run["visual_review"] = {
        "reviewed": bool(args.code_visible and args.gui_visible),
        "code_visible": bool(args.code_visible),
        "gui_visible": bool(args.gui_visible),
    }
    overlap_comps = [c for c in run.get("composites", [])
                     if c.get("single_frame") is True
                     and c.get("overlap_confirmed") is True
                     and (c.get("overlap") or {}).get("auto_verified") is True
                     and (c.get("overlap") or {}).get("ok") is True]
    app_states = [st for st in run.get("states", [])
                  if any(c.get("role") == "app" for c in st.get("captures", []))]
    overlap_shots = {c.get("shot") for c in overlap_comps}
    overlap_auto = bool(overlap_comps) and all(
        st.get("shot_name") in overlap_shots for st in app_states)
    run["visual_review"]["overlap_confirmed"] = bool(overlap_auto)
    run["visual_review"]["overlap_auto_verified"] = bool(overlap_auto)
    run["overlap_confirmed"] = bool(overlap_auto)
    run["cleanup"] = {
        "temp_files_removed": bool(args.cleanup_ok),
        "user_files_restored": bool(args.cleanup_ok),
    }
    run["workflow"] = dict(run.get("workflow") or {}, status="finalized")
    run["required_human_fields"] = []
    run["next_actions"] = [
        {"action": "bundle_evidence",
         "hint": "写 report_spec.json（references/screenshot_pipeline.md 有流程说明）后运行 "
                 "bundle_evidence.py；再由报告 embed-figures + completion-check --evidence。"},
    ]
    _write_run(out_dir, run)
    rc, data, out, err = _call("verify.py", [
        "--manifest", out_dir / "run.json", "--require-review",
        "--out", out_dir / "verification.json",
    ])
    result = {
        "ok": rc == 0 and bool((data or {}).get("ok")),
        "run_json": str(out_dir / "run.json"),
        "verification": str(out_dir / "verification.json"),
        "verify_ok": rc == 0,
        "errors": (data or {}).get("errors", []),
        "warnings": (data or {}).get("warnings", []),
        "next_actions": (data or {}).get("next_actions", []),
    }
    return (0 if result["ok"] else 2), result


def main(argv=None):
    ap = argparse.ArgumentParser(description="GUI 证据单命令编排（运行→点击→补截→关窗→退出码截图→骨架）")
    ap.add_argument("--project")
    ap.add_argument("--file")
    ap.add_argument("--out-dir", required=True)
    ap.add_argument("--profile", help="IDE profile JSON（通用；任意 IDE）")
    ap.add_argument("--recipe", help="--profile 的别名（兼容旧参数）")
    ap.add_argument("--ide-exe")
    ap.add_argument("--ide-title")
    ap.add_argument("--python", help="目标解释器；用于 permission -V 预检")
    ap.add_argument("--app-title", action="append")
    ap.add_argument("--interactions", help="JSON 字符串或文件：[{shot,label,clicks,expect_change}]")
    ap.add_argument("--button-map", help="JSON 字符串或文件：{按钮名:[dx,dy],...}（相对 app rect 物理像素）")
    ap.add_argument("--shot-name", default="start")
    ap.add_argument("--wait-app-timeout", type=float, default=15.0)
    ap.add_argument("--settle", type=float, default=0.8)
    ap.add_argument("--no-wait-stable", action="store_true",
                    help="关闭连续帧稳定等待，退回固定 --settle（排障用）")
    ap.add_argument("--stable-timeout", type=float, default=4.0)
    ap.add_argument("--stable-interval", type=float, default=0.15)
    ap.add_argument("--stable-threshold", type=float, default=0.12)
    ap.add_argument("--stable-max-diff-pixels", type=int, default=120)
    ap.add_argument("--stable-max-diff-ratio", type=float, default=0.0015)
    ap.add_argument("--open-timeout", type=float, default=30.0)
    ap.add_argument("--ide-crop")
    ap.add_argument("--app-crop")
    ap.add_argument("--no-compose", action="store_true")
    ap.add_argument("--keep-open", action="store_true")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--finalize", action="store_true", help="人工复核后写入 exit_code/visual_review/cleanup 并 verify")
    ap.add_argument("--exit-code", type=int)
    ap.add_argument("--code-visible", action="store_true")
    ap.add_argument("--gui-visible", action="store_true")
    ap.add_argument("--cleanup-ok", action="store_true")
    args = ap.parse_args(argv)
    try:
        if args.finalize:
            rc, result = finalize(args)
        else:
            if not args.project or not args.file:
                ap.error("运行模式需要 --project 和 --file")
            if not (args.profile or args.recipe):
                ap.error("运行模式需要 --profile <IDE profile JSON>（任意 IDE）；"
                         "PyCharm 示例：recipes/pycharm_tk_gui.json")
            rc, result = run_workflow(args)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return rc
    except Exception as exc:
        print(json.dumps({"ok": False, "error": str(exc),
                          "next_actions": actions_for_error(exc)},
                         ensure_ascii=False, indent=2), file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
