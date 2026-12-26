# -*- coding: utf-8 -*-
"""Generic report-structure guards.

These helpers avoid hard-coding any course or chapter names.  They reason from
the template's paragraph layout:

* blank placeholder paragraphs (runs of empty lines waiting for content);
* top-level numbered subheadings such as ``1. ...`` / ``一、...``;
* section-aware content (``write_mode="sections"``);
* placeholder phrases that pretend an asset/content has been produced.

Everything here is pure Python and JSON-serializable so parser, renderer,
auditor and post-render validator can share the same definitions.
"""
import re


PLACEHOLDER_RE = re.compile(
    r"\{\{[^{}]+\}\}|\bTODO\b|待补充|待填写|请填写|"
    r"待实际运行|运行效果截图待|"
    r"待(?:插入|补充|补上|添加|生成|绘制)[^。\n]{0,16}(?:截图|流程图|图片|图)?|"
    r"待(?:运行|实跑|执行)后[^。\n]{0,12}(?:插入|补充|补上|添加|截图|生成|再插)|"
    r"(?:截图|流程图|运行结果|运行效果|实验截图)[^。\n]{0,16}"
    r"(?:待|稍后|之后|后续|再)[^。\n]{0,12}(?:插入|补充|补上|添加|生成|绘制|贴)|"
    r"(?:此处|这里)(?:插入|粘贴|放置|补充)[^。\n]{0,12}(?:截图|图片|流程图)|"
    r"(?:暂无|缺少|尚未)(?:截图|流程图|图片)",
    re.IGNORECASE,
)

WRITE_MODES = ("replace", "after_first", "append", "sections")

_HEADING_RE = re.compile(
    r"^\s*(?:"
    r"\d{1,2}[.．、]"
    r"|[（(]?[一二三四五六七八九十]{1,3}[）)、.．]"
    r"|[（(]\d{1,2}[）)]"
    r")\s*\S"
)
_CODE_LINE_RE = re.compile(
    r"(?m)^\s*(?:import\s+\w+|from\s+\w+\s+import\s+|def\s+\w+\s*\(|"
    r"class\s+\w+|if\s+__name__\s*==|#include\s*[<\"]|int\s+main\s*\()"
)


def has_placeholder(text):
    return bool(PLACEHOLDER_RE.search(str(text or "")))


def normalize_anchor(text):
    """Normalize a section anchor for robust matching (spaces/colon only)."""
    value = re.sub(r"\s+", " ", str(text or "")).strip()
    return value.rstrip("：: ").strip()


def looks_like_code_text(text):
    text = str(text or "")
    if len(_CODE_LINE_RE.findall(text)) >= 2:
        return True
    # Appendix cells often look like [heading, source..., flowchart] even when
    # there are only a couple of obvious Python lines.
    return bool(re.search(r"(?m)^\s*(?:def|class|import)\s+\w+", text)) and len(text) > 800


def _lines_of_value(value):
    if value is None:
        return []
    if isinstance(value, str):
        return [x.rstrip("\r") for x in value.split("\n")]
    if isinstance(value, (list, tuple)):
        out = []
        for item in value:
            if isinstance(item, (dict,)):
                raise ValueError("sections 每节内容必须是文本或字符串数组，不能继续嵌套对象")
            out.extend(_lines_of_value(item))
        return out
    raise ValueError("sections 每节内容必须是文本或字符串数组")


def parse_section_spec(value):
    """Parse sections content.

    Preferred form: ``{anchor_text: text_or_lines}``.
    Also accepts a list of ``{"anchor": ..., "lines": ...}`` objects.
    Returns an ordered list of ``{"anchor": str, "lines": [str, ...]}``.
    """
    entries = []
    if isinstance(value, dict):
        for anchor, body in value.items():
            if not isinstance(anchor, str) or not anchor.strip():
                raise ValueError("sections 锚点必须是非空字符串")
            entries.append({"anchor": anchor, "lines": _lines_of_value(body)})
    elif isinstance(value, list):
        for item in value:
            if not isinstance(item, dict):
                raise ValueError(
                    "sections 内容必须是 {锚点标题: 文本或行数组}，"
                    "或 [{\"anchor\": ..., \"lines\": [...]}]")
            anchor = item.get("anchor", item.get("heading"))
            if not isinstance(anchor, str) or not anchor.strip():
                raise ValueError("sections 列表项需要非空 anchor/heading")
            body = item.get("lines", item.get("content", []))
            entries.append({"anchor": anchor, "lines": _lines_of_value(body)})
    else:
        raise ValueError(
            "write_mode=sections 的 part 内容必须是 {锚点标题: 文本或行数组}；"
            "当前实际为 %s" % type(value).__name__)
    if not entries:
        raise ValueError("sections 内容不能为空")
    seen = {}
    for entry in entries:
        key = normalize_anchor(entry["anchor"])
        if key in seen:
            raise ValueError("sections 锚点重复：%r" % entry["anchor"])
        seen[key] = entry
        entry["anchor_norm"] = key
    return entries


def blank_paragraph_stats(paragraphs, paragraph_visuals=None):
    """Count truly blank paragraphs and the longest consecutive blank run."""
    paragraphs = list(paragraphs or [])
    visuals = list(paragraph_visuals or [])
    if len(visuals) < len(paragraphs):
        visuals.extend([0] * (len(paragraphs) - len(visuals)))
    blank_count = 0
    max_run = 0
    run = 0
    for i, text in enumerate(paragraphs):
        is_blank = not str(text or "").strip() and not int(visuals[i] or 0)
        if is_blank:
            blank_count += 1
            run += 1
            max_run = max(max_run, run)
        else:
            run = 0
    return {"count": blank_count, "max_run": max_run}


def detect_subheadings(paragraphs):
    """Return top-level numbered headings likely to be real sub-sections.

    Conservative: only numbered lines that are short and not themselves
    placeholders/code are candidates.  ``make_parts`` only auto-selects
    sections mode when the cell also contains blank lines beneath headings.
    """
    out = []
    first_seen = False
    for raw in paragraphs or []:
        line = str(raw or "").strip()
        if not line or len(line) > 90 or has_placeholder(line):
            continue
        # The first non-empty paragraph is the region/section title, not a
        # subheading under it.  Long numbered sentences are list items, not
        # subheadings; only short headings (or colon-ended prompt lines) count.
        if not first_seen:
            first_seen = True
            continue
        if not _HEADING_RE.match(line):
            continue
        if line.endswith(("：", ":")):
            if len(line) <= 70:
                out.append(line)
        elif (len(line) <= 30
              and not line.endswith(("。", "！", "？", "!", "?", ".", "；", ";"))):
            out.append(line)
    return out


def analyze_region_structure(region):
    """Derive JSON-safe structural hints for one inspected region."""
    paragraphs = region.get("paragraphs")
    visuals = region.get("paragraph_visuals") or []
    if paragraphs is None:
        paragraphs = [x for x in str(region.get("text", "")).splitlines()]
    text = "\n".join(str(x) for x in paragraphs)
    code_like = looks_like_code_text(text)
    stats = blank_paragraph_stats(paragraphs, visuals)
    subheadings = [] if code_like else detect_subheadings(paragraphs)
    suggested = ("sections" if len(subheadings) >= 2 and stats["max_run"] >= 1
                 and not code_like else None)
    nonempty = [x.strip() for x in paragraphs if str(x).strip()]
    template_supplied = bool(
        not code_like and not suggested and stats["count"] == 0
        and len(subheadings) <= 1
        and len(nonempty) >= 2 and not has_placeholder(text)
        and (len(nonempty[0]) <= 60 or _HEADING_RE.match(nonempty[0])))
    return {
        "paragraph_count": len(paragraphs),
        "blank_paragraphs": stats["count"],
        "max_blank_run": stats["max_run"],
        "subheadings": subheadings,
        "subheading_count": len(subheadings),
        "suggested_write_mode": suggested,
        "template_supplied_candidate": template_supplied,
        "code_like": code_like,
    }


def find_anchor_positions(paragraphs, anchors):
    """Map normalized anchor -> paragraph indexes (exact normalized match)."""
    norm = [normalize_anchor(p) for p in paragraphs or []]
    found = {}
    for anchor in anchors:
        key = normalize_anchor(anchor)
        found[key] = [i for i, line in enumerate(norm) if line == key]
    return found


def validate_sections_layout(value, paragraphs, paragraph_visuals=None):
    """Check that rendered paragraphs put each section's lines under its anchor.

    Returns {"ok": bool, "issues": [{"anchor":..., "message":...}], "anchors": [...]}.
    """
    issues = []
    try:
        entries = parse_section_spec(value)
    except ValueError as exc:
        return {"ok": False, "issues": [{"anchor": None, "message": str(exc)}],
                "anchors": []}
    paragraphs = list(paragraphs or [])
    positions = find_anchor_positions(paragraphs,
                                      [e["anchor"] for e in entries])
    for entry in entries:
        anchor = entry["anchor"]
        hits = positions.get(entry["anchor_norm"], [])
        if len(hits) != 1:
            issues.append({
                "anchor": anchor,
                "message": ("锚点未找到" if not hits else "锚点在模板中出现多次")
                           + "（%s）" % anchor,
            })
            continue
        pos = hits[0]
        expected = list(entry["lines"])
        actual = paragraphs[pos + 1:pos + 1 + len(expected)]
        def _cmp(x):
            # number/format may be converted to real Word numbering; compare
            # the textual payload rather than the decorative leading marker.
            return re.sub(
                r"^\s*(?:[（(]?(?:\d{1,2}|[一二三四五六七八九十]{1,3})[）)、.．])\s*",
                "", str(x or "")).strip()
        if [_cmp(x) for x in actual] != [_cmp(x) for x in expected]:
            issues.append({
                "anchor": anchor,
                "message": "锚点后没有按顺序出现指定内容",
                "expected": expected[:5],
                "actual": actual[:5],
            })
    # Also catch blank placeholder paragraphs left inside a sections-mode part.
    stats = blank_paragraph_stats(paragraphs, paragraph_visuals)
    if stats["max_run"] >= 2:
        issues.append({"anchor": None,
                       "message": "sections 模式后仍有连续空白段（最长 %d 段）" % stats["max_run"]})
    return {"ok": not issues, "issues": issues,
            "anchors": [e["anchor"] for e in entries]}
