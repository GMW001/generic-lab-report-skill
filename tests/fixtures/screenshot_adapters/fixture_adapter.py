#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Deterministic fixture script adapter for the screenshot-adapter contract.

This is a **test double**, not a real capture tool: it never starts an IDE,
never touches the desktop and never reads a real screen.  It synthesises small
PNGs and a ``run.json`` manifest inside ``--out-dir`` whose *shape* satisfies
the existing ``integrations/ide-run-capture/scripts/verify.py`` gate (including
``--require-review``) for the happy path, and exposes ``fixture_mode`` switches
for failure-path tests.

Contract invocation::

    python fixture_adapter.py --request <out_dir/_adapter_request.json> \
        --out-dir <out_dir>

``fixture_mode`` / ``fixture_channel`` / ``fixture_sleep_s`` may be placed in
``request["requirement"]`` or ``request["context"]`` (requirement wins).

Modes:
  success                 write valid evidence + emit a success result (stdout)
  malformed_json          emit truncated JSON (stdout by default)
  missing_output          emit nothing and write no result (silent exit 0)
  nonzero                 write valid evidence + success result, then exit 3
  gate_fail               valid JSON/images but overlap gate metadata fails
  timeout                 sleep before doing anything (runner must kill it)
  adapter_failure         structured ok=false result (exit 0)
  invalid_result          emit a JSON array instead of an object
  missing_evidence_field  emit ok=true without the evidence object
  missing_evidence        emit ok=true pointing at run.json that was never written
  missing_image           write everything, then delete raw_app.png
  no_review               valid evidence but omit visual_review
  unsafe_path             emit ok=true with evidence paths escaping out_dir
  stale_output            emit success-shaped result reusing an existing run.json
                          without rewriting it (runner must reject stale output)

Channels (``fixture_channel``): ``stdout`` (default), ``file``
(``out_dir/result.json``), ``both``.
"""
import argparse
import datetime
import hashlib
import json
from pathlib import Path
import random
import struct
import sys
import time
import uuid
import zlib

IDE_WIDTH, IDE_HEIGHT = 480, 300
APP_WIDTH, APP_HEIGHT = 320, 220
SHOT_NAME = "calc"
FIG_NAME = "fig_calc.png"
RAW_IDE = "raw_ide.png"
RAW_APP = "raw_app.png"
RAW_OVERLAP = "raw_overlap_calc.png"
SOURCE_NAME = "fixture_source.py"
ADAPTER_SOFTWARE_VERSION = "fixture-1.0"


def _now():
    return datetime.datetime.now().astimezone().isoformat(timespec="seconds")


def _sha256_bytes(data):
    return hashlib.sha256(data).hexdigest()


def _sha256_file(path):
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _ms(start):
    return max(0, int(round((time.perf_counter() - start) * 1000)))


def _out_path(out_dir, name):
    """Resolve a fixed artifact name under out_dir; never escape out_dir."""
    path = (out_dir / name).resolve()
    try:
        path.relative_to(out_dir)
    except ValueError:
        raise RuntimeError("fixture adapter refused to write outside out_dir: %s"
                           % name)
    return path


def _write_bytes(out_dir, name, data):
    path = _out_path(out_dir, name)
    path.write_bytes(data)
    return path


def _write_text(out_dir, name, text):
    path = _out_path(out_dir, name)
    # newline="" keeps the bytes (and thus the recorded SHA-256) identical to
    # the canonical source_text on Windows too.
    with open(path, "w", encoding="utf-8", newline="") as handle:
        handle.write(text)
    return path


# ---------------------------------------------------------------------------
# stdlib-only synthetic PNG rendering (no Pillow / no desktop)
# ---------------------------------------------------------------------------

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


def _gradient_row(width, height, y, top, bottom):
    t = y / float(max(1, height - 1))
    color = bytes(int(round(top[i] + (bottom[i] - top[i]) * t))
                  for i in range(3))
    return bytearray(color * width)


def _fill(rows, x0, y0, x1, y1, color):
    x0 = max(0, int(x0))
    x1 = min(len(rows[0]) // 3, int(x1))
    y0 = max(0, int(y0))
    y1 = min(len(rows), int(y1))
    if x1 <= x0 or y1 <= y0:
        return
    strip = bytes(color) * (x1 - x0)
    for y in range(y0, y1):
        rows[y][x0 * 3:x1 * 3] = strip


def _draw_app_panel(rows, x0, y0, x1, y1):
    """Draw a simple calculator-looking window panel into mutable RGB rows."""
    _fill(rows, x0, y0, x1, y1, (214, 222, 229))
    _fill(rows, x0, y0, x1, y0 + 22, (48, 91, 138))
    _fill(rows, x0 + 8, y0 + 6, x0 + 95, y0 + 16, (232, 240, 247))
    _fill(rows, x1 - 24, y0 + 6, x1 - 10, y0 + 16, (240, 190, 110))
    dx0, dx1 = x0 + 14, x1 - 14
    dy0 = y0 + 32
    dy1 = dy0 + 42
    _fill(rows, dx0, dy0, dx1, dy1, (25, 43, 38))
    _fill(rows, dx0 + 9, dy0 + 10, dx1 - 46, dy0 + 31, (168, 234, 198))
    _fill(rows, dx1 - 38, dy0 + 10, dx1 - 9, dy0 + 31, (168, 234, 198))
    gap, pad = 6, 12
    kx0 = x0 + 14
    ky0 = dy1 + 14
    kw = max(12, (x1 - x0 - pad * 2 - gap * 3) // 4)
    kh = max(10, (y1 - ky0 - pad - gap * 2) // 3)
    for row in range(3):
        for col in range(4):
            bx = kx0 + col * (kw + gap)
            by = ky0 + row * (kh + gap)
            _fill(rows, bx, by, bx + kw, by + kh, (250, 250, 246))
            _fill(rows, bx + 5, by + kh // 2 - 2, bx + kw - 5,
                  by + kh // 2 + 2, (90, 101, 111))
            if row == 2 and col == 3:
                _fill(rows, bx, by, bx + kw, by + kh, (232, 158, 96))


def _render_images():
    """Return {filename: PNG bytes} for raw IDE, raw app, overlap and figure."""
    # ---- IDE-looking dark window -----------------------------------------
    rng = random.Random(1101)
    ide_rows = [_gradient_row(IDE_WIDTH, IDE_HEIGHT, y, (17, 22, 36),
                              (29, 39, 58)) for y in range(IDE_HEIGHT)]
    _fill(ide_rows, 0, 0, IDE_WIDTH, 28, (12, 16, 26))
    _fill(ide_rows, 14, 8, 74, 20, (48, 66, 104))
    _fill(ide_rows, 84, 8, 152, 20, (35, 48, 77))
    _fill(ide_rows, 0, 28, 50, IDE_HEIGHT, (20, 27, 43))
    palette = [(132, 190, 255), (203, 169, 255), (145, 222, 165),
               (242, 199, 120), (128, 203, 196), (224, 150, 150)]
    for line in range(10):
        base_y = 46 + line * 18
        _fill(ide_rows, 16, base_y, 36, base_y + 3, (66, 80, 110))
        start = 58 + rng.randrange(0, 54)
        length = rng.randrange(120, 330)
        y0 = base_y + rng.randrange(0, 3)
        _fill(ide_rows, start, y0, min(IDE_WIDTH - 18, start + length),
              y0 + 7, rng.choice(palette))
    _fill(ide_rows, 50, 226, IDE_WIDTH - 8, IDE_HEIGHT - 6, (15, 20, 31))
    _fill(ide_rows, 50, 226, IDE_WIDTH - 8, 230, (46, 60, 88))
    for index, width in enumerate((70, 125, 100)):
        y0 = 238 + index * 14
        _fill(ide_rows, 58, y0, 58 + width, y0 + 6, (198, 180, 132))
    # Incompressible noise strip guarantees the PNG is > 2 KB for verify.py.
    for y in range(IDE_HEIGHT - 26, IDE_HEIGHT):
        ide_rows[y][-120:] = rng.randbytes(120)
    ide_png = _encode_png(ide_rows, IDE_WIDTH, IDE_HEIGHT)

    # ---- standalone app window -------------------------------------------
    app_rows = [_gradient_row(APP_WIDTH, APP_HEIGHT, y, (232, 237, 241),
                              (198, 208, 217)) for y in range(APP_HEIGHT)]
    _draw_app_panel(app_rows, 6, 6, APP_WIDTH - 6, APP_HEIGHT - 6)
    app_rng = random.Random(2202)
    for y in range(APP_HEIGHT - 24, APP_HEIGHT):
        app_rows[y][-120:] = app_rng.randbytes(120)
    app_png = _encode_png(app_rows, APP_WIDTH, APP_HEIGHT)

    # ---- single-frame overlap image: IDE base + app panel on top ----------
    overlap_rows = [bytearray(row) for row in ide_rows]
    _draw_app_panel(overlap_rows, 150, 58, 410, 238)
    overlap_rng = random.Random(3303)
    for y in range(IDE_HEIGHT - 26, IDE_HEIGHT):
        overlap_rows[y][-120:] = overlap_rng.randbytes(120)
    overlap_png = _encode_png(overlap_rows, IDE_WIDTH, IDE_HEIGHT)

    images = {RAW_IDE: ide_png, RAW_APP: app_png, RAW_OVERLAP: overlap_png,
              FIG_NAME: overlap_png}
    for name, data in images.items():
        if len(data) < 2000:
            raise RuntimeError("fixture PNG %s unexpectedly small: %d bytes"
                               % (name, len(data)))
    return images


def _render_source(requirement, context):
    def _inline(value, limit=120):
        return " ".join(str(value or "").split())[:limit]

    description = _inline(requirement.get("description"))
    input_text = _inline(context.get("input_text"))
    return "\n".join([
        "# Synthetic fixture source for lab-report-skill screenshot adapter tests.",
        "# NOT a real IDE run; generated by fixture_adapter.py.",
        "# requirement: %s | slot=%s | %s" % (
            _inline(requirement.get("scene"), 60),
            _inline(requirement.get("slot"), 20),
            description),
        "# input: %s" % (input_text or "(none)"),
        "",
        "def main():",
        '    print("3 + 5 = 8")',
        "    return 0",
        "",
        "",
        'if __name__ == "__main__":',
        "    raise SystemExit(main())",
        "",
    ])


# ---------------------------------------------------------------------------
# run.json / result builders
# ---------------------------------------------------------------------------

def _overlap_metadata(overlap_fail=False):
    base = {
        "ok": True,
        "auto_verified": True,
        "single_frame": True,
        "app_above_ide": True,
        "overlap_ratio": 1.0,
        "min_ratio": 0.5,
        "obstructions": [],
        "crop": [0, 0, IDE_WIDTH, IDE_HEIGHT],
        "source_frame": RAW_OVERLAP,
        "reason": "fixture synthetic overlap metadata; not live geometry",
    }
    if overlap_fail:
        base.update({
            "ok": False,
            "auto_verified": False,
            "app_above_ide": False,
            "overlap_ratio": 0.10,
            "obstructions": [{"title": "Fixture obstruction window"}],
        })
    return base


def _build_run_manifest(request, requirement, context, images, source_sha,
                        started_at, recorded_at, mode):
    request_id = request.get("request_id") or "fixture-request"
    slot = requirement.get("slot") or "1."
    description = " ".join(str(requirement.get("description") or "").split())[:160]
    ide_sha = _sha256_bytes(images[RAW_IDE])
    app_sha = _sha256_bytes(images[RAW_APP])
    overlap_sha = _sha256_bytes(images[RAW_OVERLAP])
    fig_sha = _sha256_bytes(images[FIG_NAME])
    overlap_fail = mode == "gate_fail"
    overlap = _overlap_metadata(overlap_fail=overlap_fail)

    ide = {"hwnd": 1001, "title": "Fixture IDE - fixture_source.py",
           "pid": 1001, "rect": [0, 0, IDE_WIDTH, IDE_HEIGHT],
           "synthetic": True}
    app = {"hwnd": 1002, "title": "Fixture Calculator 3+5",
           "pid": 1002,
           "rect": [150, 58, 150 + 260, 58 + 180],
           "synthetic": True}
    captures = [
        {"role": "ide", "path": RAW_IDE, "sha256": ide_sha,
         "width": IDE_WIDTH, "height": IDE_HEIGHT,
         "bytes": len(images[RAW_IDE]), "method": "fixture-render",
         "content_coverage": 1.0},
        {"role": "app", "path": RAW_APP, "sha256": app_sha,
         "width": APP_WIDTH, "height": APP_HEIGHT,
         "bytes": len(images[RAW_APP]), "method": "fixture-render",
         "content_coverage": 1.0},
    ]
    composite = {
        "path": FIG_NAME,
        "sha256": fig_sha,
        "width": IDE_WIDTH,
        "height": IDE_HEIGHT,
        "layout": "ide_plus_gui",
        "composite": False,
        "single_frame": True,
        "overlap_confirmed": True,
        # NOTE: verify.py requires this top-level auto_verified flag in
        # addition to overlap.auto_verified; keep both for the real gate.
        "auto_verified": True,
        "overlap": overlap,
        "crop": [0, 0, IDE_WIDTH, IDE_HEIGHT],
        "source_frame": RAW_OVERLAP,
        "source_frame_sha256": overlap_sha,
        "inputs": [
            {"role": "ide", "path": RAW_IDE, "sha256": ide_sha,
             "label": "IDE 代码+运行面板（实拍）"},
            {"role": "app", "path": RAW_APP, "sha256": app_sha,
             "label": "真实 GUI 运行窗口（实拍）"},
        ],
        "shot": SHOT_NAME,
        "slot": slot,
        "note": ("fixture 合成单帧重叠测试图：IDE 底图 + 程序面板叠加；"
                 "不是真实 IDE 截图，不用于真实验收。"),
    }
    interactions = [
        {"step": "点击计算器按钮（fixture 合成）",
         "expected": "显示 3 + 5 = 8",
         "actual": "fixture 合成图显示 3 + 5 = 8（见 raw_app.png）",
         "pass": True, "evidence": RAW_APP},
        {"step": "关闭程序并读取退出结果（fixture 合成）",
         "expected": "退出码 0",
         "actual": "fixture run 记录 exit_code=0（合成数据，不是真实 IDE 面板）",
         "pass": True, "evidence": RAW_IDE},
    ]
    visual_review = {"reviewed": True, "code_visible": True,
                     "gui_visible": True, "overlap_confirmed": True,
                     "synthetic": True,
                     "note": "fixture 合成图，仅用于测试契约；不是人工审核真实截图。"}
    states = [{
        "shot_name": SHOT_NAME,
        "recorded_at": recorded_at,
        "captures": captures,
        "app": app,
        "ide": ide,
        "overlap": overlap,
        "overlap_confirmed": True,
        "composite": FIG_NAME,
    }]
    manifest = {
        "schema_version": 1,
        "tool": "screenshot-fixture-adapter/fixture_adapter.py",
        "kind": "gui",
        "layout": "ide_plus_gui",
        "run_id": "fixture-" + str(request_id)[:12],
        "shot_name": SHOT_NAME,
        "recorded_at": recorded_at,
        "fixture": True,
        "fixture_meta": {
            "request_id": request_id,
            "mode": mode,
            "slot": slot,
            "part_id": requirement.get("part_id"),
            "description": description,
        },
        "note": ("SYNTHETIC TEST DOUBLE EVIDENCE — not a real IDE/GUI capture; "
                 "never use for real report acceptance."),
        "project": context.get("project_dir"),
        "file": SOURCE_NAME,
        "ide": ide,
        "app": app,
        "run": {
            "started_at": started_at,
            "finished_at": recorded_at,
            "capture_only": False,
            "exit_code": 0,
            "exit_code_observed": True,
            "exit_code_source": "fixture-synthetic",
            "hotkey": [],
        },
        "captures": captures,
        "source_files": [{"path": SOURCE_NAME, "sha256": source_sha}],
        "composites": [composite],
        "interactions": interactions,
        "cleanup": {
            "temp_files_removed": True,
            "user_files_restored": True,
            "notes": ("fixture 只在 out_dir 写合成测试证据；未触碰真实 IDE、"
                      "真实项目或用户文件。"),
        },
        "visual_review": visual_review,
        "states": states,
        "overlap": overlap,
        "overlap_confirmed": True,
        "capture_ok": True,
        "final_verification_required": True,
    }
    if mode == "no_review":
        manifest.pop("visual_review", None)
    return manifest


def _build_success_result(request, requirement, manifest, timings,
                          software_version=ADAPTER_SOFTWARE_VERSION,
                          os_label="fixture-synthetic"):
    composite = manifest["composites"][0]
    slot = (composite.get("slot") or requirement.get("slot") or "1.")
    figure = {
        "slot": slot,
        "path": composite["path"],
        "sha256": composite["sha256"],
        "width": composite.get("width"),
        "height": composite.get("height"),
        "single_frame": composite.get("single_frame"),
        "composite": composite.get("composite"),
        "overlap_confirmed": composite.get("overlap_confirmed"),
        "overlap": composite.get("overlap"),
        "auto_verified": composite.get("auto_verified"),
        "source_frame": composite.get("source_frame"),
        "source_frame_sha256": composite.get("source_frame_sha256"),
    }
    return {
        "ok": True,
        "status": "success",
        "adapter_id": request.get("adapter_id"),
        "adapter_kind": request.get("adapter_kind") or "script",
        "software_id": requirement.get("software_id"),
        "scene": requirement.get("scene"),
        "layout": requirement.get("layout"),
        "slot": slot,
        "part_id": requirement.get("part_id"),
        "error": None,
        "error_code": None,
        "next_actions": [],
        "evidence": {"run_json": "run.json", "figures": [figure],
                     "verification": "verification.json"},
        "timings": timings,
        "software_version": software_version,
        "os": os_label,
        "dpi": None,
        "request_id": request.get("request_id"),
        "warnings": [],
    }


def _emit_text(out_dir, text, channel):
    if channel in ("file", "both"):
        _write_text(out_dir, "result.json", text)
    if channel in ("stdout", "both"):
        sys.stdout.write(text)
        sys.stdout.flush()


def _emit_result(out_dir, result, channel):
    _emit_text(out_dir,
               json.dumps(result, ensure_ascii=False, indent=2) + "\n",
               channel)


def _stale_result(request, requirement, out_dir):
    """Reuse an existing run.json to build a success-shaped result (no writes)."""
    run_path = _out_path(out_dir, "run.json")
    if not run_path.is_file():
        return None
    try:
        run = json.loads(run_path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return None
    if not isinstance(run, dict) or not run.get("composites"):
        return None
    figures = []
    for composite in run.get("composites") or []:
        if not isinstance(composite, dict) or not composite.get("path"):
            continue
        figures.append({
            "slot": composite.get("slot") or requirement.get("slot") or "1.",
            "path": composite["path"],
            "sha256": composite.get("sha256"),
            "single_frame": composite.get("single_frame"),
            "composite": composite.get("composite"),
            "overlap_confirmed": composite.get("overlap_confirmed"),
            "overlap": composite.get("overlap"),
            "source_frame": composite.get("source_frame"),
            "source_frame_sha256": composite.get("source_frame_sha256"),
        })
    if not figures:
        return None
    return {
        "ok": True,
        "status": "success",
        "adapter_id": request.get("adapter_id"),
        "adapter_kind": request.get("adapter_kind") or "script",
        "software_id": requirement.get("software_id"),
        "scene": requirement.get("scene"),
        "layout": requirement.get("layout"),
        "slot": requirement.get("slot") or "1.",
        "part_id": requirement.get("part_id"),
        "error": None,
        "error_code": None,
        "next_actions": [],
        "evidence": {"run_json": "run.json", "figures": figures,
                     "verification": "verification.json"},
        "timings": {"total_ms": 0, "stages": {"reuse_ms": 0}},
        "software_version": ADAPTER_SOFTWARE_VERSION,
        "os": "fixture-synthetic",
        "dpi": None,
        "request_id": request.get("request_id"),
        "warnings": [],
    }


def _success_shaped_result(request, requirement, evidence, timings=None):
    return {
        "ok": True,
        "status": "success",
        "adapter_id": request.get("adapter_id"),
        "adapter_kind": request.get("adapter_kind") or "script",
        "software_id": requirement.get("software_id"),
        "scene": requirement.get("scene"),
        "layout": requirement.get("layout"),
        "slot": requirement.get("slot") or "1.",
        "part_id": requirement.get("part_id"),
        "error": None,
        "error_code": None,
        "next_actions": [],
        "evidence": evidence,
        "timings": timings or {"total_ms": 0, "stages": {"emit_ms": 0}},
        "software_version": ADAPTER_SOFTWARE_VERSION,
        "os": "fixture-synthetic",
        "dpi": None,
        "request_id": request.get("request_id"),
        "warnings": [],
    }


# ---------------------------------------------------------------------------
# main
# ---------------------------------------------------------------------------

def _generate_and_emit(out_dir, request, requirement, context, mode, channel,
                       gate_variant="overlap"):
    """Write the synthetic evidence bundle, then emit the success result."""
    started = time.perf_counter()
    started_at = _now()
    source_text = _render_source(requirement, context)
    source_sha = _sha256_bytes(source_text.encode("utf-8"))
    images = _render_images()
    if mode == "gate_fail" and gate_variant == "empty_png":
        # Valid metadata but empty PNG files: the existing verify gate must
        # reject them (never treat a blank/empty image as evidence).
        images[FIG_NAME] = b""
        images[RAW_OVERLAP] = b""
    render_ms = _ms(started)

    write_started = time.perf_counter()
    for name, data in images.items():
        _write_bytes(out_dir, name, data)
    _write_text(out_dir, SOURCE_NAME, source_text)
    recorded_at = _now()
    manifest = _build_run_manifest(request, requirement, context, images,
                                   source_sha, started_at, recorded_at, mode)
    _write_text(out_dir, "run.json",
                json.dumps(manifest, ensure_ascii=False, indent=2) + "\n")
    if mode == "missing_image":
        # Simulate a missing raw capture; run.json + result still claim success.
        _out_path(out_dir, RAW_APP).unlink()
    write_ms = _ms(write_started)
    timings = {"total_ms": render_ms + write_ms,
               "stages": {"render_ms": render_ms, "write_ms": write_ms}}
    result = _build_success_result(request, requirement, manifest, timings)
    _emit_result(out_dir, result, channel)
    return result


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Synthetic fixture screenshot adapter (test double).")
    parser.add_argument("--request", required=True)
    parser.add_argument("--out-dir", required=True)
    args = parser.parse_args(argv)
    try:
        request = json.loads(Path(args.request).read_text(encoding="utf-8-sig"))
        if not isinstance(request, dict):
            raise ValueError("request top-level must be a JSON object")
    except Exception as exc:
        sys.stderr.write("fixture_adapter: bad request: %s\n" % exc)
        return 2
    requirement = request.get("requirement") \
        if isinstance(request.get("requirement"), dict) else {}
    context = request.get("context") \
        if isinstance(request.get("context"), dict) else {}
    out_dir = Path(args.out_dir).expanduser().resolve()
    out_dir.mkdir(parents=True, exist_ok=True)

    def _pick(key, default=None):
        value = requirement.get(key)
        if value is None:
            value = context.get(key)
        return default if value is None else value

    mode = str(_pick("fixture_mode", "success")).strip().lower()
    channel = str(_pick("fixture_channel", "stdout")).strip().lower()
    if channel not in ("stdout", "file", "both"):
        channel = "stdout"
    gate_variant = str(_pick("fixture_gate_fail", "overlap")).strip().lower()

    if mode == "timeout":
        sleep_s = float(_pick("fixture_sleep_s", 30.0))
        time.sleep(max(0.1, sleep_s))
        return 0

    if mode == "missing_output":
        sys.stderr.write("fixture_adapter: missing_output mode: emitting nothing\n")
        return 0

    if mode == "malformed_json":
        text = '{"ok": true, "evidence": {"run_json": "run.json", "figures": ['
        _emit_text(out_dir, text, channel)
        return 0

    if mode == "invalid_result":
        _emit_text(out_dir, '["not", "a", "result", "object"]\n', channel)
        return 0

    if mode == "missing_evidence_field":
        _emit_result(out_dir, {
            "ok": True,
            "status": "success",
            "adapter_id": request.get("adapter_id"),
            "software_id": requirement.get("software_id"),
            "scene": requirement.get("scene"),
            "layout": requirement.get("layout"),
        }, channel)
        return 0

    if mode == "adapter_failure":
        _emit_result(out_dir, {
            "ok": False,
            "status": "failed",
            "adapter_id": request.get("adapter_id"),
            "software_id": requirement.get("software_id"),
            "scene": requirement.get("scene"),
            "layout": requirement.get("layout"),
            "error_code": "fixture_refused",
            "error": "fixture adapter refused to capture (requested failure mode)",
            "next_actions": [
                {"action": "fixture_retry",
                 "hint": "改用 fixture_mode=success 重跑，或检查请求参数。"}],
            "timings": {"total_ms": 0, "stages": {"refuse_ms": 0}},
        }, channel)
        return 0

    if mode == "missing_evidence":
        result = _success_shaped_result(request, requirement, {
            "run_json": "run.json",
            "figures": [{"slot": requirement.get("slot") or "1.",
                         "path": FIG_NAME, "sha256": "0" * 64}],
            "verification": "verification.json",
        })
        _emit_result(out_dir, result, channel)
        return 0

    if mode == "unsafe_path":
        result = _success_shaped_result(request, requirement, {
            "run_json": "../outside_run.json",
            "figures": [{"slot": requirement.get("slot") or "1.",
                         "path": "../outside_fig.png",
                         "sha256": "0" * 64}],
            "verification": "verification.json",
        })
        _emit_result(out_dir, result, channel)
        return 0

    if mode == "stale_output":
        result = _stale_result(request, requirement, out_dir)
        if result is None:
            sys.stderr.write("fixture_adapter: stale_output requires an existing "
                             "run.json with composites\n")
            return 2
        _emit_result(out_dir, result, channel)
        return 0

    if mode in ("success", "nonzero", "gate_fail", "missing_image", "no_review"):
        _generate_and_emit(out_dir, request, requirement, context, mode,
                           channel, gate_variant)
        if mode == "nonzero":
            sys.stderr.write("fixture_adapter: nonzero mode: exit code 3\n")
            return 3
        return 0

    sys.stderr.write("fixture_adapter: unknown fixture_mode=%r\n" % mode)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
