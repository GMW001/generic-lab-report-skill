# -*- coding: utf-8 -*-
"""First complete-report orchestration and user-confirmation gate (ticket 05).

This wires existing pieces together; it does not create a second evidence
validator, renderer or screenshot tool:

    draft requirements -> screenshot adapters (ticket 01 contract)
      -> bundle_evidence (existing ide-run-capture)
      -> generate_report (existing pipeline)
      -> embed_figures (existing image embed)
      -> verify_render(..., evidence=...) / completion gate
      -> user reviews the real complete docx -> explicit confirmation

Only after ``confirm_first_complete_report`` succeeds may a first-learning
draft pass the first-run gate in ``accept_draft`` / ``finalize_draft``.
"""
from __future__ import annotations

import copy
import datetime
import hashlib
import json
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import time

from .assets import embed_flowchart, find_asset_targets, validate_flowchart_spec
from .image_embed import embed_figures
from .numbering import normalize_mode as normalize_numbering_mode
from .onboarding import (
    _selected_fill_part_ids_for_screenshots,
    _unresolved_screenshot_requirements,
    pending_confirmations,
)
from .pipeline import generate_report
from .screenshot_adapters import run_adapter
from .screenshot_memory import (
    find_adapter,
    mark_memory_stale,
    memory_compatibility,
    normalize_roots,
    resolve_adapter_descriptor,
    verify_candidate,
)
from .validators import verify_render

ROOT = Path(__file__).resolve().parent.parent
BUNDLE_SCRIPT = (ROOT / "integrations" / "ide-run-capture" / "scripts"
                 / "bundle_evidence.py")


def _now():
    return datetime.datetime.now().astimezone().isoformat(timespec="seconds")


def _sha(path):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for block in iter(lambda: fh.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def _fail(code, message, *, next_actions=None, **extra):
    out = {
        "ok": False, "status": "failed", "error_code": code,
        "error": str(message), "next_actions": next_actions or [],
    }
    out.update(extra)
    return out


def _norm_slot(value):
    return str(value or "").strip().rstrip("．.、") + "." if str(value or "").strip() else ""


def _heading_replace_conflicts(draft, selected):
    """Selected parts whose template section heading would be lost by 'replace'."""
    contract = draft.get("contract") or {}
    parts = {p.get("id"): p for p in (contract.get("parts") or [])}
    regions = {r.get("id"): r for r in (contract.get("regions") or [])}
    conflicts = []
    for pid in selected:
        part = parts.get(pid) or {}
        mode = str(part.get("write_mode") or "replace").strip()
        if mode != "replace":
            continue
        region = regions.get(part.get("source_region_id"))
        if region is None:
            region = next((r for r in regions.values()
                           if r.get("locator") == part.get("locator")), None)
        if not region:
            continue
        paragraphs = region.get("paragraphs") or []
        heading = str(paragraphs[0] if paragraphs else "").strip()
        label = str(part.get("label") or "").strip()
        if not heading:
            continue
        heading_like = bool(label) and (
            heading == label or heading in label or label in heading)
        if not heading_like:
            heading_like = bool(re.match(
                r"^[一二三四五六七八九十百]+[、.．]\s*\S+", heading))
        if heading_like and (len(paragraphs) >= 2 or heading == label):
            conflicts.append({
                "part_id": pid, "label": label, "heading": heading,
                "write_mode": mode,
            })
    return conflicts


def _read_json(path):
    return json.loads(Path(path).read_text(encoding="utf-8-sig"))


def _adapter_descriptor_for(requirement, memory_roots=None,
                            adapter_overrides=None, context=None):
    """Resolve a requirement's bound adapter to a run_adapter descriptor."""
    overrides = adapter_overrides or {}
    override = overrides.get(requirement.get("requirement_id"))
    if override is not None:
        if isinstance(override, str):
            entry = find_adapter(override, roots=memory_roots)
            if entry is None:
                return None, "adapter_not_found"
            return resolve_adapter_descriptor(entry), None
        return copy.deepcopy(override), None
    if requirement.get("memory_decision") not in ("reuse", "adapt", "new"):
        return None, "memory_decision_pending"
    adapter_id = requirement.get("adapter_id")
    if not adapter_id:
        return None, "adapter_not_bound"
    entry = find_adapter(adapter_id, version=requirement.get("adapter_version"),
                         roots=memory_roots)
    if entry is None:
        return None, "adapter_not_found"
    if entry.get("status") == "ported":
        return None, "adapter_ported_needs_revalidation"
    compat = memory_compatibility(entry, {**(requirement.get("params") or {}),
                                          **(context or {})})
    if entry.get("status") == "stale" or compat.get("needs_revalidation"):
        return None, "memory_stale_needs_revalidation"
    return resolve_adapter_descriptor(entry), None


def _bundle_evidence(spec, out_path):
    """Run the existing ide-run-capture bundle_evidence CLI."""
    spec = Path(spec)
    out_path = Path(out_path)
    proc = subprocess.run(
        [sys.executable, str(BUNDLE_SCRIPT), "--spec", str(spec),
         "--out", str(out_path)],
        capture_output=True, text=True, encoding="utf-8", errors="replace")
    if proc.returncode != 0:
        detail = (proc.stderr or proc.stdout or "").strip()
        try:
            payload = json.loads(detail)
            detail = "；".join(payload.get("errors") or [payload.get("error") or ""])
        except Exception:
            pass
        return None, detail or "bundle_evidence 失败（退出码 %d）" % proc.returncode
    try:
        return _read_json(out_path), None
    except Exception as exc:
        return None, "bundle_evidence 未写出可读 index：%s" % exc


def _run_requirement_adapter(requirement, adapter, *, context, run_root,
                             require_review, timeout_s=300.0):
    req_id = requirement["requirement_id"]
    req_dir = run_root / req_id
    req_dir.mkdir()
    req_payload = {
        "software_id": requirement.get("software_id"),
        "scene": requirement.get("scene"),
        "layout": requirement.get("layout"),
        "part_id": requirement.get("part_id"),
        "slot": requirement.get("slot"),
        "description": requirement.get("description") or "",
    }
    ctx = dict(requirement.get("params") or {})
    if isinstance(ctx.get("context"), dict):
        nested = dict(ctx.pop("context"))
        ctx.update(nested)
    ctx.update(context or {})
    ctx.setdefault("project_dir", str(requirement.get("params", {}).get("project_dir")
                                     or ctx.get("project_dir") or run_root))
    ctx.setdefault("source_files", [])
    ctx["output_dir"] = str(req_dir)
    ctx.setdefault("part_id", requirement.get("part_id"))
    ctx.setdefault("slot", requirement.get("slot"))
    result = run_adapter(adapter, req_payload, ctx, req_dir,
                         require_review=require_review, timeout_s=timeout_s)
    return result, req_dir


def _raw_from_run(run_json_path, run_dir, role, figures, primary_shot=None):
    """Find the most relevant raw evidence path for bundle_evidence, or None.

    Prefer the state matching the primary figure for the app, and the
    final_exit state (which shows the real exit code) for the IDE; fall back to
    the first matching capture for simple fixture runs.
    """
    try:
        run = _read_json(run_json_path)
    except Exception:
        return None
    states = run.get("states") or []
    ordered = []
    if role == "ide":
        ordered += [s for s in states if s.get("shot_name") == "final_exit"]
    if primary_shot:
        ordered += [s for s in states if s.get("shot_name") == primary_shot]
    ordered += states
    for state in ordered:
        for capture in state.get("captures") or []:
            if capture.get("role") == role and capture.get("path"):
                p = Path(capture["path"])
                return str(p if p.is_absolute() else (run_dir / p).resolve())
    for capture in run.get("captures") or []:
        if capture.get("role") == role and capture.get("path"):
            p = Path(capture["path"])
            return str(p if p.is_absolute() else (run_dir / p).resolve())
    return None


def _figure_for_requirement(requirement, adapter_result, req_dir):
    figures = (adapter_result.get("evidence") or {}).get("figures") or []
    if not figures:
        return None, "adapter_no_figures"
    run_json = (adapter_result.get("evidence") or {}).get("run_json")
    run_path = Path(run_json) if run_json else Path("")
    if run_path and not run_path.is_absolute():
        run_path = (req_dir / run_path).resolve()
    try:
        run = _read_json(run_path) if run_path.is_file() else {}
    except Exception:
        run = {}
    workflow = run.get("workflow") if isinstance(run.get("workflow"), dict) else {}
    param_primary = (requirement.get("params") or {}).get("primary_shot")
    primary = param_primary or workflow.get("primary_shot") or workflow.get("primary_figure")
    primary_name = Path(str(primary)).name if primary else ""
    primary_stem = Path(str(primary)).stem if primary else ""
    wanted = _norm_slot(requirement.get("slot"))
    chosen = None
    if primary:
        for figure in figures:
            path_name = Path(str(figure.get("path") or "")).name
            if (figure.get("shot") == primary
                    or (primary_name and path_name == primary_name)
                    or (primary_stem and Path(path_name).stem == primary_stem)):
                chosen = figure
                break
    if chosen is None:
        slot_matches = [f for f in figures
                        if _norm_slot(f.get("slot")) == wanted or not wanted]
        # Multiple states may share a slot (start → result); prefer the last
        # state when the adapter did not declare a primary shot.
        if slot_matches:
            chosen = slot_matches[-1]
        elif len(figures) == 1:
            chosen = figures[0]
    if chosen is None:
        return None, "figure_slot_mismatch"
    raw_path = chosen.get("path")
    if not raw_path:
        return None, "adapter_no_figure_path"
    p = Path(raw_path)
    fig_path = p if p.is_absolute() else (req_dir / p).resolve()
    if not fig_path.is_file():
        return None, "adapter_no_figure_file"
    return {
        "slot": requirement.get("slot") or chosen.get("slot"),
        "part_id": requirement.get("part_id"),
        "task": requirement.get("requirement_id"),
        "composite": str(fig_path),
        "run_json": str(run_path),
        "raw_ide": _raw_from_run(run_path, req_dir, "ide", figures, primary),
        "raw_app": _raw_from_run(run_path, req_dir, "app", figures, primary),
    }, None


def run_first_complete_report(draft, content, out_path, *,
                              evidence_dir=None, memory_roots=None,
                              context=None, adapter_overrides=None,
                              require_review=True, require_pending_ok=True,
                              adapter_timeout_s=300.0, flowcharts=None):
    """Generate and gate the first complete report; never records confirmation.

    On success the draft gets ``first_run_required=True`` and a pending
    ``first_report`` record pointing to the real rendered docx.  A separate
    explicit ``confirm_first_complete_report`` call is required from the user.
    """
    t0 = time.perf_counter()
    out_path = Path(out_path).expanduser().resolve()
    content = copy.deepcopy(content or {})
    selected = _selected_fill_part_ids_for_screenshots(draft)
    if not selected:
        return _fail("no_selected_parts", "用户没有选中任何要填充的部分")
    pending = pending_confirmations(draft)
    if pending and require_pending_ok:
        return _fail("pending_confirmations",
                     "还有 %d 个待确认事项，不能生成首次完整报告" % len(pending),
                     pending=[q.get("id") for q in pending],
                     next_actions=[{"action": "先回答所有待确认问题",
                                    "hint": "特别是字体/填充范围/截图记忆选择"}])
    requirements = [req for req in draft.get("screenshot_requirements", [])
                    if req.get("part_id") in selected]
    ids = [str(req.get("requirement_id") or "") for req in requirements]
    if any(not re.fullmatch(r"sr_[0-9]+", rid) for rid in ids) or len(ids) != len(set(ids)):
        return _fail("invalid_requirement_id", "截图需求 id 必须唯一，且格式为 sr_数字")
    unresolved = _unresolved_screenshot_requirements(
        {"screenshot_requirements": requirements})
    if unresolved:
        return _fail("screenshot_decision_pending",
                     "还有 %d 个截图需求未确认记忆选择" % len(unresolved),
                     requirements=[r.get("requirement_id") for r in unresolved])
    conflicts = _heading_replace_conflicts(draft, selected)
    if conflicts:
        return _fail(
            "heading_would_be_replaced",
            "选中部分的模板章节标题会被 write_mode=replace 覆盖丢失：%s。"
            "请先用 part-set 把对应部分改为 --write-mode after_first（或 sections），"
            "再重新生成首次完整报告。"
            % "；".join("%s「%s」" % (c["part_id"], c["heading"]) for c in conflicts),
            details={"conflicts": conflicts},
            next_actions=[{
                "action": "preserve_section_heading",
                "hint": "python core/cli.py part-set <draft.json> --id %s "
                        "--write-mode after_first（有多个小标题时用 sections）；"
                        "然后重跑 first-report-run" % conflicts[0]["part_id"],
            }])
    roots = normalize_roots(memory_roots) if memory_roots is not None else None
    template_path = Path((draft.get("template") or {}).get("path", ""))
    contract = draft.get("contract") or {}
    settings = copy.deepcopy(draft.get("settings") or {})
    # A partial run must leave omitted parts alone. Do not require their
    # assets, but keep the gate if an enabled asset has no known target at all.
    for kind in ("screenshot", "flowchart"):
        targets = {row["part_id"] for row in find_asset_targets(contract, kind)}
        if kind == "screenshot":
            targets.update(req.get("part_id") for req in draft.get("screenshot_requirements", []))
            targets.update(p["id"] for p in contract.get("parts", [])
                           if p.get("figure_policy"))
        if targets and targets.isdisjoint(selected):
            settings[kind] = {"value": "off"}
    if not template_path.is_file():
        return _fail("template_missing", "模板文件不存在：%s" % template_path)
    flowcharts = flowcharts or {}
    parts_by_id = {p["id"]: p for p in contract.get("parts", [])}
    for part_id, spec_path in flowcharts.items():
        part = parts_by_id.get(part_id) or {}
        if part_id not in selected or (part.get("locator") or {}).get("kind") != "table_cell":
            return _fail("invalid_flowchart_target",
                         "流程图需要已选中的 table_cell 部分：%s" % part_id)
        try:
            check = validate_flowchart_spec(_read_json(spec_path))
        except (OSError, ValueError) as exc:
            return _fail("invalid_flowchart_spec", str(exc))
        if not check["ok"]:
            return _fail("invalid_flowchart_spec", "流程图规格无效：%s" % part_id,
                         details=check)
    if (settings.get("flowchart") or {}).get("value") == "auto" and not flowcharts:
        return _fail("flowchart_spec_required",
                     "启用了流程图；请提供 --flowchart part_id=spec.json")
    evidence_dir = Path(evidence_dir).expanduser().resolve() if evidence_dir else (
        out_path.parent / "evidence")
    evidence_dir.mkdir(parents=True, exist_ok=True)
    run_root = Path(tempfile.mkdtemp(prefix="first-run-", dir=evidence_dir))
    adapter_results, figure_specs, adapter_bindings = [], [], []
    for req in requirements:
        run_context = dict(context or {})
        per_requirement = run_context.pop("by_requirement", {})
        if isinstance(per_requirement, dict):
            run_context.update(per_requirement.get(req["requirement_id"]) or {})
        adapter, why = _adapter_descriptor_for(
            req, memory_roots=roots, adapter_overrides=adapter_overrides, context=run_context)
        if adapter is None:
            return _fail(why or "adapter_not_bound",
                         "截图需求 %s 尚未绑定可运行的适配器（%s）"
                         % (req.get("requirement_id"), why),
                         requirements=[req.get("requirement_id")],
                         next_actions=[{"action": "完成首次适配或重新选择记忆",
                                        "hint": "使用 adapt/new 流程产出 candidate 适配器后再生成完整报告"}])
        result, req_dir = _run_requirement_adapter(
            req, adapter, context=run_context, run_root=run_root,
            require_review=require_review, timeout_s=adapter_timeout_s)
        adapter_results.append({"requirement_id": req.get("requirement_id"),
                                "adapter_id": adapter.get("adapter_id"),
                                "ok": bool(result.get("ok")),
                                "error_code": result.get("error_code"),
                                "error": result.get("error"),
                                "evidence": result.get("evidence"),
                                "timings": result.get("timings")})
        adapter_bindings.append({
            "requirement_id": req.get("requirement_id"),
            "adapter_id": adapter.get("adapter_id"),
            "adapter_version": adapter.get("version"),
            "decision": req.get("memory_decision"),
            "status": "success" if result.get("ok") else "failed",
            "software_version": result.get("software_version"),
            "os": result.get("os"),
            "dpi": result.get("dpi"),
            "evidence_dir": str(req_dir),
        })
        if not result.get("ok"):
            if req.get("adapter_id"):
                try:
                    previous = find_adapter(
                        req.get("adapter_id"),
                        version=req.get("adapter_version"), roots=roots)
                    if previous and previous.get("status") in ("verified", "stale"):
                        mark_memory_stale(
                            req.get("adapter_id"),
                            version=req.get("adapter_version"),
                            reasons=[{
                                "code": "last_run_failed",
                                "message": "%s: %s" % (
                                    result.get("error_code"), result.get("error")),
                            }],
                            memory_roots=roots)
                except Exception:
                    pass
            return _fail(result.get("error_code") or "adapter_failed",
                         "截图需求 %s 的适配器失败：%s" % (
                             req.get("requirement_id"), result.get("error")),
                         adapter_result=result,
                         next_actions=result.get("next_actions") or [])
        spec, why = _figure_for_requirement(req, result, req_dir)
        if spec is None:
            return _fail(why or "figure_missing",
                         "截图需求 %s 未产出可绑定的图：%s" % (
                             req.get("requirement_id"), why))
        if spec.get("slot") and _norm_slot(spec["slot"]) != _norm_slot(req.get("slot")):
            spec["slot"] = req.get("slot")
        figure_specs.append(spec)
        adapter_bindings[-1]["sample"] = spec.get("composite")
    evidence_index_path = None
    evidence_index = None
    if figure_specs:
        spec_path = run_root / "evidence_spec.json"
        source_files = []
        run_ids = []
        for fs in figure_specs:
            try:
                run = _read_json(fs["run_json"])
                if run.get("run_id"):
                    run_ids.append(run.get("run_id"))
                for sf in run.get("source_files") or []:
                    raw = sf.get("path") if isinstance(sf, dict) else sf
                    if raw:
                        p = Path(raw)
                        if not p.is_absolute():
                            p = (Path(fs["run_json"]).parent / p).resolve()
                        if p.is_file():
                            source_files.append(str(p))
            except Exception:
                pass
        bundle_spec = {
            # When one adapter run produces all figures they share its run_id;
            # the bundle's top-level run_id must match the figures' run_id.
            **({"run_id": run_ids[0]} if len(set(run_ids)) == 1 else {}),
            "source_files": sorted(set(source_files)),
            "figures": figure_specs,
        }
        spec_path.write_text(json.dumps(bundle_spec, ensure_ascii=False, indent=2),
                             encoding="utf-8")
        evidence_index_path = run_root / "evidence_index.json"
        evidence_index, why = _bundle_evidence(spec_path, evidence_index_path)
        if evidence_index is None:
            return _fail("evidence_bundle_failed",
                         "证据汇总失败：%s" % why,
                         next_actions=[{"action": "检查适配器证据",
                                        "hint": "确认 raw_ide/raw_app/单帧重叠与 visual_review 完整"}])
        # bundle_evidence copies interaction evidence paths verbatim from each
        # run.json.  Those are relative to the run directory, while the report
        # evidence gate resolves them relative to the evidence index.  Make
        # them absolute so the existing gate sees the real files.
        # bundle_evidence resolves several paths from the spec/base directory
        # instead of each run.json's directory.  Fill the automatic overlap
        # fields from the actual run composite (same bytes the bundle copied)
        # and make interaction evidence paths absolute; the existing gate still
        # performs all validation.
        for spec, fig in zip(figure_specs, evidence_index.get("figures") or []):
            run_path = Path(spec["run_json"]).resolve()
            run_dir = run_path.parent
            try:
                run = _read_json(run_path)
            except Exception:
                run = {}
            comp_path = Path(spec["composite"]).resolve()
            for rec in run.get("composites") or []:
                rec_path = Path(str(rec.get("path") or ""))
                if not rec_path.is_absolute():
                    rec_path = (run_dir / rec_path).resolve()
                if rec_path.resolve() == comp_path:
                    fig["single_frame"] = bool(rec.get("single_frame"))
                    fig["overlap_confirmed"] = bool(rec.get("overlap_confirmed"))
                    fig["overlap"] = copy.deepcopy(rec.get("overlap"))
                    if rec.get("layout"):
                        fig["layout"] = rec.get("layout")
                    break
            for interaction in fig.get("interactions") or []:
                ev = interaction.get("evidence")
                if not ev or Path(str(ev)).is_absolute():
                    continue
                candidate = (run_dir / ev).resolve()
                if candidate.is_file():
                    interaction["evidence"] = str(candidate)
        evidence_index_path.write_text(
            json.dumps(evidence_index, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8")
    # 1) render selected parts with complete content
    typography = settings.get("typography", {}).get("value")
    if not isinstance(typography, dict):
        typography = None
    numbering_raw = settings.get("numbering", {}).get("value")
    try:
        numbering = normalize_numbering_mode(numbering_raw) if numbering_raw else None
    except Exception:
        numbering = None
    out_path.parent.mkdir(parents=True, exist_ok=True)
    # This intermediate pass verifies text/structure. Assets are still pending;
    # the unchanged strict final gate below receives the real draft settings.
    generation = generate_report(
        template_path, contract, content, out_path, selected_ids=selected,
        typography=typography, numbering=numbering,
        audit=True, allow_audit_errors=False, strict=False)
    if not generation.get("ok") and generation.get("status") not in ("needs_assets", "passed"):
        return _fail("report_generation_failed",
                     "完整报告生成/校验失败：status=%s" % generation.get("status"),
                     generation=generation,
                     next_actions=[{"action": "修复内容/渲染错误后重试",
                                    "hint": "见 generation.verify.errors"}])
    # 2) embed figures for each selected part, then verify final report
    by_part = {}
    for spec in figure_specs:
        by_part.setdefault(spec["part_id"], []).append(
            {"slot": spec["slot"], "image": spec["composite"]})
    for part_id, figs in by_part.items():
        try:
            embed_figures(out_path, contract, part_id, figs, out_path=out_path)
        except Exception as exc:
            return _fail("figure_embed_failed",
                         "题目/图位 %s 嵌入真实截图失败：%s" % (part_id, exc))
    for part_id, spec_path in flowcharts.items():
        try:
            embed_flowchart(out_path, contract, part_id, spec_path)
        except (OSError, RuntimeError, ValueError) as exc:
            return _fail("flowchart_embed_failed", str(exc), part_id=part_id)
    final_verify = verify_render(
        template_path, out_path, contract, selected_ids=selected,
        settings=settings, content=content, strict=True,
        evidence=evidence_index_path)
    if not final_verify.get("ok"):
        return _fail("verification_failed",
                     "首次完整报告未通过 verify/completion 门禁",
                     verification=final_verify,
                     next_actions=[{"action": "修复门禁错误后重新生成完整报告",
                                    "hint": "；".join(final_verify.get("errors") or [])[:800]}])
    # Finalise the generation manifest too: earlier generate_report wrote
    # status=needs_assets because figures were embedded afterwards.  Leaving
    # that intermediate manifest next to a passed final report is misleading.
    manifest_path = Path(generation.get("manifest")
                         or out_path.with_name(out_path.stem + ".manifest.json"))
    try:
        final_manifest = _read_json(manifest_path) if manifest_path.is_file() else {}
        final_manifest.update({
            "status": "passed", "ok": True, "complete": True,
            "completed_at": _now(),
            "final_verification": final_verify,
            "evidence_index": str(evidence_index_path) if evidence_index_path else None,
            "selected_part_ids": selected,
            "output": str(out_path),
        })
        manifest_path.write_text(
            json.dumps(final_manifest, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8")
    except Exception:
        manifest_path = None
    report_sha = _sha(out_path)
    previous_record = draft.get("first_report") if isinstance(
        draft.get("first_report"), dict) else {}
    feedback_history = copy.deepcopy(previous_record.get("feedback") or [])
    revision = int(previous_record.get("revision") or 0)
    record = {
        "status": "pending_confirmation",
        "report_path": str(out_path),
        "report_sha256": report_sha,
        "generated_at": _now(),
        "selected_part_ids": selected,
        "requirements": [r.get("requirement_id") for r in requirements],
        "adapter_bindings": adapter_bindings,
        "evidence_index": str(evidence_index_path) if evidence_index_path else None,
        "manifest": str(manifest_path) if manifest_path else None,
        "generation_status": generation.get("status"),
        "verification_ok": True,
        "verification_checks": {
            k: v for k, v in (final_verify.get("checks") or {}).items()
            if k in ("figure_evidence_valid", "figure_media_matches",
                     "overlap_single_frame_confirmed", "screenshot_mode_valid")},
        "confirmed_at": None,
        "confirmed_by": None,
        "confirmation_note": None,
        "revision": revision,
        "feedback": feedback_history,
        "rejected_at": previous_record.get("rejected_at"),
        "rejected_by": previous_record.get("rejected_by"),
    }
    draft["first_run_required"] = True
    draft["first_report"] = record
    return {
        "ok": True, "status": "pending_confirmation",
        "report_path": str(out_path), "report_sha256": report_sha,
        "selected_part_ids": selected,
        "evidence_index": str(evidence_index_path) if evidence_index_path else None,
        "manifest": str(manifest_path) if manifest_path else None,
        "adapter_results": adapter_results,
        "generation": {k: generation.get(k) for k in
                       ("status", "ok", "complete", "pending_assets", "output", "manifest")},
        "verification": {
            "ok": final_verify.get("ok"),
            "checks": final_verify.get("checks"),
            "errors": final_verify.get("errors"),
            "warnings": final_verify.get("warnings"),
        },
        "first_report": copy.deepcopy(record),
        "timings": {"total_ms": int((time.perf_counter() - t0) * 1000)},
    }


def _first_report_record(draft):
    rec = draft.get("first_report")
    return rec if isinstance(rec, dict) else None


def confirm_first_complete_report(draft, report_path=None, confirmed_by=None,
                                  note=None, memory_roots=None,
                                  promote_adapters=True):
    """Record the user's explicit confirmation of the real complete report."""
    rec = _first_report_record(draft)
    if not rec or rec.get("status") != "pending_confirmation":
        raise ValueError("没有待用户确认的首次完整报告；请先运行 first-report-run")
    by = str(confirmed_by or "").strip()
    if not by:
        raise ValueError("必须记录确认人（confirmed_by），不能由 Agent 自行确认")
    path = Path(report_path or rec.get("report_path") or "").expanduser()
    if not path.is_file():
        raise FileNotFoundError("首次完整报告不存在：%s" % path)
    actual_sha = _sha(path)
    expected_sha = rec.get("report_sha256")
    if not expected_sha or actual_sha != expected_sha:
        raise ValueError("报告 SHA 与已生成待确认版本不一致，需重新生成并让用户查看")
    promotions = []
    promotion_errors = []
    if promote_adapters:
        roots = normalize_roots(memory_roots) if memory_roots is not None else None
        for binding in rec.get("adapter_bindings") or []:
            adapter_id = binding.get("adapter_id")
            if not adapter_id or binding.get("status") != "success":
                continue
            version = binding.get("adapter_version")
            entry = find_adapter(adapter_id, version=version, roots=roots)
            row = {"adapter_id": adapter_id, "version": version,
                   "requirement_id": binding.get("requirement_id")}
            if entry is None:
                row["result"] = "no_memory_entry"
                promotions.append(row)
                continue
            if entry.get("status") == "verified":
                row["result"] = "already_verified"
                promotions.append(row)
                continue
            if entry.get("status") != "candidate":
                row["result"] = "skipped_status_%s" % entry.get("status")
                promotions.append(row)
                continue
            verified_on = {k: binding.get(k) for k in
                           ("software_version", "os", "dpi")
                           if binding.get(k) is not None}
            samples = [binding["sample"]] if binding.get("sample") else []
            try:
                updated = verify_candidate(
                    adapter_id, version=version, memory_roots=roots,
                    verified_by=by, report_sha=actual_sha,
                    report_path=str(path), evidence_index=rec.get("evidence_index"),
                    verified_on=verified_on or None,
                    sample_paths=samples or None,
                    note="first complete report confirmed")
            except Exception as exc:
                promotion_errors.append("%s@%s: %s" % (adapter_id, version, exc))
                row["result"] = "error"
                row["error"] = str(exc)
                promotions.append(row)
                continue
            row["result"] = "promoted_verified"
            row["verified_at"] = updated.get("verified_at")
            promotions.append(row)
        rec["promotions"] = promotions
        if promotion_errors:
            draft["first_report"] = rec
            raise ValueError("适配器升级为 verified 失败：%s"
                             % "；".join(promotion_errors))
        publish_candidates = [
            {"adapter_id": p.get("adapter_id"), "version": p.get("version")}
            for p in promotions if p.get("result") == "promoted_verified"]
        if publish_candidates:
            rec["shared_publish_prompt"] = {
                "needs_user_confirmation": True,
                "candidates": publish_candidates,
                "question": "首次完整报告已确认；是否把这些已验证适配器脱敏写入共享库/分发包？",
                "default": "暂不发布（仅保留在本地记忆）",
            }
    rec["status"] = "confirmed"
    rec["confirmed_at"] = _now()
    rec["confirmed_by"] = by
    rec["confirmation_note"] = (str(note).strip() if note else None)
    rec["confirmed_report_sha256"] = actual_sha
    draft["first_report"] = rec
    draft["first_run_required"] = True
    return copy.deepcopy(rec)


def reject_first_complete_report(draft, feedback, rejected_by=None):
    """Record user rejection/feedback; keep the gate unconfirmed."""
    rec = _first_report_record(draft)
    if not rec or rec.get("status") not in ("pending_confirmation", "rejected"):
        raise ValueError("没有待确认的首次完整报告可拒绝")
    text = str(feedback or "").strip()
    if not text:
        raise ValueError("拒绝首次完整报告必须给出修改意见（feedback）")
    rec["status"] = "rejected"
    rec["confirmed_at"] = None
    rec["confirmed_by"] = None
    rec["rejected_at"] = _now()
    rec["rejected_by"] = str(rejected_by or "").strip() or None
    rec["revision"] = int(rec.get("revision") or 0) + 1
    rec.setdefault("feedback", []).append({
        "at": rec["rejected_at"], "revision": rec["revision"], "text": text,
    })
    draft["first_report"] = rec
    draft["first_run_required"] = True
    return copy.deepcopy(rec)


def first_report_status(draft):
    """Return a small status view for callers/tests."""
    rec = _first_report_record(draft) or {}
    return {
        "required": bool(draft.get("first_run_required")),
        "status": rec.get("status") or ("not_generated" if draft.get("first_run_required")
                                        else "not_required"),
        "report_path": rec.get("report_path"),
        "report_sha256": rec.get("report_sha256"),
        "confirmed_at": rec.get("confirmed_at"),
        "confirmed_by": rec.get("confirmed_by"),
        "revision": rec.get("revision", 0),
    }
