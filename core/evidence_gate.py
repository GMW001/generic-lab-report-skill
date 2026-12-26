# -*- coding: utf-8 -*-
"""Evidence-manifest gate for screenshot/figure parts.

The legacy asset check only counts drawings.  This gate consumes the
``ide-run-capture`` evidence index and verifies semantics that matter:

* each figure slot has raw IDE + real GUI evidence + labelled composite;
* layout matches the figure policy and screenshot mode (GUI cannot pretend to
  be single_window/overlay);
* exits/interactions/reviews were actually observed;
* the final DOCX embeds the exact composite images (SHA-256), in slot order;
* optional source binding matches the appendix source text.

It deliberately does not OCR/recognise image content; code_visible/gui_visible
are explicit human/Agent review acknowledgements backed by raw captures.
"""
import hashlib
import json
from pathlib import Path
import re
import struct

from .figure_policy import audit_figure_content, has_policy, normalize_slot, policy_items
from .template_parser import inspect_template
from .structure_guard import PLACEHOLDER_RE


def _sha_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def _norm_text(text):
    return re.sub(r"\s+", "", str(text or ""))


def _resolve(base, value):
    if isinstance(value, dict):
        value = value.get("path")
    if not value:
        return None
    p = Path(str(value))
    return p if p.is_absolute() else (base / p)


def _entry(value):
    if isinstance(value, dict):
        return {"path": value.get("path"), "sha256": value.get("sha256")}
    return {"path": value, "sha256": None}


def _png_size(path):
    data = Path(path).read_bytes()
    if len(data) < 24 or data[:8] != b"\x89PNG\r\n\x1a\n":
        raise ValueError("不是有效 PNG")
    return struct.unpack(">II", data[16:24])


def _check_file(entry, base, label, errors, *, required=True, min_png=None):
    """Resolve one evidence file; return (path, computed sha) or (None, None)."""
    e = _entry(entry)
    p = _resolve(base, e["path"])
    if not p or not p.is_file():
        if required:
            errors.append("%s 文件不存在：%r" % (label, e["path"]))
        return None, None
    digest = _sha_file(p)
    if e["sha256"] and e["sha256"].lower() != digest:
        errors.append("%s SHA-256 与 evidence 不一致：%s" % (label, e["path"]))
    if min_png:
        try:
            w, h = _png_size(p)
        except Exception as exc:
            errors.append("%s 不是有效 PNG 证据（%s）：%s" % (label, exc, e["path"]))
        else:
            if w < min_png[0] or h < min_png[1]:
                errors.append("%s 尺寸过小/疑似占位图：%dx%d（至少 %dx%d）" %
                              (label, w, h, min_png[0], min_png[1]))
    return p, digest


def validate_figure_evidence(contract, parts, selected, before, after, *,
                             evidence=None, settings=None, content=None):
    """Validate figure policies + evidence index + embedded media bindings."""
    errors, warnings = [], []
    checks = {}
    details = {"policies": [], "evidence": None, "media": []}
    by_id = {p["id"]: p for p in parts}
    def _loc_key(loc):
        return json.dumps(loc or {}, sort_keys=True, ensure_ascii=False,
                          separators=(",", ":"))
    before_by = {_loc_key(r.get("locator")): r
                 for r in (before or {}).get("regions", [])}
    after_by = {_loc_key(r.get("locator")): r
                for r in (after or {}).get("regions", [])}
    selected_parts = [by_id[pid] for pid in selected if pid in by_id]
    policy_parts = [p for p in selected_parts if has_policy(p)]
    all_policy_parts = [p for p in parts if has_policy(p)]

    # Paths are provided by CLI or tests; a dict means already loaded evidence.
    evidence_data = None
    evidence_base = None
    evidence_path = None
    if evidence is not None:
        if isinstance(evidence, dict):
            evidence_data = evidence
            evidence_base = Path(".").resolve()
        else:
            evidence_path = Path(evidence)
            evidence_base = evidence_path.resolve().parent
            try:
                evidence_data = json.loads(evidence_path.read_text(encoding="utf-8-sig"))
            except Exception as exc:
                errors.append("evidence 读取失败：%s" % exc)
                evidence_data = None
    if evidence_data is not None and not isinstance(evidence_data, dict):
        errors.append("evidence 顶层必须是对象")
        evidence_data = None

    s = settings
    if isinstance(s, dict) and isinstance(s.get("settings"), dict):
        s = s["settings"]
    s = s if isinstance(s, dict) else {}
    screenshot_val = str((s.get("screenshot") or {}).get("value", "off") or "off").lower()
    screenshot_enabled = screenshot_val in ("auto", "on", "true", "yes", "1")
    screenshot_mode = str((s.get("screenshot_mode") or {}).get("value", "unset") or "unset")
    shot_targets = []
    if screenshot_enabled:
        try:
            from .assets import find_asset_targets
            shot_targets = find_asset_targets(contract, "screenshot")
        except Exception:
            shot_targets = []
    target_ids = {t.get("part_id") for t in shot_targets}

    if screenshot_enabled and shot_targets:
        for pid in target_ids:
            part = by_id.get(pid)
            if part and not has_policy(part):
                warnings.append({
                    "type": "figure_policy_missing", "part_id": pid,
                    "message": "启用了截图但该目标 part 未定义 figure_policy/参考形态；"
                               "仅按“有图”检查不算完成，请先 part-set 设置题号/图位契约"})
    checks["figure_policy_present"] = not any(
        w.get("type") == "figure_policy_missing" for w in warnings)

    if not policy_parts and evidence_data is None:
        checks["figure_evidence_valid"] = True
        checks["figure_media_matches"] = True
        return {"ok": True, "errors": errors, "warnings": warnings,
                "checks": checks, "details": details}

    # ---- per-policy shape / mode checks ---------------------------------
    for part in policy_parts:
        pid = part["id"]
        policy = part["figure_policy"]
        layout = policy.get("layout", "ide_plus_gui")
        items = policy_items(policy)
        details["policies"].append({
            "part_id": pid, "layout": layout,
            "slots": [x["slot"] for x in items],
        })
        if content is not None and pid in content:
            fig = audit_figure_content(part, content[pid])
            for msg in fig["errors"]:
                errors.append("figure_policy 形态不符（%s）：%s" % (pid, msg))
        if layout == "ide_plus_gui":
            if screenshot_mode in ("unset", "", "auto"):
                errors.append("figure_policy=%s 采用 ide_plus_gui，但 screenshot_mode 未选" % pid)
            elif screenshot_mode != "ide_plus_gui":
                errors.append(
                    "截图模式与 figure_policy 不一致（%s）：policy=ide_plus_gui，"
                    "screenshot_mode=%s。GUI 不能用 single_window/overlay 冒充；"
                    "请改用 ide_plus_gui 并采集 raw_ide+raw_app+composite。" %
                    (pid, screenshot_mode))
        elif layout == "single_window" and screenshot_mode not in ("single_window",):
            warnings.append({
                "type": "figure_layout_mode_mismatch", "part_id": pid,
                "message": "figure_policy layout=%s 与 screenshot_mode=%s 不一致" %
                           (layout, screenshot_mode)})
        if policy.get("required", True) and evidence_data is None:
            errors.append(
                "figure_policy 要求真实图证，但未提供 --evidence manifest（%s）。"
                "仅有图/视觉计数不能通过。" % pid)

    # ---- evidence index structure ---------------------------------------
    figures = []
    if evidence_data is not None:
        details["evidence"] = str(evidence_path or "<dict>")
        figures = evidence_data.get("figures") or []
        if not isinstance(figures, list) or not figures:
            errors.append("evidence.figures 必须是非空数组")
            figures = []
        cleanup = evidence_data.get("cleanup") or {}
        if cleanup.get("temp_files_removed") is not True:
            errors.append("evidence.cleanup.temp_files_removed 必须为 true")
        if cleanup.get("user_files_restored") is not True:
            errors.append("evidence.cleanup.user_files_restored 必须为 true")
        if evidence_data.get("kind") not in (None, "gui", "console"):
            errors.append("evidence.kind 非法：%r" % evidence_data.get("kind"))
        top_run = evidence_data.get("run_id")

        # Map (part_id, slot) -> figure evidence.  Single figure-policy parts
        # may omit part_id; multiple parts must name it explicitly.
        by_key = {}
        only_policy_id = policy_parts[0]["id"] if len(policy_parts) == 1 else None
        for i, fig in enumerate(figures):
            if not isinstance(fig, dict):
                errors.append("figures[%d] 必须是对象" % i)
                continue
            fig_pid = str(fig.get("part_id") or only_policy_id or "")
            if not fig_pid:
                errors.append("figures[%d] 缺少 part_id（多个图形部分时必须指定）" % i)
                continue
            slot = str(fig.get("slot") or fig.get("label") or "").strip()
            key = normalize_slot(slot)
            if not key:
                errors.append("figures[%d] 缺少 slot" % i)
                continue
            if (fig_pid, key) in by_key:
                errors.append("evidence.figures 中 slot 重复：%s/%r" % (fig_pid, slot))
                continue
            by_key[(fig_pid, key)] = fig

        # Validate against every policy part order.
        for part in policy_parts:
            pid = part["id"]
            policy = part["figure_policy"]
            layout = policy.get("layout", "ide_plus_gui")
            items = policy_items(policy)
            expected_keys = [normalize_slot(x["slot"]) for x in items]
            missing = [x["slot"] for x, k in zip(items, expected_keys)
                       if (pid, k) not in by_key]
            extra = [k for (p, k) in by_key
                     if p == pid and k not in set(expected_keys)]
            if missing:
                errors.append("evidence 缺少图位（%s）：%s" % (pid, "、".join(missing)))
            if extra:
                errors.append("evidence 含未声明的图位（%s）：%s" % (pid, "、".join(extra)))
            composite_hashes = []
            for item in items:
                key = normalize_slot(item["slot"])
                fig = by_key.get((pid, key))
                if not fig:
                    continue
                prefix = "figures[%s]" % item["slot"]
                if fig.get("layout") != layout:
                    errors.append("%s layout=%r 与 figure_policy.layout=%r 不一致" %
                                  (prefix, fig.get("layout"), layout))
                if top_run and fig.get("run_id") and fig.get("run_id") != top_run:
                    errors.append("%s run_id 与顶层不一致" % prefix)
                comp_path, comp_sha = _check_file(
                    fig.get("composite"), evidence_base,
                    prefix + ".composite", errors, min_png=(200, 150))
                if comp_sha:
                    composite_hashes.append(comp_sha)
                # Raw evidence requirements by layout.
                if layout == "ide_plus_gui":
                    _check_file(fig.get("raw_ide"), evidence_base,
                                prefix + ".raw_ide", errors, min_png=(200, 150))
                    _check_file(fig.get("raw_app"), evidence_base,
                                prefix + ".raw_app", errors, min_png=(200, 150))
                    if fig.get("single_frame") is not True or fig.get("overlap_confirmed") is not True:
                        errors.append(
                            "%s 不是单帧重叠图（single_frame/overlap_confirmed 缺失）；"
                            "ide_plus_gui 不接受横向拼接/二次合成，请用 gui-workflow "
                            "重新采集程序窗口叠在 IDE 上的单帧截图" % prefix)
                    ov = fig.get("overlap") or {}
                    if ov.get("auto_verified") is not True or ov.get("ok") is not True:
                        errors.append("%s overlap 自动校验未通过：%r" %
                                      (prefix, ov.get("reason")))
                    if ov.get("app_above_ide") is not True:
                        errors.append("%s 程序窗口不在 IDE 之上（app_above_ide!=true）" % prefix)
                    if ov.get("obstructions"):
                        errors.append("%s 截图上仍有遮挡窗口：%s" %
                                      (prefix, [x.get("title") for x in ov.get("obstructions") or []]))
                    if float(ov.get("overlap_ratio") or 0) < float(ov.get("min_ratio") or 0.5):
                        errors.append("%s app∩IDE 覆盖率不足：%.2f" %
                                      (prefix, float(ov.get("overlap_ratio") or 0)))
                elif layout in ("single_window", "overlay", "side_by_side"):
                    _check_file(fig.get("raw_ide"), evidence_base,
                                prefix + ".raw_ide", errors, min_png=(200, 150))
                    if layout in ("overlay", "side_by_side"):
                        _check_file(fig.get("raw_app"), evidence_base,
                                    prefix + ".raw_app", errors, min_png=(200, 150))
                elif layout == "existing_file":
                    # user-provided; only composite + explicit confirmation.
                    if fig.get("user_confirmed") is not True and not policy.get("user_confirmed"):
                        errors.append("%s existing_file 需要 user_confirmed=true" % prefix)
                if fig.get("exit_code") != 0:
                    errors.append("%s exit_code 不是 0（或未填写）" % prefix)
                if fig.get("exit_code_observed") is not True:
                    errors.append("%s exit_code_observed 未确认：必须读 IDE 退出码" % prefix)
                if layout in ("ide_plus_gui", "overlay", "side_by_side"):
                    inter = fig.get("interactions") or []
                    if not inter:
                        errors.append("%s GUI 图证缺少 interactions" % prefix)
                    for j, it in enumerate(inter):
                        if not isinstance(it, dict) or it.get("pass") is not True:
                            errors.append("%s interactions[%d] 未通过" % (prefix, j))
                            continue
                        ev = it.get("evidence")
                        if ev and _resolve(evidence_base, ev) and not _resolve(evidence_base, ev).is_file():
                            errors.append("%s interactions[%d].evidence 不存在：%r" %
                                          (prefix, j, ev))
                    review = fig.get("visual_review") or {}
                    for rk in ("reviewed", "code_visible", "gui_visible"):
                        if review.get(rk) is not True:
                            errors.append("%s visual_review.%s 必须由 Agent/人工看图确认 true" %
                                          (prefix, rk))
                    if layout == "ide_plus_gui" and review.get("overlap_confirmed") is not True:
                        errors.append("%s visual_review.overlap_confirmed 必须为 true"
                                      "（自动重叠校验，不允许拼接图）" % prefix)
            if composite_hashes and len(set(composite_hashes)) != len(composite_hashes):
                errors.append("evidence 中多个 slot 复用同一张 composite：禁止一图多用")
            details.setdefault("expected_hashes", {})[pid] = composite_hashes

        # ---- source binding ------------------------------------------------
        source_files = evidence_data.get("source_files") or []
        source_contents = []
        for i, sf in enumerate(source_files):
            sfp, sfsha = _check_file(sf, evidence_base, "source_files[%d]" % i, errors)
            if sfp is not None:
                try:
                    source_contents.append(sfp.read_text(encoding="utf-8-sig",
                                                         errors="replace"))
                except Exception:
                    errors.append("source_files[%d] 无法按 UTF-8 读取：%s" % (i, sf.get("path") if isinstance(sf, dict) else sf))
        for part in policy_parts:
            src_ids = (part.get("figure_policy") or {}).get("source_part_ids") or []
            if not src_ids:
                continue
            if not source_files:
                errors.append("figure_policy.source_part_ids=%s 但 evidence 没有 source_files" %
                              src_ids)
                continue
            appendix = ""
            for sid in src_ids:
                region = None
                if sid in by_id:
                    region = after_by.get(_loc_key(by_id[sid].get("locator")))
                if region is None:
                    region = next((r for r in (after or {}).get("regions", [])
                                   if r.get("id") == sid), None)
                region = region or {}
                appendix += "\n" + str(region.get("text", ""))
            norm_appendix = _norm_text(appendix)
            for i, source_text in enumerate(source_contents):
                norm_src = _norm_text(source_text)
                if len(norm_src) < 20:
                    continue
                if norm_src not in norm_appendix:
                    errors.append(
                        "附录源码与 evidence.source_files[%d] 不一致："
                        "报告中的源码不是实际运行的那一份" % i)

        all_hashes = []
        for part in policy_parts:
            all_hashes.extend(details.get("expected_hashes", {}).get(part["id"], []))
        if len(all_hashes) != len(set(all_hashes)):
            errors.append("evidence 中多个图位复用同一张 composite：禁止一图多用")

    # ---- media (DOCX) binding -------------------------------------------
    media_details = []
    for part in policy_parts:
        pid = part["id"]
        locator = part.get("locator") or {}
        # find before/after region by locator key
        key = json.dumps(locator, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
        br = before_by.get(key, {})
        ar = after_by.get(key, {})
        before_refs = br.get("media_refs") or []
        after_refs = ar.get("media_refs") or []
        before_rids = {x.get("rId") for x in before_refs}
        new_refs = [x for x in after_refs if x.get("rId") not in before_rids]
        expected_hashes = details.get("expected_hashes", {}).get(pid) or []
        if not expected_hashes:
            # no usable evidence: legacy count check handles it; record only.
            media_details.append({"part_id": pid, "new_media": len(new_refs),
                                  "expected": 0, "ok": False})
            checks["figure_media_matches"] = False
            continue
        actual_hashes = [x.get("sha256") for x in new_refs]
        ok = actual_hashes == expected_hashes
        media_details.append({"part_id": pid, "new_media": len(new_refs),
                              "expected": len(expected_hashes), "ok": ok,
                              "actual_sha256": actual_hashes,
                              "expected_sha256": expected_hashes})
        if not ok:
            errors.append("最终 docx 的图位图片与 evidence.composite 不一致（%s）："
                          "新增图 %d 张，期望 %d 张/哈希顺序不符" %
                          (pid, len(new_refs), len(expected_hashes)))
    if policy_parts:
        checks["figure_media_matches"] = all(
            m.get("ok") for m in media_details) if media_details else False
        details["media"] = media_details
    evidence_tokens = ("figure_policy", "evidence", "figures[", "raw_ide",
                       "raw_app", "composite", "source_files", "附录源码",
                       "visual_review", "exit_code", "interactions", "cleanup",
                       "overlap", "单帧重叠", "app∩IDE")
    checks["overlap_single_frame_confirmed"] = not any(
        any(tok in e for tok in ("overlap", "单帧重叠", "app∩IDE",
                                 "app_above_ide", "遮挡窗口")) for e in errors)
    checks["figure_evidence_valid"] = not any(
        any(tok in e for tok in evidence_tokens) for e in errors)
    return {"ok": not errors, "errors": errors, "warnings": warnings,
            "checks": checks, "details": details}
