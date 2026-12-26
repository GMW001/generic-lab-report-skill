#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Probe the local Windows/IDE/Python/Tk environment for ide-run-capture.

This does NOT touch the UI or send input.  Run it first, then in the Agent call
``cua.getCapabilities()`` separately (a CLI script cannot read CUA capabilities).
"""
import argparse
import json
import os
from pathlib import Path
import platform
import shutil
import subprocess
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
try:
    from win_ui import IS_WINDOWS, list_windows
except Exception:
    IS_WINDOWS = os.name == "nt"

    def list_windows(title_contains=None, visible_only=True, include_empty=False):
        return []
import ide_profile  # noqa: E402


def _ide_candidates():
    seen, out = set(), []

    def add(p):
        if not p:
            return
        path = Path(p).expanduser()
        key = str(path).lower()
        if key not in seen:
            seen.add(key)
            out.append(path)

    env_ide = os.environ.get("PYCHARM_EXE") or os.environ.get("IDE_EXE")
    add(env_ide)
    for env_key in ("ProgramFiles", "ProgramFiles(x86)", "LOCALAPPDATA"):
        base = os.environ.get(env_key)
        if base:
            add(Path(base) / "JetBrains" / "PyCharm" / "bin" / "pycharm64.exe")
            add(Path(base) / "Programs" / "PyCharm" / "bin" / "pycharm64.exe")
            add(Path(base) / "Programs" / "Microsoft VS Code" / "Code.exe")
            add(Path(base) / "Microsoft VS Code" / "Code.exe")
    # Common custom install locations seen on Windows lab machines.
    import glob
    for pattern in (
        r"D:\PyCharm\*\*\bin\pycharm64.exe",
        r"C:\PyCharm\*\bin\pycharm64.exe",
        r"C:\Program Files\JetBrains\PyCharm*\bin\pycharm64.exe",
        r"C:\Program Files (x86)\JetBrains\PyCharm*\bin\pycharm64.exe",
        r"D:\Program Files\JetBrains\PyCharm*\bin\pycharm64.exe",
        r"C:\Program Files\Microsoft VS Code\Code.exe",
        r"C:\Program Files (x86)\Microsoft VS Code\Code.exe",
        r"D:\Microsoft VS Code\Code.exe",
        r"C:\Program Files\JetBrains\CLion*\bin\clion64.exe",
        r"C:\Program Files (x86)\Dev-Cpp\devcpp.exe",
        r"D:\Dev-Cpp\devcpp.exe",
    ):
        for hit in glob.glob(pattern):
            add(hit)
    return out


def _which_pycharm():
    for name in ("pycharm64", "pycharm", "pycharm64.exe", "pycharm.exe"):
        hit = shutil.which(name)
        if hit:
            return hit
    return None


def _which_other_ides():
    out = []
    for name in ("code", "code.cmd", "clion64", "clion", "devcpp", "devcpp.exe"):
        hit = shutil.which(name)
        if hit and hit not in out:
            out.append(hit)
    return out


def _probe_python(exe):
    """Return interpreter info; never opens a Tk window."""
    exe = str(exe)
    rec = {"path": exe, "exists": Path(exe).is_file(), "ok": False,
           "version": None, "tk": None, "turtle": False, "error": None}
    if not rec["exists"]:
        rec["error"] = "路径不存在"
        return rec
    code = (
        "import sys, json\n"
        "out = {'version': sys.version.split()[0]}\n"
        "try:\n"
        " import tkinter\n"
        " out['tk'] = str(tkinter.TkVersion)\n"
        "except Exception as e:\n"
        " out['tk'] = None; out['tk_error'] = str(e)\n"
        "try:\n"
        " import turtle\n"
        " out['turtle'] = True\n"
        "except Exception as e:\n"
        " out['turtle'] = False; out['turtle_error'] = str(e)\n"
        "print(json.dumps(out))\n"
    )
    try:
        proc = subprocess.run([exe, "-c", code], capture_output=True, text=True,
                              encoding="utf-8", errors="replace", timeout=20)
        if proc.returncode != 0:
            rec["error"] = (proc.stderr or proc.stdout).strip()[-500:]
            return rec
        data = json.loads(proc.stdout.strip().splitlines()[-1])
        rec.update({"version": data.get("version"), "tk": data.get("tk"),
                    "turtle": bool(data.get("turtle")), "ok": bool(data.get("tk"))})
        if data.get("tk_error"):
            rec["tk_error"] = data.get("tk_error")
    except Exception as exc:
        rec["error"] = str(exc)
    return rec


def _probe_permission(exe):
    """Run ``python -V`` from this process to expose sandbox token restrictions.

    The 2026-12-26 run showed PyCharm launched from a restricted agent shell
    getting exit code 5 with zero output; idea.log said `python.exe -V →
    Permission denied`.  A cheap -V probe here turns a 7-minute diagnosis into
    a preflight warning.
    """
    if not exe:
        return {"exe": None, "ok": False, "returncode": None,
                "permission_denied": False, "output": None}
    try:
        proc = subprocess.run([str(exe), "-V"], capture_output=True, text=True,
                              encoding="utf-8", errors="replace", timeout=15)
        output = ((proc.stderr or "") + (proc.stdout or "")).strip()[-500:]
        low = output.lower()
        denied = ("permission denied" in low or "access is denied" in low
                  or "拒绝访问" in output or "权限" in output)
        return {"exe": str(exe), "ok": proc.returncode == 0,
                "returncode": proc.returncode, "permission_denied": denied,
                "output": output}
    except Exception as exc:
        return {"exe": str(exe), "ok": False, "returncode": None,
                "permission_denied": "permission" in str(exc).lower()
                or "access" in str(exc).lower(), "output": str(exc)}


def _python_candidates(args):
    seen, out = set(), []

    def add(p):
        if not p:
            return
        try:
            p = str(Path(p).expanduser().resolve())
        except OSError:
            p = str(p)
        key = p.lower()
        if key not in seen:
            seen.add(key)
            out.append(p)

    for p in args.python or []:
        add(p)
    env_py = os.environ.get("PYCHARM_PYTHON") or os.environ.get("IDE_PYTHON")
    add(env_py)
    for name in ("python", "python3"):
        add(shutil.which(name))
    # The pre-configured interpreter on this machine; harmless if absent.
    add(r"D:\AI\Anacond\envs\pytorch\python.exe")
    add(sys.executable)
    return out


def _project_info(path, ide_kind=None):
    if not path:
        return None
    p = Path(path)
    rec = {"path": str(p.resolve()), "exists": p.is_dir(),
           "has_idea": (p / ".idea").is_dir(), "py_files": [],
           "warnings": []}
    if not p.is_dir():
        rec["warnings"].append("项目目录不存在")
        return rec
    try:
        rec["py_files"] = sorted(str(x.relative_to(p)) for x in p.rglob("*.py")
                                  if x.is_file())[:50]
    except OSError as exc:
        rec["warnings"].append("遍历项目失败：%s" % exc)
    if not rec["has_idea"] and (ide_kind in (None, "", "pycharm")):
        rec["warnings"].append("尚无 .idea；首次用 IDE 打开项目会生成它")
    if not rec["py_files"]:
        rec["warnings"].append("项目内没有 .py 文件")
    return rec


def main(argv=None):
    ap = argparse.ArgumentParser(description="ide-run-capture 环境探测（只读）")
    ap.add_argument("--ide-exe", help="IDE 可执行文件路径；省略则按 profile/常见位置探测")
    ap.add_argument("--profile", help="IDE profile JSON（任意 IDE；PyCharm/VS Code 等）")
    ap.add_argument("--project", help="专用项目目录")
    ap.add_argument("--python", action="append", help="目标 Python 解释器（可重复）")
    ap.add_argument("--out", help="把 JSON 写入文件")
    args = ap.parse_args(argv)

    errors, warnings = [], []
    ide = {"found": False, "path": None, "candidates": [],
           "source": None, "running_windows": [], "kind": None, "label": None,
           "profile": args.profile}
    profile = None
    ide_kind = None
    if args.profile:
        try:
            profile = ide_profile.load(args.profile)
            perr, pwar = ide_profile.validate_profile(profile)
            errors.extend(perr)
            warnings.extend(pwar)
            ide["kind"] = profile.get("ide_kind")
            ide["label"] = profile.get("ide_label") or profile.get("ide_kind")
            ide_kind = ide["kind"]
        except Exception as exc:
            errors.append("IDE profile 读取失败：%s" % exc)
    profile_exe = profile.get("ide_exe") if profile else None
    if args.ide_exe:
        explicit = Path(args.ide_exe)
        if not explicit.is_file():
            errors.append("指定的 IDE 可执行文件不存在：%s" % args.ide_exe)
        else:
            ide.update({"found": True, "path": str(explicit.resolve()),
                        "candidates": [str(explicit.resolve())],
                        "source": "argument"})
    elif profile_exe:
        explicit = Path(profile_exe)
        if not explicit.is_file():
            errors.append("profile.ide_exe 不存在：%s" % profile_exe)
        else:
            ide.update({"found": True, "path": str(explicit.resolve()),
                        "candidates": [str(explicit.resolve())],
                        "source": "profile"})
    else:
        candidates = _ide_candidates()
        which = _which_pycharm()
        if which and Path(which) not in candidates:
            candidates.append(Path(which))
        for hit in _which_other_ides():
            if Path(hit) not in candidates:
                candidates.append(Path(hit))
        ide["candidates"] = [str(x) for x in candidates]
        hit = next((x for x in candidates if x.is_file()), None)
        if hit:
            ide.update({"found": True, "path": str(hit.resolve()),
                        "source": "discovered"})
        else:
            warnings.append("未自动找到 IDE；请传 --ide-exe / --profile，或设置 IDE_EXE")

    try:
        if profile:
            terms = ide_profile.title_hints(profile, args.project)
        else:
            terms = ["pycharm", "visual studio code", "clion", "dev-c++", "devcpp"]
        ide_windows = [w for w in list_windows(visible_only=True)
                       if any(t.lower() in (w.get("title") or "").lower()
                              or t.lower() in (w.get("class_name") or "").lower()
                              for t in terms)]
        ide["running_windows"] = [
            {k: w[k] for k in ("hwnd", "title", "pid", "class_name", "rect")}
            for w in ide_windows
        ]
    except Exception as exc:
        warnings.append("窗口枚举失败：%s" % exc)

    pythons = [_probe_python(p) for p in _python_candidates(args)]
    tk_ok = [p for p in pythons if p["ok"]]
    if not tk_ok:
        errors.append("未找到可导入 tkinter 的 Python 解释器（Tk GUI 实拍需要它）")
    if args.python and not any(p["ok"] for p in pythons):
        errors.append("显式指定的 Python 解释器不可用")
    probe_py = (args.python[0] if args.python else
                (tk_ok[0]["path"] if tk_ok else None))
    permission_probe = _probe_permission(probe_py)
    if not permission_probe["ok"]:
        warnings.append("当前工具链启动 python -V 失败；IDE 子进程可能同样受限"
                        "（历史表现：Run exit code 5、无输出）。")

    electron_mode = os.environ.get("ELECTRON_RUN_AS_NODE") == "1"
    if electron_mode:
        warnings.append(
            "当前环境设置了 ELECTRON_RUN_AS_NODE=1：VS Code/Cursor 等 Electron IDE 若直接继承"
            "该变量会以 Node 方式启动（bad option / Cannot find module）。"
            "本 skill 的 launch_env 会在启动 IDE 时清除它；手工启动请先取消该变量。")

    project = _project_info(args.project, ide_kind=ide_kind)
    if args.project and not project["exists"]:
        errors.append("项目目录不存在：%s" % args.project)
    if project:
        warnings.extend(project.get("warnings", []))
        if not project["exists"] or not project.get("py_files"):
            errors.append("项目目录不可用或无 .py 文件")

    next_actions = []
    if not permission_probe["ok"]:
        next_actions.append({
            "action": "relaunch_ide_via_cua",
            "hint": "当前工具链启动 python 子进程失败：请用 CUA open_app 在独立桌面会话"
                    "重启 IDE，不要从受限 agent shell 启动；否则 Run 可能 exit 5 无输出。"})
    if electron_mode:
        next_actions.append({
            "action": "unset_electron_node_mode",
            "hint": "当前进程有 ELECTRON_RUN_AS_NODE=1；启动 VS Code 等 Electron IDE 前清除它，"
                    "或使用本 skill 的 open_file/gui-workflow（launch_env 已自动清理）。"})

    rec = {
        "schema_version": 1,
        "os": platform.platform(),
        "windows": IS_WINDOWS,
        "cua_note": "脚本无法读取 CUA capabilities；Agent 必须在任何 CUA 调用前执行 "
                    "cua.getCapabilities()，并遵守 systemInput/sessionLocked/键盘作用域。",
        "ide": ide,
        "python": pythons,
        "project": project,
        "errors": errors,
        "warnings": warnings,
        "ok": not errors,
        "recommended_python": (tk_ok[0]["path"] if tk_ok else None),
        "permission_probe": permission_probe,
        "electron_node_mode_detected": electron_mode,
        "next_actions": next_actions,
    }
    text = json.dumps(rec, ensure_ascii=False, indent=2)
    if args.out:
        Path(args.out).write_text(text + "\n", encoding="utf-8")
    print(text)
    return 0 if rec["ok"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
