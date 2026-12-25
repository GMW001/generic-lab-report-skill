# -*- coding: utf-8 -*-
"""Scope-aware cleanup of obvious AI formatting traces (prototype).

This module does not try to evade AI detectors. It removes unambiguous
formatting residue in generated prose and reports ambiguous style issues for
manual review. Code-labelled parts are never touched by clean_content().
"""
import copy
import re

DEFAULT_POLICY = {
    "clean_markdown": True,
    "clean_decorative_symbols": True,
    "clean_zero_width": True,
    "normalize_spaces": True,
    "smart_middle_dot": True,
    "warn_ai_phrases": True,
}

_EMOJI_RE = re.compile("[\U0001F000-\U0001FAFF\u2600-\u27ff\u2b00-\u2bff\ufe0f]")
_BOX_RE = re.compile(r"[\u2500-\u257f]")
_DECOR_RE = re.compile(r"[•●○◆◇▪▫▶►✓✔✗✘★☆]")
_ZERO_WIDTH_RE = re.compile(r"[\u200b-\u200f\u202a-\u202e\u2060\ufeff]")
_BOLD_RE = re.compile(r"\*\*([^*\n]{1,200}?)\*\*")
_HEADING_RE = re.compile(r"^[ \t]{0,3}#{1,6}[ \t]+", re.MULTILINE)
_BULLET_RE = re.compile(r"^[ \t]*[-*+][ \t]+", re.MULTILINE)
_FENCE_RE = re.compile(r"^[ \t]*```[A-Za-z0-9_+.-]*[ \t]*\n?", re.MULTILINE)
_INLINE_CODE_RE = re.compile(r"`([^`\n]+)`")
_AI_PHRASES = (
    "综上所述", "值得注意的是", "不难看出", "由此可见", "总而言之", "总的来说",
    "通过本次实验，我深刻认识到", "通过本次实验我深刻认识到", "为后续学习奠定",
    "完美实现", "作为一个AI", "作为AI助手",
)
_CODE_LABEL_HINTS = ("源码", "源代码", "源程序", "程序清单", "代码", "附录")


def _inc(hits, key, value=1):
    if value:
        hits[key] = hits.get(key, 0) + value


def _is_latin_or_formula_char(ch):
    if not ch:
        return False
    if (ch.isascii() and ch.isalnum()) or ch in "()[]+-_":
        return True
    return ch in "₀₁₂₃₄₅₆₇₈₉⁰¹²³⁴⁵⁶⁷⁸⁹"


def _clean_middle_dots(text, hits, warnings):
    dot_positions = [i for i, ch in enumerate(text) if ch in "·・"]
    if not dot_positions:
        return text
    protected = []
    unprotected = []
    for i in dot_positions:
        left = text[i - 1] if i > 0 else ""
        right = text[i + 1] if i + 1 < len(text) else ""
        if _is_latin_or_formula_char(left) or _is_latin_or_formula_char(right):
            protected.append(i)
        else:
            unprotected.append(i)
    if unprotected and not protected and len(unprotected) >= 2:
        n = len(unprotected)
        text = text.replace("·", "、").replace("・", "、")
        _inc(hits, "middle_dot_separator", n)
    elif len(unprotected) == 1:
        warnings.append({
            "type": "middle_dot_review",
            "message": "检测到一个可能作分隔的“·”，为保护人名/化学式未自动替换，请人工确认",
        })
    return text


def clean_text(text, policy=None):
    """Return {text, hits, warnings} for one generated prose string."""
    p = dict(DEFAULT_POLICY)
    if policy:
        p.update(policy)
    hits = {}
    warnings = []
    text = str(text).replace("\r\n", "\n").replace("\r", "\n")

    if p.get("clean_markdown"):
        text, n = _FENCE_RE.subn("", text)
        _inc(hits, "markdown_fence", n)
        text, n = _HEADING_RE.subn("", text)
        _inc(hits, "markdown_heading", n)
        text, n = _BOLD_RE.subn(r"\1", text)
        _inc(hits, "markdown_bold", n)
        text, n = _INLINE_CODE_RE.subn(r"\1", text)
        _inc(hits, "markdown_backtick", n)
        text, n = _BULLET_RE.subn("", text)
        _inc(hits, "markdown_bullet", n)

    if p.get("clean_decorative_symbols"):
        text, n = _EMOJI_RE.subn("", text)
        _inc(hits, "emoji", n)
        text, n = _BOX_RE.subn("", text)
        _inc(hits, "box_drawing", n)
        text, n = _DECOR_RE.subn("", text)
        _inc(hits, "decorative_symbol", n)

    if p.get("clean_zero_width"):
        text, n = _ZERO_WIDTH_RE.subn("", text)
        _inc(hits, "zero_width", n)

    if p.get("normalize_spaces"):
        text, n = re.subn(r"\u00a0", " ", text)
        _inc(hits, "nbsp", n)
        text, n = re.subn(r"\u3000", " ", text)
        _inc(hits, "ideographic_space", n)

    if p.get("smart_middle_dot"):
        text = _clean_middle_dots(text, hits, warnings)

    if p.get("warn_ai_phrases"):
        for phrase in _AI_PHRASES:
            n = text.count(phrase)
            if n:
                warnings.append({"type": "ai_phrase", "phrase": phrase, "count": n})

    return {"text": text, "hits": hits, "warnings": warnings}


def looks_like_code_part(part):
    if part.get("is_code") is True:
        return True
    if part.get("role") in ("code", "appendix_code", "source_code"):
        return True
    label = " ".join([str(part.get("label", ""))] +
                     [str(x) for x in (part.get("aliases") or [])])
    return any(hint in label for hint in _CODE_LABEL_HINTS)


def _clean_value(value, policy, hits, warnings):
    if isinstance(value, str):
        result = clean_text(value, policy)
        for key, n in result["hits"].items():
            _inc(hits, key, n)
        warnings.extend(result["warnings"])
        return result["text"]
    if isinstance(value, list):
        return [_clean_value(x, policy, hits, warnings) for x in value]
    if isinstance(value, dict):
        return {k: _clean_value(v, policy, hits, warnings) for k, v in value.items()}
    return value


def clean_content(content, parts, policy=None, code_part_ids=None):
    """Clean prose content values; never touch code-labelled parts.

    content: {part_id: str | [str, ...]}
    Returns {content, hits, warnings, skipped_code_part_ids, changed_part_ids}.
    The input is not mutated.
    """
    by_id = {p["id"]: p for p in parts}
    unknown = [pid for pid in content if pid not in by_id]
    if unknown:
        raise ValueError("content 包含未知 part id：%s" % "、".join(unknown))
    explicit_code = set(code_part_ids or [])
    code_ids = {p["id"] for p in parts if looks_like_code_part(p)} | explicit_code
    new_content = {}
    all_hits = {}
    warnings = []
    changed = []
    skipped = []
    for pid, value in content.items():
        if pid in code_ids:
            new_content[pid] = copy.deepcopy(value)
            skipped.append(pid)
            continue
        hits = {}
        part_warnings = []
        cleaned = _clean_value(value, policy, hits, part_warnings)
        new_content[pid] = cleaned
        if cleaned != value:
            changed.append(pid)
        for key, n in hits.items():
            _inc(all_hits, key, n)
        for warning in part_warnings:
            warnings.append(dict(warning, part_id=pid))
    return {
        "content": new_content,
        "hits": all_hits,
        "warnings": warnings,
        "skipped_code_part_ids": sorted(skipped),
        "changed_part_ids": changed,
    }
