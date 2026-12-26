#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Verify an ide-run-capture evidence manifest before claiming success.

Checks the things an Agent could otherwise hand-wave:
  * real raw PNGs exist, are non-trivial, and their SHA-256 matches;
  * GUI evidence includes BOTH IDE and a distinct real app window;
  * GUI primary image is a single-frame overlap capture (IDE behind, app in
    front), auto-verified from window geometry/Z-order; legacy side-by-side
    composites are rejected for ide_plus_gui;
  * run.exit_code == 0 and was actually observed (not "process still running");
  * GUI interactions are listed, passing, and backed by existing evidence;
  * cleanup is acknowledged (temp files removed / user project restored).

It does not OCR the Run panel or judge whether GUI pixels make sense; the Agent
must read the real screenshot and fill in exit_code / interactions honestly.
"""
import argparse
import hashlib
import json
from pathlib import Path
import struct
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from next_actions import actions_for_error  # noqa: E402


def _sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def _resolve(base, value):
    if not value:
        return None
    p = Path(value)
    return p if p.is_absolute() else (base / p)


def _png_info(path):
    data = Path(path).read_bytes()
    if not data.startswith(b"\x89PNG\r\n\x1a\n") or len(data) < 24:
        raise ValueError("不是有效 PNG：%s" % path)
    if data[12:16] != b"IHDR":
        raise ValueError("PNG 缺少 IHDR：%s" % path)
    width, height = struct.unpack(">II", data[16:24])
    return {"width": int(width), "height": int(height), "bytes": len(data)}


def verify_manifest(manifest_path, strict=False, require_review=False):
    mp = Path(manifest_path)
    base = mp.parent
    errors, warnings, checks = [], [], {}
    manifest = json.loads(mp.read_text(encoding="utf-8-sig"))
    if not isinstance(manifest, dict):
        raise ValueError("manifest 顶层必须是 JSON 对象")
    kind = manifest.get("kind")
    if kind not in ("console", "gui"):
        errors.append("kind 必须是 console 或 gui，当前：%r" % kind)
        kind = "console"
    layout = manifest.get("layout")
    if kind == "gui":
        if not layout:
            warnings.append("manifest 缺少 layout；GUI 应为 ide_plus_gui")
        elif layout not in ("ide_plus_gui", "horizontal", "vertical"):
            errors.append("GUI layout=%r 不符合要求：应为 ide_plus_gui（代码+真实 GUI 同画面）" % layout)

    # ---- raw captures ---------------------------------------------------
    raw_by_role = {"ide": [], "app": []}
    all_raw_paths = set()
    raw_hashes = {}
    captures = manifest.get("captures") or []
    if not captures:
        errors.append("captures 为空：没有任何原始窗口截图")
    for i, cap in enumerate(captures):
        if not isinstance(cap, dict):
            errors.append("captures[%d] 必须是对象" % i)
            continue
        role = cap.get("role")
        if role not in raw_by_role:
            errors.append("captures[%d].role 必须是 ide/app，当前 %r" % (i, role))
            continue
        rel = cap.get("path")
        p = _resolve(base, rel)
        if not p or not p.is_file():
            errors.append("captures[%d] 文件不存在：%r" % (i, rel))
            continue
        try:
            info = _png_info(p)
        except Exception as exc:
            errors.append("captures[%d] %s" % (i, exc))
            continue
        digest = _sha256(p)
        if cap.get("sha256") and cap["sha256"].lower() != digest:
            errors.append("captures[%d] SHA-256 与 manifest 不一致：%s" % (i, rel))
        elif not cap.get("sha256"):
            warnings.append("captures[%d] manifest 未写 sha256，已按当前文件计算：%s" %
                            (i, rel))
        if info["width"] < 200 or info["height"] < 150 or info["bytes"] < 2000:
            errors.append("captures[%d] 图像过小/疑似空白：%dx%d, %d bytes" %
                          (i, info["width"], info["height"], info["bytes"]))
        coverage = cap.get("content_coverage")
        if coverage is not None and float(coverage) < 0.88:
            errors.append("captures[%d] content_coverage=%.2f：疑似 DPI 虚拟化导致的"
                          "黑边/内容只占左上角；请重抓（已自动回退屏幕抓取仍未铺满）" %
                          (i, float(coverage)))
        if cap.get("capture_warning"):
            errors.append("captures[%d] %s" % (i, cap["capture_warning"]))
        if not cap.get("method"):
            warnings.append("captures[%d] 未记录抓图方法（printwindow/screen）" % i)
        raw_by_role[role].append(p.resolve())
        all_raw_paths.add(p.resolve())
        raw_hashes[digest] = raw_hashes.get(digest, 0) + 1

    if not raw_by_role["ide"]:
        errors.append("缺少 IDE 原始截图（role=ide）")
    if kind == "gui" and not raw_by_role["app"]:
        errors.append("GUI 证据缺少真实应用窗口原始截图（role=app）")
    if kind == "gui" and raw_by_role["ide"] and raw_by_role["app"]:
        if raw_hashes and max(raw_hashes.values()) > 1:
            # The same PNG being both IDE and app evidence would be a fake reuse.
            ide_set = {_sha256(p) for p in raw_by_role["ide"]}
            app_set = {_sha256(p) for p in raw_by_role["app"]}
            if ide_set & app_set:
                errors.append("IDE 与 app 原始截图 SHA 相同：疑似同一张图冒充两块证据")
    checks["raw_captures_present"] = bool(raw_by_role["ide"]) and (
        kind != "gui" or bool(raw_by_role["app"]))

    # ---- single-frame overlap figures (legacy side-by-side rejected) -----
    composites = manifest.get("composites") or []
    composite_paths = set()
    overlap_count = 0
    overlap_shots = set()
    if kind == "gui" and not composites:
        errors.append("GUI 证据缺少单帧重叠图（ide_plus_gui 不再接受横向拼接）")
    for i, comp in enumerate(composites):
        if not isinstance(comp, dict):
            errors.append("composites[%d] 必须是对象" % i)
            continue
        p = _resolve(base, comp.get("path"))
        if not p or not p.is_file():
            errors.append("composites[%d] 文件不存在：%r" % (i, comp.get("path")))
            continue
        try:
            info = _png_info(p)
        except Exception as exc:
            errors.append("composites[%d] %s" % (i, exc))
            continue
        digest = _sha256(p)
        if comp.get("sha256") and comp["sha256"].lower() != digest:
            errors.append("composites[%d] SHA-256 不一致：%s" % (i, comp.get("path")))
        if p.resolve() in all_raw_paths:
            errors.append("composites[%d] 指向了未合成的原始截图：%s" % (i, comp.get("path")))
        is_overlap = (comp.get("single_frame") is True
                      and comp.get("composite") is False)
        if kind == "gui":
            if not is_overlap:
                errors.append(
                    "composites[%d] 是横向拼接/二次合成（single_frame=%r, composite=%r），"
                    "ide_plus_gui 只接受程序窗口叠在 IDE 上的单帧截图；"
                    "请用 gui-workflow/run_and_capture 新流程重拍，不要用 compose_evidence "
                    "把两张分拍图拼起来。" % (
                        i, comp.get("single_frame"), comp.get("composite")))
            else:
                ov = comp.get("overlap") or {}
                shot = comp.get("shot")
                if comp.get("overlap_confirmed") is not True \
                        or comp.get("auto_verified") is not True:
                    errors.append("composites[%d] 未标记 overlap_confirmed/auto_verified=true" % i)
                if ov.get("auto_verified") is not True or ov.get("ok") is not True:
                    errors.append("composites[%d] overlap 自动校验未通过：%r" %
                                  (i, ov.get("reason")))
                if ov.get("app_above_ide") is not True:
                    errors.append("composites[%d] 程序窗口不在 IDE 之上（app_above_ide!=true）" % i)
                if ov.get("obstructions"):
                    errors.append("composites[%d] 截图上仍有遮挡窗口：%s" %
                                  (i, [x.get("title") for x in ov.get("obstructions") or []]))
                ratio = float(ov.get("overlap_ratio") or 0.0)
                min_ratio = float(ov.get("min_ratio") or 0.5)
                if ratio + 1e-9 < min_ratio:
                    errors.append("composites[%d] app∩IDE 覆盖率 %.2f < %.2f" %
                                  (i, ratio, min_ratio))
                sf = _resolve(base, comp.get("source_frame"))
                if not sf or not sf.is_file():
                    errors.append("composites[%d] 缺少 source_frame（单帧原始抓取）：%r" %
                                  (i, comp.get("source_frame")))
                else:
                    sf_digest = _sha256(sf)
                    if comp.get("source_frame_sha256") \
                            and comp["source_frame_sha256"].lower() != sf_digest:
                        errors.append("composites[%d] source_frame SHA 不一致" % i)
                    if sf_digest != digest:
                        errors.append("composites[%d] 图与 source_frame 不一致："
                                      "单帧重叠图不得二次加工/拼接" % i)
                if comp.get("overlap_confirmed") is True and ov.get("ok") is True:
                    overlap_count += 1
                    if shot:
                        overlap_shots.add(shot)
        inputs = comp.get("inputs") or []
        if not inputs:
            errors.append("composites[%d] 未记录 inputs 来源" % i)
        roles = set()
        for inp in inputs:
            roles.add(inp.get("role"))
            ip = _resolve(base, inp.get("path"))
            if not ip or not ip.is_file():
                errors.append("composites[%d] 输入文件不存在：%r" % (i, inp.get("path")))
            elif inp.get("sha256") and _sha256(ip) != inp["sha256"].lower():
                errors.append("composites[%d] 输入 SHA 不匹配：%s" %
                              (i, inp.get("path")))
            label = str(inp.get("label") or "")
            if "实拍" not in label and "合成" not in label:
                warnings.append("composites[%d] 面板标签未注明实拍/合成：%r" %
                                (i, label))
        if kind == "gui" and not {"ide", "app"} <= roles:
            errors.append("GUI 合成图必须同时包含 ide 与 app 两个实拍来源")
        composite_paths.add(p.resolve())
    missing_overlap = []
    if kind == "gui":
        app_states = [st.get("shot_name") for st in (manifest.get("states") or [])
                      if any(c.get("role") == "app" for c in (st.get("captures") or []))]
        missing_overlap = [s for s in app_states if s not in overlap_shots]
        if missing_overlap:
            errors.append("以下有 app 窗口的状态缺少单帧重叠图：%s" % missing_overlap)
    checks["overlap_single_frame_confirmed"] = (
        bool(overlap_count) and not missing_overlap) if kind == "gui" else True
    checks["composites_present"] = bool(composites) if kind == "gui" else True

    # ---- run result & exit code -----------------------------------------
    run = manifest.get("run") or {}
    if run.get("capture_only"):
        errors.append("run.capture_only=true：这只是补截状态，不是一次真实运行")
    if not run.get("started_at"):
        errors.append("run.started_at 缺失，不能证明实际发起过运行")
    if run.get("exit_code") != 0:
        errors.append("run.exit_code 不是 0，或尚未填写：%r" % run.get("exit_code"))
    if not run.get("exit_code_observed"):
        errors.append("run.exit_code_observed 未确认：必须从 IDE Run 面板/真实退出结果读到 0")
    checks["exit_code_zero_and_observed"] = (
        run.get("exit_code") == 0 and bool(run.get("exit_code_observed")))

    # ---- GUI interactions ------------------------------------------------
    interactions = manifest.get("interactions") or []
    if kind == "gui" and not interactions:
        errors.append("GUI 证据缺少按钮级 interactions；不能只放一张静态图")
    passed = 0
    for i, inter in enumerate(interactions):
        if not isinstance(inter, dict):
            errors.append("interactions[%d] 必须是对象" % i)
            continue
        if not inter.get("step") or not inter.get("actual"):
            errors.append("interactions[%d] 缺少 step 或 actual" % i)
        if inter.get("pass") is not True:
            errors.append("interactions[%d] 未通过：%r" % (i, inter.get("step")))
        ev = inter.get("evidence")
        if not ev:
            errors.append("interactions[%d] 缺少 evidence 图片/日志" % i)
        else:
            ep = _resolve(base, ev)
            if not ep or not ep.is_file():
                errors.append("interactions[%d] evidence 不存在：%r" % (i, ev))
        if inter.get("pass") is True:
            passed += 1
    checks["gui_interactions_verified"] = (kind != "gui") or (
        bool(interactions) and passed == len(interactions))

    # ---- cleanup ---------------------------------------------------------
    cleanup = manifest.get("cleanup") or {}
    if cleanup.get("temp_files_removed") is not True:
        errors.append("cleanup.temp_files_removed 必须明确为 true（清理临时文件/记录）")
    if cleanup.get("user_files_restored") is not True:
        errors.append("cleanup.user_files_restored 必须明确为 true（未改用户项目或已恢复并核对）")
    checks["cleanup_acknowledged"] = (
        cleanup.get("temp_files_removed") is True
        and cleanup.get("user_files_restored") is True)

    # ---- source files (if recorded) --------------------------------------
    source_files = manifest.get("source_files") or []
    for i, src in enumerate(source_files):
        p = _resolve(base, src.get("path") if isinstance(src, dict) else src)
        if not p or not p.is_file():
            errors.append("source_files[%d] 不存在：%r" % (i, src))
            continue
        if isinstance(src, dict) and src.get("sha256") and _sha256(p) != src["sha256"].lower():
            errors.append("source_files[%d] SHA-256 不匹配：%s" % (i, src.get("path")))

    if not manifest.get("source_files"):
        warnings.append("未记录 source_files 哈希；建议把本次源码文件与 SHA-256 写进 manifest")

    if kind == "gui":
        review = manifest.get("visual_review") or {}
        review_ok = all(review.get(k) is True
                        for k in ("reviewed", "code_visible", "gui_visible",
                                  "overlap_confirmed"))
        if require_review or review:
            if not review_ok:
                errors.append("visual_review 未完成：必须看图确认 code_visible、"
                              "gui_visible、reviewed 均为 true；overlap_confirmed "
                              "由自动重叠校验写入（单帧 IDE 在底、app 在上）")
        else:
            warnings.append("未记录 visual_review（recommended: --require-review 用于最终门禁）")

    ok = not errors and not (strict and warnings)
    report = {
        "ok": ok,
        "strict": bool(strict),
        "manifest": str(mp.resolve()),
        "kind": kind,
        "checks": checks,
        "errors": errors,
        "warnings": warnings,
        "summary": {
            "raw_ide": len(raw_by_role["ide"]),
            "raw_app": len(raw_by_role["app"]),
            "composites": len(composites),
            "overlap_single_frame": overlap_count,
            "interactions": len(interactions),
        },
    }
    if errors:
        report["next_actions"] = actions_for_error("\n".join(errors))
    return report


def main(argv=None):
    ap = argparse.ArgumentParser(description="校验 ide-run-capture 证据 manifest（不 OCR、不替代人工看图）")
    ap.add_argument("--manifest", required=True)
    ap.add_argument("--strict", action="store_true", help="把 warning 也视为失败")
    ap.add_argument("--require-review", action="store_true",
                    help="要求 visual_review(reviewed/code_visible/gui_visible) 均由人/Agent 看图确认")
    ap.add_argument("--out", help="结果 JSON 写入路径")
    args = ap.parse_args(argv)
    try:
        report = verify_manifest(args.manifest, strict=args.strict,
                                 require_review=args.require_review)
        text = json.dumps(report, ensure_ascii=False, indent=2)
        if args.out:
            Path(args.out).write_text(text + "\n", encoding="utf-8")
        print(text)
        return 0 if report["ok"] else 2
    except Exception as exc:
        print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False,
                         indent=2), file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
