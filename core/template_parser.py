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
import xml.etree.ElementTree as ET
from zipfile import ZipFile

from .ooxml import (W, block_content_controls, inline_content_controls,
                    iter_textboxes, paragraph_text, paragraph_text_without_objects,
                    paragraph_text_without_sdt, paragraph_text_without_textboxes,
                    read_document, text_with_breaks)
from .parameter_report import read_font_defaults, resolve_typography_hints
from .structure_guard import analyze_region_structure

_NS_R = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
_NS_A = "http://schemas.openxmlformats.org/drawingml/2006/main"
_VML_IMAGEDATA = "{urn:schemas-microsoft-com:vml}imagedata"


def _norm(text):
    return re.sub(r"\s+", "", text or "")


def _visual_count(node):
    """Count embedded pictures/objects (drawings, VML pict, OLE objects)."""
    if node is None:
        return 0
    tags = {W + "drawing", W + "pict", W + "object"}
    return sum(1 for el in node.iter() if el.tag in tags)


def _paragraph_visuals(paragraphs):
    return [_visual_count(p) for p in paragraphs]


def _attach_layout(region, node=None, paragraphs=None, visuals=None):
    """Attach paragraph layout + generic structure hints for gates."""
    if paragraphs is None:
        paragraphs = [str(region.get("text", ""))]
    if visuals is None:
        visuals = _paragraph_visuals(node.findall(W + "p")) if node is not None else []
        if len(visuals) < len(paragraphs):
            visuals.extend([0] * (len(paragraphs) - len(visuals)))
    region["paragraphs"] = [str(x) for x in paragraphs]
    region["paragraph_visuals"] = [int(x) for x in visuals[:len(paragraphs)]]
    region["visual_count"] = _visual_count(node) if node is not None else sum(region["paragraph_visuals"])
    region["structure_hints"] = analyze_region_structure(region)
    return region


def _load_document_media(path):
    """Map rId -> media target and compute SHA-256 for embedded images."""
    rid_map, media = {}, {}
    try:
        with ZipFile(path) as zf:
            names = set(zf.namelist())
            rel_name = "word/_rels/document.xml.rels"
            if rel_name in names:
                rels = ET.fromstring(zf.read(rel_name))
                for rel in rels:
                    typ = rel.get("Type") or ""
                    if not typ.endswith("/image"):
                        continue
                    target = rel.get("Target") or ""
                    if target.startswith("/"):
                        normalized = target.lstrip("/")
                    elif target.startswith("word/"):
                        normalized = target
                    else:
                        normalized = "word/" + target
                    rid_map[rel.get("Id")] = normalized
            for target in sorted(set(rid_map.values())):
                if target in names:
                    data = zf.read(target)
                    media[target] = {"sha256": hashlib.sha256(data).hexdigest(),
                                     "bytes": len(data)}
    except Exception:
        return {}, {}
    return rid_map, media


def _media_refs(node, rid_map, media):
    """Ordered image references inside a region (duplicates preserved)."""
    refs = []
    for el in node.iter():
        rid = None
        if el.tag == "{%s}blip" % _NS_A:
            rid = el.get("{%s}embed" % _NS_R) or el.get("{%s}link" % _NS_R)
        elif el.tag == _VML_IMAGEDATA:
            rid = el.get("{%s}id" % _NS_R)
        if not rid:
            continue
        target = rid_map.get(rid)
        if not target:
            continue
        ref = {"rId": rid, "target": target}
        ref.update(media.get(target, {"sha256": None, "bytes": None}))
        refs.append(ref)
    return refs


def _region_node(root, locator):
    kind = (locator or {}).get("kind")
    if kind in ("table_cell", "nested_table_cell"):
        from .renderer import _find_table_cell
        return _find_table_cell(root, locator)
    if kind == "body_paragraph":
        body = root.find(W + "body")
        ps = body.findall(W + "p") if body is not None else []
        i = int(locator.get("paragraph_index", -1))
        return ps[i] if 0 <= i < len(ps) else None
    if kind == "textbox":
        boxes = iter_textboxes(root)
        i = int(locator.get("textbox", -1))
        return boxes[i] if 0 <= i < len(boxes) else None
    if kind == "content_control":
        sdts = block_content_controls(root)
        i = int(locator.get("sdt", -1))
        return sdts[i].find(W + "sdtContent") if 0 <= i < len(sdts) else None
    if kind == "inline_content_control":
        sdts = inline_content_controls(root)
        i = int(locator.get("sdt", -1))
        return sdts[i].find(W + "sdtContent") if 0 <= i < len(sdts) else None
    return None


def _attach_media_refs(regions, root, path):
    rid_map, media = _load_document_media(path)
    for region in regions:
        node = None
        try:
            node = _region_node(root, region.get("locator") or {})
        except Exception:
            node = None
        region["media_refs"] = _media_refs(node, rid_map, media) if node is not None else []
    return regions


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
    extra = []
    for region in regions:
        if region.get("type") in ("textbox", "content_control",
                                  "inline_content_control", "header_footer_paragraph"):
            extra.append([region["type"], region.get("locator", {}).get("part", ""),
                          _norm(region.get("text", ""))])
    if extra:
        skeleton["extra_regions"] = extra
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


def _nested_regions(tc, base_id, base_locator):
    """Collect regions inside tables nested directly in a table cell."""
    found = []
    for table_no, table in enumerate(tc.findall(W + "tbl")):
        for row_no, tr in enumerate(table.findall(W + "tr")):
            for cell_no, cell in enumerate(tr.findall(W + "tc")):
                path = [{"table": table_no, "row": row_no, "cell": cell_no}]
                locator = dict(base_locator)
                locator["nested"] = path
                rid = base_id + "".join(
                    "_nt%d_r%d_c%d" % (x["table"], x["row"], x["cell"]) for x in path)
                paragraphs = [paragraph_text_without_sdt(p)
                              for p in cell.findall(W + "p")]
                text = "\n".join(x for x in paragraphs if x)
                grid_span, vmerge = _cell_span(cell)
                region = {
                    "id": rid,
                    "type": "nested_table_cell",
                    "locator": locator,
                    "text": text,
                    "char_count": len(text),
                    "paragraph_count": len(paragraphs),
                    "table": base_locator["table"],
                    "nested_table": table_no,
                    "nested_row": row_no,
                    "nested_cell": cell_no,
                    "grid_span": grid_span,
                    "vmerge": vmerge,
                    "depth": 1,
                }
                _attach_layout(region, cell, paragraphs)
                found.append(region)
                for child in _nested_regions(cell, rid, locator):
                    child = dict(child)
                    child["locator"] = dict(child["locator"])
                    child["locator"]["nested"] = path + list(child["locator"]["nested"])
                    child["id"] = rid + child["id"][len(rid):]
                    child["depth"] = int(child.get("depth", 1)) + 1
                    found.append(child)
    return found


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
            text = paragraph_text_without_objects(child)
            if not text:
                continue
            region = {
                "id": "p%d" % current_para,
                "type": "body_paragraph",
                "locator": {"kind": "body_paragraph", "paragraph_index": current_para},
                "text": text,
                "char_count": len(text),
                "paragraph_count": 1,
                "table": None,
            }
            _attach_layout(region, child, [text], [_visual_count(child)])
            regions.append(region)
        elif child.tag == W + "tbl":
            rows = child.findall(W + "tr")
            shapes = []
            for row_no, tr in enumerate(rows):
                cells = tr.findall(W + "tc")
                shapes.append(len(cells))
                for cell_no, tc in enumerate(cells):
                    paragraphs = [paragraph_text_without_sdt(p)
                                  for p in tc.findall(W + "p")]
                    text = "\n".join(x for x in paragraphs if x)
                    grid_span, vmerge = _cell_span(tc)
                    region = {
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
                    }
                    _attach_layout(region, tc, paragraphs)
                    regions.append(region)
                    regions.extend(_nested_regions(tc, "t%d_r%d_c%d" % (
                        table_no, row_no, cell_no),
                        {"kind": "table_cell", "table": table_no,
                         "row": row_no, "cell": cell_no}))
            table_shapes.append({"rows": len(rows), "cells_per_row": shapes})
            table_no += 1

    for box_no, box in enumerate(iter_textboxes(root)):
        paragraphs = [paragraph_text(p) for p in box.findall(W + "p")]
        text = "\n".join(x for x in paragraphs if x)
        if not text:
            continue
        region = {
            "id": "txbx%d" % box_no,
            "type": "textbox",
            "locator": {"kind": "textbox", "textbox": box_no},
            "text": text,
            "char_count": len(text),
            "paragraph_count": len(paragraphs),
            "table": None,
        }
        _attach_layout(region, box, paragraphs)
        regions.append(region)

    for sdt_no, sdt in enumerate(block_content_controls(root)):
        content = sdt.find(W + "sdtContent")
        paragraphs = [paragraph_text(p) for p in content.findall(W + "p")]
        text = "\n".join(x for x in paragraphs if x)
        if not text:
            continue
        region = {
            "id": "sdt%d" % sdt_no,
            "type": "content_control",
            "locator": {"kind": "content_control", "sdt": sdt_no},
            "text": text,
            "char_count": len(text),
            "paragraph_count": len(paragraphs),
            "table": None,
        }
        _attach_layout(region, content, paragraphs)
        regions.append(region)

    for isdt_no, sdt in enumerate(inline_content_controls(root)):
        content = sdt.find(W + "sdtContent")
        text = text_with_breaks(content)
        if not text:
            continue
        region = {
            "id": "isdt%d" % isdt_no,
            "type": "inline_content_control",
            "locator": {"kind": "inline_content_control", "sdt": isdt_no},
            "text": text,
            "char_count": len(text),
            "paragraph_count": 1,
            "table": None,
        }
        _attach_layout(region, content, [text], [_visual_count(content)])
        regions.append(region)

    with ZipFile(path) as zf:
        hf_names = sorted(n for n in zf.namelist()
                          if re.fullmatch(r"word/(?:header|footer)\d*\.xml", n))
        for hf_name in hf_names:
            try:
                part_root = ET.fromstring(zf.read(hf_name))
            except ET.ParseError:
                continue
            part_kind = "header" if "header" in Path(hf_name).name else "footer"
            for para_no, para in enumerate(part_root.findall(W + "p")):
                text = paragraph_text_without_textboxes(para)
                if not text:
                    continue
                region = {
                    "id": "%s_p%d" % (Path(hf_name).stem, para_no),
                    "type": "header_footer_paragraph",
                    "locator": {"kind": "header_footer_paragraph", "part": hf_name,
                                "paragraph_index": para_no},
                    "text": text,
                    "char_count": len(text),
                    "paragraph_count": 1,
                    "table": None,
                    "part_kind": part_kind,
                }
                _attach_layout(region, para, [text], [_visual_count(para)])
                regions.append(region)

    _attach_media_refs(regions, root, path)
    hints = _typography_hints(root)
    # Add display-ready values without changing the legacy hint keys used by
    # style_fingerprint, so existing profiles keep matching.
    hints["font_defaults"] = read_font_defaults(path)
    hints["resolved"] = resolve_typography_hints(hints, path)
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
            "nested_table_cells": sum(1 for r in regions if r["type"] == "nested_table_cell"),
            "textboxes": sum(1 for r in regions if r["type"] == "textbox"),
            "content_controls": sum(1 for r in regions if r["type"] == "content_control"),
            "inline_content_controls": sum(1 for r in regions
                                           if r["type"] == "inline_content_control"),
            "header_footer_paragraphs": sum(1 for r in regions
                                            if r["type"] == "header_footer_paragraph"),
            "media_refs": sum(len(r.get("media_refs") or []) for r in regions),
        },
        "typography_hints": hints,
        "regions": regions,
        "notes": [
            "候选区域未经用户确认；填充部分和编号需要在首次学习时确认。",
            "模板指纹只由文字/表格结构生成，不使用文件哈希。",
            "样式指纹由字体/字号/行距线索、页面设置和样式/主题定义生成；样式变化时需确认是否更新档案。",
            "支持顶层/嵌套表格单元格、正文段落、文本框、块级内容控件和页眉页脚段落；嵌套表格外层单元格仍不能整体替换（其内层单元格可单独填）。",
            "structure_hints 为通用启发式：suggested_write_mode=sections 表示多个短小标题+空白占位，应使用锚点映射；template_supplied_candidate 只提示模板可能已给全内容，不是自动只读，请结合用户确认后 part-set --fillable false。",
        ],
    }
