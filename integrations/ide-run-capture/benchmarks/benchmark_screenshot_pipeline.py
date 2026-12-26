#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Synthetic benchmark for the screenshot diff/stability helpers.

This does NOT open an IDE or click a GUI.  It measures image_diff/template_match
on generated 900x700 PNGs and simulates a 3-frame wait_for_stable sequence to
compare against the old fixed 0.8s settle.  Real capture latency must be
measured on the target machine with win_ui.capture_window.
"""
import argparse
import hashlib
import json
from pathlib import Path
import shutil
import statistics
import sys
import time

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
import image_diff  # noqa: E402
import template_match  # noqa: E402


def _make_pair(workdir):
    from PIL import Image, ImageDraw
    before = Image.new("RGB", (900, 700), (246, 246, 246))
    d = ImageDraw.Draw(before)
    for i in range(30):
        d.rectangle((40 + i * 25, 80, 52 + i * 25, 210), fill=(40 + i * 4, 90, 170))
    after = before.copy()
    da = ImageDraw.Draw(after)
    da.rectangle((420, 500, 500, 550), fill=(20, 160, 80))
    caret_only = before.copy()
    ImageDraw.Draw(caret_only).rectangle((410, 300, 412, 316), fill=(20, 20, 20))
    p_before = workdir / "before.png"
    p_after = workdir / "after.png"
    p_caret = workdir / "caret_only.png"
    before.save(p_before)
    after.save(p_after)
    caret_only.save(p_caret)
    tpl = workdir / "template.png"
    after.crop((400, 490, 520, 565)).save(tpl)
    return p_before, p_after, p_caret, tpl


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--iterations", type=int, default=3)
    ap.add_argument("--out")
    args = ap.parse_args(argv)
    workdir = ROOT / "benchmarks" / "_tmp"
    shutil.rmtree(workdir, ignore_errors=True)
    workdir.mkdir(parents=True, exist_ok=True)
    try:
        before, after, caret, tpl = _make_pair(workdir)
        full_times, roi_times, sha_times = [], [], []
        full = roi = None
        for _ in range(max(1, args.iterations)):
            t0 = time.perf_counter()
            sha_times.append((hashlib.sha256(before.read_bytes()).hexdigest(),
                              time.perf_counter() - t0)[1])
            t0 = time.perf_counter()
            full = image_diff.compare_files(before, after)
            full_times.append(time.perf_counter() - t0)
            t0 = time.perf_counter()
            roi = image_diff.compare_files(
                before, after, roi=[400, 490, 120, 75], diff_out=workdir / "diff.png")
            roi_times.append(time.perf_counter() - t0)
        caret_diff = image_diff.compare_files(
            before, caret, max_diff_pixels=80, max_diff_ratio=0.001)
        # Simulated capture: one changing frame then two identical frames.
        frames = [before, after, after]
        i = {"n": 0}

        def capture(_):
            path = frames[min(i["n"], len(frames) - 1)]
            i["n"] += 1
            return str(path)

        t0 = time.perf_counter()
        stable = image_diff.wait_for_stable(
            capture, timeout=2.0, interval=0.01, threshold=0.1,
            max_diff_pixels=120, max_diff_ratio=0.0015)
        stable_wall = (time.perf_counter() - t0) * 1000
        # Template match timing (3 runs).
        tt = []
        for _ in range(max(1, args.iterations)):
            t0 = time.perf_counter()
            m = template_match.match(after, tpl, threshold=0.8)
            tt.append((time.perf_counter() - t0) * 1000)
        result = {
            "synthetic_only": True,
            "real_gui_benchmark": False,
            "note": "合成图基准；非真实 IDE/窗口截图。真实耗时需目标机 win_ui.capture_window 测量。",
            "image_size": [900, 700],
            "iterations": max(1, args.iterations),
            "sha256_read_ms_median": round(statistics.median(sha_times) * 1000, 2),
            "image_diff_full_ms_median": round(statistics.median(full_times) * 1000, 2),
            "image_diff_roi_ms_median": round(statistics.median(roi_times) * 1000, 2),
            "full_changed_pixels": full.get("changed_pixels"),
            "roi_changed_pixels": roi.get("changed_pixels"),
            "roi_bbox": roi.get("bbox"),
            "caret_only_tolerated": not caret_diff.get("changed"),
            "caret_only_changed_pixels": caret_diff.get("changed_pixels"),
            "stable_sim": {k: stable.get(k) for k in
                           ("stable", "frames", "elapsed_ms", "timeout")},
            "stable_wall_ms_including_sleep": round(stable_wall, 2),
            "old_fixed_settle_ms": 800,
            "template_score": round(m.get("score"), 6),
            "template_ms_median": round(statistics.median(tt), 2),
            "template_center": m.get("center"),
        }
        text = json.dumps(result, ensure_ascii=False, indent=2)
        print(text)
        if args.out:
            out = Path(args.out)
            out.parent.mkdir(parents=True, exist_ok=True)
            out.write_text(text + "\n", encoding="utf-8")
    finally:
        shutil.rmtree(workdir, ignore_errors=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
