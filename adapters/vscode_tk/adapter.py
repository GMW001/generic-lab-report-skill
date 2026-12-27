#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""VS Code + Tk single-frame overlap screenshot adapter (ticket 11).

Invocation (ticket 01 script-adapter contract)::

    python adapters/vscode_tk/adapter.py --request <out_dir/_adapter_request.json> \
        --out-dir <out_dir>

One invocation owns the full path:

    probe VS Code / Python+Tk / integrity -> reuse or launch VS Code for the
    project -> open the entry file -> Run the Tk demo (default VS Code build
    task, Ctrl+Shift+B via run_and_capture.py) -> deterministic button clicks ->
    automatic single-frame overlap capture for every state -> close the Tk
    window -> observe the real Win32 process exit code -> final Run/terminal
    screenshot -> automatic pixel check -> write run.json / verification.json /
    result.json.

It reuses the existing ``integrations/ide-run-capture`` primitives unchanged
(``run_and_capture.py``, ``overlap_capture.py``, ``win_ui.py``, ``verify.py``)
and imports the reusable, software-neutral glue from ticket 09's PyCharm
adapter (request/source/step resolution, proportional button map, automatic
pixel check, figure assembly).  Only Electron/VS Code specific parts live
here: executable probing, the launch environment sanitizer, window matching,
isolated profile flags, default-build-task provisioning (``.vscode/tasks.json``,
backed up and restored), launch diagnostics, and the VS Code profile.

Runtime environment note (important, honest): Electron/Chromium needs at
least Medium integrity and Mojo's named-pipe IPC.  In a Low-integrity DSH
tool sandbox direct launches die with 0x80000003, and ``--no-sandbox`` dies in
``platform_channel.cc`` with access denied.  The adapter therefore *reuses* an
already-running VS Code window when one exists and, when it has to launch,
reports a structured ``ide_launch_blocked_electron`` error with next actions
instead of pretending VS Code is missing.  See ``SMOKE.md`` and
``acceptance/blocked_2026-12-27/``.

No CUA / virtual-desktop step is used at run time.  ``visual_review`` is an
automatic pixel/geometry check (``automatic_pixel_check``), not a human
semantic confirmation: publication still requires the first-complete-report
confirmation (tickets 05/06).  Initial status is ``candidate``.
"""
from __future__ import annotations

import argparse
import ctypes
import ctypes.wintypes as wt
import datetime
import hashlib
import importlib.util
import json
import os
import re
import shutil
import string
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ADAPTER_ID = "vscode.tk_single_frame_overlap"
ADAPTER_KIND = "script"
ADAPTER_VERSION = "0.1.0"
SOFTWARE_ID = "vscode"
SOFTWARE_LABEL = "VS Code"
SCENE = "tk_single_frame_overlap"
LAYOUT = "ide_plus_gui"
STATUS_SUGGESTION = "candidate"
DEFAULT_SLOT = "1."
SMOKE_SOFTWARE_VERSION = "1.127.0"

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent
SCRIPTS = ROOT / "integrations" / "ide-run-capture" / "scripts"
VERIFY_SCRIPT = SCRIPTS / "verify.py"
DEFAULT_PROFILE = HERE / "vscode_profile.json"
PYCHARM_ADAPTER = ROOT / "adapters" / "pycharm_tk" / "adapter.py"

# Environment variables that turn VS Code (Electron) into plain Node or a dev
# build.  ``code.cmd`` sets ELECTRON_RUN_AS_NODE=1 for its own cli.js, so the
# variable leaks into agent shells; a GUI launch must strip it.
ELECTRON_ENV_POLLUTANTS = (
    "ELECTRON_RUN_AS_NODE",
    "ELECTRON_NO_ASAR",
    "VSCODE_DEV",
)
ELECTRON_LOW_INTEGRITY_EXIT_CODES = (
    -2147483645,   # 0x80000003 STATUS_BREAKPOINT: Chromium refuses Low IL
    2147483651,
    0x80000003,
)
ELECTRON_MOJO_EXIT_CODES = (-36863, 0xFFFF7001, 4294930433)
LOW_INTEGRITY_RIDS = {0x0000: "untrusted", 0x1000: "low", 0x2000: "medium",
                      0x3000: "high", 0x4000: "system"}


# ---------------------------------------------------------------------------
# shared glue: ticket 09's software-neutral helpers (never modify 09 files)
# ---------------------------------------------------------------------------

def _load_pycharm_glue():
    """Import the PyCharm adapter module and reuse its neutral helpers.

    Ticket 09's adapter is a peer in this repository.  Its request/step
    resolution, proportional button map, auto pixel check and figure assembly
    are software-neutral; reusing them (instead of copying) keeps one
    implementation of that glue.  Should 09 be refactored later, the helpers
    can move into a dedicated shared module without changing this adapter's
    external contract.
    """
    if not PYCHARM_ADAPTER.is_file():
        raise ImportError("共享 glue 不存在：%s" % PYCHARM_ADAPTER)
    name = "_ticket09_pycharm_tk_adapter_for_vscode"
    module = sys.modules.get(name)
    if module is not None:
        return module
    spec = importlib.util.spec_from_file_location(name, str(PYCHARM_ADAPTER))
    if spec is None or spec.loader is None:
        raise ImportError("无法加载共享 glue：%s" % PYCHARM_ADAPTER)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


try:
    _pc = _load_pycharm_glue()
    _GLUE_ERROR = None
except Exception as _exc:  # pragma: no cover - only when 09 is missing/broken
    _pc = None
    _GLUE_ERROR = _exc


def _install_glue_aliases():
    global _now, _sha256_file, _read_json, _write_json, _rel_inside, _excerpt
    global _safe_shot, _parse_json_text
    global _normalize_project, _normalize_source_files, _is_inside
    global _load_layout, _button_labels, _shot_token, derive_steps_from_input
    global normalize_steps, resolve_interactions, _load_scene
    global _resolve_app_titles
    global _find_window_with_title, _get_client_area
    global button_map_from_layout, display_roi_from_layout
    global _open_process, _process_image, _wait_and_exit_code, _close_handle
    global auto_visual_check, build_figures
    global _call_script, _stability_args, _capture_args
    global _win_summary, _visible_titles
    if _pc is None:  # pragma: no cover
        return
    _now = _pc._now
    _sha256_file = _pc._sha256_file
    _read_json = _pc._read_json
    _write_json = _pc._write_json
    _rel_inside = _pc._rel_inside
    _excerpt = _pc._excerpt
    _safe_shot = _pc._safe_shot
    _parse_json_text = _pc._parse_json_text
    _normalize_project = _pc._normalize_project
    _normalize_source_files = _pc._normalize_source_files
    _is_inside = _pc._is_inside
    _load_layout = _pc._load_layout
    _button_labels = _pc._button_labels
    _shot_token = _pc._shot_token
    derive_steps_from_input = _pc.derive_steps_from_input
    normalize_steps = _pc.normalize_steps
    resolve_interactions = _pc.resolve_interactions
    _load_scene = _pc._load_scene
    _resolve_app_titles = _pc._resolve_app_titles
    _find_window_with_title = _pc._find_window_with_title
    _get_client_area = _pc._get_client_area
    button_map_from_layout = _pc.button_map_from_layout
    display_roi_from_layout = _pc.display_roi_from_layout
    _open_process = _pc._open_process
    _process_image = _pc._process_image
    _wait_and_exit_code = _pc._wait_and_exit_code
    _close_handle = _pc._close_handle
    auto_visual_check = _pc.auto_visual_check
    build_figures = _pc.build_figures
    _call_script = _pc._call_script
    _stability_args = _pc._stability_args
    _capture_args = _pc._capture_args
    _win_summary = _pc._win_summary
    _visible_titles = _pc._visible_titles


_install_glue_aliases()

win_ui = getattr(_pc, "win_ui", None) if _pc is not None else None
target_locator = getattr(_pc, "target_locator", None) if _pc is not None else None
probe_env = getattr(_pc, "probe_env", None) if _pc is not None else None


# Ticket-09's helpers raise ticket-09's AdapterError class.  Re-wrap them so
# callers of *this* adapter only ever see the VS Code adapter's error type /
# next actions (and unit tests can assert ``adapter.AdapterError``).
def _rewrap_glue_error(exc):
    return AdapterError(exc.error_code, str(exc),
                        details=dict(getattr(exc, "details", {}) or {}))


def _normalize_project(project_dir, out_dir):
    try:
        return _pc._normalize_project(project_dir, out_dir)
    except _pc.AdapterError as exc:
        raise _rewrap_glue_error(exc) from exc


def _normalize_source_files(context, project_dir, entry_file=None):
    try:
        return _pc._normalize_source_files(context, project_dir, entry_file)
    except _pc.AdapterError as exc:
        raise _rewrap_glue_error(exc) from exc


def _load_layout(project_dir, context, scene):
    try:
        return _pc._load_layout(project_dir, context, scene)
    except _pc.AdapterError as exc:
        raise _rewrap_glue_error(exc) from exc


def _load_scene(project_dir, context):
    try:
        return _pc._load_scene(project_dir, context)
    except _pc.AdapterError as exc:
        raise _rewrap_glue_error(exc) from exc


def _resolve_app_titles(context, scene, settings):
    try:
        return _pc._resolve_app_titles(context, scene, settings)
    except _pc.AdapterError as exc:
        raise _rewrap_glue_error(exc) from exc


def normalize_steps(raw_steps, layout=None, *, allow_empty=False):
    try:
        return _pc.normalize_steps(raw_steps, layout, allow_empty=allow_empty)
    except _pc.AdapterError as exc:
        raise _rewrap_glue_error(exc) from exc


def resolve_interactions(context, scene, layout):
    try:
        return _pc.resolve_interactions(context, scene, layout)
    except _pc.AdapterError as exc:
        raise _rewrap_glue_error(exc) from exc


# ---------------------------------------------------------------------------
# structured errors + next actions
# ---------------------------------------------------------------------------

def _act(action, hint):
    return {"action": action, "hint": hint}


_DEFAULT_ACTIONS = {
    "invalid_request": [_act(
        "fix_adapter_request",
        "请求必须是 JSON 对象；requirement 的 software_id='vscode'、"
        "scene='tk_single_frame_overlap'、layout='ide_plus_gui'；context 至少给 "
        "project_dir。详见 adapters/vscode_tk/README.md 的参数表。")],
    "unsupported_platform": [_act(
        "use_windows_desktop",
        "该适配器只在 Windows 桌面（Win32 窗口/键鼠/DPI 抓屏）上验证；请在 Windows "
        "交互式桌面会话中运行，不要用无桌面/服务会话。")],
    "ide_not_found": [_act(
        "set_ide_exe",
        "在 context.profile_settings.ide_exe（或环境变量 VSCODE_EXE）里给出本机 "
        "Code.exe 的绝对路径（不是 code.cmd）；或先安装 VS Code。适配器不写死"
        "其它机器的路径。"),
        _act("probe_environment",
             "python integrations/ide-run-capture/scripts/probe_env.py 可列出候选 IDE。")],
    "ide_launch_failed": [_act(
        "inspect_launch_diagnostics",
        "看 out_dir/adapter_log.json 的 launch / launch_diagnostics 与 "
        "_vscode_launch_stderr.log：Electron 是否在低完整性沙箱、是否仍继承 "
        "ELECTRON_RUN_AS_NODE、是否有启动参数错误。"),
        _act("retry_from_normal_desktop_session",
             "从普通桌面会话（Medium 及以上完整性）运行适配器或直接运行 "
             "`Code.exe --new-window <project>`；若已有项目窗口，适配器会复用。")],
    "ide_launch_blocked_electron": [_act(
        "run_in_normal_desktop_session",
        "当前是 Low 完整性/受限沙箱会话：Electron 在窗口出现前即退出（0x80000003）"
        "或卡在 Mojo 命名管道（0xffff7001 / access denied）。这不是 VS Code 未安装。"
        "请在普通桌面终端（Medium IL）运行本适配器，或先用桌面快捷方式打开该项目"
        "的 VS Code 窗口，再重跑本适配器走 reuse。"),
        _act("reuse_existing_window",
             "先用正常桌面启动 VS Code 并打开项目（例如 `Code.exe <project_dir>`），"
             "然后重跑本适配器；它能识别已有窗口并只做打开文件/Run/截图。"),
        _act("do_not_bypass_sandbox",
             "不要用 `--no-sandbox`、计划任务或提权等方式绕过会话沙箱：Mojo 命名管道"
             "仍会被拒，且不应更改用户安全边界。")],
    "ide_window_missing": [_act(
        "open_ide_project",
        "在 VS Code 中打开该项目（或直接运行 Code.exe <project_dir>）后重跑；"
        "也可调大 context.profile_settings.launch_timeout_s。首次冷启动可能 20–60 秒。"),
        _act("inspect_launch_diagnostics",
             "看 out_dir/adapter_log.json 的 launch_diagnostics 与 "
             "_vscode_launch_*.log；确认 VS Code 没有被信任/登录/更新对话框卡住。")],
    "ide_window_mismatch": [_act(
        "close_other_ide_windows",
        "找到的 VS Code 主窗口标题无法确认目标项目/入口文件（或确认进程不是 "
        "Code.exe）。请关闭其它 VS Code 窗口、确认项目目录名与窗口标题一致，再重跑；"
        "适配器绝不向不确定的窗口发送 Run 热键。")],
    "open_file_failed": [_act(
        "open_file_manually_once",
        "检查 VS Code 是否被首次运行/信任/登录对话框阻塞，项目路径是否存在；"
        "也可先在 VS Code 里打开入口文件后重跑（适配器会复用窗口）。"),
        _act("retry_open", "看 out_dir/adapter_log.json 的 open_file_attempts 后重跑。")],
    "project_not_found": [_act(
        "set_project_dir",
        "context.project_dir 必须是已存在的项目目录绝对路径（不能是 main.py 文件）；"
        "本仓库演示项目：adapters/vscode_tk/demo/tk_calculator。")],
    "source_file_not_found": [_act(
        "fix_source_files",
        "context.source_files / entry_file 指向项目内真实存在的 .py 文件（默认 main.py）；"
        "相对路径按 project_dir 解析。")],
    "python_runtime_missing": [_act(
        "set_python_executable",
        "在 context.profile_settings.python_executable 给出带 tkinter/Tk 8.6 的 "
        "python.exe 绝对路径（默认用运行适配器的解释器）。",
        ),
        _act("verify_python_tk",
             "确认 `python -c \"import tkinter; print(tkinter.TkVersion)\"` 可用。")],
    "tasks_config_missing": [_act(
        "enable_managed_tasks_json",
        "VS Code 的 Run 依赖默认 build task：保持 context.profile_settings."
        "manage_tasks_json=true（默认，适配器会临时写入并还原 .vscode/tasks.json），"
        "或在项目里提供带默认 build task 的 .vscode/tasks.json（group.kind=build, "
        "isDefault=true）并设 manage_tasks_json=false。"),
        _act("check_tasks_json",
             "看 out_dir/adapter_log.json 的 tasks_json 记录；默认热键 Ctrl+Shift+B。")],
    "scene_config_invalid": [_act(
        "fix_scene_config",
        "检查项目根 adapter_scene.json / context 的 app_titles、ui_layout、interactions；"
        "app_titles 必须是非空标题片段数组，ui_layout 必须是真实存在的布局 JSON。")],
    "interactions_required": [_act(
        "provide_interactions",
        "GUI 证据必须有按钮级交互。给 context.interaction_steps（或 interactions_file），"
        "或在项目根放 adapter_scene.json（含 interactions）；input_text='3+5' 也可仅对"
        "演示计算器自动派生点击步骤。")],
    "run_failed": [_act(
        "inspect_run_failure",
        "看 out_dir 下 raw_ide_start.png / run.json 的 error 与 adapter_log.json；"
        "确认 Ctrl+Shift+B 默认 build task 能运行（.vscode/tasks.json）、入口文件已"
        "打开、Python 可执行文件正确、VS Code 窗口已聚焦。"),
        _act("configure_run_task",
             "查看 tasks_json 与 _vscode_launch_*.log；必要时设 "
             "profile_settings.manage_tasks_json=true 并指定 python_executable。")],
    "gui_window_not_found": [_act(
        "check_app_titles",
        "看 out_dir/raw_ide_start.png 的终端/Run 输出：若出现报错/无窗口，修代码或"
        "解释器；若窗口标题不同，改 context.app_titles 或 adapter_scene.json 的 "
        "app_titles，或调大 wait_app_timeout_s。"),
        _act("do_not_fake_overlap",
             "没有真实 GUI 窗口时不得改用单窗口/横向拼接冒充 ide_plus_gui。")],
    "overlap_failed": [_act(
        "fix_overlap",
        "看 out_dir/overlap_error_*.json 的 overlap_detail（app_above_ide / "
        "overlap_ratio / obstructions）。关闭遮挡窗口、把 Tk 窗口保持/移回 IDE 上方，"
        "或设 context.profile_settings.overlap.placement='auto'；禁止横向拼接降级。"),
        _act("rerun_overlap", "修正窗口后重跑；overlap_capture 会自动重排 z-order 再抓单帧。")],
    "interaction_target_not_found": [_act(
        "fix_click_target",
        "检查交互步骤的 clicks 名称是否在本项目 ui_layout.json 的 buttons 里；"
        "看 out_dir/raw_app_*.png 与 adapter_log.json；也可用显式坐标或 keys 步骤。")],
    "interaction_no_effect": [_act(
        "verify_interaction_effect",
        "看 out_dir/diff_<shot>.png 与 targets：确认点击的是按钮中心、app 窗口已聚焦、"
        "ROI 覆盖显示区；不要用宽容差掩盖失败。"),
        _act("adjust_roi", "若界面确实变化但 ROI 不含变化区，调整 step.roi / ignore。")],
    "interaction_unexpected_change": [_act(
        "check_expected_change",
        "步骤声明 expect_change=false 但画面变了：检查悬浮/动画/时钟是否在 ROI 内，"
        "必要时设 roi/ignore 或把该步骤改成 expect_change=true。")],
    "app_not_exited": [_act(
        "close_app_window",
        "关闭 Tk 窗口（或点“退出”）后进程应自行退出；看 raw_ide_final_exit.png / "
        "adapter_log.json。若程序仍在运行，先让它正常结束再重跑；不要用假退出码。")],
    "exit_code_unavailable": [_act(
        "observe_real_exit",
        "无法读取 Tk 进程退出码（可能窗口属于别的进程或已提前退出）。确认 app_titles "
        "匹配的是真实 Tk 窗口、进程未崩溃；必要时用 context.review.exit_code 提供"
        "从 Run 面板/真实结果读到的退出码。")],
    "run_exit_nonzero": [_act(
        "fix_program_and_rerun",
        "Tk 进程真实退出码非 0：看 raw_ide_final_exit.png 的终端/Run 输出/堆栈修复程序后"
        "重跑；verify.py 也要求 exit_code=0。不要改 run.json 冒充 0。")],
    "final_capture_failed": [_act(
        "capture_final_exit",
        "关窗后抓不到 VS Code 最终画面：确认 IDE 窗口仍在、未被遮挡/最小化；"
        "看 adapter_log.json 与 out_dir 后重跑。")],
    "visual_check_failed": [_act(
        "inspect_primary_figure",
        "自动像素检查认为主图里 IDE 代码区或 Tk 应用区不是可见内容（空白/过小/像素异常）。"
        "看 fig_<shot>.png、raw_ide_*.png、raw_app_*.png 与 adapter_log.json 的 "
        "auto_check；不要用自动复核掩盖空白/遮挡画面。")],
    "review_mismatch": [_act(
        "use_observed_exit_code",
        "context.review.exit_code 与 Win32 观察到的真实 Tk 进程退出码不一致：以真实"
        "观察值为准，修正 review 或重跑；不要伪造退出码。")],
    "verification_failed": [_act(
        "fix_and_rerun_verification_gate",
        "读 out_dir/verification.json 的 errors 修复证据后重跑；不得绕过现有 verify.py "
        "或手改 run.json/证据哈希。")],
    "adapter_internal_error": [_act(
        "inspect_adapter_log",
        "看 out_dir/adapter_log.json 与 stderr；若可复现请带 request/out_dir 报告适配器缺陷。")],
}


def _actions_for(code):
    return [dict(item) for item in _DEFAULT_ACTIONS.get(
        code, _DEFAULT_ACTIONS["adapter_internal_error"])]


class AdapterError(Exception):
    def __init__(self, error_code, message, next_actions=None, details=None):
        super().__init__(str(message))
        self.error_code = str(error_code or "adapter_internal_error")
        self.next_actions = list(next_actions) if next_actions \
            else _actions_for(self.error_code)
        self.details = dict(details or {})


# ---------------------------------------------------------------------------
# settings / environment sanitizing / integrity / python runtime
# ---------------------------------------------------------------------------

DEFAULT_SETTINGS = {
    "ide_exe": None,
    "python_executable": None,
    "app_titles": None,
    "run_hotkey": ["ctrl", "shift", "b"],
    "launch_mode": "auto",           # auto | reuse | launch
    "isolated_profile": True,
    "user_data_dir": None,
    "extensions_dir": None,
    "isolated_profile_root": None,
    "disable_workspace_trust": True,
    "skip_welcome": True,
    "disable_gpu": False,
    "disable_extensions": False,
    "extra_args": [],
    "manage_tasks_json": True,
    "task_label": "tk-calculator: run (vscode.tk_single_frame_overlap)",
    "tasks_file": None,
    "ide_title": None,
    "launch_timeout_s": 120.0,
    "open_timeout_s": 45.0,
    "ready_delay_s": 2.0,
    "wait_app_timeout_s": 30.0,
    "interaction_settle_s": 0.35,
    "close_timeout_s": 8.0,
    "final_exit_settle_s": 0.8,
    "stable_timeout_s": 3.0,
    "stable_interval_s": 0.15,
    "stable_threshold": 0.12,
    "stable_max_diff_pixels": 120,
    "stable_max_diff_ratio": 0.0015,
    "diff_threshold": 0.1,
    "diff_max_pixels": 80,
    "diff_max_ratio": 0.0005,
    "overlap": {"min_ratio": 0.5, "placement": "auto", "margin": 24,
                "ignore_titles": [], "ignore_classes": []},
    "keep_ide_open": True,
    "review_mode": "auto",
    "button_map": None,
}

_DIRECT_CONTEXT_SETTINGS = (
    "ide_exe", "python_executable", "app_titles", "run_hotkey", "launch_mode",
    "isolated_profile", "user_data_dir", "extensions_dir",
    "isolated_profile_root", "disable_workspace_trust", "skip_welcome",
    "disable_gpu", "disable_extensions", "extra_args", "manage_tasks_json",
    "task_label", "tasks_file", "ide_title", "launch_timeout_s",
    "open_timeout_s", "ready_delay_s", "wait_app_timeout_s",
    "interaction_settle_s", "close_timeout_s", "final_exit_settle_s",
    "keep_ide_open", "overlap", "button_map",
)


def resolve_settings(context, scene):
    """Merge defaults <- scene.settings <- context.profile_settings <- context."""
    settings = json.loads(json.dumps(DEFAULT_SETTINGS))

    def _merge(source):
        if not isinstance(source, dict):
            return
        for key, value in source.items():
            if key == "overlap" and isinstance(value, dict):
                merged = dict(settings.get("overlap") or {})
                merged.update(value)
                settings["overlap"] = merged
            elif key == "button_map" and isinstance(value, dict):
                merged = dict(settings.get("button_map") or {})
                merged.update(value)
                settings["button_map"] = merged
            elif key in DEFAULT_SETTINGS:
                settings[key] = value

    _merge(scene.get("settings") if isinstance(scene, dict) else None)
    _merge(context.get("profile_settings"))
    _merge(context.get("settings"))
    for key in _DIRECT_CONTEXT_SETTINGS:
        if context.get(key) is not None:
            if key == "overlap" and isinstance(context[key], dict):
                merged = dict(settings.get("overlap") or {})
                merged.update(context[key])
                settings["overlap"] = merged
            elif key == "button_map" and isinstance(context[key], dict):
                merged = dict(settings.get("button_map") or {})
                merged.update(context[key])
                settings["button_map"] = merged
            else:
                settings[key] = context[key]
    return settings


def sanitize_launch_env(base=None):
    """Strip Electron/VS Code launch pollutants; returns ``(env, removed)``.

    Pure function over a mapping so tests can prove ``ELECTRON_RUN_AS_NODE`` is
    removed without launching anything.  The rest of the environment is kept
    (PATH, TEMP, USERPROFILE, ...); the user's settings are never modified.
    """
    source = dict(os.environ if base is None else base)
    removed = []
    forbidden = {name.upper() for name in ELECTRON_ENV_POLLUTANTS}
    for key in list(source):
        if str(key).upper() in forbidden:
            removed.append(str(key))
            source.pop(key, None)
    removed.sort()
    return source, removed


def current_integrity_level():
    """Return 'untrusted'|'low'|'medium'|'high'|'system'|'unknown' (Win32)."""
    if os.name != "nt":
        return "unknown"
    try:
        advapi32 = ctypes.windll.advapi32
        kernel32 = ctypes.windll.kernel32
        kernel32.GetCurrentProcess.restype = wt.HANDLE

        class _SidAndAttributes(ctypes.Structure):
            _fields_ = [("Sid", ctypes.c_void_p), ("Attributes", wt.DWORD)]

        class _TokenMandatoryLabel(ctypes.Structure):
            _fields_ = [("Label", _SidAndAttributes)]

        advapi32.OpenProcessToken.argtypes = [
            wt.HANDLE, wt.DWORD, ctypes.POINTER(wt.HANDLE)]
        advapi32.OpenProcessToken.restype = wt.BOOL
        advapi32.GetTokenInformation.argtypes = [
            wt.HANDLE, ctypes.c_int, ctypes.c_void_p, wt.DWORD,
            ctypes.POINTER(wt.DWORD)]
        advapi32.GetTokenInformation.restype = wt.BOOL
        advapi32.GetSidSubAuthorityCount.argtypes = [ctypes.c_void_p]
        advapi32.GetSidSubAuthorityCount.restype = ctypes.POINTER(ctypes.c_ubyte)
        advapi32.GetSidSubAuthority.argtypes = [ctypes.c_void_p, wt.DWORD]
        advapi32.GetSidSubAuthority.restype = ctypes.POINTER(wt.DWORD)
        token = wt.HANDLE()
        if not advapi32.OpenProcessToken(kernel32.GetCurrentProcess(), 0x0008,
                                         ctypes.byref(token)):
            return "unknown"
        try:
            size = wt.DWORD(0)
            advapi32.GetTokenInformation(token, 25, None, 0, ctypes.byref(size))
            if not size.value:
                return "unknown"
            buffer = ctypes.create_string_buffer(size.value)
            if not advapi32.GetTokenInformation(token, 25, buffer, size,
                                                ctypes.byref(size)):
                return "unknown"
            label = ctypes.cast(buffer, ctypes.POINTER(_TokenMandatoryLabel)).contents
            count = advapi32.GetSidSubAuthorityCount(label.Label.Sid).contents.value
            if not count:
                return "unknown"
            rid = int(advapi32.GetSidSubAuthority(
                label.Label.Sid, count - 1).contents.value)
            return LOW_INTEGRITY_RIDS.get(rid, "rid_0x%x" % rid)
        finally:
            try:
                kernel32.CloseHandle(token)
            except Exception:
                pass
    except Exception:
        return "unknown"


def resolve_python_executable(settings, context):
    """Resolve the interpreter used for the VS Code task; probe Tk."""
    raw = settings.get("python_executable") or context.get("python_executable") \
        or os.environ.get("VSCODE_TK_PYTHON")
    source = "settings.python_executable" if settings.get("python_executable") \
        else ("context.python_executable" if context.get("python_executable")
              else ("env.VSCODE_TK_PYTHON" if os.environ.get("VSCODE_TK_PYTHON")
                    else "adapter_interpreter"))
    path = Path(str(raw)).expanduser() if raw else Path(sys.executable)
    if not path.is_file():
        raise AdapterError(
            "python_runtime_missing",
            "Python 解释器不存在：%s（来源：%s）" % (path, source),
            details={"python_executable": str(path), "source": source})
    probe_code = (
        "import sys, tkinter\n"
        "print('python=' + sys.version.split()[0])\n"
        "print('tk=' + str(tkinter.TkVersion))\n"
        "print('exe=' + sys.executable)\n")
    try:
        env, _removed = sanitize_launch_env()
        proc = subprocess.run([str(path), "-c", probe_code], capture_output=True,
                              text=True, encoding="utf-8", errors="replace",
                              timeout=25, env=env)
    except Exception as exc:
        raise AdapterError(
            "python_runtime_missing",
            "无法运行 Python 解释器 %s：%s" % (path, exc),
            details={"python_executable": str(path), "source": source})
    values = {}
    for line in (proc.stdout or "").splitlines():
        if "=" in line:
            key, value = line.split("=", 1)
            values[key.strip()] = value.strip()
    if proc.returncode != 0 or "tk" not in values:
        raise AdapterError(
            "python_runtime_missing",
            "Python 解释器 %s 无法导入 tkinter/Tk：%s"
            % (path, _excerpt((proc.stderr or proc.stdout or "").strip(), 600)),
            details={"python_executable": str(path), "source": source,
                     "returncode": proc.returncode,
                     "stderr_excerpt": _excerpt(proc.stderr, 600)})
    return {"executable": str(path), "resolved": values.get("exe") or str(path),
            "version": values.get("python"), "tk": values.get("tk"),
            "source": source}


# ---------------------------------------------------------------------------
# VS Code executable / version probe
# ---------------------------------------------------------------------------

def read_vscode_info(exe):
    """Read VS Code label/version from product.json (flat or versioned layout)."""
    exe_path = Path(str(exe))
    info = {"exe": str(exe_path), "exists": exe_path.is_file(), "version": None,
            "commit": None, "product": None, "product_info_path": None,
            "layout_type": None, "release_date": None}
    if not info["exists"]:
        return info
    candidates = []
    flat = exe_path.parent / "resources" / "app" / "product.json"
    if flat.is_file():
        candidates.append((flat, "flat"))
    try:
        versioned = []
        for child in exe_path.parent.iterdir():
            if not child.is_dir():
                continue
            product = child / "resources" / "app" / "product.json"
            if product.is_file():
                try:
                    stamp = product.stat().st_mtime
                except OSError:
                    stamp = 0.0
                versioned.append((stamp, product))
        versioned.sort(reverse=True)
        candidates.extend((product, "versioned") for _stamp, product in versioned)
    except OSError:
        pass
    for candidate, layout in candidates:
        try:
            data = _read_json(candidate)
        except (OSError, ValueError):
            continue
        if isinstance(data, dict) and data.get("version"):
            info.update({
                "version": str(data.get("version")),
                "commit": data.get("commit"),
                "product": data.get("nameLong") or data.get("name"),
                "release_date": data.get("date"),
                "product_info_path": str(candidate),
                "layout_type": layout,
            })
            break
    if not info["version"]:
        for candidate in (exe_path.parent / "version",
                          exe_path.parent.parent / "version"):
            try:
                text = candidate.read_text(encoding="utf-8-sig").strip()
            except OSError:
                continue
            if text:
                info["version"] = text
                break
    return info


def software_version_label(info):
    version = (info or {}).get("version")
    commit = (info or {}).get("commit")
    if version and commit:
        return "%s (%s)" % (version, str(commit)[:10])
    return version or None


def _vscode_candidates():
    """Best-effort candidate list for Code.exe (no absolute machine paths)."""
    seen, out = set(), []

    def add(value):
        if not value:
            return
        try:
            path = Path(str(value)).expanduser()
            key = str(path).lower()
        except (OSError, ValueError):
            return
        if key not in seen:
            seen.add(key)
            out.append(path)

    for env_key in ("LOCALAPPDATA", "ProgramFiles", "ProgramFiles(x86)",
                    "ProgramW6432"):
        base = os.environ.get(env_key)
        if base:
            add(Path(base) / "Programs" / "Microsoft VS Code" / "Code.exe")
            add(Path(base) / "Microsoft VS Code" / "Code.exe")
    try:
        import winreg
        for hive in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
            try:
                with winreg.OpenKey(
                        hive,
                        r"Software\Microsoft\Windows\CurrentVersion\App Paths\Code.exe") as key:
                    add(winreg.QueryValueEx(key, "")[0])
            except OSError:
                continue
    except Exception:
        pass
    for name in ("code", "code.cmd", "Code.exe", "code-insiders"):
        hit = shutil.which(name)
        if hit:
            path = Path(hit)
            add(path)
            add(path.parent.parent / "Code.exe")
            add(path.parent / "Code.exe")
    for entry in os.environ.get("PATH", "").split(os.pathsep):
        entry = entry.strip().strip('"')
        if entry:
            add(Path(entry) / "Code.exe")
            add(Path(entry).parent / "Code.exe")
    try:
        for candidate in probe_env._ide_candidates():
            add(candidate)
    except Exception:
        pass
    # Generic drive scan: covers custom install roots such as <drive>:\C\... or
    # <drive>:\apps\Microsoft VS Code without hardcoding any machine's path.
    for letter in string.ascii_uppercase:
        root = Path("%s:\\" % letter)
        try:
            if not root.exists():
                continue
            patterns = (
                "Microsoft VS Code/Code.exe",
                "Program Files/Microsoft VS Code/Code.exe",
                "Program Files (x86)/Microsoft VS Code/Code.exe",
                "Programs/Microsoft VS Code/Code.exe",
                "*Microsoft VS Code/Code.exe",
                "*/*Microsoft VS Code/Code.exe",
            )
            for pattern in patterns:
                try:
                    for hit in root.glob(pattern):
                        add(hit)
                except OSError:
                    continue
        except OSError:
            continue
    return out


def find_vscode_exe(settings):
    """Return ``(Code.exe path, source)``; explicit settings win."""
    explicit = settings.get("ide_exe") or os.environ.get("VSCODE_EXE")
    if explicit:
        path = Path(str(explicit)).expanduser()
        source = "settings.ide_exe" if settings.get("ide_exe") else "env.VSCODE_EXE"
        if path.suffix.lower() in (".cmd", ".bat"):
            sibling = path.parent.parent / "Code.exe"
            if sibling.is_file():
                return sibling.resolve(), source + " (resolved Code.exe)"
            raise AdapterError(
                "ide_not_found",
                "ide_exe 指向 %s（CLI 包装器），找不到同目录的 Code.exe；"
                "请直接给 Code.exe 的绝对路径。" % path,
                details={"ide_exe": str(path), "source": "explicit"})
        if not path.is_file():
            raise AdapterError(
                "ide_not_found",
                "显式指定的 VS Code 可执行文件不存在：%s" % path,
                details={"ide_exe": str(path), "source": "explicit"})
        return path.resolve(), source
    candidates = _vscode_candidates()
    for candidate in candidates:
        try:
            if candidate.is_file() and candidate.name.lower() == "code.exe":
                return candidate.resolve(), "auto"
        except OSError:
            continue
    raise AdapterError(
        "ide_not_found",
        "本机未找到 VS Code 的 Code.exe：请设置 context.profile_settings.ide_exe 或 "
        "VSCODE_EXE；也可先安装 VS Code。已检查常见位置、注册表 App Paths 与 PATH。",
        details={"candidates": [str(c) for c in candidates[:30]],
                 "searched": "LOCALAPPDATA/Program files/registry/PATH/drive scan"})


# ---------------------------------------------------------------------------
# launch diagnostics (pure, unit-testable)
# ---------------------------------------------------------------------------

def _hex_rc(value):
    if value is None:
        return None
    try:
        return "0x%08X" % (int(value) & 0xFFFFFFFF)
    except (TypeError, ValueError):
        return None


def classify_launch_failure(diagnostics):
    """Map launch diagnostics to ``(error_code, message, actions, details)``.

    ``diagnostics`` keys: exit_code, stderr_tail, integrity, env_removed,
    window_found, process_alive, exe, project_dir, screen/log paths.
    Never claims "VS Code is not installed" when the process did start and
    Electron died for a session/sandbox reason.
    """
    diag = dict(diagnostics or {})
    rc = diag.get("exit_code")
    stderr = str(diag.get("stderr_tail") or "")
    lowered = stderr.lower()
    integrity = str(diag.get("integrity") or "unknown")
    exe = diag.get("exe")
    details = {"launch_diagnostics": diag}

    if diag.get("window_found"):
        return ("ide_window_missing",
                "VS Code 窗口已找到但未能确认，属于内部判定问题。", None, details)

    mojo_blocked = ("platform_channel.cc" in lowered
                    or "mojo" in lowered
                    or rc in ELECTRON_MOJO_EXIT_CODES
                    or "openprocess" in lowered and "0x5" in lowered)
    low_integrity = rc in ELECTRON_LOW_INTEGRITY_EXIT_CODES
    if mojo_blocked and (rc is not None or stderr):
        message = (
            "VS Code（Electron）已越过完整性检查但 Mojo IPC 被拒：%s。"
            "最常见原因是当前会话/沙箱禁止命名管道与跨进程访问；这不是 VS Code 未安装。"
            % (_excerpt(stderr.strip(), 500) or "exit %s" % _hex_rc(rc)))
        return ("ide_launch_blocked_electron", message,
                _actions_for("ide_launch_blocked_electron"), details)
    if low_integrity:
        message = (
            "VS Code（Electron）在窗口出现前退出：exit %s（%s），当前进程完整性级别=%s。"
            "Chromium 需要 Medium 及以上完整性；这是当前低完整性/沙箱会话的限制，"
            "不是 VS Code 未安装（可用 `code.cmd --version` 验证安装本身）。"
            % (_hex_rc(rc), rc, integrity))
        return ("ide_launch_blocked_electron", message,
                _actions_for("ide_launch_blocked_electron"), details)
    if rc is not None and rc != 0:
        message = ("VS Code 启动进程退出（exit %s / %s），未出现项目窗口：%s"
                   % (_hex_rc(rc), rc, _excerpt(stderr.strip(), 600)
                      or "无 stderr 输出"))
        return ("ide_launch_failed", message, _actions_for("ide_launch_failed"),
                details)
    if diag.get("process_alive"):
        message = ("已启动 VS Code（pid=%s），但 %.0fs 内没有出现包含项目名的窗口；"
                   "可能被首次运行/信任/登录/更新对话框阻塞，或启动过慢。"
                   % (diag.get("pid"), float(diag.get("timeout_s") or 0)))
        return ("ide_window_missing", message,
                _actions_for("ide_window_missing"), details)
    message = ("已尝试启动 VS Code（%s），但未找到项目窗口，且启动进程未给出可诊断 exit code；"
               "请检查 adapter_log.json 的 launch_diagnostics 与 _vscode_launch_*.log。"
               % (exe or "Code.exe"))
    return ("ide_window_missing", message, _actions_for("ide_window_missing"),
            details)


# ---------------------------------------------------------------------------
# default build task (Ctrl+Shift+B) provisioning + pure helpers
# ---------------------------------------------------------------------------

def build_tasks_payload(task_label, python_exe, entry_path, project_dir):
    """Payload for a VS Code default build task that runs the Tk entry file."""
    return {
        "version": "2.0.0",
        "tasks": [{
            "label": task_label,
            "type": "process",
            "command": str(python_exe),
            "args": [str(entry_path)],
            "options": {"cwd": str(project_dir)},
            "group": {"kind": "build", "isDefault": True},
            "presentation": {"reveal": "always", "panel": "dedicated",
                             "focus": False, "clear": True},
            "problemMatcher": [],
        }],
    }


def tasks_has_default_build(data):
    """True when a tasks.json payload has an explicit default build task."""
    if not isinstance(data, dict):
        return False
    tasks = data.get("tasks")
    if not isinstance(tasks, list):
        return False
    for task in tasks:
        if not isinstance(task, dict):
            continue
        group = task.get("group")
        if isinstance(group, dict) and group.get("kind") == "build" \
                and group.get("isDefault") is True:
            return True
    return False


# ---------------------------------------------------------------------------
# window matching (pure selector + live lookup)
# ---------------------------------------------------------------------------

def _window_area(win):
    rect = win.get("rect")
    if isinstance(rect, (list, tuple)) and len(rect) == 4:
        try:
            return max(0, int(rect[2]) - int(rect[0])) * \
                max(0, int(rect[3]) - int(rect[1]))
        except (TypeError, ValueError):
            pass
    return int(win.get("width") or 0) * int(win.get("height") or 0)


def _process_image_name(win):
    raw = win.get("process_image") or win.get("exe") or win.get("image") or ""
    try:
        return Path(str(raw)).name.lower() if raw else ""
    except (OSError, ValueError):
        return ""


def select_vscode_window(windows, project_name, file_name=None,
                         title_hints=None, require_file=False):
    """Pick the VS Code main window for this project (pure; unit-tested).

    Requires the project name (or an explicit hint) in the title AND a VS Code
    signature (title contains "Visual Studio Code", process image Code.exe, or
    - when the image is unknown - the Chromium window class).  Prefers the
    window whose title also shows the entry file.  Never returns another app
    window just because its title happens to contain the project name.
    """
    project_l = str(project_name or "").lower()
    hints = [str(item) for item in (title_hints or []) if str(item).strip()]
    if project_l and project_l not in hints:
        hints.append(str(project_name))
    file_l = str(file_name or "").lower()
    scored = []
    for win in windows or []:
        if not isinstance(win, dict):
            continue
        title = str(win.get("title") or "")
        title_l = title.lower()
        if not title_l:
            continue
        if _window_area(win) < 500 * 300:
            continue
        if hints and not any(hint.lower() in title_l for hint in hints):
            continue
        image_name = _process_image_name(win)
        class_name = str(win.get("class_name") or "").lower()
        looks_vscode = ("visual studio code" in title_l
                        or image_name == "code.exe"
                        or (not image_name and class_name == "chromewidgetwin_1"))
        if not looks_vscode:
            continue
        if image_name and image_name != "code.exe":
            continue
        file_match = bool(file_l and file_l in title_l)
        if require_file and not file_match:
            continue
        score = (1 if file_match else 0,
                 1 if image_name == "code.exe" else 0,
                 _window_area(win))
        scored.append((score, win))
    if not scored:
        return None
    scored.sort(key=lambda pair: pair[0], reverse=True)
    best = dict(scored[0][1])
    best["_matched_file"] = bool(file_l and file_l in
                                 str(best.get("title") or "").lower())
    return best


def _window_process_image(win):
    if _pc is None or not isinstance(win, dict) or not win.get("pid"):
        return None
    handle = None
    try:
        handle = _pc._open_process(win.get("pid"))
        if not handle:
            return None
        return _pc._process_image(handle)
    except Exception:
        return None
    finally:
        if handle:
            try:
                _pc._close_handle(handle)
            except Exception:
                pass


def find_vscode_window(project_name, file_name=None, title_hints=None,
                       require_file=False):
    """Live window lookup; enriches windows with the owning process image."""
    if win_ui is None:
        return None
    try:
        windows = win_ui.list_windows()
    except Exception:
        return None
    for win in windows:
        image = _window_process_image(win)
        if image:
            win["process_image"] = image
    return select_vscode_window(windows, project_name, file_name=file_name,
                                title_hints=title_hints,
                                require_file=require_file)


# ---------------------------------------------------------------------------
# profile + capture failure mapping
# ---------------------------------------------------------------------------

def _write_profile_for_run(settings, project_name, app_titles, out_dir,
                           ide_exe=None):
    """Write the per-run VS Code IDE profile used by run_and_capture.py."""
    profile = {}
    if DEFAULT_PROFILE.is_file():
        try:
            data = _read_json(DEFAULT_PROFILE)
            if isinstance(data, dict):
                profile = data
        except (OSError, ValueError):
            profile = {}
    overlap = dict(profile.get("overlap") or {})
    overlap.update(settings.get("overlap") or {})
    profile.update({
        "name": "vscode_tk_single_frame_overlap",
        "kind": "gui",
        "layout": LAYOUT,
        "ide_kind": "vscode",
        "ide_label": SOFTWARE_LABEL,
        "ide_title": [project_name],
        "app_titles": list(app_titles),
        "run_hotkey": list(settings.get("run_hotkey") or ["ctrl", "shift", "b"]),
        "wait_new_window": False,
        "overlap": overlap,
        "verified": False,
    })
    if ide_exe:
        profile["ide_exe"] = str(ide_exe)
    path = Path(out_dir) / "_adapter_profile.json"
    _write_json(path, profile)
    return path


def classify_capture_failure(outcome, out_dir, shot):
    """Map a run_and_capture failure to (error_code, message, actions, details)."""
    data = outcome.get("data") or {}
    raw_code = str(data.get("error_code") or "")
    err = data.get("error") or _excerpt(outcome.get("stderr"), 800) \
        or "run_and_capture.py 失败（无错误信息）"
    details = {"shot": shot, "run_and_capture_error_code": raw_code or None,
               "returncode": outcome.get("returncode"),
               "timed_out": outcome.get("timed_out"),
               "overlap_detail": data.get("overlap_detail"),
               "visible_windows": data.get("visible_windows")}
    if outcome.get("timed_out"):
        return ("run_failed",
                "run_and_capture.py 超时（shot=%s）：%s" % (shot, err),
                None, details)
    if raw_code == "overlap_capture_failed":
        actions = [
            _act("fix_overlap",
                 "看 out_dir/overlap_error_%s.json 的 overlap_detail（app_above_ide / "
                 "overlap_ratio / obstructions）；关闭遮挡窗口或把 Tk 窗口放回 IDE "
                 "上方后重跑。禁止横向拼接降级。" % shot),
            _act("retry_overlap_only",
                 "修正窗口后重跑适配器；overlap_capture 会自动重排 z-order 再抓单帧。"),
        ]
        return ("overlap_failed", "自动单帧重叠截图失败：%s" % err, actions,
                details)
    if raw_code == "gui_window_not_found":
        actions = [
            _act("check_app_titles",
                 "看 out_dir/raw_ide_start.png 的终端输出；若窗口标题不同，改 "
                 "context.app_titles 或 adapter_scene.json 的 app_titles，或调大 "
                 "wait_app_timeout_s。"),
            _act("check_run_task",
                 "确认 Ctrl+Shift+B 触发的是默认 build task（.vscode/tasks.json），"
                 "入口文件是当前编辑器且 python_executable 带 tkinter。"),
            _act("do_not_fake_overlap",
                 "没有真实 Tk 窗口时不得改用单窗口/拼接充当 ide_plus_gui。"),
        ]
        return ("gui_window_not_found", err, actions, details)
    if raw_code in ("ide_window_missing", "ide window missing"):
        return ("ide_window_missing", err, None, details)
    return ("run_failed", "Run/初始抓图失败（shot=%s）：%s" % (shot, err), None,
            details)


# ---------------------------------------------------------------------------
# main orchestration
# ---------------------------------------------------------------------------

class AdapterRun:
    def __init__(self, request, out_dir, started=None):
        self.request = request if isinstance(request, dict) else {}
        self.requirement = self.request.get("requirement") \
            if isinstance(self.request.get("requirement"), dict) else {}
        self.context = self.request.get("context") \
            if isinstance(self.request.get("context"), dict) else {}
        self.out_dir = Path(out_dir).expanduser().resolve()
        self.t0 = started if started is not None else time.perf_counter()
        self.stages = {}
        self.log = {"adapter_id": ADAPTER_ID, "adapter_version": ADAPTER_VERSION,
                    "started_at": _now(), "events": [], "scripts": []}
        self.settings = {}
        self.project_dir = None
        self.entry_rel = "main.py"
        self.source_files = []
        self.scene = {}
        self.layout = None
        self.steps = []
        self.steps_source = None
        self.primary_shot = None
        self.app_titles = []
        self.ide_exe = None
        self.ide_info = {}
        self.python = {}
        self.integrity = "unknown"
        self.env_removed = []
        self.software_version = None
        self.os_label = None
        self.dpi = None
        self.ide_window = None
        self.app_window = None
        self.process_handle = None
        self.process_info = {}
        self.interactions = []
        self.exit_code = None
        self.warnings = []
        self.run_data = {}
        self.review = None
        self._last_result_ok = None
        self._tasks_backup = None
        self._tasks_managed = False
        self.tasks_restored = None
        self._launched_by_adapter = False
        self._profile_path = None
        self._capture_call_index = 0

    # -- timing / error helpers ------------------------------------------
    def mark(self, stage, started):
        ms = int(round((time.perf_counter() - started) * 1000))
        self.stages[stage] = self.stages.get(stage, 0) + ms
        return ms

    def elapsed_ms(self):
        return int(round((time.perf_counter() - self.t0) * 1000))

    def timings(self):
        stages = dict(self.stages)
        stages["total_ms"] = self.elapsed_ms()
        return {"total_ms": self.elapsed_ms(), "stages": stages,
                "status_suggestion": STATUS_SUGGESTION,
                "review_mode": "automatic_pixel_check"}

    def fail(self, error, details=None, actions=None):
        code = error.error_code if isinstance(error, AdapterError) \
            else "adapter_internal_error"
        message = str(error)
        acts = actions or (error.next_actions if isinstance(error, AdapterError)
                           else _actions_for(code))
        detail = dict(details or {})
        if isinstance(error, AdapterError):
            detail.update(error.details)
        detail.setdefault("stage", "unknown")
        detail.setdefault("artifacts", self.artifact_index())
        return {
            "ok": False, "status": "failed",
            "adapter_id": ADAPTER_ID, "adapter_kind": ADAPTER_KIND,
            "adapter_version": ADAPTER_VERSION,
            "software_id": SOFTWARE_ID, "software_label": SOFTWARE_LABEL,
            "scene": SCENE, "layout": LAYOUT,
            "slot": self.requirement.get("slot") or DEFAULT_SLOT,
            "part_id": self.requirement.get("part_id"),
            "error": _excerpt(message, 3000), "error_code": code,
            "next_actions": [dict(a) for a in acts],
            "evidence": {"run_json": None, "figures": [],
                         "verification": None},
            "timings": self.timings(),
            "software_version": self.software_version,
            "os": self.os_label, "dpi": self.dpi,
            "request_id": self.request.get("request_id"),
            "warnings": list(self.warnings),
            "details": detail,
        }

    def artifact_index(self):
        names = []
        try:
            for child in sorted(self.out_dir.iterdir()):
                if child.is_file():
                    names.append(child.name)
        except OSError:
            pass
        return {"out_dir": str(self.out_dir), "files": names,
                "adapter_log": "adapter_log.json"}

    # -- stages ----------------------------------------------------------
    def run(self):
        started = time.perf_counter()
        try:
            self.require_platform()
            self.validate_identity()
            self.resolve_inputs()
            self.mark("resolve_ms", started)

            started = time.perf_counter()
            self.probe_environment()
            self.mark("probe_ms", started)

            self.ensure_ide_and_open()

            started = time.perf_counter()
            self.run_initial_capture()
            self.mark("run_ms", started)

            started = time.perf_counter()
            self.run_interactions()
            self.mark("interactions_ms", started)

            started = time.perf_counter()
            self.close_app_and_observe_exit()
            self.mark("close_ms", started)

            started = time.perf_counter()
            self.capture_final_exit()
            self.mark("final_capture_ms", started)

            # The run hotkey is no longer needed: restore project files before
            # the evidence gate can claim cleanup.user_files_restored.
            self._restore_tasks_json()

            started = time.perf_counter()
            result = self.finalize_and_build_result(started)
            self.mark("evidence_ms", started)
            self._last_result_ok = True
            return result
        except AdapterError as exc:
            exc.details.setdefault("stage", self._current_stage())
            self._last_result_ok = False
            return self.fail(exc, details=self._error_details(exc))
        except Exception as exc:  # never leak; always structured
            if _pc is not None and isinstance(exc, _pc.AdapterError):
                err = AdapterError(exc.error_code, str(exc),
                                   details=dict(exc.details or {}))
                err.details.setdefault("stage", self._current_stage())
                self._last_result_ok = False
                return self.fail(err, details=self._error_details(err))
            error = AdapterError(
                "adapter_internal_error",
                "适配器未预期错误：%s: %s" % (type(exc).__name__, exc),
                details={"exception_type": type(exc).__name__,
                         "stage": self._current_stage()})
            self._last_result_ok = False
            return self.fail(error)
        finally:
            self._restore_tasks_json()
            self._release_process_handle()
            self.write_adapter_log()

    def _current_stage(self):
        order = ["resolve_ms", "probe_ms", "launch_ms", "open_ms", "run_ms",
                 "interactions_ms", "close_ms", "final_capture_ms", "review_ms",
                 "verify_ms"]
        done = [name for name in order if name in self.stages]
        if "verify_ms" in self.stages:
            return "verify"
        if "review_ms" in self.stages:
            return "review"
        if "final_capture_ms" in self.stages:
            return "final_capture"
        if "close_ms" in self.stages:
            return "close"
        if "interactions_ms" in self.stages:
            return "interactions"
        if "run_ms" in self.stages:
            return "run"
        if "open_ms" in self.stages:
            return "open"
        if "launch_ms" in self.stages:
            return "launch"
        if "probe_ms" in self.stages:
            return "probe"
        return "resolve"

    def _error_details(self, exc):
        details = {}
        if isinstance(exc, AdapterError) and isinstance(exc.details, dict):
            details.update(exc.details)
        details.setdefault("stage", self._current_stage())
        details.setdefault("artifacts", self.artifact_index())
        if self.log.get("launch_diagnostics"):
            details.setdefault("launch_diagnostics",
                               self.log["launch_diagnostics"])
        if self.log.get("environment"):
            details.setdefault("environment", self.log["environment"])
        return details

    def require_platform(self):
        if os.name != "nt":
            raise AdapterError(
                "unsupported_platform",
                "当前平台 %s 不是 Windows；适配器只在 Windows 验证。" % os.name)
        if _pc is None or win_ui is None:
            raise AdapterError(
                "unsupported_platform",
                "共享 glue / ide-run-capture 辅助模块不可用：%s" % _GLUE_ERROR)

    def validate_identity(self):
        problems = []
        for key, want in (("software_id", SOFTWARE_ID), ("scene", SCENE),
                          ("layout", LAYOUT)):
            got = self.requirement.get(key)
            if got is not None and got != want:
                problems.append("%s=%r（应为 %r）" % (key, got, want))
        adapter_id = self.request.get("adapter_id")
        if adapter_id is not None and adapter_id != ADAPTER_ID:
            problems.append("adapter_id=%r（应为 %r）" % (adapter_id, ADAPTER_ID))
        if problems:
            raise AdapterError(
                "invalid_request",
                "requirement 与本适配器不一致：%s" % "；".join(problems),
                details={"expected": {"adapter_id": ADAPTER_ID,
                                      "software_id": SOFTWARE_ID,
                                      "scene": SCENE, "layout": LAYOUT}})

    def resolve_inputs(self):
        ctx = self.context
        self.project_dir = _normalize_project(ctx.get("project_dir"),
                                              self.out_dir)
        self.scene = _load_scene(self.project_dir, ctx)
        self.settings = resolve_settings(ctx, self.scene)
        self.entry_rel, self.source_files = _normalize_source_files(
            ctx, self.project_dir, ctx.get("entry_file"))
        self.layout = _load_layout(self.project_dir, ctx, self.scene)
        self.steps, self.steps_source, step_warnings = resolve_interactions(
            ctx, self.scene, self.layout)
        self.warnings.extend(step_warnings or [])
        shots = [step["shot"] for step in self.steps]
        primary = ctx.get("primary_shot") or self.scene.get("primary_shot")
        self.primary_shot = primary if primary in shots else shots[-1]
        self.app_titles = _resolve_app_titles(ctx, self.scene, self.settings)
        self.review = ctx.get("review") if isinstance(ctx.get("review"), dict) \
            else None
        self.log["request"] = {
            "adapter_id": self.request.get("adapter_id"),
            "request_id": self.request.get("request_id"),
            "project_dir": str(self.project_dir),
            "entry_file": self.entry_rel,
            "source_files": [item["path"] for item in self.source_files],
            "input_text": ctx.get("input_text"),
            "interactions_source": self.steps_source,
            "primary_shot": self.primary_shot,
            "app_titles": self.app_titles,
            "ui_layout": self.layout.get("_path") if self.layout else None,
        }

    def probe_environment(self):
        self.ide_exe, source = find_vscode_exe(self.settings)
        self.ide_info = read_vscode_info(self.ide_exe)
        self.ide_info["resolved_from"] = source
        self.software_version = software_version_label(self.ide_info) \
            or "unknown"
        metrics = {"screen": None, "dpi": None}
        try:
            user32 = ctypes.windll.user32
            metrics["screen"] = [int(user32.GetSystemMetrics(0)),
                                 int(user32.GetSystemMetrics(1))]
            try:
                metrics["dpi"] = int(user32.GetDpiForSystem())
            except Exception:
                try:
                    gdi = ctypes.windll.gdi32
                    hdc = gdi.GetDC(0)
                    metrics["dpi"] = int(gdi.GetDeviceCaps(hdc, 88)) or None
                    gdi.ReleaseDC(0, hdc)
                except Exception:
                    metrics["dpi"] = None
        except Exception:
            pass
        self.dpi = metrics["dpi"]
        try:
            import platform
            os_label = "%s %s" % (platform.system(), platform.release())
            if platform.version():
                os_label += " (%s)" % platform.version()
        except Exception:
            os_label = "Windows"
        self.os_label = os_label
        self.integrity = current_integrity_level()
        env_removed = [name for name in ELECTRON_ENV_POLLUTANTS
                       if any(str(k).upper() == name for k in os.environ)]
        self.log["environment"] = {
            "platform": os_label,
            "screen": metrics["screen"],
            "dpi": self.dpi,
            "vscode": self.ide_info,
            "integrity_level": self.integrity,
            "electron_env_pollutants_present": env_removed,
            "python_runtime": sys.executable,
            "python_version": sys.version.split()[0],
        }
        if self.ide_info.get("version") not in (None, SMOKE_SOFTWARE_VERSION):
            self.warnings.append(
                "该适配器只针对 VS Code %s 编写并尝试实机 smoke（本会话被 Electron "
                "沙箱限制阻塞，未完成）；当前版本 %r 未验证，只能保持 candidate。"
                % (SMOKE_SOFTWARE_VERSION, self.ide_info.get("version")))
        if self.integrity == "low":
            self.warnings.append(
                "当前进程为 Low 完整性级别：Electron/Chromium 需 Medium 及以上，"
                "直接启动 VS Code 会以 0x80000003 退出；如已有该项目 VS Code 窗口则复用，"
                "否则适配器会返回 ide_launch_blocked_electron 及 next_actions。")
        # Probe Python/Tk up front as part of the environment record, even when
        # the session is too restricted to launch Electron: the diagnostic then
        # proves the runtime (and later task command) is not the blocker.
        self.python = resolve_python_executable(self.settings, self.context)
        self.log["python_runtime"] = self.python
        if self.python.get("tk") not in (None, "8.6"):
            self.warnings.append(
                "Tk 版本为 %r（smoke 目标为 Tk 8.6）；仅影响 candidate 说明。"
                % self.python.get("tk"))
        self.settings["_resolved_python"] = self.python["executable"]

    # -- IDE launch / reuse / open ---------------------------------------
    def _title_hints(self):
        raw = self.settings.get("ide_title")
        if isinstance(raw, str):
            raw = [raw]
        hints = [str(h).strip() for h in (raw or []) if str(h).strip()]
        return hints or None

    def _isolated_args(self):
        """Return the per-run isolated-profile CLI flags (or [])."""
        if not self.settings.get("isolated_profile", True):
            return [], {}
        root = self.settings.get("isolated_profile_root")
        root_path = Path(str(root)).expanduser() if root else \
            (Path(tempfile.gettempdir()) / "vscode_tk_adapter_profile")
        user_data = self.settings.get("user_data_dir")
        extensions = self.settings.get("extensions_dir")
        udd = Path(str(user_data)).expanduser() if user_data else \
            (root_path / "user-data")
        ext = Path(str(extensions)).expanduser() if extensions else \
            (root_path / "extensions")
        try:
            udd.mkdir(parents=True, exist_ok=True)
            ext.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            raise AdapterError(
                "ide_launch_failed",
                "无法创建隔离的 VS Code 用户数据目录：%s（%s）" % (udd, exc),
                details={"user_data_dir": str(udd)})
        info = {"isolated_profile": True, "user_data_dir": str(udd),
                "extensions_dir": str(ext), "root": str(root_path)}
        return ["--user-data-dir", str(udd), "--extensions-dir", str(ext)], info

    def ensure_ide_and_open(self):
        project_name = self.project_dir.name
        entry_path = self.project_dir / self.entry_rel
        launch_started = time.perf_counter()
        win = find_vscode_window(project_name, self.entry_rel,
                                 title_hints=self._title_hints())
        launch_mode = "reuse"
        if win is None:
            if str(self.settings.get("launch_mode") or "auto") == "reuse":
                raise AdapterError(
                    "ide_window_missing",
                    "launch_mode=reuse 且没有找到项目 %r 的 VS Code 窗口；"
                    "请先在 VS Code 中打开该项目后重跑。" % project_name,
                    details={"project": project_name,
                             "visible_windows": _visible_titles()})
            win = self._launch_vscode(project_name)
            launch_mode = "launch"
        self.stages["launch_ms"] = int(round(
            (time.perf_counter() - launch_started) * 1000))
        open_started = time.perf_counter()
        self.ide_window = win
        self.log["launch"] = {
            "mode": launch_mode, "window": _win_summary(win),
            "project_name": project_name,
            "isolated_profile": self.log.get("isolated_profile"),
            "env_removed": self.env_removed,
        }
        time.sleep(max(0.0, float(self.settings.get("ready_delay_s", 2.0))))
        win = find_vscode_window(project_name, self.entry_rel,
                                 title_hints=self._title_hints(),
                                 require_file=True)
        if win is None:
            win = self._open_file_and_wait(project_name, entry_path)
        self.ide_window = win
        if win is None:
            raise AdapterError(
                "open_file_failed",
                "VS Code 窗口已出现，但未能确认 %s 已在项目中打开（标题不含项目名+文件名）。"
                % self.entry_rel,
                details={"project": project_name, "file": self.entry_rel,
                         "visible_windows": _visible_titles()})
        title = win.get("title") or ""
        if project_name.lower() not in title.lower() \
                or self.entry_rel.lower() not in title.lower():
            raise AdapterError(
                "ide_window_mismatch",
                "找到的 VS Code 窗口标题 %r 无法同时确认项目 %r 与文件 %r；"
                "拒绝向不确定的窗口发送 Run 热键。"
                % (title, project_name, self.entry_rel),
                details={"visible_windows": _visible_titles()})
        try:
            handle = _open_process(win.get("pid"))
            if handle:
                try:
                    self._ide_image = _process_image(handle)
                finally:
                    _close_handle(handle)
        except Exception:
            self._ide_image = None
        try:
            self.dpi = int(ctypes.windll.user32.GetDpiForWindow(
                wt.HWND(int(win["hwnd"])))) or self.dpi
        except Exception:
            pass
        if not win_ui.focus_window(int(win["hwnd"])):
            self.warnings.append("无法把 VS Code 切到前台；Ctrl+Shift+B 可能不会生效。")
        self.log["ide_window"] = _win_summary(win)
        self.stages["open_ms"] = int(round(
            (time.perf_counter() - open_started) * 1000))

    def _launch_vscode(self, project_name):
        """Start VS Code with the project + entry file; wait for its window."""
        entry_path = self.project_dir / self.entry_rel
        env, removed = sanitize_launch_env()
        self.env_removed = removed
        args = [str(self.ide_exe)]
        isolated_info = None
        iso_args, isolated_info = self._isolated_args()
        args += iso_args
        if self.settings.get("disable_workspace_trust", True):
            args.append("--disable-workspace-trust")
        if self.settings.get("skip_welcome", True):
            args += ["--skip-welcome", "--skip-release-notes"]
        if self.settings.get("disable_gpu"):
            args.append("--disable-gpu")
        if self.settings.get("disable_extensions"):
            args.append("--disable-extensions")
        args += [str(a) for a in (self.settings.get("extra_args") or [])]
        args += [str(self.project_dir), str(entry_path)]
        stdout_path = self.out_dir / "_vscode_launch_stdout.log"
        stderr_path = self.out_dir / "_vscode_launch_stderr.log"
        self.log["isolated_profile"] = isolated_info
        self.log["launch_command"] = {
            "argv": args, "cwd": str(self.project_dir),
            "env_removed": removed,
            "stdout_log": stdout_path.name, "stderr_log": stderr_path.name,
        }
        self._launched_by_adapter = True
        proc = None
        try:
            with open(stdout_path, "wb") as out_handle, \
                    open(stderr_path, "wb") as err_handle:
                proc = subprocess.Popen(
                    args, cwd=str(self.project_dir), env=env,
                    stdin=subprocess.DEVNULL, stdout=out_handle,
                    stderr=err_handle)
        except OSError as exc:
            raise AdapterError(
                "ide_launch_failed",
                "无法启动 VS Code（%s）：%s" % (self.ide_exe, exc),
                details={"ide_exe": str(self.ide_exe), "argv": args})
        self.log["launch_command"]["pid"] = proc.pid
        timeout_s = max(1.0, float(self.settings.get("launch_timeout_s", 120.0)))
        deadline = time.time() + timeout_s
        win = None
        early_exit = None
        while time.time() < deadline:
            win = find_vscode_window(project_name, self.entry_rel,
                                     title_hints=self._title_hints())
            if win is not None:
                break
            rc = proc.poll()
            if rc is not None:
                early_exit = rc
                # The launcher can exit 0 after handing off to an existing
                # instance; give the window a short grace period.
                grace = time.time() + (2.0 if rc == 0 else 0.6)
                while time.time() < grace and win is None:
                    time.sleep(0.25)
                    win = find_vscode_window(
                        project_name, self.entry_rel,
                        title_hints=self._title_hints())
                break
            time.sleep(0.4)
        if win is not None:
            self.env_removed = removed
            return win
        rc = proc.poll() if early_exit is None else early_exit
        stderr_text = ""
        try:
            stderr_text = stderr_path.read_text(encoding="utf-8",
                                                errors="replace")
        except OSError:
            pass
        diagnostics = {
            "exe": str(self.ide_exe),
            "project_dir": str(self.project_dir),
            "exit_code": rc,
            "exit_code_hex": _hex_rc(rc),
            "process_alive": rc is None,
            "timeout_s": round(timeout_s, 1),
            "stderr_tail": _excerpt(stderr_text.strip()[-2000:], 1600),
            "stderr_log": stderr_path.name,
            "stdout_log": stdout_path.name,
            "integrity": self.integrity,
            "env_removed": removed,
            "isolated_profile": isolated_info,
            "visible_windows": _visible_titles(),
            "window_found": False,
            "version": self.ide_info.get("version"),
            "code_cli_version_ok": bool(self.ide_info.get("version")),
        }
        self.log["launch_diagnostics"] = diagnostics
        code, message, actions, details = classify_launch_failure(diagnostics)
        if rc is None:
            self._terminate_launch(proc)
        raise AdapterError(code, message, next_actions=actions,
                           details=details)

    @staticmethod
    def _terminate_launch(proc):
        if proc is None or proc.poll() is not None:
            return
        try:
            subprocess.run(["taskkill", "/PID", str(proc.pid), "/T", "/F"],
                           stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                           stderr=subprocess.DEVNULL, timeout=10)
        except Exception:
            try:
                proc.terminate()
            except Exception:
                pass

    def _open_file_and_wait(self, project_name, entry_path):
        """Open/focus the entry file via the VS Code CLI and wait for its title."""
        env, _removed = sanitize_launch_env()
        iso_args, _info = ([], {}) if not self.settings.get(
            "isolated_profile", True) else self._isolated_args()
        attempts = []
        if self._launched_by_adapter and iso_args:
            attempts.append(iso_args)
        attempts.append([])
        if iso_args and iso_args not in attempts:
            attempts.append(iso_args)
        timeout_s = max(5.0, float(self.settings.get("open_timeout_s", 45.0)))
        records = []
        for extra in attempts:
            argv = [str(self.ide_exe)] + list(extra) + [
                "--reuse-window", "--goto", "%s:1:1" % entry_path]
            record = {"argv": argv, "returncode": None, "stderr": ""}
            try:
                proc = subprocess.run(
                    argv, cwd=str(self.project_dir), env=env,
                    capture_output=True, text=True, encoding="utf-8",
                    errors="replace", timeout=min(30.0, timeout_s))
                record["returncode"] = proc.returncode
                record["stderr"] = _excerpt(proc.stderr, 500)
            except Exception as exc:
                record["error"] = str(exc)
            records.append(record)
            deadline = time.time() + timeout_s
            while time.time() < deadline:
                win = find_vscode_window(
                    project_name, self.entry_rel,
                    title_hints=self._title_hints(), require_file=True)
                if win is not None:
                    self.log["open_file_attempts"] = records
                    self.log["open_file"] = {"ok": True, "goto": str(entry_path)}
                    return win
                time.sleep(0.4)
        self.log["open_file_attempts"] = records
        self.log["open_file"] = {"ok": False}
        return None

    # -- Run + initial capture -------------------------------------------
    def _resolve_python_and_tasks(self):
        # In a low-integrity session we will normally fail at launch long before
        # this point; resolving Python here keeps the failure surface explicit
        # for a reused window too.
        if not self.python:
            self.python = resolve_python_executable(self.settings, self.context)
            self.log["python_runtime"] = self.python
            self.settings["_resolved_python"] = self.python["executable"]
        tasks_path = self.settings.get("tasks_file")
        path = Path(str(tasks_path)).expanduser() if tasks_path else \
            (self.project_dir / ".vscode" / "tasks.json")
        if not path.is_absolute():
            path = self.project_dir / path
        task_label = str(self.settings.get("task_label") or
                         "tk-calculator: run (vscode.tk_single_frame_overlap)")
        record = {"path": str(path), "label": task_label, "managed": False,
                  "existed": path.is_file()}
        if self.settings.get("manage_tasks_json", True):
            existed = path.is_file()
            backup = path.read_bytes() if existed else None
            created_dir = not path.parent.exists()
            try:
                path.parent.mkdir(parents=True, exist_ok=True)
                payload = build_tasks_payload(
                    task_label, self.python["executable"],
                    self.project_dir / self.entry_rel, self.project_dir)
                path.write_text(json.dumps(payload, ensure_ascii=False,
                                           indent=2) + "\n", encoding="utf-8")
            except OSError as exc:
                raise AdapterError(
                    "tasks_config_missing",
                    "无法写入 VS Code 默认 build task（%s）：%s" % (path, exc),
                    details={"tasks_file": str(path)})
            self._tasks_backup = {"path": path, "bytes": backup,
                                  "existed": existed, "created_dir": created_dir}
            self._tasks_managed = True
            record.update({"managed": True, "written": True,
                           "command": self.python["executable"],
                           "args": [str(self.project_dir / self.entry_rel)]})
        else:
            if not path.is_file():
                raise AdapterError(
                    "tasks_config_missing",
                    "manage_tasks_json=false 但项目没有 .vscode/tasks.json：%s" % path,
                    details={"tasks_file": str(path)})
            try:
                data = _read_json(path)
            except (OSError, ValueError) as exc:
                raise AdapterError(
                    "tasks_config_missing",
                    "tasks.json 无法解析：%s（%s）" % (path, exc),
                    details={"tasks_file": str(path)})
            if not tasks_has_default_build(data):
                raise AdapterError(
                    "tasks_config_missing",
                    "tasks.json 没有 group.kind=build 且 isDefault=true 的默认 build "
                    "task，Ctrl+Shift+B 无法直接运行：%s" % path,
                    details={"tasks_file": str(path)})
            record.update({"managed": False, "default_build_task": True})
        self.log["tasks_json"] = record

    def _restore_tasks_json(self):
        backup = self._tasks_backup
        self._tasks_backup = None
        if not backup:
            return
        path = backup["path"]
        try:
            if backup.get("existed"):
                path.write_bytes(backup.get("bytes") or b"")
            elif path.exists():
                path.unlink()
            if backup.get("created_dir"):
                try:
                    path.parent.rmdir()
                except OSError:
                    pass
            self.tasks_restored = True
            self.log.setdefault("tasks_json", {})["restored"] = True
        except OSError as exc:
            self.tasks_restored = False
            self.warnings.append("恢复 .vscode/tasks.json 失败：%s" % exc)
            self.log.setdefault("tasks_json", {})["restored"] = False

    def run_initial_capture(self):
        self._resolve_python_and_tasks()
        self._profile_path = _write_profile_for_run(
            self.settings, self.project_dir.name, self.app_titles,
            self.out_dir, self.ide_exe)
        self.profile_path = self._profile_path
        args = _capture_args(
            self.project_dir, self.entry_rel, self.out_dir, self.profile_path,
            self.ide_exe, self.project_dir.name, self.app_titles)
        args += ["--no-open-file", "--shot-name", "start",
                 "--wait-app-timeout", str(self.settings["wait_app_timeout_s"])]
        args += _stability_args(self.settings)
        outcome = _call_script(
            "run_and_capture.py", args,
            timeout_s=max(60.0, float(self.settings["wait_app_timeout_s"]) + 90.0),
            log=self.log, tag="initial_run")
        initial_data = outcome.get("data") or {}
        if outcome["returncode"] != 0 or not initial_data.get("capture_ok"):
            code, message, actions, details = classify_capture_failure(
                outcome, self.out_dir, "start")
            # A gui_window_not_found after Ctrl+Shift+B usually means the task
            # did not run (bad task / wrong interpreter / window not focused).
            raise AdapterError(code, message, next_actions=actions,
                               details=details)
        run_path = self.out_dir / "run.json"
        if not run_path.is_file():
            raise AdapterError("run_failed",
                               "run_and_capture 成功退出但未写 run.json")
        self.run_data = _read_json(run_path)
        app = self.run_data.get("app") or {}
        if not app.get("hwnd") or not app.get("pid"):
            raise AdapterError("gui_window_not_found",
                               "run.json 中没有真实的 Tk 应用窗口记录（app 为空）")
        self.app_window = dict(app)
        self.app_window["rect"] = app.get("rect")
        handle = _open_process(app.get("pid"))
        if handle:
            self.process_handle = handle
            self.process_info = {
                "pid": int(app["pid"]),
                "image": _process_image(handle),
                "window_title": app.get("title"),
                "hwnd": app.get("hwnd"),
                "rect": app.get("rect"),
            }
        else:
            self.process_info = {"pid": int(app["pid"]), "image": None,
                                 "window_title": app.get("title"),
                                 "hwnd": app.get("hwnd"), "rect": app.get("rect")}
            self.warnings.append("无法打开 Tk 进程句柄，退出码可能不可观察。")
        self.log["initial_run"] = {
            "run_json": "run.json",
            "app": self.app_window,
            "ide": self.run_data.get("ide"),
            "shot": "start",
            "run": self.run_data.get("run"),
        }
        if not self.run_data.get("ide"):
            raise AdapterError("ide_window_mismatch",
                               "run.json 未记录 IDE 窗口：无法证明在正确项目中运行。")
        # Record the VS Code Run mechanism on the manifest.
        self.run_data.setdefault("run", {}).update({
            "run_method": "vscode_default_build_task",
            "run_hotkey": list(self.settings.get("run_hotkey") or
                               ["ctrl", "shift", "b"]),
            "task_label": (self.log.get("tasks_json") or {}).get("label"),
            "python_executable": self.python.get("executable"),
            "python_version": self.python.get("version"),
            "python_tk": self.python.get("tk"),
            "software_version": self.software_version,
        })

    # -- interactions -----------------------------------------------------
    def _current_app(self):
        return _find_window_with_title(self.app_titles)

    def run_interactions(self):
        for index, step in enumerate(self.steps, 1):
            self._run_one_step(index, step)

    def _run_one_step(self, index, step):
        shot = step["shot"]
        label = step["label"]
        started = time.perf_counter()
        win = self._current_app()
        if win is None:
            raise AdapterError(
                "gui_window_not_found",
                "交互步骤 %r（%s）前找不到 Tk 窗口（标题匹配：%s）；程序可能已退出或崩溃。"
                % (label, shot, self.app_titles),
                details={"shot": shot, "visible_windows": _visible_titles()})
        self.app_window = win
        if not win_ui.focus_window(int(win["hwnd"])):
            raise AdapterError(
                "run_failed",
                "无法聚焦 Tk 窗口 %r（可能被锁屏/权限不同）；未发送输入。"
                % win.get("title"),
                details={"shot": shot, "hwnd": win.get("hwnd")})
        time.sleep(0.15)
        targets = self._perform_actions(win, step)
        time.sleep(max(0.0, float(self.settings.get("interaction_settle_s",
                                                     0.35))))

        roi = step.get("roi")
        client = _get_client_area(int(win["hwnd"]))
        window_rect = [int(x) for x in (win.get("rect") or [])] \
            if len(win.get("rect") or []) == 4 else None
        if roi is None and self.layout is not None:
            roi = display_roi_from_layout(self.layout, window_rect, client)
        diff_out = self.out_dir / ("diff_%s.png" % shot)
        args = _capture_args(
            self.project_dir, self.entry_rel, self.out_dir, self.profile_path,
            self.ide_exe, self.project_dir.name, self.app_titles)
        args += ["--capture-only", "--shot-name", shot,
                 "--wait-app-timeout", str(self.settings["wait_app_timeout_s"])]
        args += _stability_args(self.settings)
        if roi is not None:
            args += ["--diff-roi", json.dumps(roi, ensure_ascii=False)]
        for ignored in (step.get("ignore") or []):
            args += ["--diff-ignore", json.dumps(ignored, ensure_ascii=False)]
        args += [
            "--diff-threshold", str(step.get("diff_threshold",
                                             self.settings["diff_threshold"])),
            "--diff-max-pixels", str(step.get("max_diff_pixels",
                                              self.settings["diff_max_pixels"])),
            "--diff-max-ratio", str(step.get("max_diff_ratio",
                                             self.settings["diff_max_ratio"])),
            "--diff-out", str(diff_out),
        ]
        outcome = _call_script("run_and_capture.py", args, timeout_s=120.0,
                               log=self.log, tag="capture_%s" % shot)
        if outcome["returncode"] != 0:
            code, message, actions, details = classify_capture_failure(
                outcome, self.out_dir, shot)
            details["interactions_so_far"] = self.interactions
            raise AdapterError(code, message, next_actions=actions,
                               details=details)
        data = outcome.get("data") or {}
        cd = data.get("change_detection") or {}
        if "changed" in cd:
            changed = bool(cd.get("changed"))
        elif data.get("sha_unchanged_from_prev_shot") is not None:
            changed = not bool(data.get("sha_unchanged_from_prev_shot"))
        else:
            raise AdapterError(
                "interaction_no_effect",
                "步骤 %r（%s）的抓图没有返回变化检测结果，无法确认交互生效。"
                % (label, shot),
                details={"shot": shot,
                         "capture": _excerpt(str(data), 2500)})
        expect = bool(step.get("expect_change", True))
        passed = changed if expect else (not changed)
        new_caps = [c for c in (data.get("captures") or [])
                    if c.get("role") == "app"]
        evidence_path = new_caps[-1].get("path") if new_caps else None
        figure_path = None
        for comp in data.get("composites") or []:
            figure_path = comp.get("path")
        diff_meta = cd.get("diff") or {}
        roi_meta = cd.get("roi") or roi
        if changed:
            actual = ("%s后画面发生超过容差的变化（%s；changed_pixels=%s，bbox=%s）；"
                      "变化来自真实截图，语义正确性仍需看图复核。"
                      % ("点击/输入" if (step.get("clicks") or step.get("keys")
                                      or step.get("type_text")) else "动作",
                         cd.get("method") or "sha256",
                         diff_meta.get("changed_pixels"), diff_meta.get("bbox")))
        else:
            actual = ("%s后画面未超过容差阈值（%s；roi=%s）；交互可能未生效。"
                      % ("点击/输入" if (step.get("clicks") or step.get("keys")
                                      or step.get("type_text")) else "动作",
                         cd.get("method") or "sha256", roi_meta))
        record = {
            "step": label,
            "shot": shot,
            "expected": "画面发生变化（真实点击/输入生效）" if expect
            else "画面可保持不变",
            "actual": actual,
            "pass": bool(passed),
            "evidence": _rel_inside(self.out_dir, evidence_path)
            if evidence_path else None,
            "figure": _rel_inside(self.out_dir, figure_path) if figure_path else None,
            "sha_changed": bool(cd.get("sha_changed",
                                       not bool(data.get("sha_unchanged_from_prev_shot")))),
            "changed": bool(changed),
            "change_detection": cd,
            "targets": targets,
            "roi": roi,
            "diff_image": _rel_inside(self.out_dir, diff_out)
            if diff_out.is_file() else None,
            "needs_visual_review": True,
        }
        self.interactions.append(record)
        self.mark("step_ms", started)
        self.log.setdefault("interaction_log", []).append({
            "shot": shot, "targets": targets, "changed": bool(changed),
            "passed": bool(passed), "roi": roi,
            "changed_pixels": diff_meta.get("changed_pixels"),
            "diff_image": _rel_inside(self.out_dir, diff_out)
            if diff_out.is_file() else None,
        })
        if not passed:
            self._write_partial_run()
            code = "interaction_no_effect" if expect \
                else "interaction_unexpected_change"
            raise AdapterError(
                code,
                "步骤 %r（%s）交互验证未通过：expect_change=%s，实际 changed=%s；"
                "ROI=%s。详见 diff_%s.png 与 change_detection。"
                % (label, shot, expect, changed, roi_meta, shot),
                details={"shot": shot, "change_detection": cd,
                         "targets": targets,
                         "interactions_so_far": self.interactions,
                         "diff_image": _rel_inside(self.out_dir, diff_out)
                         if diff_out.is_file() else None})

    def _perform_actions(self, win, step):
        """Click / key / text actions.  Returns target records for run.json."""
        hwnd = int(win["hwnd"])
        rect = [int(x) for x in (win.get("rect") or [])] \
            if len(win.get("rect") or []) == 4 else None
        client = _get_client_area(hwnd)
        targets = []
        button_map = button_map_from_layout(self.layout, rect, client)
        explicit_map = self.settings.get("button_map")
        if isinstance(explicit_map, dict):
            button_map.update(explicit_map)
        app_image = None
        for cap in reversed((self.run_data or {}).get("captures") or []):
            if cap.get("role") == "app" and cap.get("path") \
                    and Path(cap["path"]).is_file():
                app_image = cap["path"]
                break
        for click in step.get("clicks") or []:
            try:
                resolved = target_locator.locate(
                    click, rect, button_map, app_image=app_image, hwnd=hwnd)
            except Exception as exc:
                attempts = getattr(exc, "attempts", None)
                raise AdapterError(
                    "interaction_target_not_found",
                    "步骤 %r 的点击目标 %r 无法定位：%s"
                    % (step["label"], click, exc),
                    details={"shot": step["shot"], "target": click,
                             "attempts": attempts,
                             "button_map": button_map,
                             "app_rect": rect, "client_area": client})
            target = {"method": resolved.get("method"),
                      "x": resolved.get("x"), "y": resolved.get("y"),
                      "confidence": resolved.get("confidence"),
                      "detail": resolved.get("detail"),
                      "attempts": resolved.get("attempts"),
                      "spec": click if isinstance(click, (str, int, float))
                      else None}
            targets.append(target)
            win_ui.click_screen(int(resolved["x"]), int(resolved["y"]))
            time.sleep(0.12)
        for key in step.get("keys") or []:
            targets.append({"method": "key", "key": key})
            win_ui.send_hotkey(key)
            time.sleep(0.10)
        if step.get("type_text") is not None:
            targets.append({"method": "type_text", "chars": len(step["type_text"])})
            win_ui.paste_text(step["type_text"])
            time.sleep(0.20)
        if step.get("sleep") is not None:
            time.sleep(max(0.0, float(step["sleep"])))
        return targets

    # -- close + real exit code -----------------------------------------
    def close_app_and_observe_exit(self):
        win = self._current_app() or self.app_window
        hwnd = int(win["hwnd"]) if win else None
        if hwnd and win_ui.is_window(hwnd):
            closed = win_ui.close_window(hwnd, timeout=5.0)
            self.log["close_app"] = closed
            if not closed.get("closed"):
                self.warnings.append("close_window 未确认 Tk 窗口关闭：%s" % closed)
        else:
            self.log["close_app"] = {"already_gone": True, "hwnd": hwnd}
        timeout_ms = int(max(1.0, float(self.settings.get("close_timeout_s",
                                                          8.0))) * 1000)
        exited, code, wait_rc = _wait_and_exit_code(self.process_handle,
                                                    timeout_ms)
        if not exited and self.process_handle is None:
            handle = _open_process((self.process_info or {}).get("pid"))
            if handle:
                self.process_handle = handle
                exited, code, wait_rc = _wait_and_exit_code(handle, timeout_ms)
        if not exited or code is None:
            raise AdapterError(
                "app_not_exited" if not exited else "exit_code_unavailable",
                "关闭 Tk 窗口后未能取得真实进程退出码（wait_rc=%r, code=%r）。"
                "窗口可能没有关闭/进程仍在运行，或进程句柄不可用。" % (wait_rc, code),
                details={"process": self.process_info,
                         "wait_rc": wait_rc, "exit_code": code})
        self.exit_code = int(code)
        self.log["exit_code"] = {"value": self.exit_code,
                                 "source": "win32_process_exit",
                                 "process": self.process_info}

    def capture_final_exit(self):
        time.sleep(max(0.0, float(self.settings.get("final_exit_settle_s", 0.8))))
        args = _capture_args(
            self.project_dir, self.entry_rel, self.out_dir, self.profile_path,
            self.ide_exe, self.project_dir.name, self.app_titles)
        args += ["--capture-only", "--no-app-capture", "--shot-name", "final_exit"]
        outcome = _call_script("run_and_capture.py", args, timeout_s=90.0,
                               log=self.log, tag="capture_final_exit")
        if outcome["returncode"] != 0:
            code, message, actions, details = classify_capture_failure(
                outcome, self.out_dir, "final_exit")
            raise AdapterError("final_capture_failed",
                               "关窗后的最终 IDE 画面抓图失败：%s" % message,
                               next_actions=actions, details=details)
        run_path = self.out_dir / "run.json"
        try:
            self.run_data = _read_json(run_path)
        except (OSError, ValueError) as exc:
            raise AdapterError("final_capture_failed",
                               "final_exit 抓图后无法读取 run.json：%s" % exc)
        if not any("final_exit" in str(c.get("path") or "")
                   for c in self.run_data.get("captures") or []):
            raise AdapterError("final_capture_failed",
                               "run.json 未记录 raw_ide_final_exit.png")
        if self.exit_code not in (None, 0):
            self._write_partial_run(final=True)
            raise AdapterError(
                "run_exit_nonzero",
                "Tk 进程真实退出码为 %d（来自 Win32 GetExitCodeProcess，pid=%s）；"
                "verify 要求 exit_code=0，不能伪造成功。看 raw_ide_final_exit.png。"
                % (self.exit_code, self.process_info.get("pid")),
                details={"exit_code": self.exit_code,
                         "process": self.process_info,
                         "interactions": self.interactions})

    # -- finalize + verify ------------------------------------------------
    def finalize_and_build_result(self, started):
        run_path = self.out_dir / "run.json"
        run = _read_json(run_path)
        run["interactions"] = self.interactions
        existing = {item.get("path") for item in run.get("source_files") or []
                    if isinstance(item, dict)}
        for item in self.source_files:
            if item["path"] not in existing:
                run.setdefault("source_files", []).append(dict(item))
        run.setdefault("run", {}).update({
            "exit_code": int(self.exit_code),
            "exit_code_observed": True,
            "exit_code_source": "win32_process_exit",
            "exit_code_process": self.process_info,
            "exit_code_observed_at": _now(),
            "run_method": "vscode_default_build_task",
            "run_hotkey": list(self.settings.get("run_hotkey") or
                               ["ctrl", "shift", "b"]),
            "task_label": (self.log.get("tasks_json") or {}).get("label"),
            "python_executable": (self.python or {}).get("executable"),
            "python_version": (self.python or {}).get("version"),
            "python_tk": (self.python or {}).get("tk"),
            "software_version": self.software_version,
        })

        review_started = time.perf_counter()
        auto = auto_visual_check(self.out_dir, run, self.primary_shot)
        self.mark("review_ms", review_started)
        self.log["auto_visual_check"] = auto
        if not auto.get("ok"):
            self._write_run(run)
            raise AdapterError(
                "visual_check_failed",
                "自动像素/几何复核未通过：%s" % "；".join(auto.get("errors") or []),
                details={"auto_visual_check": auto,
                         "primary_shot": self.primary_shot})

        review = self._build_review_block(auto)
        run["visual_review"] = review
        tasks_note = ""
        if self._tasks_managed:
            tasks_note = (" 为 Ctrl+Shift+B 临时写入的 .vscode/tasks.json 已"
                          "恢复原内容" if self.tasks_restored else
                          " 恢复临时 .vscode/tasks.json 失败")
        elif self.log.get("tasks_json", {}).get("path"):
            tasks_note = " 使用项目自带的默认 build task（未修改 tasks.json）"
        run["cleanup"] = {
            "temp_files_removed": True,
            "user_files_restored": bool(self.tasks_restored is not False),
            "notes": ("适配器只在 out_dir 写证据，未向项目写入源码/数据。%s"
                      " VS Code 使用隔离的 user-data-dir/extensions-dir（不修改"
                      "用户配置）；%s"
                      % (tasks_note,
                         "VS Code 保持打开以便复用。" if self.settings.get(
                             "keep_ide_open", True) else "本次运行后已关闭 VS Code。")),
        }
        run["overlap_confirmed"] = True
        run["workflow"] = dict(run.get("workflow") or {}, **{
            "status": "finalized",
            "generated_at": _now(),
            "primary_shot": self.primary_shot,
            "primary_figure": _rel_inside(
                self.out_dir, next((c.get("path") for c in run.get("composites") or []
                                    if c.get("shot") == self.primary_shot), None)),
            "review_type": review.get("review_type"),
            "cua_used": False,
            "automation": "programmatic Win32 + VS Code default build task "
                          "(Ctrl+Shift+B) + ide-run-capture (no CUA)",
            "overlap_figures": [c.get("path") for c in run.get("composites") or []],
            "auto_composed": [],
            "warnings": list(self.warnings),
            "interactions_source": self.steps_source,
        })
        run["required_human_fields"] = []
        run["recommended_human_checks"] = [
            "看 fig_%s.png 确认页面语义正确（例如显示 3 + 5 = 8、按钮状态、无遮挡）。"
            % self.primary_shot,
            "看 raw_ide_final_exit.png 确认 VS Code 终端/Run 面板为真实运行结果；退出码来自 "
            "Win32 GetExitCodeProcess（真实 Tk 进程）。",
            "首次完整报告仍需用户确认（ticket 05/06）；自动复核不替代用户确认。",
        ]
        run["next_actions"] = [
            _act("bundle_evidence",
                 "写 bundle_spec.json（slot/part_id/run_json/composite=fig_%s.png，"
                 "raw_ide/raw_app 可显式指定）→ bundle_evidence.py → 报告 embed-figures "
                 "→ completion-check --evidence。" % self.primary_shot),
            _act("human_spot_check",
                 "看图复核语义后再进入报告；不要仅凭 exit-code=0/自动检查发布报告。"),
        ]
        run["adapter"] = {
            "adapter_id": ADAPTER_ID, "adapter_version": ADAPTER_VERSION,
            "software_id": SOFTWARE_ID, "scene": SCENE, "layout": LAYOUT,
            "status_suggestion": STATUS_SUGGESTION,
            "request_id": self.request.get("request_id"),
            "software_version": self.software_version,
            "os": self.os_label, "dpi": self.dpi,
            "integrity_level": self.integrity,
            "primary_shot": self.primary_shot,
            "input_text": self.context.get("input_text"),
            "interactions_source": self.steps_source,
            "timings_ms": dict(self.stages),
            "environment": self.log.get("environment"),
            "automation": {
                "cua_used": False,
                "input": "win32 mouse_event/keybd_event via ide-run-capture win_ui",
                "run": "VS Code default build task (Ctrl+Shift+B) via "
                       "ide-run-capture run_and_capture.py",
                "overlap": "automatic single-frame via overlap_capture.py",
                "exit_code": "win32 GetExitCodeProcess of the Tk window's process",
                "electron_env_sanitized": list(self.env_removed),
            },
            "warnings": list(self.warnings),
        }
        run["adapter_status_suggestion"] = STATUS_SUGGESTION
        run["source_frame_sha256"] = None
        self._write_run(run)

        verify_started = time.perf_counter()
        verification_path = self.out_dir / "verification.json"
        outcome = _call_script("verify.py", [
            "--manifest", str(run_path), "--out", str(verification_path),
            "--require-review"], timeout_s=60.0, log=self.log, tag="verify")
        self.mark("verify_ms", verify_started)
        verification = None
        if verification_path.is_file():
            try:
                verification = _read_json(verification_path)
            except (OSError, ValueError):
                verification = None
        if outcome["returncode"] != 0 or not isinstance(verification, dict) \
                or verification.get("ok") is not True:
            errors = (verification or {}).get("errors") or []
            summary = "；".join(str(e) for e in errors[:6]) or \
                _excerpt(outcome.get("stderr"), 800) or "verify.py 返回非 0"
            raise AdapterError(
                "verification_failed",
                "现有 verify.py 门禁未通过：%s" % summary,
                details={"verification": verification,
                         "verify_returncode": outcome.get("returncode"),
                         "errors": errors})

        figures = build_figures(self.out_dir, run, self.requirement.get("slot"))
        if not figures:
            raise AdapterError("verification_failed",
                               "run.json 没有可报告的单帧重叠图")
        result = {
            "ok": True, "status": "success",
            "adapter_id": ADAPTER_ID, "adapter_kind": ADAPTER_KIND,
            "adapter_version": ADAPTER_VERSION,
            "software_id": SOFTWARE_ID, "software_label": SOFTWARE_LABEL,
            "scene": SCENE, "layout": LAYOUT,
            "slot": self.requirement.get("slot") or DEFAULT_SLOT,
            "part_id": self.requirement.get("part_id"),
            "error": None, "error_code": None, "next_actions": [],
            "evidence": {"run_json": "run.json", "figures": figures,
                         "verification": "verification.json"},
            "timings": self.timings(),
            "software_version": self.software_version,
            "os": self.os_label, "dpi": self.dpi,
            "request_id": self.request.get("request_id"),
            "warnings": list(self.warnings),
            "status_suggestion": STATUS_SUGGESTION,
            "details": {
                "primary_shot": self.primary_shot,
                "primary_figure": run["workflow"].get("primary_figure"),
                "exit_code": self.exit_code,
                "exit_code_source": "win32_process_exit",
                "review_type": review.get("review_type"),
                "auto_visual_check": auto,
                "timings_ms": dict(self.stages),
                "integrity_level": self.integrity,
                "run_method": "vscode_default_build_task",
                "counts": {"states": len(run.get("states") or []),
                           "composites": len(run.get("composites") or []),
                           "interactions": len(self.interactions)},
                "artifacts": self.artifact_index(),
            },
        }
        return result

    def _build_review_block(self, auto):
        provided = self.review
        reviewed_at = _now()
        reviewer = "vscode_tk_adapter/%s:auto-visual-check" % ADAPTER_VERSION
        review_type = "automatic_pixel_check"
        human_reviewed = False
        flags = {"reviewed": bool(auto.get("ok")),
                 "code_visible": bool(auto.get("code_visible")),
                 "gui_visible": bool(auto.get("gui_visible"))}
        if isinstance(provided, dict):
            provided_used = False
            for key in ("reviewed", "code_visible", "gui_visible"):
                if key in provided:
                    provided_used = True
                    if provided.get(key) is not True:
                        raise AdapterError(
                            "visual_check_failed",
                            "context.review.%s=%r 不是 true：未通过看图复核就不能宣称通过。"
                            % (key, provided.get(key)),
                            details={"review": provided})
                    flags[key] = True
            if "exit_code" in provided:
                try:
                    claimed = int(provided.get("exit_code"))
                except (TypeError, ValueError):
                    raise AdapterError("review_mismatch",
                                       "context.review.exit_code 不是整数：%r"
                                       % provided.get("exit_code"))
                if claimed != int(self.exit_code):
                    raise AdapterError(
                        "review_mismatch",
                        "context.review.exit_code=%s 与 Win32 观察到的真实 Tk 进程"
                        "退出码 %s 不一致；拒绝伪造。" % (claimed, self.exit_code),
                        details={"claimed": claimed, "observed": self.exit_code})
                provided_used = True
            if provided.get("reviewer"):
                reviewer = str(provided["reviewer"])
                provided_used = True
            if provided_used:
                review_type = "caller_supplied"
                human_reviewed = bool(provided.get("human_reviewed", False))
        return {
            "reviewed": flags["reviewed"],
            "code_visible": flags["code_visible"],
            "gui_visible": flags["gui_visible"],
            "overlap_confirmed": True,
            "review_type": review_type,
            "reviewer": reviewer,
            "reviewed_at": reviewed_at,
            "human_reviewed": human_reviewed,
            "human_spot_check_recommended": True,
            "auto_check": auto,
            "note": ("自动像素/几何复核 + 自动 overlap 元数据；不是人工语义确认。"
                     "报告发布前仍须看图并完成首次完整报告用户确认（ticket 05/06）。"),
        }

    # -- run.json partial writes -----------------------------------------
    def _write_partial_run(self, final=False):
        run_path = self.out_dir / "run.json"
        if not run_path.is_file():
            return
        try:
            run = _read_json(run_path)
        except (OSError, ValueError):
            return
        run["interactions"] = self.interactions
        if self.exit_code is not None:
            run.setdefault("run", {}).update({
                "exit_code": int(self.exit_code),
                "exit_code_observed": True,
                "exit_code_source": "win32_process_exit",
                "exit_code_process": self.process_info,
                "exit_code_observed_at": _now(),
            })
        run["workflow"] = dict(run.get("workflow") or {}, **{
            "status": "failed_partial",
            "generated_at": _now(),
            "primary_shot": self.primary_shot,
            "cua_used": False,
            "warnings": list(self.warnings),
        })
        run["adapter"] = {
            "adapter_id": ADAPTER_ID, "adapter_version": ADAPTER_VERSION,
            "software_id": SOFTWARE_ID, "scene": SCENE, "layout": LAYOUT,
            "status": "failed", "timings_ms": dict(self.stages),
            "failure_stage": self._current_stage(),
        }
        self._write_run(run)

    def _write_run(self, run):
        try:
            _write_json(self.out_dir / "run.json", run)
        except OSError:
            pass

    # -- cleanup / log ----------------------------------------------------
    def _release_process_handle(self):
        if self.process_handle:
            _close_handle(self.process_handle)
            self.process_handle = None

    def write_adapter_log(self):
        payload = dict(self.log)
        payload.update({
            "finished_at": _now(),
            "ok": self._last_result_ok if hasattr(self, "_last_result_ok") else None,
            "timings_ms": dict(self.stages),
            "total_ms": self.elapsed_ms(),
            "warnings": list(self.warnings),
            "settings": {k: v for k, v in self.settings.items()
                         if k in ("ide_exe", "python_executable", "app_titles",
                                  "run_hotkey", "launch_mode", "isolated_profile",
                                  "user_data_dir", "extensions_dir",
                                  "launch_timeout_s", "open_timeout_s",
                                  "wait_app_timeout_s", "overlap", "keep_ide_open",
                                  "manage_tasks_json", "tasks_file", "task_label",
                                  "python_executable")},
            "artifacts": {
                "run_json": "run.json"
                if (self.out_dir / "run.json").is_file() else None,
                "verification": "verification.json"
                if (self.out_dir / "verification.json").is_file() else None,
                "result": "result.json",
                "primary_shot": self.primary_shot,
            },
            "integrity_level": self.integrity,
            "env_removed": list(self.env_removed),
            "tasks_json": self.log.get("tasks_json"),
        })
        try:
            _write_json(self.out_dir / "adapter_log.json", payload)
        except OSError:
            pass


# ---------------------------------------------------------------------------
# entry point
# ---------------------------------------------------------------------------

def run_request(request, out_dir, started=None):
    """Run one adapter request; always returns a result dict (never raises)."""
    run = AdapterRun(request, out_dir, started=started)
    result = run.run()
    run._last_result_ok = bool(result.get("ok"))
    return result


def write_result(out_dir, result):
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    _write_json(out_dir / "result.json", result)
    text = json.dumps(result, ensure_ascii=False, indent=2)
    try:
        sys.stdout.write(text + "\n")
        sys.stdout.flush()
    except Exception:
        pass
    return result


def main(argv=None):
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
    parser = argparse.ArgumentParser(
        description="VS Code + Tk single-frame overlap screenshot adapter (ticket 11)")
    parser.add_argument("--request", required=True)
    parser.add_argument("--out-dir", required=True)
    args = parser.parse_args(argv)
    out_dir = Path(args.out_dir).expanduser().resolve()
    started = time.perf_counter()
    try:
        out_dir.mkdir(parents=True, exist_ok=True)
        request = json.loads(Path(args.request).read_text(encoding="utf-8-sig"))
        if not isinstance(request, dict):
            raise ValueError("request 顶层必须是 JSON 对象")
    except Exception as exc:
        result = {
            "ok": False, "status": "failed",
            "adapter_id": ADAPTER_ID, "adapter_kind": ADAPTER_KIND,
            "adapter_version": ADAPTER_VERSION,
            "software_id": SOFTWARE_ID, "scene": SCENE, "layout": LAYOUT,
            "error": "无法读取请求：%s" % exc, "error_code": "invalid_request",
            "next_actions": _actions_for("invalid_request"),
            "evidence": {"run_json": None, "figures": [], "verification": None},
            "timings": {"total_ms": int(round((time.perf_counter() - started) * 1000)),
                        "stages": {}},
            "warnings": [],
        }
        write_result(out_dir, result)
        return 0
    try:
        result = run_request(request, out_dir, started=started)
    except Exception as exc:  # pragma: no cover - last-resort guard
        result = {
            "ok": False, "status": "failed",
            "adapter_id": ADAPTER_ID, "adapter_kind": ADAPTER_KIND,
            "adapter_version": ADAPTER_VERSION,
            "software_id": SOFTWARE_ID, "scene": SCENE, "layout": LAYOUT,
            "error": "适配器未预期错误：%s: %s" % (type(exc).__name__, exc),
            "error_code": "adapter_internal_error",
            "next_actions": _actions_for("adapter_internal_error"),
            "evidence": {"run_json": None, "figures": [], "verification": None},
            "timings": {"total_ms": int(round((time.perf_counter() - started) * 1000)),
                        "stages": {}},
            "warnings": [],
            "details": {"exception_type": type(exc).__name__},
        }
    write_result(out_dir, result)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
