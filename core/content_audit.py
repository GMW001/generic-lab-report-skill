# -*- coding: utf-8 -*-
"""Content-level, warning-oriented checks for generated report text.

These checks are deliberately heuristic. They are not a semantic proof; they
surface likely issues for the Skill/Agent to review before rendering.
"""
import re

from .deai import clean_text

_PLACEHOLDER_RE = re.compile(r"\{\{[^{}]+\}\}|\bTODO\b|待补充|待填写|请填写")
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
    if isinstance(value, (list, tuple)):
        return "\n".join(str(x) for x in value)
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


def audit_content(content, parts):
    """Audit {part_id: text/list} against parts (with optional prompt_aspects)."""
    by_id = {p["id"]: p for p in parts}
    unknown = [pid for pid in content if pid not in by_id]
    if unknown:
        raise ValueError("content 包含未知 part id：%s" % "、".join(unknown))
    errors, warnings = [], []
    for pid, value in content.items():
        part = by_id[pid]
        text = _text_of(value)
        if not text.strip():
            errors.append({"part_id": pid, "type": "empty_content",
                           "message": "部分内容为空"})
            continue
        if _PLACEHOLDER_RE.search(text):
            errors.append({"part_id": pid, "type": "placeholder",
                           "message": "仍含占位符/待补充内容"})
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
        aspects = part.get("prompt_aspects") or []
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
