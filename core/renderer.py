# -*- coding: utf-8 -*-
"""Generic DOCX renderer prototype.

Only word/document.xml is changed. Selected table cells or body paragraphs are
replaced with content produced by the caller; unselected regions and all other
OOXML parts stay byte-identical.
"""
import copy
import os
from pathlib import Path
import re
import tempfile
import xml.etree.ElementTree as ET
from zipfile import ZipFile, ZIP_DEFLATED, ZipInfo

from .ooxml import (W, block_content_controls, inline_content_controls,
                    iter_textboxes, paragraph_text)
from .numbering import apply_numpr, normalize_mode as normalize_numbering_mode
from .structure_guard import (WRITE_MODES, normalize_anchor,
                              parse_section_spec, blank_paragraph_stats)

XML_SPACE = "{http://www.w3.org/XML/1998/namespace}space"


def _register_namespaces(xml_bytes):
    head = xml_bytes[:4000].decode("utf-8", errors="ignore")
    for prefix, uri in re.findall(r'xmlns:([A-Za-z0-9_]+)="([^"]+)"', head):
        if re.fullmatch(r"ns\d+", prefix):
            continue
        ET.register_namespace(prefix, uri)
    m = re.search(r'xmlns="([^"]+)"', head)
    if m:
        ET.register_namespace("", m.group(1))


def _read_root(docx_path):
    return _read_xml_part(docx_path, "word/document.xml")


def _read_xml_part(docx_path, part_name):
    with ZipFile(docx_path) as zf:
        xml_bytes = zf.read(part_name)
    _register_namespaces(xml_bytes)
    return ET.fromstring(xml_bytes), xml_bytes


def _serialize_document(root, original_xml):
    """Serialize and restore namespace declarations required by mc:Ignorable."""
    xml = ET.tostring(root, encoding="utf-8", xml_declaration=True)
    head = original_xml.decode("utf-8", errors="ignore")[:4000]
    declared = dict(re.findall(r'xmlns:([A-Za-z0-9_]+)="([^"]+)"', head))
    m = re.search(r'mc:Ignorable="([^"]+)"', head)
    if m:
        patch = []
        for prefix in m.group(1).split():
            if prefix not in declared:
                continue
            if ('xmlns:%s="%s"' % (prefix, declared[prefix])).encode() in xml:
                continue
            patch.append(' xmlns:%s="%s"' % (prefix, declared[prefix]))
        if patch:
            declaration_end = xml.find(b"?>")
            search_from = declaration_end + 2 if declaration_end >= 0 else 0
            start = xml.find(b"<", search_from)
            end = xml.find(b">", start)
            if start >= 0 and end > start:
                xml = xml[:end] + "".join(patch).encode("utf-8") + xml[end:]
    ET.fromstring(xml)
    return xml


def _split_lines(value):
    if isinstance(value, str):
        return [x.rstrip("\r") for x in value.split("\n")]
    if isinstance(value, (list, tuple)):
        lines = []
        for item in value:
            lines.extend(_split_lines(str(item)))
        return lines
    if value is None:
        return [""]
    return _split_lines(str(value))


def _element_text(p):
    return "".join(t.text or "" for t in p.iter(W + "t"))


_NONBLANK_TAGS = {
    W + "drawing", W + "pict", W + "object", W + "br", W + "fldSimple",
    W + "instrText", W + "sym",
}


def _is_blank_placeholder(p):
    """True only for a genuinely empty line; keeps images/page breaks intact."""
    if _element_text(p).strip():
        return False
    return not any(el.tag in _NONBLANK_TAGS for el in p.iter())


def _fill_sections(container, entries, typography=None):
    """Fill a table cell / text box / block content control by its subheadings.

    ``entries`` is the parsed form from ``structure_guard.parse_section_spec``:
    [{"anchor": heading, "lines": [...], "nums": [...] or None}, ...].
    Every anchor must already exist in the template; content lines are inserted
    immediately after that anchor.  Blank placeholder paragraphs in the region
    are removed so answers cannot pile up at the bottom of the cell.
    """
    heading_spec, body_spec = typography if typography is not None else (None, None)
    ps = container.findall(W + "p")
    if container.find(W + "tbl") is not None:
        raise ValueError("sections 模式暂不支持替换含嵌套表格的单元格")
    if not ps:
        raise ValueError("sections 模式需要已有小标题的模板区域（当前区域没有段落）")
    norm = [normalize_anchor(_element_text(p)) for p in ps]
    anchor_pos = {}
    for entry in entries:
        hits = [i for i, text in enumerate(norm) if text == entry["anchor_norm"]]
        if len(hits) != 1:
            available = [t for t in norm if t][:8]
            raise ValueError(
                "sections 锚点%s：%r；模板现有短标题示例：%s" % (
                    "未找到" if not hits else "出现多次", entry["anchor"],
                    available))
        anchor_pos[entry["anchor_norm"]] = hits[0]
    # Keep one template blank paragraph as the body-style template.
    blanks = [p for p in ps if _is_blank_placeholder(p)]
    if blanks:
        body_ppr, body_rpr = _first_ppr(blanks[0]), _first_rpr(blanks[0])
    elif len(ps) > 1:
        body_ppr, body_rpr = _first_ppr(ps[1]), _first_rpr(ps[1])
    else:
        body_ppr, body_rpr = _first_ppr(ps[0]), _first_rpr(ps[0])
    # Remove all empty placeholder lines in this region, not only under the
    # headings we are about to fill: a sectioned region should be clean.
    for p in blanks:
        container.remove(p)
    for entry in entries:
        anchor_el = None
        for p in container.findall(W + "p"):
            if normalize_anchor(_element_text(p)) == entry["anchor_norm"]:
                anchor_el = p
                break
        if anchor_el is None:  # defensive: should be impossible after validation
            raise ValueError("sections 锚点消失：%r" % entry["anchor"])
        nums = entry.get("nums")
        pos = list(container).index(anchor_el)
        for i, line in enumerate(entry["lines"]):
            p = _new_paragraph(body_ppr, body_rpr, line)
            _apply_typography(p, body_spec)
            if nums and i < len(nums) and nums[i]:
                apply_numpr(p, nums[i])
            container.insert(pos + 1 + i, p)


def _make_text(text):
    t = ET.Element(W + "t")
    t.set(XML_SPACE, "preserve")
    t.text = str(text)
    return t


def _first_rpr(p):
    for run in p.iter(W + "r"):
        r_pr = run.find(W + "rPr")
        if r_pr is not None:
            return copy.deepcopy(r_pr)
    return None


def _first_ppr(p):
    p_pr = p.find(W + "pPr")
    return copy.deepcopy(p_pr) if p_pr is not None else None


def _new_paragraph(ppr, rpr, text):
    p = ET.Element(W + "p")
    if ppr is not None:
        ppr = copy.deepcopy(ppr)
        num_pr = ppr.find(W + "numPr")
        if num_pr is not None:
            ppr.remove(num_pr)
        p.append(ppr)
    run = ET.SubElement(p, W + "r")
    if rpr is not None:
        run.append(copy.deepcopy(rpr))
    run.append(_make_text(text))
    return p


def _normalize_typography(typography):
    """Return (heading_spec, body_spec); both may be None.

    Accepted: None / "inherit_template" / {"body": {...}, "heading": {...}} /
    simple {"east_asia_font": ..., ...} (treated as body) / {"overrides": ...}.
    """
    if not typography or isinstance(typography, str):
        return None, None
    if not isinstance(typography, dict):
        raise ValueError("typography 必须是 dict、'inherit_template' 或 None")
    if "overrides" in typography:
        typography = typography.get("overrides") or {}
    if not typography:
        return None, None
    allowed = {"east_asia_font", "latin_font", "size_pt", "bold",
               "line_spacing_pt", "line_rule", "first_line_chars", "alignment",
               "space_before_pt", "space_after_pt"}
    if "body" in typography or "heading" in typography:
        heading = typography.get("heading") or None
        body = typography.get("body") or None
    else:
        heading, body = None, typography
    for spec in (heading, body):
        if spec is not None:
            if not isinstance(spec, dict):
                raise ValueError("typography 的 body/heading 必须是对象")
            extra = set(spec) - allowed
            if extra:
                raise ValueError("未知 typography 字段：%s" % "、".join(sorted(extra)))
    return heading, body


def _ensure_child(parent, tag, first=False):
    child = parent.find(W + tag)
    if child is None:
        child = ET.Element(W + tag)
        if first:
            parent.insert(0, child)
        else:
            parent.append(child)
    return child


def _apply_typography(paragraph, spec):
    """Apply optional font/size/spacing overrides to one generated paragraph."""
    if not spec:
        return
    p_pr = _ensure_child(paragraph, "pPr", first=True)
    if spec.get("alignment") is not None:
        mapping = {"left": "left", "center": "center", "right": "right",
                   "both": "both", "justify": "both", "justified": "both"}
        value = str(spec["alignment"]).strip().lower()
        if value not in mapping:
            raise ValueError("未知 alignment：%r（left/center/right/both）" % spec["alignment"])
        _ensure_child(p_pr, "jc").set(W + "val", mapping[value])
    if spec.get("first_line_chars") is not None:
        ind = _ensure_child(p_pr, "ind")
        ind.set(W + "firstLineChars", str(int(round(float(spec["first_line_chars"]) * 100))))
        ind.attrib.pop(W + "firstLine", None)
    uses_spacing = any(spec.get(k) is not None for k in
                       ("line_spacing_pt", "space_before_pt", "space_after_pt"))
    if uses_spacing:
        spacing = _ensure_child(p_pr, "spacing")
        if spec.get("line_spacing_pt") is not None:
            spacing.set(W + "line", str(int(round(float(spec["line_spacing_pt"]) * 20))))
            spacing.set(W + "lineRule", str(spec.get("line_rule") or "exact"))
        if spec.get("space_before_pt") is not None:
            spacing.set(W + "before", str(int(round(float(spec["space_before_pt"]) * 20))))
        if spec.get("space_after_pt") is not None:
            spacing.set(W + "after", str(int(round(float(spec["space_after_pt"]) * 20))))
    for run in paragraph.findall(W + "r"):
        has_run_override = any(spec.get(k) is not None for k in
                               ("east_asia_font", "latin_font", "size_pt", "bold"))
        if not has_run_override:
            continue
        r_pr = run.find(W + "rPr")
        if r_pr is None:
            r_pr = ET.Element(W + "rPr")
            run.insert(0, r_pr)
        if spec.get("east_asia_font") is not None or spec.get("latin_font") is not None:
            rf = _ensure_child(r_pr, "rFonts", first=True)
            if spec.get("east_asia_font") is not None:
                rf.set(W + "eastAsia", str(spec["east_asia_font"]))
                rf.attrib.pop(W + "eastAsiaTheme", None)
            if spec.get("latin_font") is not None:
                rf.set(W + "ascii", str(spec["latin_font"]))
                rf.set(W + "hAnsi", str(spec["latin_font"]))
                rf.attrib.pop(W + "asciiTheme", None)
                rf.attrib.pop(W + "hAnsiTheme", None)
        if spec.get("size_pt") is not None:
            half_points = str(int(round(float(spec["size_pt"]) * 2)))
            _ensure_child(r_pr, "sz").set(W + "val", half_points)
            _ensure_child(r_pr, "szCs").set(W + "val", half_points)
        if spec.get("bold") is not None:
            for tag in ("b", "bCs"):
                node = r_pr.find(W + tag)
                if spec["bold"] and node is None:
                    ET.SubElement(r_pr, W + tag)
                elif not spec["bold"] and node is not None:
                    r_pr.remove(node)


def _find_table_cell(root, locator):
    tables = root.find(W + "body").findall(W + "tbl")
    t, r, c = locator["table"], locator["row"], locator["cell"]
    if not (0 <= t < len(tables)):
        raise ValueError("表格定位越界：%r" % locator)
    rows = tables[t].findall(W + "tr")
    if not (0 <= r < len(rows)):
        raise ValueError("表格行定位越界：%r" % locator)
    cells = rows[r].findall(W + "tc")
    if not (0 <= c < len(cells)):
        raise ValueError("表格单元格定位越界：%r" % locator)
    cell = cells[c]
    for depth, step in enumerate(locator.get("nested") or []):
        nested_tables = cell.findall(W + "tbl")
        nt, nr, nc = step["table"], step["row"], step["cell"]
        if not (0 <= nt < len(nested_tables)):
            raise ValueError("嵌套表格定位越界（第 %d 层）：%r" % (depth + 1, locator))
        nested_rows = nested_tables[nt].findall(W + "tr")
        if not (0 <= nr < len(nested_rows)):
            raise ValueError("嵌套表格行定位越界（第 %d 层）：%r" % (depth + 1, locator))
        nested_cells = nested_rows[nr].findall(W + "tc")
        if not (0 <= nc < len(nested_cells)):
            raise ValueError("嵌套表格单元格定位越界（第 %d 层）：%r" % (depth + 1, locator))
        cell = nested_cells[nc]
    return cell


def _fill_table_cell(cell, lines, mode="replace", typography=None,
                     line_numbering=None):
    heading_spec, body_spec = typography if typography is not None else (None, None)
    if cell.find(W + "tbl") is not None:
        raise ValueError("暂不支持替换含嵌套表格的单元格")
    ps = cell.findall(W + "p")
    if not ps:
        p = ET.SubElement(cell, W + "p")
        ps = [p]
    head, body = ps[0], (ps[1] if len(ps) > 1 else ps[0])
    head_ppr, head_rpr = _first_ppr(head), _first_rpr(head)
    body_ppr, body_rpr = _first_ppr(body), _first_rpr(body)
    if mode == "append":
        for i, line in enumerate(lines):
            p = _new_paragraph(body_ppr, body_rpr, line)
            _apply_typography(p, body_spec)
            if line_numbering and line_numbering[i]:
                apply_numpr(p, line_numbering[i])
            cell.append(p)
        return
    if mode == "after_first":
        for p in ps[1:]:
            cell.remove(p)
        for i, line in enumerate(lines):
            p = _new_paragraph(body_ppr, body_rpr, line)
            _apply_typography(p, body_spec)
            if line_numbering and line_numbering[i]:
                apply_numpr(p, line_numbering[i])
            cell.append(p)
        return
    if mode != "replace":
        raise ValueError("未知写入模式：%s" % mode)
    for p in ps:
        cell.remove(p)
    for i, line in enumerate(lines):
        ppr = head_ppr if i == 0 else body_ppr
        rpr = head_rpr if i == 0 else body_rpr
        p = _new_paragraph(ppr, rpr, line)
        _apply_typography(p, heading_spec if i == 0 else body_spec)
        if line_numbering and line_numbering[i]:
            apply_numpr(p, line_numbering[i])
        cell.append(p)


def _fill_body_paragraph(body, locator, lines, mode="replace", typography=None,
                         line_numbering=None):
    _heading_spec, body_spec = typography if typography is not None else (None, None)
    paragraphs = body.findall(W + "p")
    idx = locator["paragraph_index"]
    if not (0 <= idx < len(paragraphs)):
        raise ValueError("段落定位越界：%r" % locator)
    original = paragraphs[idx]
    ppr, rpr = _first_ppr(original), _first_rpr(original)
    new = [_new_paragraph(ppr, rpr, line) for line in lines]
    for i, p in enumerate(new):
        _apply_typography(p, body_spec)
        if line_numbering and line_numbering[i]:
            apply_numpr(p, line_numbering[i])
    parent = body
    if mode == "append":
        pos = list(parent).index(original) + 1
        for i, p in enumerate(new):
            parent.insert(pos + i, p)
    else:
        pos = list(parent).index(original)
        parent.remove(original)
        for i, p in enumerate(new):
            parent.insert(pos + i, p)


def _fill_container(container, lines, mode="replace", typography=None,
                    line_numbering=None):
    """Replace/append all direct paragraphs of a text box or content control."""
    heading_spec, body_spec = typography if typography is not None else (None, None)
    ps = container.findall(W + "p")
    if not ps:
        p = ET.SubElement(container, W + "p")
        ps = [p]
    head = ps[0]
    body = ps[1] if len(ps) > 1 else ps[0]
    head_ppr, head_rpr = _first_ppr(head), _first_rpr(head)
    body_ppr, body_rpr = _first_ppr(body), _first_rpr(body)
    if mode in ("replace", "after_first"):
        first_index = list(container).index(head)
        for p in ps:
            container.remove(p)
        for i, line in enumerate(lines):
            ppr = head_ppr if i == 0 else body_ppr
            rpr = head_rpr if i == 0 else body_rpr
            p = _new_paragraph(ppr, rpr, line)
            _apply_typography(p, heading_spec if i == 0 else body_spec)
            if line_numbering and line_numbering[i]:
                apply_numpr(p, line_numbering[i])
            container.insert(first_index + i, p)
        return
    if mode == "append":
        for i, line in enumerate(lines):
            p = _new_paragraph(body_ppr, body_rpr, line)
            _apply_typography(p, body_spec)
            if line_numbering and line_numbering[i]:
                apply_numpr(p, line_numbering[i])
            container.append(p)
        return
    raise ValueError("未知写入模式：%s" % mode)


def _fill_inline_control(sdt, lines, mode="replace", typography=None):
    """Replace/add inline runs inside an inline w:sdt (newlines as w:br)."""
    content = sdt.find(W + "sdtContent")
    if content is None:
        raise ValueError("内联内容控件缺少 w:sdtContent")
    _heading_spec, body_spec = typography if typography is not None else (None, None)
    first_rpr = None
    for run in content.iter(W + "r"):
        rpr = run.find(W + "rPr")
        if rpr is not None:
            first_rpr = copy.deepcopy(rpr)
            break
    if mode == "append":
        has_text = bool("".join(t.text or "" for t in content.iter(W + "t")).strip())
        if has_text:
            br = ET.SubElement(content, W + "r")
            ET.SubElement(br, W + "br")
    else:
        for child in list(content):
            content.remove(child)
    p = ET.Element(W + "p")
    for i, line in enumerate(lines):
        if i > 0:
            br = ET.SubElement(p, W + "r")
            ET.SubElement(br, W + "br")
        run = ET.Element(W + "r")
        if first_rpr is not None:
            run.append(copy.deepcopy(first_rpr))
        run.append(_make_text(line))
        p.append(run)
    _apply_typography(p, body_spec)
    for child in list(p):
        if child.tag != W + "pPr":
            content.append(child)


def _write_package(template_path, out_path, replacements, new_parts=None):
    template_path, out_path = Path(template_path).resolve(), Path(out_path).resolve()
    if template_path == out_path:
        raise ValueError("输出路径不能覆盖模板本身，请另存为新文件")
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with ZipFile(template_path) as zin:
        entries = [(info, zin.read(info.filename)) for info in zin.infolist()]
        existing_names = set(zin.namelist())
    fd, tmp_name = tempfile.mkstemp(prefix=".lab-report-", suffix=".docx",
                                    dir=str(out_path.parent))
    os.close(fd)
    tmp = Path(tmp_name)
    try:
        with ZipFile(tmp, "w", ZIP_DEFLATED) as zout:
            for info, data in entries:
                zout.writestr(info, replacements.get(info.filename, data))
            for name, data in (new_parts or {}).items():
                if name in existing_names:
                    raise ValueError("新增部件与已有部件重名：%s" % name)
                info = ZipInfo(name)
                info.compress_type = ZIP_DEFLATED
                zout.writestr(info, data)
        with ZipFile(tmp) as check:
            if check.testzip() is not None:
                raise ValueError("生成的 docx 压缩包完整性检查失败")
            for name in replacements:
                if name.lower().endswith(".xml") or name.endswith(".rels"):
                    ET.fromstring(check.read(name))
        os.replace(str(tmp), str(out_path))
    finally:
        if tmp.exists():
            tmp.unlink()


def render_document(template_path, out_path, contract, parts, content, selected_ids=None,
                    typography=None, numbering=None,
                    allow_append=False, allow_readonly=False):
    """Fill selected confirmed parts of a template.

    ``parts`` is the user-confirmed list. Each part has id, locator and optional
    write_mode: replace (default) / after_first (table cell) / sections / append.
    ``sections`` expects content ``{anchor_heading: text_or_lines}`` and fills
    below existing template subheadings, clearing blank placeholder paragraphs.
    ``append`` is risky by default (can pile content at the end of a structured
    cell), so callers must opt in with ``allow_append=True``.
    ``content`` maps part id -> string or list of strings (each line = paragraph).
    ``numbering="word_auto"`` converts explicit leading list markers (1. / 一、)
    into real Word automatic numbering (numPr + numbering.xml).
    Returns a small manifest dict.
    """
    template_path, out_path = Path(template_path), Path(out_path)
    by_id = {p["id"]: p for p in parts}
    selected = list(selected_ids) if selected_ids is not None else list(by_id)
    unknown = [pid for pid in selected if pid not in by_id]
    if unknown:
        raise ValueError("本次填充包含未知部分：%s" % "、".join(unknown))
    if selected_ids is None:
        selected = [p["id"] for p in parts if p.get("fillable", True)]
    for pid in selected:
        if pid not in content:
            raise ValueError("选中部分缺少内容：%s" % pid)
    for pid in selected:
        mode = by_id[pid].get("write_mode", "replace")
        if mode not in WRITE_MODES:
            raise ValueError("未知写入模式：%s（允许：%s）" %
                             (mode, " / ".join(WRITE_MODES)))
        value = content[pid]
        section_like = isinstance(value, dict) or (
            isinstance(value, list) and any(isinstance(x, dict) for x in value))
        if mode != "sections" and section_like:
            raise ValueError(
                "sections 形式的内容（锚点映射）只能配 write_mode=sections；"
                "part %s 当前 write_mode=%s，请改 write_mode 或改回普通行数组。" %
                (pid, mode))
    readonly_selected = [pid for pid in selected
                         if not by_id[pid].get("fillable", True)]
    if readonly_selected and not allow_readonly:
        raise ValueError(
            "选中的 part 被标为只读（fillable=false），可能是模板已给全内容的区域：%s。"
            "请勿用 --only / 填充范围把它加入；如确需填写，先 part-set --fillable true，"
            "或显式确认 --allow-readonly。" % "、".join(readonly_selected))
    append_selected = [pid for pid in selected
                       if by_id[pid].get("write_mode", "replace") == "append"]
    if append_selected and not allow_append:
        raise ValueError(
            "write_mode=append 默认被拦截：整块追加会越过模板小标题、落到单元格末尾，"
            "造成标题/内容错位或过度填充。请改用 sections（模板有多个小标题）、"
            "after_first 或 replace；如用户明确要求整块追加，请显式加 --allow-append。"
            "涉及部分：%s" % "、".join(append_selected))
    typography = _normalize_typography(typography)
    numbering_mode = normalize_numbering_mode(numbering)
    plans, section_plans = {}, {}
    for pid in selected:
        if by_id[pid].get("write_mode", "replace") == "sections":
            entries = parse_section_spec(content[pid])
            for entry in entries:
                entry["nums"] = None
            section_plans[pid] = {"entries": entries}
    if numbering_mode == "word_auto":
        from .numbering import analyze_lines
        for pid in selected:
            if pid in section_plans:
                entries = section_plans[pid]["entries"]
                flat = []
                for entry in entries:
                    flat.extend(entry["lines"])
                cleaned, styles = analyze_lines(flat)
                pos = 0
                for entry in entries:
                    n = len(entry["lines"])
                    entry["lines"] = cleaned[pos:pos + n]
                    pos += n
                section_plans[pid]["styles"] = styles
                continue
            lines = _split_lines(content[pid])
            cleaned, styles = analyze_lines(lines)
            plans[pid] = {"lines": cleaned, "styles": styles}
    pairs = []
    if numbering_mode == "word_auto":
        for pid in selected:
            styles = (section_plans[pid]["styles"]
                      if pid in section_plans else plans[pid]["styles"])
            for style in styles:
                if style:
                    pairs.append((pid, style))
    num_alloc, num_changes, num_info = {}, {"replacements": {}, "new_parts": {}}, {}
    if pairs:
        from .numbering import prepare_numbering
        num_alloc, num_changes, num_info = prepare_numbering(template_path, pairs)
    for pid, sp in section_plans.items():
        styles = sp.get("styles")
        if not styles:
            continue
        pos = 0
        for entry in sp["entries"]:
            n = len(entry["lines"])
            entry["nums"] = [num_alloc.get((pid, st)) if st else None
                             for st in styles[pos:pos + n]]
            pos += n

    root, original_xml = _read_root(template_path)
    body = root.find(W + "body")
    extra_roots = {}
    for pid in selected:
        part = by_id[pid]
        locator = part.get("locator", {})
        plan = plans.get(pid)
        lines = plan["lines"] if plan else _split_lines(content[pid])
        line_numbering = None
        if plan is not None:
            line_numbering = [num_alloc.get((pid, st)) if st else None
                              for st in plan["styles"]]
        mode = part.get("write_mode", "replace")
        kind = locator.get("kind")
        if mode == "sections":
            entries = section_plans[pid]["entries"]
            if kind == "table_cell":
                _fill_sections(_find_table_cell(root, locator), entries,
                               typography=typography)
            elif kind == "textbox":
                textboxes = iter_textboxes(root)
                i = int(locator["textbox"])
                if not (0 <= i < len(textboxes)):
                    raise ValueError("文本框定位越界：%r" % locator)
                _fill_sections(textboxes[i], entries, typography=typography)
            elif kind == "content_control":
                sdts = block_content_controls(root)
                i = int(locator["sdt"])
                if not (0 <= i < len(sdts)):
                    raise ValueError("内容控件定位越界：%r" % locator)
                content_el = sdts[i].find(W + "sdtContent")
                _fill_sections(content_el, entries, typography=typography)
            else:
                raise ValueError(
                    "write_mode=sections 只支持 table_cell / textbox / content_control；"
                    "当前 locator kind=%r" % kind)
            continue
        if kind == "table_cell":
            cell = _find_table_cell(root, locator)
            _fill_table_cell(cell, lines, mode, typography=typography,
                             line_numbering=line_numbering)
        elif kind == "body_paragraph":
            _fill_body_paragraph(body, locator, lines, mode, typography=typography,
                                 line_numbering=line_numbering)
        elif kind == "textbox":
            textboxes = iter_textboxes(root)
            i = int(locator["textbox"])
            if not (0 <= i < len(textboxes)):
                raise ValueError("文本框定位越界：%r" % locator)
            _fill_container(textboxes[i], lines, mode, typography=typography,
                            line_numbering=line_numbering)
        elif kind == "content_control":
            sdts = block_content_controls(root)
            i = int(locator["sdt"])
            if not (0 <= i < len(sdts)):
                raise ValueError("内容控件定位越界：%r" % locator)
            content_el = sdts[i].find(W + "sdtContent")
            _fill_container(content_el, lines, mode, typography=typography,
                            line_numbering=line_numbering)
        elif kind == "inline_content_control":
            if line_numbering and any(line_numbering):
                raise ValueError("内联内容控件不支持 Word 自动编号（请用 template_order 或改为块级控件）")
            sdts = inline_content_controls(root)
            i = int(locator["sdt"])
            if not (0 <= i < len(sdts)):
                raise ValueError("内联内容控件定位越界：%r" % locator)
            _fill_inline_control(sdts[i], lines, mode, typography=typography)
        elif kind == "header_footer_paragraph":
            part_name = locator.get("part", "")
            if not re.fullmatch(r"word/(?:header|footer)\d*\.xml", part_name):
                raise ValueError("页眉页脚部件名无效：%r" % part_name)
            if part_name not in extra_roots:
                extra_roots[part_name] = _read_xml_part(template_path, part_name)
            _fill_body_paragraph(extra_roots[part_name][0],
                                 {"paragraph_index": locator["paragraph_index"]},
                                 lines, mode, typography=typography,
                                 line_numbering=line_numbering)
        else:
            raise ValueError("不支持的 locator：%r" % locator)
    replacements = {"word/document.xml": _serialize_document(root, original_xml)}
    for part_name, (part_root, part_original) in extra_roots.items():
        replacements[part_name] = _serialize_document(part_root, part_original)
    new_parts = {}
    if pairs:
        replacements.update(num_changes.get("replacements") or {})
        new_parts.update(num_changes.get("new_parts") or {})
    _write_package(template_path, out_path, replacements, new_parts)
    result = {
        "output": str(out_path),
        "written_part_ids": selected,
        "untouched_part_ids": [p["id"] for p in parts if p["id"] not in selected],
        "write_modes": {pid: by_id[pid].get("write_mode", "replace")
                        for pid in selected},
        "template": str(template_path),
        "changed_parts": sorted(replacements) + sorted(new_parts),
    }
    if numbering_mode == "word_auto":
        result["numbering"] = {
            "mode": numbering_mode,
            "converted_lines": sum(
                1 for pid in selected
                for st in (section_plans[pid]["styles"]
                           if pid in section_plans else plans[pid]["styles"]) if st),
            "nums": num_info.get("nums", 0),
            "existing_numbering_part": num_info.get("existing_numbering_part"),
        }
    return result
