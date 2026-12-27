#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Deterministic test double for ``core.codeblocks.compile_and_capture``.

This is a **fixture**, not a real capture tool.  It never launches Code::Blocks,
never compiles C++, never touches the desktop and never reads a real screen.  It
is loaded by ``core/screenshot_codeblocks_adapter.py`` through the test-only
``SCREENSHOT_CODEBLOCKS_CAPTURE`` hook (never in normal runs) and mimics the
legacy contract::

    compile_and_capture(src_dir, bin_dir, out_dir, names=None, inputs=None,
                        jobs=None, cb_dir=None, mingw_dir=None, style="compact")

Behaviour:

* writes ``<bin_dir>/<name>.exe`` (fake), ``<bin_dir>/<name>_output.txt`` and
  ``<bin_dir>/input_<name>.txt`` (when the job received standard input);
* writes ``<out_dir>/<style>_<name>.png`` — a real, valid, deterministic PNG
  that is large enough for the existing ``ide-run-capture`` verify gate;
* writes ``<out_dir>/_simulation_call.json`` recording exactly which arguments
  the adapter passed (source dir, names, inputs, jobs, cb_dir, mingw_dir,
  style, ...), so tests can assert parameter passing;
* returns ``{"compile": <legacy-style stdout>, "capture": ..., "screenshots":
  [...], "out_dir": ...}`` like the real ``compile_and_capture``.

Failure modes (read from ``SCREENSHOT_CODEBLOCKS_SIM_MODE``):

``success`` (default)
    All jobs compile, exit rc=0, screenshots written.
``compile_fail``
    Record the call, then raise ``RuntimeError`` with a legacy-looking message.
``missing_shot``
    Compile/run reports rc=0 but no PNG is written (screenshots=[]).
``rc3``
    Compile/run stdout says ``rc=3``; a PNG is still written (the adapter must
    refuse to treat it as success).
``no_rc``
    No ``=== RUN <name> (rc=N) ===`` line is emitted; a PNG is written (the
    adapter must not claim an observed exit code).

Environment: ``SCREENSHOT_CODEBLOCKS_SIM_MODE`` (above) and optional
``SCREENSHOT_CODEBLOCKS_SIM_RECORD`` (absolute path for an extra copy of the
call record; tests normally read the copy inside the capture out_dir).
"""
import hashlib
import json
import os
import random
import struct
import zlib
from pathlib import Path

MODE_ENV = "SCREENSHOT_CODEBLOCKS_SIM_MODE"
RECORD_ENV = "SCREENSHOT_CODEBLOCKS_SIM_RECORD"
RECORD_NAME = "_simulation_call.json"
STYLE_SIZES = {"compact": (960, 320), "overlap": (880, 560)}
MODES = ("success", "compile_fail", "missing_shot", "rc3", "no_rc")


def _chunk(tag, data):
    return (struct.pack(">I", len(data)) + tag + data
            + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF))


def _encode_png(rows, width, height):
    raw = b"".join(b"\x00" + bytes(row) for row in rows)
    return (b"\x89PNG\r\n\x1a\n"
            + _chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2,
                                          0, 0, 0))
            + _chunk(b"IDAT", zlib.compress(raw, 6))
            + _chunk(b"IEND", b""))


def _fill(row, x0, x1, color):
    x0 = max(0, int(x0))
    x1 = min(len(row) // 3, int(x1))
    if x1 > x0:
        row[x0 * 3:x1 * 3] = bytes(color) * (x1 - x0)


def _render_png(style, name):
    """Return deterministic PNG bytes (>2 KB) for one legacy screenshot."""
    width, height = STYLE_SIZES.get(style, (880, 420))
    seed = int(hashlib.sha256(("%s:%s" % (style, name)).encode("utf-8"))
               .hexdigest()[:16], 16)
    rng = random.Random(seed)
    rows = []
    for y in range(height):
        t = y / float(max(1, height - 1))
        if style == "overlap":
            top, bottom = (16, 21, 34), (34, 44, 62)
        else:
            top, bottom = (239, 243, 247), (214, 222, 231)
        color = bytes(int(round(top[i] + (bottom[i] - top[i]) * t))
                      for i in range(3))
        row = bytearray(color * width)
        if style == "overlap":
            # dark IDE chrome: title bar, toolbar, side project panel
            _fill(row, 0, width, (22, 28, 42)) if y < 24 else None
            _fill(row, 14, 120, (48, 68, 104)) if 8 <= y < 18 else None
            _fill(row, 0, 56, (26, 34, 51)) if y >= 24 else None
        else:
            _fill(row, 0, width, (250, 251, 253)) if y < 30 else None
            _fill(row, 20, 220, (42, 96, 156)) if 8 <= y < 18 else None
        # fake code lines / console output lines
        if 40 <= y < height - 40 and (y - 40) % 18 < 7:
            palette = [(132, 190, 255), (203, 169, 255), (145, 222, 165),
                       (242, 199, 120)]
            start = 70 + rng.randrange(0, 40)
            length = rng.randrange(80, max(90, width // 2))
            _fill(row, start, start + length, rng.choice(palette))
        if style == "overlap" and y >= 70:
            # console window floating over the right part of the IDE frame
            _fill(row, int(width * 0.44), width - 24, (18, 22, 30))
            if (y - 70) % 18 < 6:
                _fill(row, int(width * 0.44) + 16,
                      int(width * 0.44) + 16 + rng.randrange(100, 260),
                      (220, 226, 190))
        rows.append(row)
    # Incompressible strip guarantees PNG > 2 KB for verify.py.
    for y in range(max(0, height - 24), height):
        rows[y][-180:] = rng.randbytes(180)
    data = _encode_png(rows, width, height)
    if len(data) < 2200:
        raise RuntimeError("simulated PNG unexpectedly small: %d bytes"
                           % len(data))
    return data


def _write_record(out_dir, record, extra_path=None):
    text = json.dumps(record, ensure_ascii=False, indent=2) + "\n"
    (out_dir / RECORD_NAME).write_text(text, encoding="utf-8")
    if extra_path:
        target = Path(extra_path)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text, encoding="utf-8")


def compile_and_capture(src_dir, bin_dir, out_dir, names=None, inputs=None,
                        jobs=None, cb_dir=None, mingw_dir=None,
                        style="compact"):
    """Stand-in for ``core.codeblocks.compile_and_capture`` (see module docs)."""
    src_dir = Path(src_dir)
    bin_dir = Path(bin_dir)
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    bin_dir.mkdir(parents=True, exist_ok=True)
    mode = (os.environ.get(MODE_ENV) or "success").strip().lower()
    if mode not in MODES:
        mode = "success"
    extra_record = (os.environ.get(RECORD_ENV) or "").strip() or None

    names_in = list(names or [])
    if not names_in:
        for item in (jobs or []):
            names_in.append(str(item).split("=", 1)[0])
    if not names_in:
        names_in = sorted(p.stem for p in src_dir.glob("*.cpp"))

    record = {
        "tool": "simulated_capture.py (fixture test double)",
        "synthetic": True,
        "mode": mode,
        "style": style,
        "src_dir": str(src_dir),
        "bin_dir": str(bin_dir),
        "out_dir": str(out_dir),
        "names": names_in,
        "inputs": dict(inputs or {}),
        "jobs": [str(job) for job in (jobs or [])],
        "cb_dir": cb_dir,
        "mingw_dir": mingw_dir,
        "source_sha256": {},
        "screenshots": [],
    }
    for name in names_in:
        source = src_dir / (name + ".cpp")
        if not source.is_file():
            record["missing_source"] = str(source)
            _write_record(out_dir, record, extra_record)
            raise RuntimeError(
                "命令失败（退出码 1）：[MISSING] %s" % source)
        record["source_sha256"][name] = hashlib.sha256(
            source.read_bytes()).hexdigest()

    if mode == "compile_fail":
        _write_record(out_dir, record, extra_record)
        raise RuntimeError(
            "命令失败（退出码 1）：[FAIL] simulated C++ compile error for %s"
            % (names_in[0] if names_in else "<no job>"))

    compile_lines = []
    for name in names_in:
        compile_lines.append("[COMPILED] %s.exe 4096 bytes" % name)
        (bin_dir / (name + ".exe")).write_bytes(b"SIMULATED_EXE")
        input_text = (inputs or {}).get(name)
        output_text = "simulated output for %s\n3 + 5 = 8\n" % name
        (bin_dir / (name + "_output.txt")).write_text(
            output_text, encoding="utf-8")
        if input_text is not None:
            (bin_dir / ("input_" + name + ".txt")).write_text(
                str(input_text), encoding="ascii", errors="replace")
            compile_lines.append("输入：%s" % input_text)
        rc = 3 if mode == "rc3" else 0
        if mode != "no_rc":
            compile_lines.append("=== RUN %s (rc=%d) ===" % (name, rc))
        compile_lines.append("3 + 5 = 8")
        if mode != "missing_shot":
            png = _render_png(style, name)
            (out_dir / ("%s_%s.png" % (style, name))).write_bytes(png)

    screenshots = sorted(str(p) for p in out_dir.glob("*.png"))
    record["screenshots"] = screenshots
    record["outputs"] = sorted(p.name for p in bin_dir.iterdir()
                               if p.is_file())
    _write_record(out_dir, record, extra_record)
    return {
        "compile": "\n".join(compile_lines),
        "capture": "CAPTURED %d simulated screenshot(s) [%s]" % (
            len(screenshots), style),
        "screenshots": screenshots,
        "out_dir": str(out_dir),
    }


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(
        description="Fixture test double for core.codeblocks.compile_and_capture")
    parser.add_argument("--src-dir", required=True)
    parser.add_argument("--bin-dir", required=True)
    parser.add_argument("--out-dir", required=True)
    parser.add_argument("--style", choices=sorted(STYLE_SIZES), default="compact")
    parser.add_argument("names", nargs="*")
    args = parser.parse_args()
    result = compile_and_capture(args.src_dir, args.bin_dir, args.out_dir,
                                 names=args.names or None, style=args.style)
    print(json.dumps(result, ensure_ascii=False, indent=2))
