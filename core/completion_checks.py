# -*- coding: utf-8 -*-
"""Completion gates on top of the legacy verify_render().

The old verifier answers "did only allowed regions change, and is their text
well-formed?".  These gates answer the question that was missed in practice:
"did the report actually finish the assets and respect template structure?"
"""
import json
from pathlib import Path

from .assets import find_asset_targets
from .deai import looks_like_code_part
from .evidence_gate import validate_figure_evidence
from .structure_guard import (analyze_region_structure, blank_paragraph_stats,
                              validate_sections_layout)
from .template_parser import inspect_template


def _locator_key(locator):
    return json.dumps(locator or {}, sort_keys=True, ensure_ascii=False,
                      separators=(",", ":"))


def _paras(region):
    if not region:
        return []
    if "paragraphs" in region:
        return list(region.get("paragraphs") or [])
    return [x for x in str(region.get("text", "")).splitlines()]


def _visuals(region):
    if not region:
        return []
    if "paragraph_visuals" in region:
        return list(region.get("paragraph_visuals") or [])
    return [0] * len(_paras(region))


def _settings_dict(settings):
    if not isinstance(settings, dict):
        return {}
    if isinstance(settings.get("settings"), dict):
        return settings["settings"]
    if isinstance(settings.get("assets_options"), dict):
        return settings["assets_options"]
    return settings


def _asset_enabled(settings, kind):
    raw = _settings_dict(settings).get(kind) or {}
    value = raw.get("value", "off") if isinstance(raw, dict) else raw
    return str(value or "off").strip().lower() in (
        "auto", "on", "true", "yes", "生成", "自动生成", "开启", "是")


def apply_completion_guards(base_report, template_path, out_path, contract,
                            selected_ids=None, parts=None, settings=None,
                            content=None, allow_append=False,
                            allow_readonly=False, strict=False, evidence=None):
    """Augment a legacy verifier report with generic structure/asset gates."""
    parts = parts if parts is not None else contract.get("parts", [])
    by_id = {p["id"]: p for p in parts}
    selected = list(base_report.get("selected_part_ids") or [])
    before = inspect_template(template_path)
    after = inspect_template(out_path)
    before_map = {_locator_key(r.get("locator")): r for r in before.get("regions", [])}
    after_map = {_locator_key(r.get("locator")): r for r in after.get("regions", [])}
    errors = list(base_report.get("errors") or [])
    warnings = list(base_report.get("warnings") or [])
    checks = dict(base_report.get("checks") or {})
    structure_checks = {
        "blank_paragraph_issues": [],
        "section_layout_issues": [],
        "append_parts": [],
        "readonly_selected_parts": [],
        "template_supplied_part_warnings": [],
        "sectioned_mode_warnings": [],
    }
    asset_checks = {}

    # ---- selected-content presence -------------------------------------
    if content is not None:
        missing = [pid for pid in selected if pid not in content]
        if missing:
            errors.append("选中部分缺少内容：%s" % "、".join(missing))

    # ---- explicit acknowledgement for risky write modes -----------------
    append_parts = [pid for pid in selected
                    if by_id.get(pid, {}).get("write_mode", "replace") == "append"]
    readonly_selected = [pid for pid in selected
                         if pid in by_id and not by_id[pid].get("fillable", True)]
    structure_checks["append_parts"] = append_parts
    structure_checks["readonly_selected_parts"] = readonly_selected
    if append_parts and not allow_append:
        errors.append(
            "write_mode=append 会把整块内容追加到单元格末尾，易造成标题/内容错位和过度填充；"
            "请改用 sections / after_first / replace，或显式确认 --allow-append：%s" %
            "、".join(append_parts))
    if readonly_selected and not allow_readonly:
        errors.append(
            "以下 part 标为只读（fillable=false，模板可能已给全内容），却被列入本次填充：%s。"
            "请从 --only / 填充范围移除；如确需填写，先 part-set --fillable true 或显式 "
            "--allow-readonly。" % "、".join(readonly_selected))
    checks["append_mode_allowed"] = not (append_parts and not allow_append)
    checks["readonly_selection_allowed"] = not (readonly_selected and not allow_readonly)

    # ---- paragraph structure / sections layout / overfill hints ---------
    for pid in selected:
        part = by_id.get(pid)
        if not part:
            continue
        key = _locator_key(part.get("locator"))
        before_r = before_map.get(key)
        after_r = after_map.get(key)
        if after_r is None:
            continue
        mode = part.get("write_mode", "replace")
        hints = part.get("structure_hints")
        if not hints and before_r:
            hints = analyze_region_structure(before_r)
        hints = hints or {}
        stats = blank_paragraph_stats(_paras(after_r), _visuals(after_r))
        is_code = looks_like_code_part(part)
        if stats["max_run"] >= 2 and not is_code:
            detail = {"part_id": pid, "blank_count": stats["count"],
                      "max_blank_run": stats["max_run"],
                      "message": "仍有连续空白占位段（最长 %d 段）" % stats["max_run"]}
            structure_checks["blank_paragraph_issues"].append(detail)
            errors.append("仍有连续空白占位段（最长 %d 段）：%s" %
                          (stats["max_run"], pid))
        if mode == "sections":
            if content is not None and pid in content:
                layout = validate_sections_layout(content[pid], _paras(after_r),
                                                  _visuals(after_r))
                if not layout["ok"]:
                    structure_checks["section_layout_issues"].append(
                        {"part_id": pid, "issues": layout["issues"]})
                    for issue in layout["issues"]:
                        errors.append("sections 结构不符（%s）：%s" %
                                      (pid, issue.get("message")))
            elif content is None:
                warnings.append({"type": "sections_layout_not_checked",
                                 "part_id": pid,
                                 "message": "未提供 content，未核对 sections 锚点与内容顺序"})
        else:
            if hints.get("suggested_write_mode") == "sections" and mode in (
                    "replace", "after_first"):
                detail = {"part_id": pid, "write_mode": mode,
                          "subheadings": hints.get("subheadings", [])}
                structure_checks["sectioned_mode_warnings"].append(detail)
                warnings.append({
                    "type": "sectioned_template_mode_mismatch", "part_id": pid,
                    "message": "模板有多个小标题和空白占位，建议 write_mode=sections；"
                               "当前 %s 可能不按小标题落位" % mode})
            if mode == "append":
                warnings.append({"type": "append_mode_used", "part_id": pid,
                                 "message": "使用了 append；请确认没有把内容追加到模板末尾"})
            before_text = before_r.get("text", "") if before_r else ""
            if (hints.get("template_supplied_candidate")
                    and after_r.get("text", "") != before_text):
                detail = {"part_id": pid}
                structure_checks["template_supplied_part_warnings"].append(detail)
                warnings.append({
                    "type": "template_supplied_part_filled", "part_id": pid,
                    "message": "该区域没有空白占位，模板可能已给全内容；已填写，"
                               "请确认不是同义复述/过度填充。如无需填写请设为 fillable=false"})

    checks["no_blank_paragraph_runs"] = not structure_checks["blank_paragraph_issues"]
    checks["sections_layout_valid"] = not structure_checks["section_layout_issues"]

    # ---- figure policy + evidence manifest + embedded media SHA ---------
    figure_gate = validate_figure_evidence(
        contract, parts, selected, before, after,
        evidence=evidence, settings=settings, content=content)
    errors.extend(figure_gate["errors"])
    warnings.extend(figure_gate["warnings"])
    checks.update(figure_gate["checks"])
    figure_evidence = figure_gate["details"]
    policy_screen_parts = [
        pid for pid in selected
        if pid in by_id and (by_id[pid].get("figure_policy") or {}).get("kind",
                                                                       "screenshots") == "screenshots"
        and by_id[pid].get("figure_policy")]

    # ---- screenshot / flowchart must actually be embedded ---------------
    if settings is not None:
        s = _settings_dict(settings)
        for kind, check_key in (("screenshot", "screenshot_assets_present"),
                                ("flowchart", "flowchart_assets_present")):
            if not _asset_enabled(settings, kind):
                asset_checks[kind] = {"enabled": False, "ok": True}
                continue
            if kind == "screenshot" and policy_screen_parts:
                # Legacy keyword/count check is delegated to the stricter
                # figure evidence gate; don't double-fail on heuristic targets.
                asset_checks[kind] = {
                    "enabled": True, "delegated_to": "figure_evidence",
                    "ok": bool(figure_gate["ok"]),
                }
                checks.setdefault(
                    "screenshot_assets_present",
                    bool(figure_gate["checks"].get("figure_evidence_valid"))
                    and bool(figure_gate["checks"].get("figure_media_matches")))
                checks["screenshot_assets_present"] = (
                    bool(figure_gate["checks"].get("figure_evidence_valid"))
                    and bool(figure_gate["checks"].get("figure_media_matches")))
                continue
            targets = find_asset_targets(contract, kind)
            mode = None
            if kind == "screenshot":
                mode = (s.get("screenshot_mode") or {}).get("value", "unset")
                if mode in (None, "", "unset", "auto"):
                    errors.append(
                        "screenshot=auto 但 screenshot_mode 未选；先让用户确认截图方式，"
                        "不能把“自动生成”当成已经完成。")
            if not targets:
                asset_checks[kind] = {"enabled": True, "ok": False,
                                      "targets": [], "message": "未找到资产目标 part"}
                errors.append("%s 已启用，但没有找到对应目标 part；无法确认资产已落地。" % kind)
                checks[check_key] = False
                continue
            details = []
            for t in targets:
                part = by_id.get(t["part_id"])
                if not part:
                    continue
                key = _locator_key(part.get("locator"))
                br = before_map.get(key, {})
                ar = after_map.get(key, {})
                bv = int(br.get("visual_count", 0) or 0)
                av = int(ar.get("visual_count", 0) or 0)
                details.append({"part_id": t["part_id"], "label": t.get("label"),
                                "before_visuals": bv, "after_visuals": av,
                                "ok": av > bv})
            satisfied = any(d["ok"] for d in details)
            asset_checks[kind] = {
                "enabled": True, "ok": satisfied, "mode": mode,
                "targets": details,
                "message": ("目标区域没有新增真实截图/流程图。"
                            "“截图/流程图=auto”只是计划，不是完成状态。")
                           if not satisfied else None,
            }
            checks[check_key] = satisfied
            if not satisfied:
                errors.append(
                    "%s 已启用但目标区域没有新增嵌入式截图/流程图（auto 是计划，不是完成）：%s" %
                    (kind, "、".join(d["part_id"] for d in details)))

    merged = dict(base_report)
    merged["errors"] = errors
    merged["warnings"] = warnings
    merged["checks"] = checks
    merged["structure_checks"] = structure_checks
    merged["asset_checks"] = asset_checks
    merged["figure_evidence"] = figure_evidence
    from .next_actions import completion_next_actions
    merged["next_actions"] = completion_next_actions(errors, warnings)
    merged["ok"] = (not errors) and not (strict and warnings)
    merged["strict"] = bool(strict)
    if strict and warnings and not errors:
        merged["strict_warning_failure"] = True
    return merged
