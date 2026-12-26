# -*- coding: utf-8 -*-
"""User-facing parameter report in plain Chinese.

Internal values such as ``inherit_template``, ``360/auto`` or ``? + ?`` are
not meaningful to end users. This module turns profile/draft settings into a
stable echo block using familiar typography names (宋体、小四、固定值 20 磅…).
"""
import re
from pathlib import Path
from zipfile import ZipFile
import xml.etree.ElementTree as ET


W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"

FONT_SIZE_NAMES = {
    42.0: "初号", 36.0: "小初", 26.0: "一号", 24.0: "小一",
    22.0: "二号", 18.0: "小二", 16.0: "三号", 15.0: "小三",
    14.0: "四号", 12.0: "小四", 10.5: "五号", 9.0: "小五",
    7.5: "六号", 6.5: "小六", 5.5: "七号", 5.0: "八号",
}

SCREENSHOT_MODE_NAMES = {
    "single_window": "同软件运行截图",
    "ide_plus_gui": "GUI 单帧重叠",
    "overlay": "叠窗截图",
    "side_by_side": "并排截图",
    "full_screen": "整屏截图",
    "existing_file": "已有截图直接插入",
}


def _pt_value(value):
    if isinstance(value, (int, float)):
        return float(value)
    m = re.search(r"-?\d+(?:\.\d+)?", str(value))
    return float(m.group()) if m else None


def font_size_label(value):
    """12.0pt / 24 half-points -> 小四（12pt）; unknown sizes stay in pt."""
    pt = _pt_value(value)
    if pt is None:
        return str(value)
    name = FONT_SIZE_NAMES.get(round(pt, 1))
    if name:
        return "%s（%gpt）" % (name, pt)
    return "%gpt" % pt


def _line_value_label(value, rule):
    rule = str(rule or "auto").strip().lower()
    try:
        number = float(value)
    except (TypeError, ValueError):
        return str(value)
    if rule in ("auto", ""):
        multiple = number / 240.0
        if abs(multiple - 1.0) < 0.02:
            return "单倍行距"
        return "%g 倍行距" % round(multiple, 2)
    if rule in ("exact",):
        return "固定值 %g 磅" % (number / 20.0)
    if rule in ("atleast", "at_least"):
        return "最小值 %g 磅" % (number / 20.0)
    return "%s/%s" % (value, rule)


def _line_points_label(points, rule):
    """Format a typography override, where line_spacing_pt is already 磅."""
    try:
        points = float(points)
    except (TypeError, ValueError):
        return str(points)
    rule = str(rule or "exact").strip().lower()
    if rule == "auto":
        multiple = points * 20.0 / 240.0
        return "单倍行距" if abs(multiple - 1.0) < 0.02 else "%g 倍行距" % round(multiple, 2)
    if rule == "atleast":
        return "最小值 %g 磅" % points
    return "固定值 %g 磅" % points


def line_spacing_label(raw):
    """Turn Word's ``360/auto`` / ``400/exact`` hint into human wording."""
    if isinstance(raw, dict):
        if raw.get("line_spacing_pt") is not None:
            return _line_points_label(raw.get("line_spacing_pt"),
                                      raw.get("line_rule", "exact"))
        if raw.get("line_spacing_multiple") is not None:
            return "%g 倍行距" % float(raw.get("line_spacing_multiple"))
        return str(raw)
    text = str(raw or "").strip()
    if "/" in text:
        value, rule = text.split("/", 1)
    else:
        value, rule = text, "auto"
    return _line_value_label(value, rule)


def _rfonts_values(node):
    if node is None:
        return {}
    return {key: node.get(W + key) for key in ("eastAsia", "ascii", "hAnsi", "cs")
            if node.get(W + key)}


def read_font_defaults(template_path):
    """Read documentDefaults/Normal font names so '?' can be resolved."""
    if not template_path or not Path(template_path).is_file():
        return {}
    try:
        with ZipFile(template_path) as zf:
            if "word/styles.xml" not in zf.namelist():
                return {}
            root = ET.fromstring(zf.read("word/styles.xml"))
    except Exception:
        return {}
    values = {}
    defaults = root.find(W + "docDefaults/" + W + "rPrDefault/" + W + "rPr/" + W + "rFonts")
    values.update(_rfonts_values(defaults))
    for style in root.findall(W + "style"):
        if style.get(W + "type") != "paragraph":
            continue
        if style.get(W + "default") not in ("1", "true", "on"):
            continue
        for key, value in _rfonts_values(style.find(W + "rPr/" + W + "rFonts")).items():
            values.setdefault(key, value)
    return {
        "east_asia": values.get("eastAsia") or values.get("cs") or "",
        "latin": values.get("ascii") or values.get("hAnsi") or values.get("cs") or "",
    }


def _font_pair(pair_text, defaults):
    east, sep, latin = str(pair_text or "").partition(" + ")
    if not sep:
        east, latin = str(pair_text or ""), ""
    east = east.strip()
    latin = latin.strip()
    if east in ("", "?", "未知", "未读取到"):
        east = defaults.get("east_asia") or ""
    if latin in ("", "?", "未知", "未读取到"):
        latin = defaults.get("latin") or ""
    return east, latin


def resolve_typography_hints(hints, template_path=None):
    """Resolve raw template hints into display-ready fonts/size/leading."""
    hints = hints or {}
    defaults = hints.get("font_defaults")
    if not isinstance(defaults, dict) or not defaults:
        defaults = read_font_defaults(template_path)
    pairs = []
    for item in hints.get("eastAsia_ascii_fonts") or []:
        if isinstance(item, (list, tuple)) and item:
            pair = item[0]
            count = item[1] if len(item) > 1 else 0
        else:
            pair, count = item, 0
        east, latin = _font_pair(pair, defaults)
        if east or latin:
            pairs.append({"east_asia": east, "latin": latin, "count": count})
    top = pairs[0] if pairs else {
        "east_asia": defaults.get("east_asia") or "",
        "latin": defaults.get("latin") or "",
    }
    sizes = hints.get("sizes") or []
    size_raw = sizes[0][0] if sizes and isinstance(sizes[0], (list, tuple)) else (
        sizes[0] if sizes else "")
    leads = hints.get("line_spacing_raw") or []
    lead_raw = leads[0][0] if leads and isinstance(leads[0], (list, tuple)) else (
        leads[0] if leads else "")
    east, latin = top.get("east_asia") or "", top.get("latin") or ""
    if east and latin and east == latin:
        font_text = east
    elif east and latin:
        font_text = "中文 %s / 西文 %s" % (east, latin)
    else:
        font_text = east or latin or "未读取到"
    return {
        "east_asia_font": top.get("east_asia") or "",
        "latin_font": top.get("latin") or "",
        "font_text": font_text,
        "size_raw": str(size_raw),
        "size_text": font_size_label(size_raw) if size_raw else "未读取到",
        "line_spacing_raw": str(lead_raw),
        "line_spacing_text": line_spacing_label(lead_raw) if lead_raw else "未读取到",
    }


def _spec_text(spec):
    parts = []
    if spec.get("east_asia_font") or spec.get("latin_font"):
        parts.append("字体 中文 %s / 西文 %s" % (
            spec.get("east_asia_font") or "沿用模板",
            spec.get("latin_font") or "沿用模板"))
    if spec.get("size_pt") is not None:
        parts.append("字号 %s" % font_size_label(spec.get("size_pt")))
    if spec.get("line_spacing_multiple") is not None:
        parts.append("行距 %g 倍行距" % float(spec["line_spacing_multiple"]))
    elif spec.get("line_spacing_pt") is not None:
        parts.append("行距 %s" % _line_points_label(
            spec.get("line_spacing_pt"), spec.get("line_rule", "exact")))
    if spec.get("first_line_chars") is not None:
        parts.append("首行缩进 %g 字符" % float(spec["first_line_chars"]))
    return "；".join(parts)


def typography_report_lines(value, hints=None, template_path=None):
    """Return readable font/size/line-spacing lines for the echo block."""
    if isinstance(value, dict) and value:
        lines = []
        for key, label in (("heading", "标题"), ("body", "正文")):
            spec = value.get(key)
            if isinstance(spec, dict) and spec:
                text = _spec_text(spec)
                if text:
                    lines.append("%s %s" % (label, text))
        if lines:
            return lines
        return ["自定义字体字号行距（未能解析具体值）"]
    resolved = resolve_typography_hints(hints or {}, template_path=template_path)
    size_text = resolved["size_text"]
    if size_text.endswith("）"):
        size_text = size_text[:-1] + "，沿用模板）"
    else:
        size_text += "（沿用模板）"
    lines = ["字体：%s（沿用模板）" % resolved["font_text"],
             "字号：%s" % size_text]
    lead = resolved["line_spacing_text"]
    raw = resolved["line_spacing_raw"]
    lines.append("行距：%s（沿用模板%s）" % (
        lead, "；模板值 %s" % raw if raw and raw != "未读取到" else ""))
    return lines


def _parts_list(contract):
    return list((contract or {}).get("parts") or [])


def _scope_ids_and_label(value, parts):
    fillable = [p for p in parts if p.get("fillable", True)]
    fillable_ids = [p["id"] for p in fillable]
    if value in (None, "", "all"):
        ids = fillable_ids
    elif isinstance(value, (list, tuple)):
        ids = [pid for pid in value if pid in {p["id"] for p in parts}]
    else:
        ids = [p["id"] for p in parts if p.get("id") == value]
    if set(ids) == set(fillable_ids):
        text = "全部可填区域"
        raw = "all"
    else:
        by_id = {p["id"]: p for p in parts}
        labels = []
        for pid in ids:
            p = by_id.get(pid)
            if not p:
                continue
            no = p.get("display_no")
            labels.append(("第 %s 部分" % no) if no is not None else p.get("label", pid))
        text = "、".join(labels) or "（无）"
        raw = "selected"
    return ids, text, raw, len(fillable_ids)


def _value_of(settings, key, default=None):
    entry = (settings or {}).get(key) or {}
    return entry.get("value", default), entry.get("display")


def _asset_chinese(value):
    if value in ("auto", "on", "true", "自动", "自动生成"):
        return "自动生成"
    if value in ("off", "none", "false", "不生成", "关闭"):
        return "不生成"
    return str(value) if value is not None else "未设置"


def _render_report(*, template_name, course, report_type, profile_id,
                   profile_version, skill_version, settings, contract,
                   template_path, default_ids, selected_ids, request,
                   request_label=None):
    lines = ["本次使用：%s" % (template_name or "未命名模板"),
             "课程/类型：%s / %s" % (course or "未指定课程", report_type or "未指定报告类型")]
    if profile_id:
        version = ("v%s" % profile_version) if profile_version is not None else "未知"
        lines.append("档案：%s（档案版本 %s；技能版本 v%s）" % (
            profile_id, version, skill_version or "?"))
    else:
        lines.append("档案：未写入正式档案（首次学习草稿；档案版本：未建档）")
    parts = _parts_list(contract)
    ids, scope_text, raw_scope, fillable_count = _scope_ids_and_label(
        selected_ids if selected_ids is not None else default_ids, parts)
    count_text = "%d/%d 部分" % (len(ids), fillable_count) if fillable_count else "部分待确认"
    lines.append("填充范围：%s（fill_scope=%s；%s）" % (scope_text, raw_scope, count_text))
    if request:
        def_ids, def_text, _, _ = _scope_ids_and_label(default_ids, parts)
        lines.append("本次临时范围：%s（仅本次，未写入档案；档案默认：%s）" % (
            scope_text if set(selected_ids) != set(def_ids) else def_text,
            def_text))
    typo_value, typo_display = _value_of(settings, "typography", "inherit_template")
    hints = (contract or {}).get("typography_hints") or {}
    lines.append("")
    lines.append("字体与版式：")
    for text in typography_report_lines(typo_value, hints, template_path):
        lines.append("- %s" % text)
    numbering_value, numbering_display = _value_of(settings, "numbering", "template_order")
    style_value, style_display = _value_of(settings, "writing_style", "academic")
    shot_value, shot_display = _value_of(settings, "screenshot", "off")
    flow_value, flow_display = _value_of(settings, "flowchart", "off")
    mode_value, mode_display = _value_of(settings, "screenshot_mode", "unset")
    lines.append("")
    lines.append("其他参数：")
    lines.append("- 编号：%s（%s）" % (numbering_display or numbering_value or "沿用模板顺序",
                                     numbering_value or "template_order"))
    lines.append("- 写作风格：%s（%s）" % (style_display or "学术写作风格", style_value or "academic"))
    shot_line = "- 运行截图：%s（%s）" % (_asset_chinese(shot_value), shot_value)
    if shot_value == "auto":
        mode_text = SCREENSHOT_MODE_NAMES.get(mode_value) or mode_display or "待选择"
        shot_line += "；截图方式：%s（%s）" % (
            mode_text, mode_value or "unset")
    lines.append(shot_line)
    lines.append("- 流程图：%s（%s）" % (_asset_chinese(flow_value), flow_value))
    return {
        "template_name": template_name,
        "course": course,
        "report_type": report_type,
        "profile_id": profile_id,
        "profile_version": profile_version,
        "skill_version": skill_version,
        "fill_scope": "all" if raw_scope == "all" else "selected",
        "selected_part_ids": ids,
        "typography": typography_report_lines(typo_value, hints, template_path),
        "lines": lines,
        "text": "\n".join(lines),
    }


def _current_skill_version():
    try:
        from . import __version__
        return __version__
    except Exception:
        return ""


def profile_parameter_report(entry, profile, profile_dir=None, request=None,
                             selected_ids=None, default_ids=None):
    """Build a report from one loaded profile + entry."""
    manifest = (profile or {}).get("manifest", {}) or entry or {}
    contract = (profile or {}).get("template_contract", {}) or {}
    settings = (profile or {}).get("settings", {}) or {}
    parts = _parts_list(contract)
    fillable = [p["id"] for p in parts if p.get("fillable", True)]
    if default_ids is None:
        fs = (profile or {}).get("fill_scope", {}) or {}
        if fs.get("mode") == "selected" and fs.get("part_ids"):
            default_ids = list(fs["part_ids"])
        else:
            value, _disp = _value_of(settings, "fill_scope", "all")
            default_ids, _, _, _ = _scope_ids_and_label(value, parts)
    if selected_ids is None:
        selected_ids = default_ids
    if request:
        from .fill_planner import resolve_fill_request
        selected_ids = resolve_fill_request(request, parts)
    pid = entry.get("id") if entry else manifest.get("id")
    version = (entry.get("profile_version") if entry else None) or manifest.get("profile_version", 1)
    template_path = (Path(profile_dir) / "template.docx") if profile_dir else None
    return _render_report(
        template_name=manifest.get("template_name") or contract.get("template_name"),
        course=manifest.get("course"), report_type=manifest.get("report_type"),
        profile_id=pid, profile_version=version,
        skill_version=_current_skill_version(), settings=settings,
        contract=contract, template_path=template_path,
        default_ids=default_ids, selected_ids=selected_ids, request=request)


def draft_parameter_report(draft, profile_entry=None, profiles_root=None,
                           request=None, selected_ids=None):
    """Build a report from a draft JSON (first-time learning or reopened)."""
    draft = draft or {}
    template = draft.get("template", {}) or {}
    contract = draft.get("contract", {}) or {}
    settings = draft.get("settings", {}) or {}
    parts = _parts_list(contract)
    value, _disp = _value_of(settings, "fill_scope", "all")
    default_ids, _, _, _ = _scope_ids_and_label(value, parts)
    if selected_ids is None:
        selected_ids = default_ids
    if request:
        from .fill_planner import resolve_fill_request
        selected_ids = resolve_fill_request(request, parts)
    entry = profile_entry
    if entry is None and profiles_root is not None:
        try:
            from .profile_store import ProfileStore
            store = ProfileStore(profiles_root)
            found = store.find(fingerprint=template.get("structure_fingerprint"),
                               course=template.get("course") or None,
                               report_type=template.get("report_type") or None)
            if len(found) == 1:
                entry = found[0]
        except Exception:
            entry = None
    profile_id = draft.get("profile_id") or (entry.get("id") if entry else None)
    profile_version = draft.get("profile_version")
    if profile_version is None and entry:
        profile_version = entry.get("profile_version")
    template_path = template.get("path")
    return _render_report(
        template_name=template.get("template_name") or contract.get("template_name"),
        course=template.get("course"), report_type=template.get("report_type"),
        profile_id=profile_id, profile_version=profile_version,
        skill_version=_current_skill_version(), settings=settings,
        contract=contract, template_path=template_path,
        default_ids=default_ids, selected_ids=selected_ids, request=request)
