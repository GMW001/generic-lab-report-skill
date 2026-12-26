# -*- coding: utf-8 -*-
"""Generic figure-slot policy for report sections such as "题号 + 截图".

A part opts in with ``content_kind="figure_slots"`` and a ``figure_policy``:

    {
      "required": true,
      "allow_prose": false,
      "layout": "ide_plus_gui",
      "items": [{"slot": "1.", "caption": "..."}, ...],
      "reference": {"source": "...", "note": "..."},
      "source_part_ids": ["part_014"]
    }

In sample/final content a figure part is represented by slot labels, e.g.
``["1.", "2.", "3.", "4."]`` or ``{"items": [{"slot": "1."}, ...]}``.
No "待插入截图" placeholder is needed: the slots are a legitimate structure,
and the final completion gate requires real embedded images matching evidence.
"""
import re


_SLOT_RE = re.compile(
    r"^\s*(?P<slot>"
    r"(?:\d{1,2}[.、．)）])"
    r"|(?:[（(]\d{1,2}[)）])"
    r"|(?:[一二三四五六七八九十]{1,3}[、.．])"
    r")\s*(?P<caption>.*)$"
)

DEFAULT_MAX_CAPTION_CHARS = 30


def normalize_slot(text):
    value = re.sub(r"\s+", "", str(text or ""))
    return value.replace("．", ".").replace("：", "").strip()


def has_policy(part):
    return bool(part.get("figure_policy")) or part.get("content_kind") == "figure_slots"


def get_policy(part):
    policy = part.get("figure_policy")
    if isinstance(policy, dict):
        return policy
    if part.get("content_kind") == "figure_slots":
        return {}
    return None


def policy_items(policy):
    """Return normalized [{slot, caption}] from a figure_policy."""
    policy = policy or {}
    raw = policy.get("items")
    if raw is None:
        count = int(policy.get("expected_count") or 0)
        raw = [{"slot": "%d." % i} for i in range(1, count + 1)]
    out = []
    for i, item in enumerate(raw or []):
        if isinstance(item, str):
            slot, caption = _split_slot(item) or ("%d." % (i + 1), item)
        elif isinstance(item, dict):
            slot = str(item.get("slot") or item.get("label") or ("%d." % (i + 1)))
            caption = str(item.get("caption") or item.get("title") or "")
        else:
            raise ValueError("figure_policy.items[%d] 必须是字符串或对象" % i)
        out.append({"slot": slot.strip(), "caption": caption.strip(),
                    "slot_key": normalize_slot(slot)})
    return out


def _split_slot(text):
    m = _SLOT_RE.match(str(text or ""))
    if not m:
        return None
    return m.group("slot").strip(), m.group("caption").strip()


def normalize_figure_content(value):
    """Parse a figure part's content into items.

    Returns (items, errors).  Each item: {slot, caption, raw}.
    Accepted forms:
      ["1.", "2.", "3.", "4."]
      ["1. Canvas 四种图形", ...]
      {"items": [{"slot": "1.", "caption": "..."}, ...]}
      {"1.": "Canvas 四种图形", ...}
    """
    errors = []
    rows = []
    if isinstance(value, dict):
        if isinstance(value.get("items"), list):
            raw = value["items"]
        else:
            raw = []
            for slot, caption in value.items():
                if isinstance(caption, str):
                    raw.append({"slot": slot, "caption": caption})
                else:
                    errors.append("图形 part 的 %r 内容必须是字符串图注" % slot)
        if not raw:
            errors.append("图形 part 的 content.items 不能为空")
    elif isinstance(value, (list, tuple)):
        raw = list(value)
        if not raw:
            errors.append("图形 part 的 content 不能为空")
    elif isinstance(value, str):
        raw = [x for x in value.splitlines() if x.strip()]
    else:
        errors.append("图形 part content 必须是数组或 {items:[...]}，当前为 %s" %
                      type(value).__name__)
        raw = []

    for i, item in enumerate(raw):
        if isinstance(item, str):
            line = item.strip()
            parsed = _split_slot(line)
            if parsed:
                slot, caption = parsed
            else:
                slot, caption = "%d." % (i + 1), line
                errors.append(
                    "图形 part 第 %d 行缺少题号（如 1.）；图形型内容只写题号/短图注，"
                    "不能写长段说明：%r" % (i + 1, line[:60]))
            rows.append({"slot": slot, "caption": caption, "raw": line})
        elif isinstance(item, dict):
            slot = str(item.get("slot") or item.get("label") or "").strip()
            caption = str(item.get("caption") or item.get("title") or "").strip()
            if not slot:
                slot = "%d." % (i + 1)
                errors.append("图形 part 第 %d 个 item 缺少 slot" % (i + 1))
            if item.get("prose"):
                errors.append("图形 part 的 item 不能带 prose 字段；说明必须放图注或正文外的其他部分")
            rows.append({"slot": slot, "caption": caption, "raw": item})
        else:
            errors.append("图形 part 第 %d 个 item 类型不支持：%s" %
                          (i + 1, type(item).__name__))
    return rows, errors


def audit_figure_content(part, value):
    """Morphology/label audit for a figure-only part (no image requirements here)."""
    policy = get_policy(part)
    if policy is None:
        return {"ok": True, "errors": [], "warnings": [], "items": []}
    errors = []
    warnings = []
    items, parse_errors = normalize_figure_content(value)
    errors.extend(parse_errors)
    expected = policy_items(policy)
    if expected:
        exp_slots = [x["slot_key"] for x in expected]
        got_slots = [normalize_slot(x["slot"]) for x in items]
        if got_slots != exp_slots:
            errors.append("图形 slot 不匹配：期望 %s，实际 %s" %
                          (exp_slots, got_slots))
    allow_prose = bool(policy.get("allow_prose", False))
    max_chars = int(policy.get("max_caption_chars", DEFAULT_MAX_CAPTION_CHARS))
    if not allow_prose:
        for item in items:
            caption = item.get("caption") or ""
            if len(caption) > max_chars:
                errors.append(
                    "图形型部分禁止描述性长文：slot %s 的图注有 %d 字（上限 %d）。"
                    "请只保留题号/短图注，效果说明改为真实截图。" %
                    (item["slot"], len(caption), max_chars))
            elif "\n" in caption or "\r" in caption:
                errors.append("图形型部分的图注只能是一行：slot %s" % item["slot"])
    # Caption/slot text itself must not be a placeholder (audit_content also
    # checks placeholders, but this gives a policy-specific message).
    from .structure_guard import has_placeholder
    for item in items:
        if has_placeholder(item.get("slot", "") + " " + item.get("caption", "")):
            errors.append("图形 slot %s 仍含占位/待插入内容" % item.get("slot"))
    return {"ok": not errors, "errors": errors, "warnings": warnings,
            "items": items, "expected_slots": [x["slot"] for x in expected]}


def slots_from_content(value):
    """Best-effort slot extraction for validators (returns normalized slots)."""
    items, _errors = normalize_figure_content(value)
    return [normalize_slot(x["slot"]) for x in items]
