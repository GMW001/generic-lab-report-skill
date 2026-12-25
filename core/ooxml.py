# -*- coding: utf-8 -*-
"""Small OOXML helpers used by the prototype core. Standard library only."""
from pathlib import Path
import xml.etree.ElementTree as ET
from zipfile import ZipFile

W_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
W = "{%s}" % W_NS


def read_document(path):
    """Read word/document.xml from a .docx without touching the package."""
    path = Path(path)
    if path.suffix.lower() != ".docx":
        raise ValueError("只支持 .docx 模板：%s" % path)
    try:
        with ZipFile(path) as zf:
            return ET.fromstring(zf.read("word/document.xml"))
    except Exception as exc:
        raise ValueError("无法读取 Word 文档：%s" % exc) from exc


def paragraph_text(p):
    return "".join(node.text or "" for node in p.iter(W + "t")).strip()


def _text_nodes(node, skip_tags=()):
    for child in node:
        if child.tag in skip_tags:
            continue
        if child.tag == W + "t":
            yield child
        else:
            yield from _text_nodes(child, skip_tags)


def paragraph_text_without_textboxes(p):
    return "".join(node.text or "" for node in
                   _text_nodes(p, (W + "txbxContent",))).strip()


def paragraph_text_without_sdt(p):
    return "".join(node.text or "" for node in _text_nodes(p, (W + "sdt",))).strip()


def paragraph_text_without_objects(p):
    return "".join(node.text or "" for node in
                   _text_nodes(p, (W + "txbxContent", W + "sdt"))).strip()


def cell_paragraphs(tc):
    return [paragraph_text(p) for p in tc.findall(W + "p")]


def iter_textboxes(root):
    """Return w:txbxContent nodes in document order."""
    return list(root.iter(W + "txbxContent"))


def block_content_controls(root):
    """Return block-level content controls (w:sdt containing direct w:p).

    Inline controls inside a paragraph are intentionally skipped; their text is
    part of the outer paragraph and should be edited there.
    """
    parents = {child: parent for parent in root.iter() for child in parent}
    result = []
    for sdt in root.iter(W + "sdt"):
        content = sdt.find(W + "sdtContent")
        if content is None or content.find(W + "p") is None:
            continue
        anc = parents.get(sdt)
        inside_para_or_sdt = False
        while anc is not None:
            if anc.tag in (W + "p", W + "sdt"):
                inside_para_or_sdt = True
                break
            anc = parents.get(anc)
        if not inside_para_or_sdt:
            result.append(sdt)
    return result


def inline_content_controls(root):
    """Return outermost inline w:sdt controls located inside a paragraph."""
    parents = {child: parent for parent in root.iter() for child in parent}
    result = []
    for sdt in root.iter(W + "sdt"):
        content = sdt.find(W + "sdtContent")
        if content is None:
            continue
        anc = parents.get(sdt)
        inside_p = inside_sdt = inside_txbx = False
        while anc is not None:
            if anc.tag == W + "p":
                inside_p = True
            if anc.tag == W + "sdt":
                inside_sdt = True
            if anc.tag == W + "txbxContent":
                inside_txbx = True
            anc = parents.get(anc)
        if inside_p and not inside_sdt and not inside_txbx:
            result.append(sdt)
    return result


def text_with_breaks(element):
    """Text with w:br/w:cr treated as newlines (for inline controls)."""
    out = []

    def walk(node):
        for child in node:
            if child.tag == W + "t":
                out.append(child.text or "")
            elif child.tag in (W + "br", W + "cr"):
                out.append("\n")
            else:
                walk(child)

    walk(element)
    return "".join(out).strip()
