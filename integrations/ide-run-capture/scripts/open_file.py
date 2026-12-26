#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Open a specific file in a running IDE (or launch a dedicated project).

Default keyboard sequence (PyCharm 2026.2.1 verified; other IDEs use --profile):
  Ctrl+Shift+N → wait for a separate Go-to-File popup → paste filename →
  Down → Enter → verify the main window title contains the filename.

Safety: if no popup window takes foreground after Ctrl+Shift+N, this script
ABORTS without typing, so text cannot accidentally be pasted into the editor.
"""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parent))
import win_ui  # noqa: E402
import ide_profile  # noqa: E402


def _area(w):
    return max(1, w.get("width", 0)) * max(1, w.get("height", 0))


def locate_ide(ide_title=None, project=None):
    """Find the main IDE window by explicit title fragment or project folder name."""
    term = ide_title
    if not term and project:
        term = Path(project).name
    if not term:
        raise ValueError("需要 --ide-title 或 --project 才能定位 IDE 主窗口")
    wins = [w for w in win_ui.list_windows() if term.lower() in w["title"].lower()]
    if not wins:
        raise LookupError(
            "没有标题包含 %r 的可见窗口；请先打开项目，或加 --launch 让脚本启动专用项目" % term)
    return max(wins, key=_area)


def launch_project(ide_exe, project, term=None, timeout=60.0):
    """Launch the IDE with a specific project directory and wait for its window."""
    if not ide_exe or not Path(ide_exe).is_file():
        raise FileNotFoundError("找不到 IDE 可执行文件；请传 --ide-exe")
    project = str(Path(project).resolve())
    if not Path(project).is_dir():
        raise FileNotFoundError("项目目录不存在：%s" % project)
    term = term or Path(project).name
    proc = subprocess.Popen([str(ide_exe), project], cwd=project,
                            env=ide_profile.launch_env())
    wins = win_ui.wait_for_window(term, timeout=timeout)
    if not wins:
        raise RuntimeError(
            "已启动进程 pid=%s，但 %.0fs 内没有出现标题包含 %r 的 IDE 窗口。"
            "请检查是否有 Trust 对话框、启动残留或改用 Agent 手动打开专用项目。" %
            (proc.pid, timeout, term))
    return {"pid": proc.pid, "windows": wins}


def open_file_via_cli(ide_exe, project, filename, timeout=25.0,
                      open_args=None, profile=None):
    """Open project+file directly using profile.open_args (PyCharm example:
    ``pycharm64.exe <project> <file>``).

    Verified faster on PyCharm Community 2023.2.1 where Go-to-File overlay
    detection is unreliable.  It also works with an already-running instance
    (JetBrains forwards the command to the existing instance).
    """
    if not ide_exe or not Path(ide_exe).is_file():
        raise FileNotFoundError("找不到 IDE 可执行文件；请传 --ide-exe")
    project_path = Path(project).resolve()
    if not project_path.is_dir():
        raise FileNotFoundError("项目目录不存在：%s" % project)
    file_path = project_path / filename
    if not file_path.is_file():
        raise FileNotFoundError("目标文件不存在：%s" % file_path)
    if profile is not None:
        command = ide_profile.build_open_command(profile, ide_exe, project_path,
                                                 file_path)
    elif open_args is not None:
        command = [str(ide_exe)] + [
            ide_profile.expand(a, project_path, file_path) for a in open_args]
    else:
        command = [str(ide_exe), str(project_path), str(file_path)]
    proc = subprocess.Popen(command, cwd=str(project_path),
                            env=ide_profile.launch_env())
    opened = win_ui.wait_for_condition(
        lambda: next((w for w in win_ui.find_windows(filename)), None), timeout=timeout)
    if not opened:
        raise RuntimeError(
            "已用命令行打开项目+文件（pid=%s），但 %.0fs 内主窗口标题没有出现 %r。"
            "请查看 IDE 是否被 Trust 对话框/已有实例/权限问题阻塞。" %
            (proc.pid, timeout, filename))
    return {
        "opened": True, "file": filename, "method": "cli",
        "title_after": opened.get("title"),
        "ide": {k: opened.get(k) for k in ("hwnd", "title", "pid", "rect")},
        "ide_exe": str(ide_exe),
    }


def _default_ide_exe():
    env_py = os.environ.get("PYCHARM_EXE")
    if env_py:
        return env_py
    try:
        from probe_env import _ide_candidates
        for candidate in _ide_candidates():
            if Path(candidate).is_file():
                return str(candidate)
    except Exception:
        pass
    return None


def open_file_via_goto(ide_window, filename, popup_timeout=4.0,
                       open_timeout=12.0, down_presses=1):
    """Open ``filename`` via the IDE's Go-to-File shortcut (PyCharm specific)."""
    ide_hwnd = int(ide_window["hwnd"])
    before_title = ide_window.get("title", "")
    if not win_ui.focus_window(ide_hwnd):
        raise RuntimeError("无法把 PyCharm 切到前台（可能被锁屏/权限不同）；未发送任何按键")
    time.sleep(0.35)
    win_ui.send_hotkey(["ctrl", "shift", "n"])
    # The Go-to-File popup is a SEPARATE top-level window in this PyCharm.
    # Wait for foreground to leave the main window before typing anything.
    popup_hwnd = win_ui.wait_foreground_change(ide_hwnd, timeout=popup_timeout)
    if not popup_hwnd:
        raise RuntimeError(
            "Ctrl+Shift+N 后没有出现独立 Go to File 弹窗（前台仍在主窗口）；"
            "已停止，未粘贴文件名，避免误写入代码编辑器。请先看窗口截图/焦点后重试。")
    win_ui.set_clipboard_text(filename)
    win_ui.send_hotkey(["ctrl", "v"])
    time.sleep(1.0)
    for _ in range(max(0, int(down_presses))):
        win_ui.send_hotkey(["down"])
        time.sleep(0.12)
    win_ui.send_hotkey(["enter"])
    time.sleep(1.0)

    def _opened():
        wins = win_ui.find_windows(filename)
        return wins[0] if wins else None

    opened = win_ui.wait_for_condition(_opened, timeout=open_timeout)
    after_title = opened["title"] if opened else (
        win_ui.get_window(ide_hwnd) or {}).get("title", "")
    if not opened and filename not in after_title:
        raise RuntimeError(
            "已执行打开动作，但主窗口标题未包含 %r（当前：%r）。"
            "请查看当前窗口截图再决定下一步，不要直接继续运行。" %
            (filename, after_title))
    return {
        "opened": True,
        "file": filename,
        "ide_hwnd": ide_hwnd,
        "popup_hwnd": int(popup_hwnd),
        "title_before": before_title,
        "title_after": after_title,
    }


def main(argv=None):
    ap = argparse.ArgumentParser(description="在 PyCharm 中通过 Ctrl+Shift+N 打开指定文件")
    ap.add_argument("--ide-title", help="PyCharm 主窗口标题片段；--project 时默认用项目目录名")
    ap.add_argument("--profile", help="IDE profile JSON（通用；任意 IDE）")
    ap.add_argument("--project", help="专用项目目录")
    ap.add_argument("--file", required=True, help="要打开的文件名（建议唯一文件名）")
    ap.add_argument("--ide-exe", help="PyCharm 可执行文件（--launch 时使用）")
    ap.add_argument("--method", choices=["auto", "cli", "goto"], default="auto",
                    help="auto=优先 pycharm64.exe <project> <file>（2023.2.1 更可靠），失败可改用 goto")
    ap.add_argument("--launch", action="store_true", help="没有项目窗口时启动该专用项目")
    ap.add_argument("--no-activate", action="store_true", help="仅查询，不发送按键")
    ap.add_argument("--list-windows", action="store_true", help="列出当前可见窗口后退出")
    ap.add_argument("--popup-timeout", type=float, default=4.0)
    ap.add_argument("--open-timeout", type=float, default=12.0)
    ap.add_argument("--down", type=int, default=1, help="Go to File 结果中按几下方向键")
    ap.add_argument("--out", help="把结果 JSON 写入文件")
    args = ap.parse_args(argv)

    if args.list_windows:
        print(json.dumps(win_ui.list_windows(), ensure_ascii=False, indent=2))
        return 0

    try:
        if args.project and not Path(args.project).is_dir():
            raise FileNotFoundError("项目目录不存在：%s" % args.project)
        profile = ide_profile.load(args.profile) if args.profile else None
        if profile:
            perr, pwar = ide_profile.validate_profile(profile)
            if perr:
                raise ValueError("IDE profile 无效：" + "；".join(perr))
        method = args.method
        exe = args.ide_exe or (profile.get("ide_exe") if profile else None) or _default_ide_exe()
        if method == "auto":
            if profile and ide_profile.open_method(profile) == "goto_file":
                method = "goto"
            else:
                method = "cli" if (args.project and exe) else "goto"
        if method == "cli":
            if args.no_activate:
                ide = (ide_profile.find_ide_window(profile, args.project, args.file,
                                                   override=args.ide_title)
                       if profile else locate_ide(args.ide_title, args.project))
                result = {"ide": {k: ide.get(k) for k in ("hwnd", "title", "pid", "rect")},
                          "file": args.file, "opened": False,
                          "no_activate": True, "method": "cli"}
            else:
                result = open_file_via_cli(
                    exe, args.project, args.file, timeout=args.open_timeout,
                    open_args=(profile.get("open_args") if profile else None),
                    profile=profile)
                result["no_activate"] = False
        else:
            try:
                if profile:
                    ide = ide_profile.find_ide_window(
                        profile, args.project, args.file,
                        override=args.ide_title)
                else:
                    ide = locate_ide(args.ide_title, args.project)
            except LookupError:
                if not args.launch:
                    raise
                ide = None
            if ide is None:
                if args.no_activate or not args.launch:
                    raise LookupError("当前没有 PyCharm 窗口；--no-activate 不启动项目")
                launched = launch_project(exe, args.project, args.ide_title)
                ide = max(launched["windows"], key=_area)
            result = {
                "ide": {k: ide.get(k) for k in ("hwnd", "title", "pid", "rect")},
                "file": args.file,
                "opened": False,
                "no_activate": bool(args.no_activate),
                "method": "goto",
            }
            if not args.no_activate:
                result.update(open_file_via_goto(
                    ide, args.file, popup_timeout=args.popup_timeout,
                    open_timeout=args.open_timeout, down_presses=args.down))
        text = json.dumps(result, ensure_ascii=False, indent=2)
        if args.out:
            Path(args.out).write_text(text + "\n", encoding="utf-8")
        print(text)
        return 0
    except Exception as exc:
        print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False,
                         indent=2), file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
