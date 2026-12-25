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


def cell_paragraphs(tc):
    return [paragraph_text(p) for p in tc.findall(W + "p")]
