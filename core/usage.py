# -*- coding: utf-8 -*-
"""Subsequent-use helpers: load a learned profile, show its usage banner and
resolve this-run / saved-default fill scopes.
"""
import datetime
from pathlib import Path

from .fill_planner import resolve_fill_request
from .onboarding import lookup_profiles
from .parameter_report import profile_parameter_report
from .profile_store import ProfileStore, default_profiles_root


def _now():
    return datetime.datetime.now().astimezone().isoformat(timespec="seconds")


def _scope_text(part_ids, parts):
    part_ids = list(part_ids)
    fillable = [p for p in parts if p.get("fillable", True)]
    if set(part_ids) == {p["id"] for p in fillable}:
        return "全部"
    by_id = {p["id"]: p for p in parts}
    numbers = [by_id[pid].get("display_no") for pid in part_ids if pid in by_id]
    if numbers and len(numbers) == len(part_ids):
        return "第 " + "、".join(str(x) for x in numbers) + " 部分"
    return "、".join(by_id[pid].get("label", pid) for pid in part_ids if pid in by_id)


def _asset_text(setting):
    value = setting.get("value") if isinstance(setting, dict) else None
    if value in ("auto", "on", "true", "自动", "自动生成"):
        return "自动生成"
    if value in ("off", "none", "false", "不生成", "关闭"):
        return "不生成"
    return "未知"


def _default_scope_info(fill_scope, contract):
    fillable = [p["id"] for p in contract.get("parts", []) if p.get("fillable", True)]
    if fill_scope.get("mode") == "all":
        return fillable, "all"
    ids = fill_scope.get("part_ids") or fillable
    return ids, "selected"


def _usage_line(profile, contract, default_ids, selected_ids, request):
    manifest = profile.get("manifest", {})
    settings = profile.get("settings", {})
    parts = contract.get("parts", [])
    date = str(manifest.get("learned_at") or "")[:10] or "未知日期"
    name = manifest.get("template_name") or contract.get("template_name") or "未命名模板"
    course = manifest.get("course") or "未指定课程"
    report_type = manifest.get("report_type") or "未指定报告类型"
    version = manifest.get("profile_version", 1)
    profile_id = manifest.get("id") or "未知档案"
    scope_text = _scope_text(selected_ids, parts)
    default_text = _scope_text(default_ids, parts)
    if request is not None and set(default_ids) != set(selected_ids):
        scope = "默认填充：%s；本次填充：%s" % (default_text, scope_text)
    else:
        scope = "填充范围：%s" % scope_text
    shot = _asset_text(settings.get("screenshot", {}))
    flow = _asset_text(settings.get("flowchart", {}))
    used = ("本次使用%s" % name if name.startswith("《")
            else "本次使用《%s》" % name)
    return ("%s（课程：%s / 类型：%s / 档案：%s，档案版本 v%s；%s 学习）。%s；截图：%s；流程图：%s。" %
            (used, course, report_type, profile_id, version, date, scope, shot, flow))


def resolve_usage(template_path, profiles_root=None, course=None, report_type=None,
                  request=None, profile_id=None):
    """Match a template to a learned profile and resolve a run plan.

    Returns status no_profile / ambiguous / matched. ``request`` only affects
    this call; it does not change the saved default fill scope.
    """
    info = lookup_profiles(template_path, profiles_root, course, report_type)
    matches = info["matches"]
    base = {
        "structure_fingerprint": info["structure_fingerprint"],
        "style_fingerprint": info.get("style_fingerprint"),
    }
    root = Path(profiles_root or default_profiles_root())
    store = ProfileStore(root)
    if profile_id is not None:
        chosen = store.get_entry(profile_id)
        if chosen is None:
            return {**base, "status": "profile_missing", "profile_id": profile_id,
                    "matches": [], "message": "指定档案已不存在"}
        if chosen.get("structure_fingerprint") != info["structure_fingerprint"]:
            return {**base, "status": "profile_mismatch", "profile_id": profile_id,
                    "matches": matches,
                    "message": "指定档案与当前模板结构不匹配"}
        matches = [chosen]
    else:
        if not matches:
            return {**base, "status": "no_profile", "matches": []}
        if len(matches) > 1:
            return {**base, "status": "ambiguous", "matches": matches}
    entry = matches[0]
    stored_style = entry.get("style_fingerprint")
    current_style = info.get("style_fingerprint")
    if stored_style and current_style and stored_style != current_style:
        return {
            **base,
            "status": "style_changed",
            "matches": matches,
            "stored_style_fingerprint": stored_style,
            "current_style_fingerprint": current_style,
            "message": "模板字体/字号/行距/页面设置等样式有变化；需确认后重新学习或更新档案，不能直接复用旧档案。",
        }
    profile = store.load_profile(entry["id"])
    contract = profile.get("template_contract", {})
    parts = contract.get("parts", [])
    fill_scope = profile.get("fill_scope", {})
    default_ids, default_mode = _default_scope_info(fill_scope, contract)
    valid_ids = {p["id"] for p in parts}
    default_ids = [pid for pid in default_ids if pid in valid_ids]
    if request is None or not str(request).strip():
        selected_ids, source = default_ids, "profile_default"
    else:
        selected_ids, source = resolve_fill_request(request, parts), "request"
    profile_dir = store.root / entry["id"]
    template_file = profile_dir / "template.docx"
    usage_line = _usage_line(profile, contract, default_ids, selected_ids, request)
    parameter_report = profile_parameter_report(
        entry, profile, profile_dir, request=request,
        default_ids=default_ids, selected_ids=selected_ids)
    profile_version = entry.get("profile_version", profile.get("manifest", {}).get("profile_version", 1))
    return {
        **base,
        "status": "matched",
        "profile_id": entry["id"],
        "profile_version": profile_version,
        "skill_version": entry.get("skill_version"),
        "template_name": entry.get("template_name"),
        "course": entry.get("course"),
        "report_type": entry.get("report_type"),
        "style_check": "matched" if stored_style and current_style else "unknown",
        "usage_line": usage_line,
        "parameter_report": parameter_report["text"],
        "parameter_report_data": parameter_report,
        "default_part_ids": default_ids,
        "selected_part_ids": selected_ids,
        "fill_plan": {
            "source": source,
            "request": request,
            "part_ids": selected_ids,
            "default_mode": default_mode,
        },
        "template_path": str(template_file if template_file.is_file() else Path(template_path).resolve()),
        "profile_dir": str(profile_dir),
        "contract": contract,
        "settings": profile.get("settings", {}),
        "screenshot_bindings": profile.get("screenshot_bindings") or {
            "schema_version": 1, "requirements": [], "bindings": [],
            "all_decided": True,
        },
    }


def set_default_scope(template_path, request, profiles_root=None, course=None,
                      report_type=None):
    """Persist a new default fill scope for a uniquely matched profile."""
    info = lookup_profiles(template_path, profiles_root, course, report_type)
    if not info["matches"]:
        raise LookupError("没有匹配的已学档案，请先完成首次学习")
    if len(info["matches"]) > 1:
        raise LookupError("匹配到多个档案，无法确定要更新哪个")
    entry = info["matches"][0]
    root = Path(profiles_root or default_profiles_root())
    store = ProfileStore(root)
    profile = store.load_profile(entry["id"])
    contract = profile.get("template_contract", {})
    fillable = [p["id"] for p in contract.get("parts", []) if p.get("fillable", True)]
    text = (request or "").strip()
    if text.lower() in ("all", "全部", "全部填充", "全填", "默认"):
        ids, mode = fillable, "all"
    else:
        ids, mode = resolve_fill_request(text, contract.get("parts", [])), "selected"
    fill_scope = {
        "mode": mode,
        "part_ids": ids,
        "source": "user_request",
        "request": text,
        "status": "accepted",
        "updated_at": _now(),
    }
    store.update_artifact(entry["id"], "fill_scope", fill_scope)
    return {"profile_id": entry["id"], "fill_scope": fill_scope,
            "message": "已更新以后默认填充范围。"}
