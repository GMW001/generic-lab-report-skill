# -*- coding: utf-8 -*-
"""IDE profile helpers: generic IDE adapter fields without hardcoded PyCharm.

A profile/recipe may describe any IDE:

  {
    "name": "vscode_python_gui_example",
    "ide_kind": "vscode", "ide_label": "VS Code", "verified": false,
    "ide_exe": "code.cmd",
    "open_method": "launch_args",
    "open_args": ["--reuse-window", "{file}"],
    "ide_title": ["{project_name}", "Visual Studio Code"],
    "run_hotkey": ["ctrl", "f5"],
    "wait_new_window": true,
    "app_titles": [], "button_map": {}
  }

Placeholders: {project}, {project_name}, {file}, {file_name}; legacy
``<PROJECT>`` is accepted as project name.  PyCharm recipes are simply
profiles with ide_kind=pycharm; no report code depends on the kind.
"""
import json
import os
from pathlib import Path


def launch_env(base=None):
    """Environment for launching GUI IDEs.

    Agent/DSH shells may export ``ELECTRON_RUN_AS_NODE=1`` (VS Code's own
    bin/code.cmd sets it for its CLI).  Inheriting it makes VS Code/Cursor etc.
    start as plain Node ("bad option", "Cannot find module"), so strip it for
    GUI launches.  This is generic for all Electron IDEs.
    """
    env = dict(os.environ if base is None else base)
    for key in ("ELECTRON_RUN_AS_NODE", "ELECTRON_NO_ASAR", "VSCODE_DEV"):
        env.pop(key, None)
    return env


def load(path):
    obj = json.loads(Path(path).read_text(encoding="utf-8-sig"))
    if not isinstance(obj, dict):
        raise ValueError("IDE profile 顶层必须是对象：%s" % path)
    return obj


def _context(project=None, file=None):
    project_path = Path(project).resolve() if project else None
    if file:
        fp = Path(file)
        if not fp.is_absolute() and project_path:
            fp = project_path / fp
        file_path = str(fp)
        file_name = fp.name
    else:
        file_path = file_name = ""
    return {
        "project": str(project_path) if project_path else "",
        "project_name": project_path.name if project_path else "",
        "file": file_path,
        "file_name": file_name,
    }


def expand(value, project=None, file=None):
    """Expand profile placeholders (also legacy <PROJECT>)."""
    ctx = _context(project, file)
    text = str(value or "")
    for key, val in ctx.items():
        text = text.replace("{%s}" % key, val)
    text = text.replace("<PROJECT>", ctx["project_name"])
    text = text.replace("<FILE_NAME>", ctx["file_name"])
    text = text.replace("<FILE>", ctx["file"])
    return text


def title_hints(profile, project=None, file=None, override=None):
    raw = override if override is not None else (
        profile.get("ide_title") or ["{project_name}"])
    if isinstance(raw, str):
        raw = [raw]
    hints = []
    for item in raw or []:
        hint = expand(item, project, file).strip()
        if hint and hint not in hints:
            hints.append(hint)
    if not hints and project:
        hints = [Path(project).name]
    return hints


def find_ide_window(profile, project=None, file=None, override=None):
    """Find the IDE main window using profile title hints (no PyCharm assumption)."""
    from win_ui import list_windows
    hints = title_hints(profile, project, file, override=override)
    if not hints:
        raise ValueError("profile 没有 ide_title，且无法从 project 推导窗口标题")
    wins = list_windows()
    matches = [w for w in wins
               if any(h.lower() in (w.get("title") or "").lower() for h in hints)]
    if not matches:
        raise LookupError("没有标题包含 %s 的可见窗口；IDE 可能未打开、被最小化或"
                          " profile.ide_title 与窗口标题不符" % hints)
    win = max(matches, key=lambda w: max(1, w["width"]) * max(1, w["height"]))
    win = dict(win)
    win["matched_hints"] = hints
    return win


def open_method(profile):
    return str(profile.get("open_method") or "launch_args")


def build_open_command(profile, ide_exe, project, file):
    """Build the configured project+file launch command, or None for goto/CUA."""
    method = open_method(profile)
    if method == "goto_file":
        return None
    if method != "launch_args":
        raise ValueError("profile.open_method=%r 不支持（launch_args / goto_file）" % method)
    args = profile.get("open_args")
    if args is None:
        # Backward compatibility for old PyCharm recipes; other IDE kinds must
        # declare open_args explicitly rather than silently using PyCharm args.
        if str(profile.get("ide_kind", "")).lower() == "pycharm":
            args = ["{project}", "{file}"]
        else:
            raise ValueError(
                "profile %r 缺少 open_args；请声明打开项目+文件的参数模板，"
                "例如 [\"--reuse-window\", \"{file}\"]" % profile.get("name"))
    if isinstance(args, str):
        args = [args]
    if not isinstance(args, (list, tuple)):
        raise ValueError("profile.open_args 必须是数组")
    exe = os.path.expandvars(os.path.expanduser(str(ide_exe or profile.get("ide_exe") or "")))
    if not exe:
        raise ValueError("缺少 IDE 可执行文件：ide_exe/profile.ide_exe")
    return [exe] + [expand(a, project, file) for a in args]


def validate_profile(profile):
    """Return (errors, warnings) for a profile; never assumes PyCharm fields."""
    errors, warnings = [], []
    if not isinstance(profile, dict):
        return ["profile 必须是对象"], warnings
    if not profile.get("ide_kind"):
        warnings.append("profile 未声明 ide_kind（report/evidence 不依赖它，但便于识别）")
    if not profile.get("ide_label"):
        warnings.append("profile 未声明 ide_label；next_actions 会显示为 IDE")
    if not profile.get("ide_exe"):
        warnings.append("profile 未声明 ide_exe；需在命令行 --ide-exe 提供")
    method = open_method(profile)
    if method == "launch_args" and not profile.get("open_args") \
            and str(profile.get("ide_kind", "")).lower() != "pycharm":
        errors.append("profile.open_args 缺失：非 PyCharm IDE 不能自动使用 PyCharm 参数")
    if not profile.get("run_hotkey"):
        errors.append("profile.run_hotkey 缺失（如何在该 IDE 里 Run 当前文件）")
    if not profile.get("ide_title"):
        warnings.append("profile.ide_title 缺失；默认用项目目录名匹配窗口，可能不唯一")
    if not profile.get("app_titles") and not profile.get("wait_new_window"):
        warnings.append("profile 未声明 app_titles/wait_new_window；GUI 运行后可能找不到结果窗口")
    if profile.get("verified") is not True:
        warnings.append("profile.verified 不是 true：该 IDE/版本尚未实机验收，只能 dry-run/冒烟后再用")
    return errors, warnings
