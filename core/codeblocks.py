# -*- coding: utf-8 -*-
"""Thin adapter for Code::Blocks 17 compile + paired screenshot scripts.

Requires Windows, a Code::Blocks 17 install (codeblocks17.exe +
cb_console_runner.exe) and its MinGW directory. The generic core never claims
these screenshots exist without running the real tools.
"""
import os
from pathlib import Path
import subprocess
import sys

_CORE_DIR = Path(__file__).resolve().parent
_COMPILE = _CORE_DIR / "compile_codeblocks.py"
_CAPTURE = _CORE_DIR / "capture_results.py"


def _existing_dir(value):
    if not value:
        return None
    p = Path(value).expanduser()
    return p if p.is_dir() else None


def find_codeblocks_dir(explicit=None):
    candidates = []
    if explicit:
        candidates.append(explicit)
    if os.environ.get("CODEBLOCKS_DIR"):
        candidates.append(os.environ["CODEBLOCKS_DIR"])
    for base in (os.environ.get("ProgramFiles"), os.environ.get("ProgramFiles(x86)"),
                 "C:/Program Files", "C:/Program Files (x86)"):
        if base:
            candidates.append(str(Path(base) / "codeblocks17"))
            candidates.append(str(Path(base) / "CodeBlocks"))
    for candidate in candidates:
        cb = _existing_dir(candidate)
        if cb and (cb / "codeblocks17.exe").is_file() and (cb / "cb_console_runner.exe").is_file():
            return cb
    return None


def find_mingw_dir(cb_dir, explicit=None):
    for value in (explicit, os.environ.get("CODEBLOCKS_MINGW_DIR"), str(Path(cb_dir) / "MinGW")):
        p = _existing_dir(value)
        if p and (p / "bin" / "g++.exe").is_file():
            return p
    return None


def check_environment(cb_dir=None, mingw_dir=None):
    if os.name != "nt":
        return {"available": False, "missing": ["Windows"],
                "message": "Code::Blocks 自动编译/截图仅支持 Windows"}
    cb = find_codeblocks_dir(cb_dir)
    if cb is None:
        return {"available": False, "missing": ["Code::Blocks 17"],
                "message": "未找到 codeblocks17.exe 与 cb_console_runner.exe；用 --cb-dir 指定"}
    mingw = find_mingw_dir(cb, mingw_dir)
    if mingw is None:
        return {"available": False, "missing": ["MinGW"], "cb_dir": str(cb),
                "message": "未找到 MinGW（需 --mingw-dir 或 cb_dir/MinGW 下有 bin/g++.exe）"}
    return {"available": True, "cb_dir": str(cb), "mingw_dir": str(mingw)}


def _run(cmd):
    proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8",
                          errors="replace")
    if proc.returncode != 0:
        detail = (proc.stderr or proc.stdout or "").strip()
        raise RuntimeError("命令失败（退出码 %d）：%s" % (proc.returncode, detail[-1200:]))
    return proc.stdout


def compile_and_capture(src_dir, bin_dir, out_dir, names=None, inputs=None,
                        jobs=None, cb_dir=None, mingw_dir=None, style="compact"):
    """Compile real C++ sources, capture real output, then capture paired PNGs."""
    env = check_environment(cb_dir, mingw_dir)
    if not env["available"]:
        raise RuntimeError("Code::Blocks 自动截图环境不可用：%s" % env.get("message"))
    src_dir, bin_dir, out_dir = Path(src_dir), Path(bin_dir), Path(out_dir)
    if not str(src_dir).isascii():
        raise ValueError("capture_results 要求源码目录为纯 ASCII 路径：%s" % src_dir)
    if not src_dir.is_dir():
        raise FileNotFoundError("src-dir 不存在：%s" % src_dir)
    bin_dir.mkdir(parents=True, exist_ok=True)
    out_dir.mkdir(parents=True, exist_ok=True)
    compile_cmd = [sys.executable, str(_COMPILE), "--src-dir", str(src_dir),
                   "--bin-dir", str(bin_dir), "--mingw-dir", env["mingw_dir"]]
    for name, text in (inputs or {}).items():
        compile_cmd += ["--input", "%s=%s" % (name, text)]
    compile_cmd += list(names or [])
    compile_stdout = _run(compile_cmd)
    capture_cmd = [sys.executable, str(_CAPTURE), "--src-dir", str(src_dir),
                   "--bin-dir", str(bin_dir), "--out-dir", str(out_dir),
                   "--cb-dir", env["cb_dir"], "--style", style]
    for job in (jobs or []):
        capture_cmd += ["--job", str(job)]
    capture_stdout = _run(capture_cmd)
    pictures = sorted(str(p) for p in out_dir.glob("*.png"))
    return {"compile": compile_stdout.strip(), "capture": capture_stdout.strip(),
            "screenshots": pictures, "out_dir": str(out_dir)}
