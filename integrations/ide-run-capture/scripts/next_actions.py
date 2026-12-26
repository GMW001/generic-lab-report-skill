# -*- coding: utf-8 -*-
"""Structured failure -> next action suggestions for ide-run-capture scripts.

The 2026-12-26 execution log showed most wasted time was diagnostic loops after
a failure.  Every script should end with ``next_actions`` instead of a bare
error string: a small if-then decision tree for the most common failure modes.
"""
from pathlib import Path


SCRIPTS = Path(__file__).resolve().parent


def _act(action, hint, **extra):
    item = {"action": action, "hint": hint}
    item.update(extra)
    return item


def actions_for_error(message, stage=""):
    """Return a short ordered list of concrete next actions for an error message."""
    msg = str(message or "")
    low = msg.lower()
    out = []
    if ("permission" in low or "access is denied" in low or "拒绝访问" in msg
            or "exit code 5" in low or "exit code 5" in msg):
        out.append(_act(
            "relaunch_ide_via_cua",
            "IDE 由受限工具链启动时，Run 子进程可能 Permission denied/exit code 5 "
            "（无窗口、无输出）。请用 CUA open_app 在独立桌面会话启动 IDE，"
            "不要从 agent shell 启动；详见 probe_env.py 的 permission_probe。"))
    if ("go to file" in low or "弹窗" in msg or "popup" in low
            or "open_file" in low):
        out.append(_act(
            "open_file_cli",
            "若 Go to File 浮层枚举不到（PyCharm 2023.2.1 曾出现），改用 IDE profile 的 "
            "open_args：`python scripts/open_file.py --profile <profile.json> --method cli "
            "--project <项目> --file <文件>`（PyCharm 例：直接 pycharm64.exe <project> <file>）。"
            "若 profile 没有 open_args，由 CUA 手动打开文件后继续。"))
    if ("foreground" in low or "foreground" in msg or "聚焦" in msg
            or "focus" in low or "minimized" in low or "最小化" in msg):
        out.append(_act(
            "focus_restore",
            "先跑 `python scripts/focus_window.py --hwnd <hwnd>`（IsIconic→SW_RESTORE→"
            "AttachThreadInput→SetForegroundWindow）；CUA 看不到最小化窗口时不要连续点击。"))
    if ("未找到期望的 gui 窗口" in msg or "app window" in low
            or "没有匹配的 app" in msg or "gui window" in low):
        out.append(_act(
            "check_run_panel",
            "看 IDE 的 Run/输出面板：若 exit code 5/Permission denied，按权限链处理；"
            "若正常退出但没有窗口，确认 app-title 是否匹配真实窗口标题，"
            "或加 --wait-new-window。"))
        out.append(_act(
            "restore_and_list_windows",
            "运行 focus_window.py --list 查看实际窗口状态；最小化/不可见时先恢复，"
            "不要把 CUA 看不见当作窗口不存在。"))
    if ("coverage" in low or "content_coverage" in low or "黑边" in msg
            or "capture_warning" in low or "dpi" in low):
        out.append(_act(
            "recapture_dpi",
            "疑似 DPI 虚拟化/局部黑边：确认目标窗口可见、未被遮挡；"
            "重新 run_and_capture（capture_window 已自动回退屏幕抓取）；"
            "不要手工裁掉黑边冒充完整窗口。"))
    if ("unchanged" in low or "sha" in low or "未生效" in msg
            or "交互" in msg):
        out.append(_act(
            "verify_interaction",
            "截图 SHA 与上一状态相同：交互可能未生效。先做单字符/单次点击对照并立即截图；"
            "键盘到不了 Tk Entry 时改用鼠标 click（button_map 坐标按物理像素/窗口 rect 校准）；"
            "不要连发整串输入后才发现失败。"))
    if ("visual_review" in low or "interactions" in low or "cleanup" in low
            or "exit_code" in low or "exit_code_observed" in low):
        out.append(_act(
            "fill_human_fields",
            "从真实截图/IDE 输出面板补 run.json：exit_code+exit_code_observed、"
            "interactions（pass/actual/evidence）、visual_review（reviewed/code_visible/"
            "gui_visible）、cleanup；全部实测后才能 true，不能猜或编造。"))
    if ("evidence" in low or "completion-check" in low or "media" in low):
        out.append(_act(
            "check_evidence_bundle",
            "核对 evidence index 的 slot/part_id/composite SHA、raw_ide/raw_app、"
            "exit_code/observed、interactions、visual_review、cleanup 与 source_files；"
            "并把 index 交给报告 `completion-check --evidence`。"))
    if not out:
        out.append(_act(
            "inspect_state",
            "查看当前窗口/证据目录与对应脚本的 --help；先确认状态再重试，不要盲目重复同一动作。"))
    out.append(_act(
        "view_windows",
        "可运行 `python scripts/focus_window.py --list` 或 CUA getWindows() 获取当前窗口状态。",
        script=str(SCRIPTS / "focus_window.py")))
    return out


def actions_for_capture_count(missing_roles=None):
    return [_act(
        "check_gui_capture",
        "GUI 证据需要 raw_ide（代码+IDE 输出面板）与 raw_app（真实 GUI 窗口）两种 capture；"
        "当前缺：%s。请在有窗口时先完成一次 run_and_capture，再补截。" %
        ("、".join(missing_roles or []) or "?"))]
