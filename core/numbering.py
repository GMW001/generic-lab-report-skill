# -*- coding: utf-8 -*-
"""Optional Word automatic numbering for generated list-like content lines."""
import re
import xml.etree.ElementTree as ET
import zipfile

from .ooxml import W, W_NS

REL_NS = "http://schemas.openxmlformats.org/package/2006/relationships"
CT_NS = "http://schemas.openxmlformats.org/package/2006/content-types"
REL_TYPE = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/numbering"
CT_TYPE = "application/vnd.openxmlformats-officedocument.wordprocessingml.numbering+xml"

ET.register_namespace("w", W_NS)

_ARABIC_RE = re.compile(r"^\s*(?:\(|（)?(\d{1,3})(?:\)|）|[.．、])(?!\d)\s*(.*)$")
_CHINESE_RE = re.compile(r"^\s*(?:\(|（)?([一二三四五六七八九十百零〇两]+)(?:\)|）|[、.．])\s*(.*)$")

_MODE_ALIASES = {
    "template_order": "template_order", "template": "template_order",
    "keep": "template_order", "按模板": "template_order", "沿用模板": "template_order",
    "按模板当前顺序": "template_order", "不重排": "template_order",
    "word_auto": "word_auto", "word": "word_auto", "auto": "word_auto",
    "自动编号": "word_auto", "word自动编号": "word_auto",
    "word_auto_number": "word_auto", "重排": "word_auto", "自动重排": "word_auto",
}
_DISPLAY = {
    "template_order": "按模板当前顺序；模板有编号则沿用",
    "word_auto": "Word 自动编号（把 1. / 一、 等显式序号转换成 Word 编号）",
}


def normalize_mode(value):
    if isinstance(value, dict):
        value = value.get("value", "template_order")
    if value is None:
        return "template_order"
    text = str(value).strip()
    if text in _MODE_ALIASES:
        return _MODE_ALIASES[text]
    if text.lower() in _MODE_ALIASES:
        return _MODE_ALIASES[text.lower()]
    raise ValueError("未知编号方式：%r（template_order / word_auto）" % value)


def display_for(mode):
    return _DISPLAY.get(mode, str(mode))


def analyze_lines(lines):
    """Strip explicit leading list markers; return (cleaned_lines, styles).

    styles[i] is None / "arabic" / "chinese". Only lines that start with an
    explicit number marker are changed; ordinary prose and headings pass through.
    """
    cleaned, styles = [], []
    for line in lines:
        text = str(line)
        m = _ARABIC_RE.match(text)
        style = "arabic"
        if not m:
            m = _CHINESE_RE.match(text)
            style = "chinese"
        if m:
            rest = m.group(2).strip()
            if rest:
                cleaned.append(rest)
                styles.append(style)
                continue
        cleaned.append(text)
        styles.append(None)
    return cleaned, styles


def _max_id(root, tag, attr):
    values = []
    for node in root.findall(W + tag):
        try:
            values.append(int(node.get(W + attr)))
        except (TypeError, ValueError):
            pass
    return max(values) if values else 0


def _insert_abstract(root, elem):
    children = list(root)
    for i, child in enumerate(children):
        if child.tag in (W + "num", W + "numIdMacAtCleanup"):
            root.insert(i, elem)
            return
    root.append(elem)


def _insert_num(root, elem):
    for i, child in enumerate(list(root)):
        if child.tag == W + "numIdMacAtCleanup":
            root.insert(i, elem)
            return
    root.append(elem)


def _make_abstract(style, abstract_id):
    elem = ET.Element(W + "abstractNum", {W + "abstractNumId": str(abstract_id)})
    ET.SubElement(elem, W + "multiLevelType").set(W + "val", "singleLevel")
    lvl = ET.SubElement(elem, W + "lvl", {W + "ilvl": "0"})
    ET.SubElement(lvl, W + "start").set(W + "val", "1")
    ET.SubElement(lvl, W + "numFmt").set(
        W + "val", "decimal" if style == "arabic" else "chineseCounting")
    ET.SubElement(lvl, W + "suff").set(W + "val", "space")
    ET.SubElement(lvl, W + "lvlText").set(
        W + "val", "%1." if style == "arabic" else "%1、")
    ET.SubElement(lvl, W + "lvlJc").set(W + "val", "left")
    ppr = ET.SubElement(lvl, W + "pPr")
    ET.SubElement(ppr, W + "ind", {W + "left": "420", W + "hanging": "420"})
    return elem


def _new_numbering_part():
    root = ET.Element(W + "numbering")
    return root


def prepare_numbering(docx_path, pairs):
    """Add Word numbering definitions for (part_id, style) pairs.

    Returns (alloc, changes, info):
      alloc[(part_id, style)] = numId
      changes = {"replacements": {zip name: xml bytes}, "new_parts": {...}}
    """
    clean_pairs = []
    seen = set()
    for part_id, style in pairs or []:
        if style not in ("arabic", "chinese") or (part_id, style) in seen:
            continue
        seen.add((part_id, style))
        clean_pairs.append((part_id, style))
    pairs = clean_pairs
    if not pairs:
        return {}, {"replacements": {}, "new_parts": {}}, {
            "nums": 0, "converted_lines": 0, "existing_numbering_part": False}

    from .renderer import _serialize_document, _read_xml_part

    with zipfile.ZipFile(docx_path) as zf:
        names = set(zf.namelist())
    existing = "word/numbering.xml" in names
    replacements, new_parts = {}, {}
    if existing:
        root, original = _read_xml_part(docx_path, "word/numbering.xml")
    else:
        root, original = _new_numbering_part(), None

    next_abstract = _max_id(root, "abstractNum", "abstractNumId") + 1
    next_num = _max_id(root, "num", "numId") + 1
    style_abstract = {}
    for style in sorted({style for _pid, style in pairs}):
        elem = _make_abstract(style, next_abstract)
        _insert_abstract(root, elem)
        style_abstract[style] = next_abstract
        next_abstract += 1

    alloc = {}
    for part_id, style in pairs:
        num_id = next_num
        next_num += 1
        num = ET.Element(W + "num", {W + "numId": str(num_id)})
        ET.SubElement(num, W + "abstractNumId").set(W + "val", str(style_abstract[style]))
        _insert_num(root, num)
        alloc[(part_id, style)] = num_id

    if existing:
        replacements["word/numbering.xml"] = _serialize_document(root, original)
    else:
        new_parts["word/numbering.xml"] = ET.tostring(
            root, encoding="utf-8", xml_declaration=True)
        rels, rels_original = _read_xml_part(docx_path, "word/_rels/document.xml.rels")
        used = []
        for node in rels:
            rid = node.get("Id") or ""
            m = re.fullmatch(r"rId(\d+)", rid)
            if m:
                used.append(int(m.group(1)))
        next_rid = max(used) + 1 if used else 1
        rid = "rId%d" % next_rid
        ET.SubElement(rels, "{%s}Relationship" % REL_NS, {
            "Id": rid, "Type": REL_TYPE, "Target": "numbering.xml"})
        replacements["word/_rels/document.xml.rels"] = _serialize_document(rels, rels_original)
        ct, ct_original = _read_xml_part(docx_path, "[Content_Types].xml")
        if not any(e.get("PartName") == "/word/numbering.xml" for e in ct):
            ET.SubElement(ct, "{%s}Override" % CT_NS, {
                "PartName": "/word/numbering.xml", "ContentType": CT_TYPE})
        replacements["[Content_Types].xml"] = _serialize_document(ct, ct_original)

    info = {"nums": len(alloc), "abstract_nums": len(style_abstract),
            "existing_numbering_part": existing}
    return alloc, {"replacements": replacements, "new_parts": new_parts}, info


def apply_numpr(paragraph, num_id):
    """Attach a direct w:numPr (level 0) to one generated paragraph."""
    ppr = paragraph.find(W + "pPr")
    if ppr is None:
        ppr = ET.Element(W + "pPr")
        paragraph.insert(0, ppr)
    old = ppr.find(W + "numPr")
    if old is not None:
        ppr.remove(old)
    numpr = ET.Element(W + "numPr")
    ET.SubElement(numpr, W + "ilvl").set(W + "val", "0")
    ET.SubElement(numpr, W + "numId").set(W + "val", str(int(num_id)))
    pos = 0
    for i, child in enumerate(list(ppr)):
        if child.tag == W + "pStyle":
            pos = i + 1
            break
    ppr.insert(pos, numpr)
