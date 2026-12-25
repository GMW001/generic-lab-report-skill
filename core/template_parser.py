# -*- coding: utf-8 -*-
"""Read a Word template as a generic list of editable regions.

This is deliberately independent of the data-structures template. It does not
decide which regions are "parts": that is confirmed during onboarding.
"""
from collections import Counter
import hashlib
import json
from pathlib import Path
import re
from zipfile import ZipFile

from .ooxml import W, cell_paragraphs, paragraph_text, read_document


def _norm(text):
    return re.sub(r"\s+", "", text or "")


def _cell_span(tc):
    tc_pr = tc.find(W + "tcPr")
    if tc_pr is None:
        return None, None
    span = tc_pr.find(W + "gridSpan")
    vmerge = tc_pr.find(W + "vMerge")
    return (
        span.get(W + "val") if span is not None else None,
        vmerge.get(W + "val") if vmerge is not None else ("continue" if vmerge is not None else None),
    )


def _typography_hints(root, limit=5):
    """Return frequent font/size/line-spacing hints found in run/paragraph props."""
    fonts, sizes, spacing = Counter(), Counter(), Counter()
    for p in root.iter(W + "p"):
        if not paragraph_text(p):
            continue
        p_pr = p.find(W + "pPr")
        if p_pr is not None:
            sp = p_pr.find(W + "spacing")
            if sp is not None and sp.get(W + "line"):
                spacing["%s/%s" % (sp.get(W + "line"), sp.get(W + "lineRule") or "auto")] += 1
        for r in p.findall(W + "r"):
            if not "".join(t.text or "" for t in r.iter(W + "t")).strip():
                continue
            r_pr = r.find(W + "rPr")
            if r_pr is None:
                continue
            r_fonts = r_pr.find(W + "rFonts")
            if r_fonts is not None:
                key = "%s + %s" % (
                    r_fonts.get(W + "eastAsia") or "?",
                    r_fonts.get(W + "ascii") or "?",
                )
                fonts[key] += 1
            sz = r_pr.find(W + "sz")
            if sz is not None and sz.get(W + "val"):
                try:
                    sizes["%.1fpt" % (int(sz.get(W + "val")) / 2)] += 1
                except ValueError:
                    pass
    return {
        "eastAsia_ascii_fonts": fonts.most_common(limit),
        "sizes": sizes.most_common(limit),
        "line_spacing_raw": spacing.most_common(limit),
    }


def _fingerprint(body, regions):
    """Stable structural fingerprint: titles, table geometry and normalized text."""
    tables = []
    for table in body.findall(W + "tbl"):
        rows = []
        for tr in table.findall(W + "tr"):
            rows.append([_norm("".join(t.text or "" for t in tc.iter(W + "t")))
                         for tc in tr.findall(W + "tc")])
        tables.append(rows)
    paragraphs = [_norm(paragraph_text(p)) for p in body.findall(W + "p")
                  if paragraph_text(p)]
    skeleton = {"tables": tables, "paragraphs": paragraphs}
    blob = json.dumps(skeleton, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()[:16]


def _style_definitions_digest(path):
    """Include style/theme/font-table definitions so theme-level font edits are seen."""
    chunks = []
    try:
        with ZipFile(path) as zf:
            names = set(zf.namelist())
            for name in ("word/styles.xml", "word/theme/theme1.xml", "word/fontTable.xml"):
                if name in names:
                    chunks.append(name.encode("utf-8") + b"\0" + zf.read(name))
    except Exception:
        return ""
    return hashlib.sha256(b"\0".join(chunks)).hexdigest()[:16]


def _style_fingerprint(root, hints, style_definitions_digest=""):
    """Fingerprint visible typography hints and page setup (not the file hash)."""
    def values(pairs):
        return sorted(str(value) for value, _count in pairs)

    setup = []
    for sect in root.iter(W + "sectPr"):
        item = {}
        for tag in ("pgSz", "pgMar", "cols"):
            node = sect.find(W + tag)
            if node is not None:
                item[tag] = {k.split("}")[-1]: v for k, v in sorted(node.attrib.items())}
        if item:
            setup.append(item)
    skeleton = {
        "fonts": values(hints.get("eastAsia_ascii_fonts", [])),
        "sizes": values(hints.get("sizes", [])),
        "line_spacing": values(hints.get("line_spacing_raw", [])),
        "page_setup": setup,
        "style_definitions": style_definitions_digest,
    }
    blob = json.dumps(skeleton, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()[:16]


def inspect_template(path):
    """Return a JSON-serializable TemplateContract candidate (no user decisions)."""
    path = Path(path).resolve()
    root = read_document(path)
    body = root.find(W + "body")
    if body is None:
        raise ValueError("文档缺少 w:body")

    regions = []
    table_shapes = []
    table_no = 0
    body_children = list(body)
    paragraph_cursor = 0
    for child_index, child in enumerate(body_children):
        if child.tag == W + "p":
            current_para = paragraph_cursor
            paragraph_cursor += 1
            text = paragraph_text(child)
            if not text:
                continue
            regions.append({
                "id": "p%d" % current_para,
                "type": "body_paragraph",
                "locator": {"kind": "body_paragraph", "paragraph_index": current_para},
                "text": text,
                "char_count": len(text),
                "paragraph_count": 1,
                "table": None,
            })
        elif child.tag == W + "tbl":
            rows = child.findall(W + "tr")
            shapes = []
            for row_no, tr in enumerate(rows):
                cells = tr.findall(W + "tc")
                shapes.append(len(cells))
                for cell_no, tc in enumerate(cells):
                    paragraphs = cell_paragraphs(tc)
                    text = "\n".join(x for x in paragraphs if x)
                    grid_span, vmerge = _cell_span(tc)
                    regions.append({
                        "id": "t%d_r%d_c%d" % (table_no, row_no, cell_no),
                        "type": "table_cell",
                        "locator": {"kind": "table_cell", "table": table_no,
                                    "row": row_no, "cell": cell_no},
                        "text": text,
                        "char_count": len(text),
                        "paragraph_count": len(paragraphs),
                        "table": table_no,
                        "row": row_no,
                        "cell": cell_no,
                        "grid_span": grid_span,
                        "vmerge": vmerge,
                    })
            table_shapes.append({"rows": len(rows), "cells_per_row": shapes})
            table_no += 1

    hints = _typography_hints(root)
    return {
        "schema_version": 1,
        "template_name": path.stem,
        "structure_fingerprint": _fingerprint(body, regions),
        "style_fingerprint": _style_fingerprint(root, hints, _style_definitions_digest(path)),
        "summary": {
            "tables": table_no,
            "table_shapes": table_shapes,
            "regions": len(regions),
            "nonempty_regions": sum(1 for r in regions if r["text"].strip()),
            "top_level_paragraphs": sum(1 for r in regions if r["type"] == "body_paragraph"),
        },
        "typography_hints": hints,
        "regions": regions,
        "notes": [
            "候选区域未经用户确认；填充部分和编号需要在首次学习时确认。",
            "模板指纹只由文字/表格结构生成，不使用文件哈希。",
            "样式指纹由字体/字号/行距线索、页面设置和样式/主题定义生成；样式变化时需确认是否更新档案。",
        ],
    }
