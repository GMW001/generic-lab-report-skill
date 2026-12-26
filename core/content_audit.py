# -*- coding: utf-8 -*-
"""Content-level, warning-oriented checks for generated report text.

These checks are deliberately heuristic. They are not a semantic proof; they
surface likely issues for the Skill/Agent to review before rendering.
"""
import re

from .deai import clean_text
from .figure_policy import audit_figure_content, has_policy
from .structure_guard import (PLACEHOLDER_RE, normalize_anchor,
                              parse_section_spec)

_PLACEHOLDER_RE = PLACEHOLDER_RE
_SENTENCE_SPLIT_RE = re.compile(r"[。！？!?；;\n]+")

_COLLOQUIAL_TERMS = (
    "我觉得", "我认为", "大家", "咱们", "说白了", "简单来说", "其实",
    "挺简单", "挺难", "挺好的", "蛮好", "搞定", "搞不懂", "啥", "咋",
    "特别棒", "超级", "非常棒", "乱七八糟", "没准", "差不多", "反正", "估计",
)

_ASPECT_SYNONYMS = {
    "收获": ("掌握", "学会", "学到", "了解", "认识", "理解", "收获"),
    "心得体会": ("心得", "体会", "感悟", "感受", "认识"),
    "注意事项": ("注意", "易错", "容易出错", "细节", "规范", "风险", "当心"),
    "存在问题": ("问题", "不足", "局限", "缺陷", "毛病"),
    "存在问题及解决办法": ("问题", "不足", "局限", "缺陷", "解决", "改进", "修复", "弥补"),
    "解决办法": ("解决", "改进", "修复", "弥补", "处理", "整改"),
    "建议": ("建议", "改进方向", "展望", "后续", "可以"),
}


def _text_of(value):
    if isinstance(value, str):
        return value
    if isinstance(value, dict):
        if "anchor" in value or "heading" in value:
            body = value.get("lines", value.get("content", []))
            return _text_of(body)
        return "\n".join(_text_of(v) for v in value.values())
    if isinstance(value, (list, tuple)):
        return "\n".join(_text_of(x) for x in value)
    return str(value)


def _aspect_covered(text, aspect):
    if aspect in text:
        return True
    for syn in _ASPECT_SYNONYMS.get(aspect, ()):
        if syn in text:
            return True
    pieces = [p for p in re.split(r"[及和与或]", aspect) if p.strip()]
    if len(pieces) > 1:
        return all(_aspect_covered(text, p.strip()) for p in pieces)
    return False


def audit_content(content, parts, required_ids=None):
    """Audit {part_id: text/list/sections-mapping} against parts.

    ``required_ids`` lets generate() require every selected part to be present;
    the legacy two-argument call keeps checking only the keys it receives.
    """
    by_id = {p["id"]: p for p in parts}
    unknown = [pid for pid in content if pid not in by_id]
    if unknown:
        raise ValueError("content 包含未知 part id：%s" % "、".join(unknown))
    errors, warnings = [], []
    if required_ids is not None:
        for pid in required_ids:
            if pid not in content:
                errors.append({"part_id": pid, "type": "missing_content",
                               "message": "选中部分缺少内容（required_ids）"})
    for pid, value in content.items():
        part = by_id[pid]
        text = _text_of(value)
        if not text.strip():
            errors.append({"part_id": pid, "type": "empty_content",
                           "message": "部分内容为空"})
            continue
        matches = sorted(set(m.group(0) for m in _PLACEHOLDER_RE.finditer(text)))
        if matches:
            errors.append({"part_id": pid, "type": "placeholder",
                           "phrases": matches,
                           "message": "仍含占位符/待补充内容：%s" %
                                      "、".join(matches[:5])})
        is_mapping = isinstance(value, dict) or (
            isinstance(value, list) and any(isinstance(x, dict) for x in value))
        is_figure_part = has_policy(part)
        if is_figure_part:
            fig = audit_figure_content(part, value)
            for msg in fig["errors"]:
                errors.append({"part_id": pid, "type": "figure_policy",
                               "message": msg})
            for msg in fig["warnings"]:
                warnings.append({"part_id": pid, "type": "figure_policy",
                                 "message": msg})
        mode = part.get("write_mode", "replace")
        if mode == "sections" and not is_figure_part:
            if not is_mapping:
                errors.append({"part_id": pid, "type": "sections_requires_mapping",
                               "message": "write_mode=sections 需要 {锚点标题: 文本或行数组} 形式"})
            else:
                try:
                    entries = parse_section_spec(value)
                except ValueError as exc:
                    errors.append({"part_id": pid, "type": "invalid_sections",
                                   "message": str(exc)})
                    entries = []
                hints = part.get("structure_hints") or {}
                known = {normalize_anchor(x) for x in hints.get("subheadings", [])}
                if known:
                    unknown_anchors = [e["anchor"] for e in entries
                                       if e["anchor_norm"] not in known]
                    if unknown_anchors:
                        errors.append({"part_id": pid, "type": "unknown_section_anchor",
                                       "anchors": unknown_anchors,
                                       "message": "sections 锚点不是模板中的小标题：%s" %
                                                  "、".join(unknown_anchors)})
        elif is_mapping and not is_figure_part:
            errors.append({"part_id": pid, "type": "mapping_requires_sections",
                           "message": "锚点映射内容必须把该 part 的 write_mode 设为 sections"})
        for term in _COLLOQUIAL_TERMS:
            if term in text:
                warnings.append({"part_id": pid, "type": "colloquial",
                                 "term": term,
                                 "message": "检测到可能偏口语的表达，请改为客观学术表述"})
        for warning in clean_text(text).get("warnings", []):
            entry = dict(warning)
            entry["part_id"] = pid
            warnings.append(entry)
        seen = {}
        for sentence in _SENTENCE_SPLIT_RE.split(text):
            normalized = re.sub(r"\s+", "", sentence)
            if len(normalized) < 12:
                continue
            seen[normalized] = seen.get(normalized, 0) + 1
        for sentence, count in seen.items():
            if count > 1:
                warnings.append({"part_id": pid, "type": "duplicate_sentence",
                                 "count": count,
                                 "message": "同一段内有重复句子：%s…" % sentence[:40]})
        aspects = [] if is_figure_part else (part.get("prompt_aspects") or [])
        for aspect in aspects:
            if not _aspect_covered(text, aspect):
                warnings.append({"part_id": pid, "type": "missing_aspect",
                                 "aspect": aspect,
                                 "message": "模板提示的方面可能未覆盖（启发式检查，请语义复核）"})
    return {
        "ok": not errors,
        "errors": errors,
        "warnings": warnings,
        "stats": {"parts_checked": len(content),
                  "errors": len(errors), "warnings": len(warnings)},
    }
