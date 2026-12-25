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
from zipfile import ZipFile, ZIP_DEFLATED

from .ooxml import W, paragraph_text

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
    with ZipFile(docx_path) as zf:
        xml_bytes = zf.read("word/document.xml")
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
            start = xml.find(b"<w:document ")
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
    return cells[c]


def _fill_table_cell(cell, lines, mode="replace"):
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
        for line in lines:
            cell.append(_new_paragraph(body_ppr, body_rpr, line))
        return
    if mode == "after_first":
        for p in ps[1:]:
            cell.remove(p)
        for line in lines:
            cell.append(_new_paragraph(body_ppr, body_rpr, line))
        return
    if mode != "replace":
        raise ValueError("未知写入模式：%s" % mode)
    for p in ps:
        cell.remove(p)
    for i, line in enumerate(lines):
        ppr = head_ppr if i == 0 else body_ppr
        rpr = head_rpr if i == 0 else body_rpr
        cell.append(_new_paragraph(ppr, rpr, line))


def _fill_body_paragraph(body, locator, lines, mode="replace"):
    paragraphs = body.findall(W + "p")
    idx = locator["paragraph_index"]
    if not (0 <= idx < len(paragraphs)):
        raise ValueError("段落定位越界：%r" % locator)
    original = paragraphs[idx]
    ppr, rpr = _first_ppr(original), _first_rpr(original)
    new = [_new_paragraph(ppr, rpr, line) for line in lines]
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


def _write_package(template_path, out_path, document_xml):
    template_path, out_path = Path(template_path).resolve(), Path(out_path).resolve()
    if template_path == out_path:
        raise ValueError("输出路径不能覆盖模板本身，请另存为新文件")
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with ZipFile(template_path) as zin:
        entries = [(info, zin.read(info.filename)) for info in zin.infolist()]
    fd, tmp_name = tempfile.mkstemp(prefix=".lab-report-", suffix=".docx",
                                    dir=str(out_path.parent))
    os.close(fd)
    tmp = Path(tmp_name)
    try:
        with ZipFile(tmp, "w", ZIP_DEFLATED) as zout:
            for info, data in entries:
                if info.filename == "word/document.xml":
                    zout.writestr(info, document_xml)
                else:
                    zout.writestr(info, data)
        with ZipFile(tmp) as check:
            if check.testzip() is not None:
                raise ValueError("生成的 docx 压缩包完整性检查失败")
            ET.fromstring(check.read("word/document.xml"))
        os.replace(str(tmp), str(out_path))
    finally:
        if tmp.exists():
            tmp.unlink()


def render_document(template_path, out_path, contract, parts, content, selected_ids=None):
    """Fill selected confirmed parts of a template.

    ``parts`` is the user-confirmed list. Each part has id, locator and optional
    write_mode: replace (default) / after_first (table cell) / append.
    ``content`` maps part id -> string or list of strings (each line = paragraph).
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
    root, original_xml = _read_root(template_path)
    body = root.find(W + "body")
    for pid in selected:
        part = by_id[pid]
        locator = part.get("locator", {})
        lines = _split_lines(content[pid])
        mode = part.get("write_mode", "replace")
        if locator.get("kind") == "table_cell":
            cell = _find_table_cell(root, locator)
            _fill_table_cell(cell, lines, mode)
        elif locator.get("kind") == "body_paragraph":
            _fill_body_paragraph(body, locator, lines, mode)
        else:
            raise ValueError("不支持的 locator：%r" % locator)
    xml = _serialize_document(root, original_xml)
    _write_package(template_path, out_path, xml)
    return {
        "output": str(out_path),
        "written_part_ids": selected,
        "untouched_part_ids": [p["id"] for p in parts if p["id"] not in selected],
        "template": str(template_path),
    }
