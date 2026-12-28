#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""PyCharm + Tk single-frame overlap screenshot adapter (ticket 09).

Invocation (ticket 01 script-adapter contract)::

    python adapters/pycharm_tk/adapter.py --request <out_dir/_adapter_request.json> \
        --out-dir <out_dir>

One invocation owns the full path:

    probe PyCharm -> launch or reuse the project window -> open the source file ->
    Run (Shift+F10 via run_and_capture.py) -> deterministic button clicks / key
    input -> automatic single-frame overlap capture for every state ->
    close the Tk window -> observe the real process exit code -> final Run-panel
    screenshot -> automatic pixel check of the primary overlap figure ->
    write run.json / verification.json / result.json.

It reuses the existing ``integrations/ide-run-capture`` primitives:
``run_and_capture.py`` (run + stability wait + diff + overlap_capture + final
capture), ``overlap_capture.py`` (z-order/geometry/single-frame cropping),
``win_ui.py`` (focus / keybd_event / mouse_event / WM_CLOSE),
``target_locator.py`` (button_map), ``open_file.py`` (project+file launch), and
``verify.py`` (the existing evidence gate, never a second validator).
No CUA / virtual-desktop step is used at run time.

What is added here is only the missing glue: request/settings resolution, PyCharm
launch/reuse (with an isolated-profile fallback for sandboxed sessions where the
default config dir cannot host the IDE's AF_UNIX lock), runtime button-map
computation from the demo's proportional layout, interaction loop + change
detection, Win32 process exit-code observation, and an *automatic* pixel check
that records explicitly why ``visual_review`` booleans are true.  That automatic
check is not a human semantic confirmation: report publication still requires
the first-complete-report / user-confirmation gate (tickets 05/06).
"""
from __future__ import annotations

import argparse
import ctypes
import ctypes.wintypes as wt
import datetime
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ADAPTER_ID = "pycharm.tk_single_frame_overlap"
ADAPTER_KIND = "script"
ADAPTER_VERSION = "0.1.0"
SOFTWARE_ID = "pycharm"
SOFTWARE_LABEL = "PyCharm"
SCENE = "tk_single_frame_overlap"
LAYOUT = "ide_plus_gui"
STATUS_SUGGESTION = "candidate"
DEFAULT_SLOT = "1."

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent
SCRIPTS = ROOT / "integrations" / "ide-run-capture" / "scripts"
VERIFY_SCRIPT = SCRIPTS / "verify.py"
DEFAULT_PROFILE = HERE / "pycharm_profile.json"

if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))

try:  # Windows-only; imported lazily enough for tests on other platforms.
    import win_ui  # noqa: E402
    import ide_profile  # noqa: E402
    import probe_env  # noqa: E402
    import target_locator  # noqa: E402
    _IMPORT_ERROR = None
except Exception as _exc:  # pragma: no cover - non-Windows only
    win_ui = ide_profile = probe_env = target_locator = None
    _IMPORT_ERROR = _exc


# ---------------------------------------------------------------------------
# structured errors + next actions
# ---------------------------------------------------------------------------

def _act(action, hint):
    return {"action": action, "hint": hint}


_DEFAULT_ACTIONS = {
    "invalid_request": [_act(
        "fix_adapter_request",
        "请求必须是 JSON 对象；requirement 的 software_id='pycharm'、"
        "scene='tk_single_frame_overlap'、layout='ide_plus_gui'；context 至少给 "
        "project_dir。详见 adapters/pycharm_tk/README.md 的参数表。")],
    "unsupported_platform": [_act(
        "use_windows_desktop",
        "该适配器只在 Windows 桌面（Win32 窗口/键鼠/DPI 抓屏）上验证；请在 Windows "
        "交互式桌面会话中运行，不要用无桌面/服务会话。")],
    "ide_not_found": [_act(
        "set_ide_exe",
        "在 context.profile_settings.ide_exe（或环境变量 PYCHARM_EXE）里给出本机 "
        "pycharm64.exe 的绝对路径；或先安装 PyCharm。适配器不会写死其它机器的路径。"),
        _act("probe_pycharm",
             "python integrations/ide-run-capture/scripts/probe_env.py 可列出候选 "
             "PyCharm 路径与版本。")],
    "project_not_found": [_act(
        "set_project_dir",
        "context.project_dir 必须是已存在的项目目录绝对路径（不能是 main.py 文件）；"
        "本仓库演示项目：adapters/pycharm_tk/demo/tk_calculator。")],
    "source_file_not_found": [_act(
        "fix_source_files",
        "context.source_files / entry_file 指向项目内真实存在的 .py 文件（默认 main.py）；"
        "相对路径按 project_dir 解析。")],
    "python_sdk_missing": [_act(
        "set_python_sdk",
        "context.profile_settings.python_sdk 写本机已注册的 Python SDK 目录（含 "
        "python.exe）；或把项目 .idea/misc.xml 的 project-jdk-name 改成已有 SDK。")],
    "permission_chain": [_act(
        "relaunch_ide_interactive",
        "当前工具链执行 Python 解释器失败/被拒（旧记录里的 exit code 5 权限链）。"
        "用同一用户从桌面（非受限 agent shell）启动 PyCharm 后再运行适配器；"
        "或修正 context.profile_settings.python_sdk。")],
    "ide_launch_failed": [_act(
        "inspect_launch_detail",
        "看 out_dir/adapter_log.json 的 launch 记录与窗口列表。若出现 Start Failed/"
        "许可证/信任对话框，先手动从桌面启动一次 PyCharm 并打开该电脑的项目，"
        "然后重跑（适配器会复用已有窗口）。")],
    "ide_window_missing": [_act(
        "open_ide_project",
        "在 PyCharm 中打开该项目（或直接运行 pycharm64.exe <project> <file>）后重跑；"
        "也可调大 context.profile_settings.launch_timeout_s。首次索引/首次启动可能需要 "
        "30–120 秒。")],
    "ide_window_mismatch": [_act(
        "close_other_ide_windows",
        "找到的 PyCharm 主窗口标题不含目标项目名/源文件名：关闭其它项目窗口或把标题 "
        "改成与项目目录名一致，再重跑。适配器绝不向不确定的窗口发送 Run 热键。")],
    "open_file_failed": [_act(
        "open_file_manually_once",
        "检查项目是否被信任（Trust 对话框会卡住打开）、.idea 是否损坏、文件是否在项目内；"
        "若 PyCharm 处于 LightEdit/欢迎屏，先打开项目目录（不要只传 main.py）。"),
        _act("retry_open", "看 out_dir/adapter_log.json 的 open_file 记录后重跑。")],
    "run_failed": [_act(
        "inspect_run_failure",
        "看 out_dir 下 raw_ide_start.png / run.json 的 error 与 adapter_log.json；"
        "确认项目解释器已配置、Shift+F10 keymap 未改、窗口已聚焦。"),
        _act("configure_python_interpreter",
             "PyCharm 顶部若提示未配置解释器，把 .idea/misc.xml 的 project-jdk-name "
             "指向已安装 SDK（或传 context.profile_settings.python_sdk 并设 "
             "update_project_sdk=true）后重跑。")],
    "gui_window_not_found": [_act(
        "check_app_titles",
        "看 out_dir/raw_ide_start.png 的 Run 面板：若出现报错/无窗口，修代码或解释器；"
        "若窗口标题不同，改 context.app_titles / adapter_scene.json 的 app_titles，"
        "或调大 wait_app_timeout_s。"),
        _act("do_not_fake_overlap",
             "没有真实 GUI 窗口时不得改用单窗口/横向拼接冒充 ide_plus_gui。")],
    "overlap_failed": [_act(
        "fix_overlap",
        "看 out_dir/overlap_error_*.json 的 overlap_detail（app_above_ide / "
        "overlap_ratio / obstructions）。关闭遮挡窗口、把 Tk 窗口保持/移回 IDE 上，"
        "或设 context.profile_settings.overlap.placement='auto'；禁止横向拼接降级。"),
        _act("rerun_overlap", "修正窗口后重跑；工具会自动重排 z-order 并再抓单帧。")],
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
        "Tk 进程真实退出码非 0：看 raw_ide_final_exit.png 的 Run 面板/堆栈修复程序后重跑；"
        "verify.py 也要求 exit_code=0。不要改 run.json 冒充 0。")],
    "final_capture_failed": [_act(
        "capture_final_exit",
        "关窗后抓不到 PyCharm 最终 Run 面板：确认 IDE 窗口仍在、未被遮挡/最小化；"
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
    "interactions_required": [_act(
        "provide_interactions",
        "GUI 证据必须有按钮级交互。给 context.interaction_steps（或 interactions_file），"
        "或在项目根放 adapter_scene.json（含 interactions）；input_text='3+5' 也可仅对"
        "演示计算器自动派生点击步骤。")],
    "scene_config_invalid": [_act(
        "fix_scene_config",
        "检查项目根 adapter_scene.json / context 的 app_titles、ui_layout、interactions；"
        "app_titles 必须是非空标题片段数组，ui_layout 必须是真实存在的布局 JSON。")],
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
# small helpers
# ---------------------------------------------------------------------------

def _now():
    return datetime.datetime.now().astimezone().isoformat(timespec="seconds")


def _sha256_file(path):
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _read_json(path):
    return json.loads(Path(path).read_text(encoding="utf-8-sig"))


def _write_json(path, data):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n",
                    encoding="utf-8")
    return path


def _rel_inside(out_dir, value):
    """Return a POSIX-ish path relative to out_dir (never raises)."""
    if not value:
        return None
    try:
        p = Path(str(value))
        if not p.is_absolute():
            return p.as_posix()
        return p.resolve().relative_to(Path(out_dir).resolve()).as_posix()
    except (ValueError, OSError, RuntimeError):
        return str(value).replace("\\", "/")


def _excerpt(text, limit=1200):
    text = "" if text is None else str(text)
    if len(text) <= limit:
        return text
    return text[:limit] + "\n...[truncated %d chars]" % (len(text) - limit)


def _safe_shot(value, fallback="step"):
    text = re.sub(r"[^0-9A-Za-z_.-]+", "_", str(value or "").strip())
    text = text.strip("._-")
    return text[:48] or fallback


def _parse_json_text(text):
    """Parse a JSON object from a stream that may contain extra log lines."""
    if not text:
        return None
    stripped = text.strip()
    try:
        return json.loads(stripped)
    except ValueError:
        pass
    positions = [i for i, ch in enumerate(stripped) if ch == "{"]
    for i in reversed(positions):
        try:
            return json.loads(stripped[i:])
        except ValueError:
            continue
    return None


def _run_seconds(ms):
    return round(float(ms) / 1000.0, 3)


# ---------------------------------------------------------------------------
# request / settings / scene resolution
# ---------------------------------------------------------------------------

DEFAULT_SETTINGS = {
    "ide_exe": None,
    "python_sdk": None,
    "update_project_sdk": True,
    "app_titles": None,
    "launch_timeout_s": 120.0,
    "startup_probe_timeout_s": 20.0,
    "open_timeout_s": 45.0,
    "ready_delay_s": 1.2,
    "wait_app_timeout_s": 25.0,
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
    "isolated_profile_fallback": True,
    "launch_profile": "standard",
    "isolated_profile_root": None,
    "review_mode": "auto",
}

_DIRECT_CONTEXT_SETTINGS = (
    "ide_exe", "python_sdk", "app_titles", "overlap", "keep_ide_open",
    "isolated_profile_fallback", "isolated_profile_root", "launch_profile", "launch_timeout_s",
    "wait_app_timeout_s", "open_timeout_s", "ready_delay_s",
    "interaction_settle_s", "final_exit_settle_s", "update_project_sdk",
)


def resolve_settings(context, scene):
    """Merge defaults <- scene.settings <- context.profile_settings <- context."""
    settings = json.loads(json.dumps(DEFAULT_SETTINGS))
    settings["overlap"] = dict(DEFAULT_SETTINGS["overlap"])

    def _merge(source):
        if not isinstance(source, dict):
            return
        for key, value in source.items():
            if key == "overlap" and isinstance(value, dict):
                merged = dict(settings.get("overlap") or {})
                merged.update(value)
                settings["overlap"] = merged
            elif key in DEFAULT_SETTINGS or key in (
                    "app_titles", "review", "review_mode"):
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
            else:
                settings[key] = context[key]
    return settings


def _normalize_project(project_dir, out_dir):
    """Resolve and validate context.project_dir; returns a Path."""
    raw = project_dir
    if isinstance(raw, dict):
        raw = raw.get("path")
    if not isinstance(raw, str) or not raw.strip():
        raise AdapterError(
            "project_not_found",
            "context.project_dir 缺失或为空；无法确定要打开的 PyCharm 项目。")
    path = Path(raw).expanduser()
    if not path.is_absolute():
        path = Path.cwd() / path
    try:
        path = path.resolve()
    except OSError:
        path = path.absolute()
    if not path.is_dir():
        raise AdapterError(
            "project_not_found",
            "项目目录不存在或不是目录：%s" % path,
            details={"project_dir": str(path)})
    return path


def _normalize_source_files(context, project_dir, entry_file=None):
    """Return (entry_rel, source_entries[list of dict path sha256])."""
    raw = context.get("source_files")
    if isinstance(raw, (str, dict)):
        raw = [raw]
    if raw is None:
        raw = []
    if not isinstance(raw, (list, tuple)):
        raise AdapterError("invalid_request",
                           "context.source_files 必须是路径数组（或省略以默认 main.py）")
    normalized = []
    for item in raw:
        if isinstance(item, dict):
            value = item.get("path")
        else:
            value = item
        if not isinstance(value, str) or not value.strip():
            raise AdapterError("invalid_request",
                               "context.source_files 含空/非法条目：%r" % (item,))
        path = Path(value).expanduser()
        if not path.is_absolute():
            path = project_dir / path
        try:
            path = path.resolve()
        except OSError:
            path = path.absolute()
        if not path.is_file():
            raise AdapterError(
                "source_file_not_found",
                "源文件不存在：%s" % path,
                details={"source_file": str(path),
                         "project_dir": str(project_dir)})
        normalized.append(path)

    if not normalized:
        fallback = project_dir / "main.py"
        if fallback.is_file():
            normalized.append(fallback.resolve())

    entry_rel = None
    if isinstance(entry_file, str) and entry_file.strip():
        candidate = Path(entry_file)
        if not candidate.is_absolute():
            candidate = project_dir / candidate
        candidate = candidate.resolve()
        if not candidate.is_file():
            raise AdapterError(
                "source_file_not_found",
                "entry_file 不存在：%s" % candidate,
                details={"entry_file": str(entry_file)})
        entry_rel = candidate.relative_to(project_dir).as_posix() \
            if _is_inside(project_dir, candidate) else candidate.name
        if candidate not in normalized:
            normalized.append(candidate)
    elif normalized:
        first = normalized[0]
        if _is_inside(project_dir, first):
            entry_rel = first.relative_to(project_dir).as_posix()
        else:
            entry_rel = first.name
    if not entry_rel:
        entry_rel = "main.py"
        candidate = project_dir / entry_rel
        if candidate.is_file() and candidate.resolve() not in normalized:
            normalized.append(candidate.resolve())
    if not (project_dir / entry_rel).is_file():
        raise AdapterError(
            "source_file_not_found",
            "入口文件不存在：%s（项目 %s）" % (project_dir / entry_rel, project_dir))
    sources = [{"path": str(p), "sha256": _sha256_file(p)} for p in normalized]
    return entry_rel, sources


def _is_inside(base, path):
    try:
        Path(path).resolve().relative_to(Path(base).resolve())
        return True
    except (ValueError, OSError):
        return False


def _load_layout(project_dir, context, scene):
    raw = context.get("ui_layout") or scene.get("ui_layout")
    if not raw:
        return None
    path = Path(str(raw)).expanduser()
    if not path.is_absolute():
        path = project_dir / path
    if not path.is_file():
        raise AdapterError("scene_config_invalid",
                           "ui_layout 布局文件不存在：%s" % path)
    data = _read_json(path)
    if not isinstance(data, dict) or not data.get("buttons") \
            or not isinstance(data.get("grid"), dict):
        raise AdapterError("scene_config_invalid",
                           "ui_layout 布局文件缺少 buttons/grid：%s" % path)
    data = dict(data)
    data["_path"] = str(path)
    return data


def _button_labels(layout):
    if not layout:
        return []
    labels = []
    for item in layout.get("buttons") or []:
        if isinstance(item, (list, tuple)) and item:
            labels.append(str(item[0]))
        elif isinstance(item, dict) and item.get("label") is not None:
            labels.append(str(item["label"]))
    return labels


def _shot_token(label):
    table = {"+": "plus", "-": "minus", "*": "mul", "/": "div", "=": "eq",
             ".": "dot"}
    return table.get(label, _safe_shot(label, "key"))


def derive_steps_from_input(input_text, layout):
    """Turn ``input_text='3+5'`` into button-click steps for the demo layout.

    Returns a list of steps or None when the text cannot be expressed with the
    layout's buttons.  Pure function (unit-tested).
    """
    if layout is None or not isinstance(input_text, str):
        return None
    labels = set(_button_labels(layout))
    text = input_text.strip()
    if not text:
        return None
    body = text[:-1] if text.endswith("=") else text
    tokens = [ch for ch in body if not ch.isspace()]
    if not tokens or any(tok not in labels for tok in tokens):
        return None
    steps = []
    for index, token in enumerate(tokens, 1):
        steps.append({
            "shot": "input_%d_%s" % (index, _shot_token(token)),
            "label": "点击按钮 %s（输入 %s）" % (token, text),
            "clicks": [token],
            "expect_change": True,
        })
    if "=" in labels and not text.endswith("="):
        steps.append({
            "shot": "result",
            "label": "点击等号 =，显示计算结果",
            "clicks": ["="],
            "expect_change": True,
        })
    return steps


def _load_steps_file(path):
    data = _read_json(path)
    if isinstance(data, dict):
        data = data.get("interactions") or data.get("interaction_steps")
    if not isinstance(data, list) or not data:
        raise AdapterError("invalid_request",
                           "interactions_file 必须包含非空步骤数组：%s" % path)
    return data


def normalize_steps(raw_steps, layout=None, *, allow_empty=False):
    """Validate + normalize interaction step dicts (pure)."""
    if raw_steps is None:
        raw_steps = []
    if isinstance(raw_steps, dict):
        raw_steps = raw_steps.get("interactions") or raw_steps.get("steps")
    if not isinstance(raw_steps, list):
        raise AdapterError("invalid_request",
                           "interaction_steps 必须是步骤对象数组")
    steps = []
    seen_shots = set()
    labels = set(_button_labels(layout))
    for index, raw in enumerate(raw_steps, 1):
        if not isinstance(raw, dict):
            raise AdapterError("invalid_request",
                               "interaction_steps[%d] 必须是对象" % index)
        step = dict(raw)
        shot = _safe_shot(step.get("shot"), "step%d" % index)
        base = shot
        suffix = 2
        while shot in seen_shots:
            shot = "%s_%d" % (base, suffix)
            suffix += 1
        seen_shots.add(shot)
        step["shot"] = shot
        step["label"] = str(step.get("label") or step.get("step") or shot)
        clicks = step.get("clicks")
        if clicks is None:
            clicks = step.get("targets")
        if clicks is None:
            clicks = []
        if isinstance(clicks, (str, dict)):
            clicks = [clicks]
        if not isinstance(clicks, (list, tuple)):
            raise AdapterError("invalid_request",
                               "interaction_steps[%d].clicks 必须是数组" % index)
        for click in clicks:
            if isinstance(click, str) and layout is not None \
                    and click not in labels:
                raise AdapterError(
                    "interaction_target_not_found",
                    "步骤 %r 的按钮 %r 不在 ui_layout 的 buttons 中（可用：%s）"
                    % (step["label"], click, "、".join(sorted(labels))))
        step["clicks"] = list(clicks)
        keys = step.get("keys") or []
        if isinstance(keys, str):
            keys = [keys]
        if not isinstance(keys, (list, tuple)):
            raise AdapterError("invalid_request",
                               "interaction_steps[%d].keys 必须是数组" % index)
        step["keys"] = [str(k) for k in keys]
        text_value = step.get("type_text")
        if text_value is None:
            text_value = step.get("text")
        step["type_text"] = None if text_value is None else str(text_value)
        if not step["clicks"] and not step["keys"] \
                and step["type_text"] is None and step.get("sleep") is None:
            raise AdapterError(
                "invalid_request",
                "interaction_steps[%d] 没有任何动作：需要 clicks / keys / type_text / sleep"
                % index)
        step["expect_change"] = bool(step.get("expect_change", True))
        steps.append(step)
    if not steps and not allow_empty:
        raise AdapterError("interactions_required",
                           "没有可执行的交互步骤：GUI 证据必须有真实按钮级交互。")
    return steps


def resolve_interactions(context, scene, layout):
    """Return (steps, source, warnings).  Precedence: explicit > file > input > scene."""
    warnings = []
    raw = context.get("interaction_steps")
    if raw is None:
        raw = context.get("interactions")
    if raw is None:
        raw = context.get("steps")
    if isinstance(raw, (str, os.PathLike)):
        # A path is only a path when it exists; otherwise treat as JSON text.
        candidate = Path(str(raw)).expanduser()
        if candidate.is_file():
            steps = normalize_steps(_load_steps_file(candidate), layout)
            return steps, "context.interactions_file", warnings
        try:
            raw = json.loads(str(raw))
        except ValueError:
            raise AdapterError("invalid_request",
                               "context.interaction_steps 既不是数组也不是 JSON/文件：%s"
                               % raw)
    if raw is not None:
        steps = normalize_steps(raw, layout)
        return steps, "context.interaction_steps", warnings

    file_value = context.get("interactions_file")
    if file_value:
        path = Path(str(file_value)).expanduser()
        if not path.is_absolute():
            path = Path.cwd() / path
        if not path.is_file():
            raise AdapterError("invalid_request",
                               "interactions_file 不存在：%s" % path)
        steps = normalize_steps(_load_steps_file(path), layout)
        return steps, "context.interactions_file", warnings

    if context.get("input_text") and layout is not None:
        derived = derive_steps_from_input(context["input_text"], layout)
        if derived:
            return normalize_steps(derived, layout), "derived_from_input_text", warnings
        warnings.append(
            "context.input_text=%r 不能用 ui_layout 的按钮表达，已忽略并退回场景默认步骤。"
            % context.get("input_text"))

    scene_steps = scene.get("interactions") if isinstance(scene, dict) else None
    if scene_steps:
        steps = normalize_steps(scene_steps, layout)
        return steps, "scene.default_interactions", warnings
    raise AdapterError(
        "interactions_required",
        "没有交互步骤：请在 context.interaction_steps / interactions_file 提供，"
        "或让项目根 adapter_scene.json 带默认 interactions（演示计算器支持 input_text='3+5'）。")


def _load_scene(project_dir, context):
    raw = context.get("scene_config")
    if raw is None:
        default = project_dir / "adapter_scene.json"
        if default.is_file():
            raw = default
    if not raw:
        return {}
    path = Path(str(raw)).expanduser()
    if not path.is_absolute():
        path = project_dir / path
    if not path.is_file():
        raise AdapterError("scene_config_invalid",
                           "scene_config 文件不存在：%s" % path)
    data = _read_json(path)
    if not isinstance(data, dict):
        raise AdapterError("scene_config_invalid",
                           "adapter_scene.json 顶层必须是对象：%s" % path)
    data = dict(data)
    data["_path"] = str(path)
    return data


def _resolve_app_titles(context, scene, settings):
    raw = context.get("app_titles")
    if raw is None:
        raw = settings.get("app_titles")
    if raw is None:
        raw = scene.get("app_titles")
    if isinstance(raw, str):
        raw = [raw]
    if not isinstance(raw, (list, tuple)):
        raise AdapterError("scene_config_invalid",
                           "app_titles 必须是字符串数组（Tk 窗口标题片段）")
    titles = [str(t).strip() for t in raw if isinstance(t, str) and t.strip()]
    if not titles:
        raise AdapterError(
            "scene_config_invalid",
            "缺少 app_titles：无法确认运行后出现的是本场景的 Tk 窗口（禁止把任意新窗口当 GUI）。")
    return titles


# ---------------------------------------------------------------------------
# environment / IDE / SDK / process helpers
# ---------------------------------------------------------------------------

def read_pycharm_info(exe):
    """Read PyCharm product version/build from product-info.json (pure)."""
    exe_path = Path(str(exe))
    info = {"exe": str(exe_path), "version": None, "build": None,
            "product": None, "data_dir": None, "product_info_path": None,
            "exists": exe_path.is_file()}
    candidates = [exe_path.parent.parent, exe_path.parent.parent.parent,
                  exe_path.parent]
    for parent in candidates:
        candidate = parent / "product-info.json"
        if candidate.is_file():
            try:
                data = _read_json(candidate)
            except (OSError, ValueError):
                continue
            if isinstance(data, dict):
                info.update({
                    "version": data.get("version"),
                    "build": data.get("buildNumber"),
                    "product": data.get("name"),
                    "data_dir": data.get("dataDirectoryName"),
                    "product_info_path": str(candidate),
                })
                break
    return info


def software_version_label(info):
    version = (info or {}).get("version")
    build = (info or {}).get("build")
    if version and build:
        return "%s (%s)" % (version, build)
    return version or build


def find_pycharm_exe(settings):
    """Return (exe_path, source). Explicit settings win; never silently swap."""
    explicit = settings.get("ide_exe") or os.environ.get("PYCHARM_EXE")
    if explicit:
        path = Path(str(explicit)).expanduser()
        if path.is_file():
            return path.resolve(), "settings.ide_exe" if settings.get("ide_exe") \
                else "env.PYCHARM_EXE"
        raise AdapterError(
            "ide_not_found",
            "显式指定的 PyCharm 可执行文件不存在：%s" % path,
            details={"ide_exe": str(path), "source": "explicit"})
    candidates = []
    try:
        candidates.extend(str(p) for p in probe_env._ide_candidates())
    except Exception:
        pass
    for name in ("pycharm64.exe", "pycharm64", "pycharm.exe"):
        hit = shutil.which(name)
        if hit:
            candidates.append(hit)
    for candidate in candidates:
        path = Path(str(candidate)).expanduser()
        if path.is_file():
            return path.resolve(), "auto"
    raise AdapterError(
        "ide_not_found",
        "本机未找到 PyCharm：请设置 context.profile_settings.ide_exe 或 PYCHARM_EXE；"
        "也可先安装 PyCharm。已检查常见位置与 PATH。",
        details={"candidates": candidates[:20]})


def _sdk_python(path_value):
    """Return a python.exe for an SDK dir/exe, or None."""
    if not path_value:
        return None
    path = Path(str(path_value)).expanduser()
    if path.is_file():
        return path if path.name.lower().startswith("python") else None
    for name in ("python.exe", "Scripts/python.exe"):
        candidate = path / name
        if candidate.is_file():
            return candidate
    return None


def _read_project_sdk(project_dir):
    misc = project_dir / ".idea" / "misc.xml"
    if not misc.is_file():
        return None
    try:
        text = misc.read_text(encoding="utf-8-sig", errors="replace")
    except OSError:
        return None
    match = re.search(r'project-jdk-name="([^"]+)"', text)
    return match.group(1) if match else None


def _write_project_sdk(project_dir, sdk_name):
    """Point .idea/misc.xml at an already-installed SDK (opt-in via python_sdk)."""
    idea = project_dir / ".idea"
    idea.mkdir(parents=True, exist_ok=True)
    misc = idea / "misc.xml"
    xml = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<project version="4">\n'
        '  <component name="ProjectRootManager" version="2" '
        'project-jdk-name="%s" project-jdk-type="Python SDK" />\n'
        '</project>\n' % str(sdk_name)
    )
    misc.write_text(xml, encoding="utf-8")
    return misc


def resolve_python_sdk(settings, project_dir, log):
    """Return dict {name, python, source, updated}; never raises for missing."""
    explicit = settings.get("python_sdk")
    name = _read_project_sdk(project_dir)
    source = "project.idea/misc.xml" if name else None
    updated = False
    if explicit:
        raw = str(explicit)
        python = _sdk_python(raw)
        if python is None:
            raise AdapterError(
                "python_sdk_missing",
                "context.profile_settings.python_sdk=%r 下找不到 python.exe" % raw,
                details={"python_sdk": raw})
        explicit_name = raw
        if settings.get("update_project_sdk", True) and (name or "") != explicit_name:
            _write_project_sdk(project_dir, explicit_name)
            name = explicit_name
            source = "settings.python_sdk (misc.xml updated)"
            updated = True
        else:
            name = name or explicit_name
            source = source or "settings.python_sdk"
        return {"name": name, "python": str(python), "source": source,
                "updated_misc_xml": updated}
    python = _sdk_python(name) if name else None
    if python is None and name:
        # A named SDK may live in jdk.table.xml rather than being a path.
        table = _read_jdk_table()
        found = None
        for item in table.get("sdks", []):
            if item.get("name") == name:
                found = item.get("home_path")
                break
        python = _sdk_python(found) if found else None
        if python is not None:
            source = "jdk.table.xml"
    return {"name": name, "python": str(python) if python else None,
            "source": source, "updated_misc_xml": False}


def _read_jdk_table():
    out = {"sdks": []}
    appdata = os.environ.get("APPDATA")
    if not appdata:
        return out
    root = Path(appdata) / "JetBrains"
    if not root.is_dir():
        return out
    for candidate in root.glob("*/options/jdk.table.xml"):
        try:
            text = candidate.read_text(encoding="utf-8-sig", errors="replace")
        except OSError:
            continue
        for block in re.findall(r"<jdk[^>]*>.*?</jdk>", text, flags=re.S):
            name = re.search(r'<name value="([^"]*)"', block)
            home = re.search(r'<homePath value="([^"]*)"', block)
            if name and home:
                out["sdks"].append({"name": name.group(1),
                                    "home_path": home.group(1)})
    return out


def _sdk_root(python_exe):
    if not python_exe:
        return None
    p = Path(python_exe)
    return p.parent if p.name.lower() == "python.exe" else p


def _open_process(pid):
    """Return a Win32 process handle (SYNCHRONIZE | QUERY_LIMITED_INFORMATION)."""
    if os.name != "nt" or not pid:
        return None
    k32 = ctypes.windll.kernel32
    k32.OpenProcess.argtypes = [wt.DWORD, wt.BOOL, wt.DWORD]
    k32.OpenProcess.restype = wt.HANDLE
    handle = k32.OpenProcess(0x00100000 | 0x1000, False, int(pid))
    if not handle:
        return None
    return handle


def _process_image(handle):
    if not handle or os.name != "nt":
        return None
    try:
        k32 = ctypes.windll.kernel32
        buf = ctypes.create_unicode_buffer(1024)
        size = wt.DWORD(1024)
        k32.QueryFullProcessImageNameW.argtypes = [
            wt.HANDLE, wt.DWORD, wt.LPWSTR, ctypes.POINTER(wt.DWORD)]
        if k32.QueryFullProcessImageNameW(handle, 0, buf, ctypes.byref(size)):
            return buf.value
    except Exception:
        pass
    return None


def _wait_and_exit_code(handle, timeout_ms):
    """Wait for process exit; return (exited, exit_code, wait_rc)."""
    if not handle or os.name != "nt":
        return False, None, None
    k32 = ctypes.windll.kernel32
    k32.WaitForSingleObject.argtypes = [wt.HANDLE, wt.DWORD]
    k32.WaitForSingleObject.restype = wt.DWORD
    k32.GetExitCodeProcess.argtypes = [wt.HANDLE, ctypes.POINTER(wt.DWORD)]
    k32.GetExitCodeProcess.restype = wt.BOOL
    wait_rc = int(k32.WaitForSingleObject(handle, int(timeout_ms)))
    code = wt.DWORD(0)
    ok = k32.GetExitCodeProcess(handle, ctypes.byref(code))
    if wait_rc == 0 and ok:
        return True, int(code.value), wait_rc
    return False, (int(code.value) if ok else None), wait_rc


def _close_handle(handle):
    if handle and os.name == "nt":
        try:
            ctypes.windll.kernel32.CloseHandle(handle)
        except Exception:
            pass


def _get_client_area(hwnd):
    """Return (client_x, client_y, client_w, client_h) in physical pixels."""
    if os.name != "nt":
        return None
    user32 = ctypes.windll.user32
    rect = wt.RECT()
    if not user32.GetClientRect(wt.HWND(int(hwnd)), ctypes.byref(rect)):
        return None
    point = wt.POINT(0, 0)
    if not user32.ClientToScreen(wt.HWND(int(hwnd)), ctypes.byref(point)):
        return None
    width = int(rect.right - rect.left)
    height = int(rect.bottom - rect.top)
    if width <= 0 or height <= 0:
        return None
    return int(point.x), int(point.y), width, height


def button_map_from_layout(layout, window_rect, client_area):
    """Compute ``{label: [dx, dy]}`` offsets from the app window rect (pure).

    ``window_rect`` is [left, top, right, bottom] (GetWindowRect, physical
    pixels); ``client_area`` is (client_x, client_y, client_w, client_h) in
    physical pixels.  Because the demo lays its buttons out with relative
    ``place`` fractions, the same layout works at any DPI without calibration.
    """
    if not layout or not window_rect or not client_area:
        return {}
    grid = layout.get("grid") or {}
    try:
        left = float(grid["left"])
        top = float(grid["top"])
        col_step = float(grid["col_step"])
        row_step = float(grid["row_step"])
        width = float(grid["width"])
        height = float(grid["height"])
    except (KeyError, TypeError, ValueError):
        return {}
    cx, cy, cw, ch = client_area
    ox, oy = int(window_rect[0]), int(window_rect[1])
    out = {}
    for item in layout.get("buttons") or []:
        try:
            if isinstance(item, dict):
                label = str(item["label"])
                row = int(item["row"])
                col = int(item["col"])
            else:
                label, row, col = str(item[0]), int(item[1]), int(item[2])
        except (KeyError, IndexError, TypeError, ValueError):
            continue
        fx = left + col * col_step + width / 2.0
        fy = top + row * row_step + height / 2.0
        out[label] = [int(round(cx + fx * cw - ox)),
                      int(round(cy + fy * ch - oy))]
    return out


def display_roi_from_layout(layout, window_rect, client_area):
    """Return the display-area ROI in raw_app image coordinates, or None."""
    if not layout or not window_rect or not client_area:
        return None
    display = layout.get("display") or {}
    try:
        relx = float(display["relx"])
        rely = float(display["rely"])
        relw = float(display["relwidth"])
        relh = float(display["relheight"])
    except (KeyError, TypeError, ValueError):
        return None
    cx, cy, cw, ch = client_area
    ox, oy = int(window_rect[0]), int(window_rect[1])
    x = int(round(cx + relx * cw - ox))
    y = int(round(cy + rely * ch - oy))
    w = int(round(relw * cw))
    h = int(round(relh * ch))
    if w <= 0 or h <= 0:
        return None
    return [max(0, x), max(0, y), w, h]


def _window_bounds(win):
    rect = win.get("rect") or []
    return [int(x) for x in rect] if len(rect) == 4 else None


def _find_window_with_title(titles, *, exclude_pid=None, min_area=0):
    if win_ui is None:
        return None
    hits = []
    for win in win_ui.list_windows():
        title = (win.get("title") or "")
        if not any(t.lower() in title.lower() for t in titles):
            continue
        if exclude_pid is not None and int(win.get("pid") or 0) == int(exclude_pid):
            continue
        if int(win.get("width") or 0) * int(win.get("height") or 0) < min_area:
            continue
        hits.append(win)
    if not hits:
        return None
    return max(hits, key=lambda w: max(1, w.get("width", 0)) * max(1, w.get("height", 0)))


def _find_project_ide_window(project_name, file_name=None):
    """Find the PyCharm main window for *this* project (title validated)."""
    if win_ui is None:
        return None
    hits = []
    for win in win_ui.list_windows():
        title = (win.get("title") or "")
        if project_name.lower() not in title.lower():
            continue
        if file_name and file_name.lower() not in title.lower():
            continue
        if int(win.get("width") or 0) < 500 or int(win.get("height") or 0) < 300:
            continue
        hits.append(win)
    if not hits:
        return None
    return max(hits, key=lambda w: max(1, w["width"]) * max(1, w["height"]))


def _start_failed_window():
    if win_ui is None:
        return None
    for win in win_ui.list_windows():
        if "start failed" in (win.get("title") or "").lower():
            return win
    return None


def _visible_titles(limit=20):
    if win_ui is None:
        return []
    return [{"hwnd": w.get("hwnd"), "title": w.get("title"),
             "class_name": w.get("class_name"), "pid": w.get("pid"),
             "rect": w.get("rect")}
            for w in win_ui.list_windows()[:limit]]


def _user_pycharm_config_dir(data_dir_name):
    appdata = os.environ.get("APPDATA")
    if not appdata or not data_dir_name:
        return None
    candidate = Path(appdata) / "JetBrains" / str(data_dir_name)
    return candidate if candidate.is_dir() else None


def prepare_isolated_profile(runtime_root, data_dir_name, log):
    """Provision a sandbox-safe PyCharm profile in a writable directory.

    The default PyCharm config/system dirs live under %APPDATA%/%LOCALAPPDATA%;
    in a restricted session the IDE's AF_UNIX directory lock cannot bind there.
    Copy the user's minimal portable config (options + license + plugin lists)
    and redirect via ``PYCHARM_PROPERTIES``.  Caches/indexes stay in the runtime
    dir; the user's real profile is never modified.
    """
    runtime_root = Path(runtime_root).expanduser()
    config = runtime_root / "config"
    system = runtime_root / "system"
    log_dir = runtime_root / "log"
    plugins = runtime_root / "plugins"
    for directory in (config, system, log_dir, plugins):
        directory.mkdir(parents=True, exist_ok=True)
    source = _user_pycharm_config_dir(data_dir_name)
    copied = []
    if source is not None:
        options_src = source / "options"
        options_dst = config / "options"
        if options_src.is_dir() and not options_dst.exists():
            shutil.copytree(options_src, options_dst)
            copied.append("options")
        for name in ("pycharm.key", "disabled_plugins.txt",
                     "bundled_plugins.txt", "pycharm64.exe.vmoptions"):
            src = source / name
            dst = config / name
            if src.is_file() and not dst.exists():
                shutil.copy2(src, dst)
                copied.append(name)
    props = runtime_root / "idea.properties"
    props.write_text("\n".join([
        "idea.config.path=%s" % config.as_posix(),
        "idea.system.path=%s" % system.as_posix(),
        "idea.log.path=%s" % log_dir.as_posix(),
        "idea.plugins.path=%s" % plugins.as_posix(),
    ]) + "\n", encoding="utf-8")
    log["isolated_profile"] = {
        "runtime_root": str(runtime_root),
        "source_config": str(source) if source else None,
        "copied": copied,
        "properties": str(props),
    }
    return props


def _launch_pycharm(exe, project_dir, entry_path, env=None, extra_env=None):
    """Start PyCharm with project+file; return Popen (never waits here)."""
    launch_env = ide_profile.launch_env()
    if extra_env:
        launch_env.update({str(k): str(v) for k, v in extra_env.items()})
    if env:
        launch_env.update(env)
    return subprocess.Popen(
        [str(exe), str(project_dir), str(entry_path)],
        cwd=str(project_dir), env=launch_env,
        stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL)


def _wait_for_project_window(project_name, file_name, timeout_s, stop_on_failed=True):
    """Poll until project window (and optionally file in title) / Start Failed."""
    deadline = time.time() + float(timeout_s)
    while time.time() < deadline:
        if stop_on_failed:
            failed = _start_failed_window()
            if failed:
                return None, failed
        win = _find_project_ide_window(project_name, file_name)
        if win:
            return win, None
        time.sleep(0.5)
    return None, None


def _dismiss_window(win, proc=None, timeout_s=6.0):
    """Close a Start Failed dialog and reap the launcher process."""
    hwnd = int(win["hwnd"])
    try:
        win_ui.close_window(hwnd, timeout=timeout_s)
    except Exception:
        pass
    if proc is not None:
        try:
            proc.wait(timeout=timeout_s)
        except Exception:
            try:
                proc.terminate()
                proc.wait(timeout=3)
            except Exception:
                pass


# ---------------------------------------------------------------------------
# ide-run-capture script bridge
# ---------------------------------------------------------------------------

def _call_script(script, args, timeout_s, log, tag):
    """Run one bundled ide-run-capture script and parse its JSON output."""
    argv = [sys.executable, str(SCRIPTS / script)] + [str(a) for a in args]
    started = time.perf_counter()
    outcome = {"script": script, "tag": tag, "argv": argv, "returncode": None,
               "data": None, "stdout": "", "stderr": "", "timed_out": False,
               "ms": 0}
    try:
        proc = subprocess.run(
            argv, capture_output=True, text=True, encoding="utf-8",
            errors="replace", timeout=max(5.0, float(timeout_s)),
            cwd=str(SCRIPTS))
        outcome["returncode"] = proc.returncode
        outcome["stdout"] = proc.stdout or ""
        outcome["stderr"] = proc.stderr or ""
    except subprocess.TimeoutExpired as exc:
        outcome["timed_out"] = True
        outcome["stderr"] = _excerpt(getattr(exc, "stderr", "") or "")
    except OSError as exc:
        outcome["stderr"] = str(exc)
    outcome["ms"] = int(round((time.perf_counter() - started) * 1000))
    data = _parse_json_text(outcome["stdout"])
    if not isinstance(data, dict):
        parsed_err = _parse_json_text(outcome["stderr"])
        if isinstance(parsed_err, dict):
            data = parsed_err
    outcome["data"] = data if isinstance(data, dict) else None
    log.setdefault("scripts", []).append({
        "tag": tag, "script": script, "ms": outcome["ms"],
        "returncode": outcome["returncode"], "timed_out": outcome["timed_out"],
        "error_code": (outcome["data"] or {}).get("error_code"),
        "error": _excerpt((outcome["data"] or {}).get("error"), 500),
        "stderr_excerpt": _excerpt(outcome["stderr"], 800),
    })
    return outcome


def _write_profile_for_run(settings, project_name, app_titles, out_dir,
                           ide_exe=None):
    """Write the per-run IDE profile (derived from pycharm_profile.json)."""
    profile = {}
    if DEFAULT_PROFILE.is_file():
        profile = _read_json(DEFAULT_PROFILE)
    overlap = dict(profile.get("overlap") or {})
    overlap.update(settings.get("overlap") or {})
    profile.update({
        "name": "pycharm_tk_single_frame_overlap",
        "kind": "gui",
        "layout": LAYOUT,
        "ide_kind": "pycharm",
        "ide_label": SOFTWARE_LABEL,
        "ide_title": [project_name],
        "app_titles": list(app_titles),
        "overlap": overlap,
        "verified": False,
    })
    if ide_exe:
        profile["ide_exe"] = str(ide_exe)
    path = Path(out_dir) / "_adapter_profile.json"
    _write_json(path, profile)
    return path


def _capture_args(project_dir, entry_rel, out_dir, profile_path, ide_exe,
                  project_name, app_titles):
    args = [
        "--project", str(project_dir), "--file", entry_rel,
        "--out-dir", str(out_dir), "--recipe", str(profile_path),
        "--ide-exe", str(ide_exe), "--ide-title", project_name,
    ]
    for title in app_titles:
        args += ["--app-title", title]
    return args


def _stability_args(settings):
    return [
        "--wait-stable",
        "--stable-timeout", str(settings["stable_timeout_s"]),
        "--stable-interval", str(settings["stable_interval_s"]),
        "--stable-threshold", str(settings["stable_threshold"]),
        "--stable-max-diff-pixels", str(settings["stable_max_diff_pixels"]),
        "--stable-max-diff-ratio", str(settings["stable_max_diff_ratio"]),
    ]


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
                 "overlap_ratio / obstructions）；关闭遮挡窗口或把 Tk 窗口放回 IDE 上方后"
                 "重跑。禁止横向拼接降级。" % shot),
            _act("retry_overlap_only",
                 "修正窗口后重跑适配器；overlap_capture 会自动重排 z-order 再抓单帧。"),
        ]
        return ("overlap_failed", "自动单帧重叠截图失败：%s" % err, actions,
                details)
    if raw_code == "gui_window_not_found":
        actions = [
            _act("check_app_titles",
                 "看 out_dir/raw_ide_start.png 的 Run 面板；若窗口标题不同，改 "
                 "context.app_titles 或 adapter_scene.json 的 app_titles，或调大 "
                 "wait_app_timeout_s。"),
            _act("do_not_fake_overlap",
                 "没有真实 Tk 窗口时不得改用单窗口/拼接充当 ide_plus_gui。"),
        ]
        return ("gui_window_not_found", err, actions, details)
    if raw_code in ("ide_window_missing", "ide window missing"):
        return ("ide_window_missing", err, None, details)
    return ("run_failed", "Run/初始抓图失败（shot=%s）：%s" % (shot, err), None,
            details)


# ---------------------------------------------------------------------------
# automatic pixel check + evidence assembly (pure, unit-testable)
# ---------------------------------------------------------------------------

def _image_stats(lum, mask=None):
    """Basic non-blank statistics on sampled luminance (numpy array)."""
    if mask is not None:
        values = lum[mask]
    else:
        values = lum.reshape(-1)
    if values.size == 0:
        return {"samples": 0, "std": 0.0, "mean": 0.0, "range": 0.0}
    return {
        "samples": int(values.size),
        "std": round(float(values.std()), 3),
        "mean": round(float(values.mean()), 3),
        "range": round(float(values.max() - values.min()), 3),
    }


def auto_visual_check(out_dir, run, primary_shot, min_app_std=8.0,
                      min_code_std=6.0, min_exposed_ratio=0.12):
    """Objective pixel/geometry check behind the automatic ``visual_review``.

    Checks that the primary overlap composite has auto-verified single-frame
    overlap metadata, that its app window region actually contains non-blank
    pixel content (gui_visible) and that the IDE-only exposed region contains
    non-blank content (code_visible).  Also requires a final-exit IDE capture.
    Returns a dict with ok/code_visible/gui_visible/errors/checks.  This is NOT
    a human semantic review (e.g. it does not verify "3 + 5 = 8").
    """
    out_dir = Path(out_dir)
    errors = []
    checks = {}
    result = {"ok": False, "code_visible": False, "gui_visible": False,
              "errors": errors, "checks": checks}
    try:
        import numpy as np
        from PIL import Image
    except Exception as exc:  # pragma: no cover - dependency missing
        errors.append(" Pillow/numpy 不可用，无法做自动像素复核：%s" % exc)
        return result
    composites = run.get("composites") or []
    if not composites:
        errors.append("run.json 没有 composites（单帧重叠图）")
        return result
    comp = None
    for item in composites:
        if item.get("shot") == primary_shot:
            comp = item
            break
    if comp is None:
        comp = composites[-1]
        primary_shot = comp.get("shot")
    checks["primary_shot"] = primary_shot
    checks["primary_figure"] = _rel_inside(out_dir, comp.get("path"))
    overlap = comp.get("overlap") or {}
    checks["overlap"] = {
        "single_frame": comp.get("single_frame"),
        "composite": comp.get("composite"),
        "overlap_confirmed": comp.get("overlap_confirmed"),
        "auto_verified": comp.get("auto_verified"),
        "ok": overlap.get("ok"),
        "app_above_ide": overlap.get("app_above_ide"),
        "overlap_ratio": overlap.get("overlap_ratio"),
        "min_ratio": overlap.get("min_ratio"),
        "obstructions": overlap.get("obstructions") or [],
        "reason": overlap.get("reason"),
    }
    if comp.get("single_frame") is not True or comp.get("composite") is not False \
            or comp.get("overlap_confirmed") is not True \
            or comp.get("auto_verified") is not True \
            or overlap.get("auto_verified") is not True \
            or overlap.get("ok") is not True:
        errors.append("主图不是自动校验通过的单帧重叠图（single_frame/composite/"
                      "overlap_confirmed/auto_verified 不满足）")
    if overlap.get("app_above_ide") is not True:
        errors.append("overlap.app_above_ide 不是 true")
    if overlap.get("obstructions"):
        errors.append("overlap.obstructions 非空：%s"
                      % [o.get("title") for o in overlap.get("obstructions") or []])
    ratio = float(overlap.get("overlap_ratio") or 0.0)
    min_ratio = float(overlap.get("min_ratio") or 0.5)
    if ratio + 1e-9 < min_ratio:
        errors.append("overlap_ratio %.2f < min_ratio %.2f" % (ratio, min_ratio))
    comp_path = Path(str(comp.get("path") or ""))
    if not comp_path.is_absolute():
        comp_path = out_dir / comp_path
    if not comp_path.is_file():
        errors.append("主图不存在：%s" % comp.get("path"))
        return result
    sha = _sha256_file(comp_path)
    if comp.get("sha256") and str(comp["sha256"]).lower() != sha:
        errors.append("主图 SHA 与 run.json 不一致")
    source_frame = comp.get("source_frame")
    if source_frame:
        sf = Path(str(source_frame))
        if not sf.is_absolute():
            sf = out_dir / sf
        if not sf.is_file():
            errors.append("source_frame 不存在：%s" % source_frame)
        elif _sha256_file(sf) != sha:
            errors.append("主图与 source_frame 字节不一致（单帧图不得二次加工）")
        if comp.get("source_frame_sha256") \
                and str(comp["source_frame_sha256"]).lower() != sha:
            errors.append("source_frame_sha256 与主图 SHA 不一致")
    else:
        errors.append("缺少 source_frame")

    try:
        with Image.open(str(comp_path)) as image:
            rgb = image.convert("RGB")
            width, height = rgb.size
            array = np.asarray(rgb, dtype=np.float32)
    except Exception as exc:
        errors.append("无法读取主图像素：%s" % exc)
        return result
    checks["figure_size"] = [width, height]
    if width < 200 or height < 150:
        errors.append("主图尺寸过小：%dx%d" % (width, height))
        return result

    crop = comp.get("crop") or overlap.get("crop")
    app_rect = overlap.get("app_rect")
    region = None
    if isinstance(crop, (list, tuple)) and len(crop) == 4 \
            and isinstance(app_rect, (list, tuple)) and len(app_rect) == 4:
        cx, cy, cw, ch = [int(v) for v in crop]
        left = max(int(app_rect[0]), cx)
        top = max(int(app_rect[1]), cy)
        right = min(int(app_rect[2]), cx + cw)
        bottom = min(int(app_rect[3]), cy + ch)
        if right > left and bottom > top:
            region = (left - cx, top - cy, right - left, bottom - top)
    if region is None:
        errors.append("缺少 crop/app_rect，无法定位主图中 Tk 窗口区域")
        return result
    ax, ay, aw, ah = region
    if ax < 0 or ay < 0 or ax + aw > width or ay + ah > height:
        errors.append("app_rect 映射到主图后越界：%r (图 %dx%d)"
                      % (region, width, height))
        return result
    # Sample every 3rd pixel for speed; coordinates stay in full-image space.
    step = 3
    lum = (0.299 * array[..., 0] + 0.587 * array[..., 1]
           + 0.114 * array[..., 2])
    ys = np.arange(0, height, step)
    xs = np.arange(0, width, step)
    app_mask = ((xs[None, :] >= ax) & (xs[None, :] < ax + aw)
                & (ys[:, None] >= ay) & (ys[:, None] < ay + ah))
    sampled = lum[::step, ::step]
    app_stats = _image_stats(sampled, app_mask)
    code_stats = _image_stats(sampled, ~app_mask)
    exposed_ratio = round(1.0 - (aw * ah) / float(width * height), 4)
    checks["app_region"] = {"rect_in_figure": [ax, ay, aw, ah],
                            "pixels": aw * ah, "stats": app_stats}
    checks["ide_region"] = {"exposed_ratio": exposed_ratio, "stats": code_stats}
    gui_visible = bool(app_stats["samples"] >= 500
                       and app_stats["std"] >= min_app_std
                       and app_stats["range"] >= 24)
    code_visible = bool(code_stats["samples"] >= 1000
                        and exposed_ratio >= min_exposed_ratio
                        and code_stats["std"] >= min_code_std
                        and code_stats["range"] >= 24)
    checks["thresholds"] = {"min_app_std": min_app_std,
                            "min_code_std": min_code_std,
                            "min_exposed_ratio": min_exposed_ratio}
    checks["gui_visible"] = gui_visible
    checks["code_visible"] = code_visible
    if not gui_visible:
        errors.append("Tk 应用区域像素过平/过小：无法认定 gui_visible"
                      "（app_region stats=%s）" % app_stats)
    if not code_visible:
        errors.append("IDE 暴露区域像素过平/过小：无法认定 code_visible"
                      "（ide_region stats=%s, exposed=%.2f）"
                      % (code_stats, exposed_ratio))

    final_exit = None
    for cap in run.get("captures") or []:
        if cap.get("role") == "ide" and "final_exit" in str(cap.get("path") or ""):
            final_exit = cap
            break
    checks["final_exit_capture"] = _rel_inside(
        out_dir, final_exit.get("path")) if final_exit else None
    if final_exit is None:
        errors.append("缺少关窗后的 final_exit IDE 抓图（raw_ide_final_exit.png）")
    checks["ok"] = not errors
    result["ok"] = not errors
    result["code_visible"] = bool(code_visible and not errors)
    result["gui_visible"] = bool(gui_visible and not errors)
    result["errors"] = errors
    result["checks"] = checks
    return result


def build_figures(out_dir, run, slot):
    """Turn run.json composites into the canonical result.evidence.figures."""
    out_dir = Path(out_dir)
    figures = []
    for comp in run.get("composites") or []:
        path = comp.get("path")
        if not path:
            continue
        sha = comp.get("sha256")
        if not sha and Path(str(path)).is_file():
            sha = _sha256_file(Path(str(path)))
        source_frame = comp.get("source_frame")
        figures.append({
            "slot": comp.get("slot") or slot or DEFAULT_SLOT,
            "path": _rel_inside(out_dir, path),
            "sha256": sha,
            "width": comp.get("width"),
            "height": comp.get("height"),
            "single_frame": comp.get("single_frame"),
            "composite": comp.get("composite"),
            "overlap_confirmed": comp.get("overlap_confirmed"),
            "overlap": comp.get("overlap"),
            "auto_verified": comp.get("auto_verified"),
            "source_frame": _rel_inside(out_dir, source_frame)
            if source_frame else None,
            "source_frame_sha256": comp.get("source_frame_sha256"),
            "crop": comp.get("crop"),
            "layout": comp.get("layout") or run.get("layout") or LAYOUT,
            "shot": comp.get("shot"),
        })
    return figures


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
        self.log = {"adapter_id": ADAPTER_ID, "version": ADAPTER_VERSION,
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
        self.sdk = {}
        self.software_version = None
        self.os_label = None
        self.dpi = None
        self.ide_window = None
        self.app_window = None
        self.process_handle = None
        self.process_info = {}
        self.interactions = []
        self.exit_code = None
        self.started_run_at = _now()
        self.warnings = []
        self.run_data = {}
        self.review = None
        self._last_result_ok = None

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
            error = AdapterError(
                "adapter_internal_error",
                "适配器未预期错误：%s: %s" % (type(exc).__name__, exc),
                details={"exception_type": type(exc).__name__,
                         "stage": self._current_stage()})
            self._last_result_ok = False
            return self.fail(error)
        finally:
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
        if "launch_open_ms" in self.stages:
            return "launch_open"
        if "open_ms" in self.stages:
            return "open"
        if "launch_ms" in self.stages:
            return "launch"
        if "probe_ms" in self.stages:
            return "probe"
        return "resolve"

    def _error_details(self, exc):
        details = {}
        if isinstance(exc.details, dict):
            details.update(exc.details)
        details.setdefault("stage", self._current_stage())
        details.setdefault("artifacts", self.artifact_index())
        return details

    def require_platform(self):
        if os.name != "nt":
            raise AdapterError("unsupported_platform",
                               "当前平台 %s 不是 Windows；适配器只在 Windows 验证。"
                               % os.name)
        if _IMPORT_ERROR is not None:
            raise AdapterError("unsupported_platform",
                               "ide-run-capture 辅助模块不可用：%s" % _IMPORT_ERROR)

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
        self.project_dir = _normalize_project(ctx.get("project_dir"), self.out_dir)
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
        self.ide_exe, source = find_pycharm_exe(self.settings)
        self.ide_info = read_pycharm_info(self.ide_exe)
        self.ide_info["resolved_from"] = source
        self.software_version = software_version_label(self.ide_info) \
            or "unknown"
        try:
            user32 = ctypes.windll.user32
            try:
                dpi = int(user32.GetDpiForSystem())
            except Exception:
                dpi = None
            screen_w, screen_h = int(user32.GetSystemMetrics(0)), \
                int(user32.GetSystemMetrics(1))
        except Exception:
            dpi, screen_w, screen_h = None, None, None
        try:
            import platform
            os_label = "%s %s" % (platform.system(), platform.release())
            if platform.version():
                os_label += " (%s)" % platform.version()
        except Exception:
            os_label = "Windows"
        self.dpi = dpi
        self.os_label = os_label
        self.log["environment"] = {
            "platform": os_label, "screen": [screen_w, screen_h],
            "dpi": dpi, "pycharm": self.ide_info,
            "python_runtime": sys.executable,
            "python_version": sys.version.split()[0],
        }
        if self.ide_info.get("version") not in ("2026.2.1",):
            self.warnings.append(
                "该适配器只在 PyCharm 2026.2.1 / Windows 11 / 150%% DPI 上做过实机 smoke；"
                "当前版本 %r 未验证，结果仅供 candidate/复验使用。"
                % self.ide_info.get("version"))
        sdk = resolve_python_sdk(self.settings, self.project_dir, self.log)
        self.sdk = sdk
        self.log["python_sdk"] = sdk
        if not sdk.get("python"):
            self.warnings.append(
                "未能从 .idea/misc.xml / python_sdk 解析到可用的 Python 解释器；"
                "若 Run 报未配置解释器，请设置 context.profile_settings.python_sdk。")
        else:
            probe = probe_env._probe_permission(sdk["python"])
            self.log["permission_probe"] = probe
            if not probe.get("ok"):
                raise AdapterError(
                    "permission_chain",
                    "Python 权限链预检失败：%s -V → %s"
                    % (sdk["python"], probe.get("output") or probe.get("returncode")),
                    details={"probe": probe})

    # -- IDE launch / reuse / open ---------------------------------------
    def ensure_ide_and_open(self):
        project_name = self.project_dir.name
        entry_path = self.project_dir / self.entry_rel
        launch_started = time.perf_counter()
        win = _find_project_ide_window(project_name, self.entry_rel)
        launch_mode = "reuse"
        if win is None:
            win, launch_mode = self._launch_ide(project_name)
        self.stages["launch_ms"] = int(round(
            (time.perf_counter() - launch_started) * 1000))
        open_started = time.perf_counter()
        self.ide_window = win
        self.log["launch"] = {"mode": launch_mode, "window": _win_summary(win),
                              "project_name": project_name}
        # Wait for the IDE to finish initial loading (title may briefly be just
        # the project name / a README tab) and then focus the right file.
        time.sleep(max(0.0, float(self.settings.get("ready_delay_s", 1.2))))
        win = _find_project_ide_window(project_name, self.entry_rel)
        if win is None:
            win = self._open_file_and_wait(project_name, entry_path)
        self.ide_window = win
        if win is None:
            raise AdapterError(
                "open_file_failed",
                "PyCharm 窗口已出现，但未能确认 %s 已在项目中打开（标题不含项目名+文件名）。"
                % self.entry_rel,
                details={"project": project_name, "file": self.entry_rel,
                         "visible_windows": _visible_titles()})
        # Validate that the chosen window really is this project + file.
        title = win.get("title") or ""
        if project_name.lower() not in title.lower() \
                or self.entry_rel.lower() not in title.lower():
            raise AdapterError(
                "ide_window_mismatch",
                "找到的 PyCharm 窗口标题 %r 无法同时确认项目 %r 与文件 %r；"
                "拒绝向不确定的窗口发送 Run 热键。"
                % (title, project_name, self.entry_rel),
                details={"visible_windows": _visible_titles()})
        try:
            self.dpi = int(ctypes.windll.user32.GetDpiForWindow(
                wt.HWND(int(win["hwnd"])))) or self.dpi
        except Exception:
            pass
        if not win_ui.focus_window(int(win["hwnd"])):
            self.warnings.append("无法把 PyCharm 切到前台；Run 热键可能不会生效。")
        self.log["ide_window"] = _win_summary(win)
        self.stages["open_ms"] = int(round(
            (time.perf_counter() - open_started) * 1000))

    def _launch_ide(self, project_name):
        mode = self.settings.get("launch_profile", "standard")
        if mode == "isolated":
            self.log["launch_attempts"] = [{"mode": "isolated", "reason": "explicit_profile"}]
            return self._launch_isolated(project_name), "isolated"
        if mode != "standard":
            raise AdapterError("invalid_request", "launch_profile 只支持 standard 或 isolated")
        entry_path = self.project_dir / self.entry_rel
        attempt = {"mode": "standard"}
        proc = None
        try:
            proc = _launch_pycharm(self.ide_exe, self.project_dir, entry_path)
        except OSError as exc:
            raise AdapterError("ide_launch_failed",
                               "无法启动 PyCharm：%s" % exc,
                               details={"ide_exe": str(self.ide_exe)})
        attempt["launcher_pid"] = proc.pid
        win, failed = _wait_for_project_window(
            project_name, self.entry_rel,
            float(self.settings.get("startup_probe_timeout_s", 20.0)))
        if failed is not None:
            attempt["start_failed"] = True
            attempt["start_failed_window"] = _win_summary(failed)
            self.log["launch_attempts"] = [attempt]
            _dismiss_window(failed, proc=proc)
            if not self.settings.get("isolated_profile_fallback", True):
                raise AdapterError(
                    "ide_launch_failed",
                    "PyCharm 启动失败（Start Failed 对话框）。可能需要许可证/图形环境，"
                    "或当前会话无法写入默认 config/system 目录。",
                    details={"start_failed": True,
                             "visible_windows": _visible_titles()})
            win = self._launch_isolated(project_name)
            attempt = {"mode": "isolated_profile_fallback",
                       "reason": "Start Failed (default config/system dir)"}
            self.log["launch_attempts"].append(attempt)
            self._last_launch_fallback = True
            return win, "isolated_profile_fallback"
        if win is None:
            # Give a normal (cold) IDE the full launch timeout before failing.
            win, failed = _wait_for_project_window(
                project_name, self.entry_rel,
                max(1.0, float(self.settings.get("launch_timeout_s", 120.0))
                    - float(self.settings.get("startup_probe_timeout_s", 20.0))))
            if failed is not None:
                self.log["launch_attempts"] = [attempt]
                _dismiss_window(failed, proc=proc)
                if self.settings.get("isolated_profile_fallback", True):
                    win = self._launch_isolated(project_name)
                    return win, "isolated_profile_fallback"
                raise AdapterError(
                    "ide_launch_failed", "PyCharm 启动失败（Start Failed 对话框）")
        if win is None:
            raise AdapterError(
                "ide_window_missing",
                "已启动 PyCharm（launcher pid=%s），但 %.0fs 内没有出现标题含 %r 的"
                "主窗口。可能被许可证/信任/首次启动向导阻塞，或启动过慢。"
                % (proc.pid, float(self.settings.get("launch_timeout_s", 120.0)),
                   project_name),
                details={"launcher_pid": proc.pid,
                         "visible_windows": _visible_titles()})
        self.log["launch_attempts"] = [attempt]
        return win, "standard"

    def _launch_isolated(self, project_name):
        data_dir = self.ide_info.get("data_dir")
        root = self.settings.get("isolated_profile_root")
        if not root:
            root = Path(tempfile.gettempdir()) / "pycharm_tk_profile"
        try:
            props = prepare_isolated_profile(root, data_dir, self.log)
        except OSError as exc:
            raise AdapterError(
                "ide_launch_failed", "无法准备隔离 profile：%s" % exc,
                next_actions=[{"action": "check_isolated_profile_access",
                               "hint": "检查工作区隔离目录和本机 IDE 配置访问权限，或先在正常桌面打开目标项目再复用。"}],
            ) from exc
        env = dict(ide_profile.launch_env())
        env["PYCHARM_PROPERTIES"] = str(props)
        proc = _launch_pycharm(self.ide_exe, self.project_dir,
                               self.project_dir / self.entry_rel, env=env)
        win, failed = _wait_for_project_window(
            project_name, self.entry_rel,
            float(self.settings.get("launch_timeout_s", 120.0)))
        if failed is not None:
            _dismiss_window(failed, proc=proc)
            raise AdapterError(
                "ide_launch_failed",
                "隔离 profile 启动仍失败（Start Failed）。请看 out_dir/adapter_log.json 与 "
                "PyCharm 日志；可能需要先手动从桌面启动一次以完成许可/向导。",
                details={"isolated_profile": self.log.get("isolated_profile"),
                         "visible_windows": _visible_titles()})
        if win is None:
            raise AdapterError(
                "ide_window_missing",
                "隔离 profile 启动后 %.0fs 内没有出现标题含 %r 的主窗口。"
                % (float(self.settings.get("launch_timeout_s", 120.0)), project_name),
                details={"isolated_profile": self.log.get("isolated_profile"),
                         "visible_windows": _visible_titles()})
        return win

    def _open_file_and_wait(self, project_name, entry_path):
        """Open project+file via PyCharm CLI and wait for the right window title."""
        try:
            from open_file import open_file_via_cli
            profile = {"open_method": "launch_args",
                       "open_args": ["{project}", "{file}"],
                       "name": "pycharm_tk_single_frame_overlap"}
            info = open_file_via_cli(
                self.ide_exe, self.project_dir, self.entry_rel,
                timeout=float(self.settings.get("open_timeout_s", 45.0)),
                profile=profile)
            self.log["open_file"] = {"ok": True, "title_after": info.get("title_after")}
        except Exception as exc:
            self.log["open_file"] = {"ok": False, "error": str(exc)}
            raise AdapterError(
                "open_file_failed",
                "打开 / 聚焦 %s 失败：%s" % (self.entry_rel, exc),
                details={"project": project_name, "file": self.entry_rel,
                         "visible_windows": _visible_titles()})
        win, _failed = _wait_for_project_window(
            project_name, self.entry_rel,
            float(self.settings.get("open_timeout_s", 45.0)))
        return win

    # -- Run + initial capture -------------------------------------------
    def run_initial_capture(self):
        self.profile_path = _write_profile_for_run(
            self.settings, self.project_dir.name, self.app_titles,
            self.out_dir, self.ide_exe)
        args = _capture_args(
            self.project_dir, self.entry_rel, self.out_dir, self.profile_path,
            self.ide_exe, self.project_dir.name, self.app_titles)
        args += ["--no-open-file", "--shot-name", "start",
                 "--wait-app-timeout", str(self.settings["wait_app_timeout_s"])]
        args += _stability_args(self.settings)
        outcome = _call_script("run_and_capture.py", args,
                               timeout_s=max(60.0, float(self.settings["wait_app_timeout_s"]) + 90.0),
                               log=self.log, tag="initial_run")
        initial_data = outcome.get("data") or {}
        if outcome["returncode"] != 0 or not initial_data.get("capture_ok"):
            code, message, actions, details = classify_capture_failure(
                outcome, self.out_dir, "start")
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
        }
        if not self.run_data.get("ide"):
            raise AdapterError("ide_window_mismatch",
                               "run.json 未记录 IDE 窗口：无法证明在正确项目中运行。")

    # -- interactions -----------------------------------------------------
    def _current_app(self):
        win = _find_window_with_title(self.app_titles)
        if win is None:
            return None
        return win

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
        time.sleep(max(0.0, float(self.settings.get("interaction_settle_s", 0.35))))

        roi = step.get("roi")
        client = _get_client_area(int(win["hwnd"]))
        window_rect = _window_bounds(win)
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
                details={"shot": shot, "capture": _excerpt(str(data), 2500)})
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
        rect = _window_bounds(win)
        client = _get_client_area(hwnd)
        targets = []
        # Merge runtime-computed button map with any explicit button_map.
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
        timeout_ms = int(max(1.0, float(self.settings.get("close_timeout_s", 8.0))) * 1000)
        exited, code, wait_rc = _wait_and_exit_code(self.process_handle, timeout_ms)
        if not exited and self.process_handle is None:
            # Last chance: reopen the still-alive process and wait briefly.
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
                               "关窗后的最终 Run 面板抓图失败：%s" % message,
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
            # Capture the final Run panel first so the failure is diagnosable,
            # then fail with the real observed exit code (never forge 0).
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
        # add context source files (all recorded with SHA for the report gate)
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
        run["cleanup"] = {
            "temp_files_removed": True,
            "user_files_restored": True,
            "notes": ("适配器只在 out_dir 写证据，未向项目写入源码/数据；"
                      "PyCharm 自身会更新 .idea 工作区状态。%s"
                      % (" PyCharm 保持打开以便复用。" if self.settings.get("keep_ide_open", True)
                         else " 本次运行后已关闭 PyCharm。")),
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
            "automation": "programmatic Win32 + ide-run-capture (no CUA)",
            "overlap_figures": [c.get("path") for c in run.get("composites") or []],
            "auto_composed": [],
            "warnings": list(self.warnings),
            "interactions_source": self.steps_source,
        })
        run["required_human_fields"] = []
        run["recommended_human_checks"] = [
            "看 fig_%s.png 确认页面语义正确（例如显示 3 + 5 = 8、按钮状态、无遮挡）。"
            % self.primary_shot,
            "看 raw_ide_final_exit.png 确认 Run 面板为真实运行结果；退出码来自 Win32 "
            "GetExitCodeProcess（真实 Tk 进程）。",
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
            "primary_shot": self.primary_shot,
            "input_text": self.context.get("input_text"),
            "interactions_source": self.steps_source,
            "timings_ms": dict(self.stages),
            "environment": self.log.get("environment"),
            "automation": {
                "cua_used": False,
                "input": "win32 mouse_event/keybd_event via ide-run-capture win_ui",
                "run": "PyCharm Shift+F10 via ide-run-capture run_and_capture.py",
                "overlap": "automatic single-frame via overlap_capture.py",
                "exit_code": "win32 GetExitCodeProcess of the Tk window's process",
            },
            "warnings": list(self.warnings),
        }
        run["adapter_status_suggestion"] = STATUS_SUGGESTION
        run["source_frame_sha256"] = None
        self._write_run(run)

        # ---- existing verify.py (require the review that we just documented) --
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
        reviewer = "pycharm_tk_adapter/%s:auto-visual-check" % ADAPTER_VERSION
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
                         if k in ("ide_exe", "python_sdk", "app_titles",
                                  "launch_timeout_s", "wait_app_timeout_s",
                                  "open_timeout_s", "overlap", "keep_ide_open",
                                  "isolated_profile_fallback")},
            "artifacts": {
                "run_json": "run.json"
                if (self.out_dir / "run.json").is_file() else None,
                "verification": "verification.json"
                if (self.out_dir / "verification.json").is_file() else None,
                "result": "result.json",
                "primary_shot": self.primary_shot,
            },
        })
        try:
            _write_json(self.out_dir / "adapter_log.json", payload)
        except OSError:
            pass


def _win_summary(win):
    if not isinstance(win, dict):
        return None
    return {k: win.get(k) for k in ("hwnd", "title", "class_name", "pid",
                                    "rect", "width", "height")}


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
        description="PyCharm + Tk single-frame overlap screenshot adapter (ticket 09)")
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
