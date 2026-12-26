# -*- coding: utf-8 -*-
"""Embed inline PNG images into a table-cell part (generic locator based)."""
import os
from pathlib import Path
import re
import tempfile
import zipfile
import xml.etree.ElementTree as ET

from .ooxml import W, block_content_controls, iter_textboxes
from .renderer import _read_root, _serialize_document, _find_table_cell

NS_WP = "http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing"
NS_A = "http://schemas.openxmlformats.org/drawingml/2006/main"
NS_PIC = "http://schemas.openxmlformats.org/drawingml/2006/picture"
NS_R = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
NS_REL = "http://schemas.openxmlformats.org/package/2006/relationships"
CT_NS = "http://schemas.openxmlformats.org/package/2006/content-types"
ET.register_namespace("wp", NS_WP)
ET.register_namespace("a", NS_A)
ET.register_namespace("pic", NS_PIC)
ET.register_namespace("r", NS_R)


def png_size(path):
    data = Path(path).read_bytes()
    if len(data) < 24 or data[:8] != b"\x89PNG\r\n\x1a\n":
        raise ValueError("不是有效 PNG：%s" % path)
    return int.from_bytes(data[16:20], "big"), int.from_bytes(data[20:24], "big")


def make_image_paragraph(rid, docpr_id, cnvpr_id, name, width_pt, px_w, px_h):
    """Build one centered inline picture paragraph (same OOXML layout as old embed_png)."""
    h_pt = width_pt * px_h / px_w
    emu = lambda pt: int(pt * 12700)
    p = ET.Element(W + "p")
    ppr = ET.SubElement(p, W + "pPr")
    ET.SubElement(ppr, W + "jc").set(W + "val", "center")
    run = ET.SubElement(p, W + "r")
    drawing = ET.SubElement(run, W + "drawing")
    inline = ET.SubElement(drawing, "{%s}inline" % NS_WP,
                           {"distT": "0", "distB": "0", "distL": "0", "distR": "0"})
    ET.SubElement(inline, "{%s}extent" % NS_WP,
                  {"cx": str(emu(width_pt)), "cy": str(emu(h_pt))})
    ET.SubElement(inline, "{%s}effectExtent" % NS_WP,
                  {"l": "0", "t": "0", "r": "0", "b": "0"})
    ET.SubElement(inline, "{%s}docPr" % NS_WP, {"id": str(docpr_id), "name": name})
    ET.SubElement(inline, "{%s}cNvGraphicFramePr" % NS_WP)
    graphic = ET.SubElement(inline, "{%s}graphic" % NS_A)
    gdata = ET.SubElement(graphic, "{%s}graphicData" % NS_A,
                          {"uri": "http://schemas.openxmlformats.org/drawingml/2006/picture"})
    pic = ET.SubElement(gdata, "{%s}pic" % NS_PIC)
    nv = ET.SubElement(pic, "{%s}nvPicPr" % NS_PIC)
    ET.SubElement(nv, "{%s}cNvPr" % NS_PIC, {"id": str(cnvpr_id), "name": name})
    ET.SubElement(nv, "{%s}cNvPicPr" % NS_PIC)
    bf = ET.SubElement(pic, "{%s}blipFill" % NS_PIC)
    ET.SubElement(bf, "{%s}blip" % NS_A).set("{%s}embed" % NS_R, rid)
    stretch = ET.SubElement(bf, "{%s}stretch" % NS_A)
    ET.SubElement(stretch, "{%s}fillRect" % NS_A)
    sp_pr = ET.SubElement(pic, "{%s}spPr" % NS_PIC)
    xfrm = ET.SubElement(sp_pr, "{%s}xfrm" % NS_A)
    ET.SubElement(xfrm, "{%s}off" % NS_A, {"x": "0", "y": "0"})
    ET.SubElement(xfrm, "{%s}ext" % NS_A,
                  {"cx": str(emu(width_pt)), "cy": str(emu(h_pt))})
    geom = ET.SubElement(sp_pr, "{%s}prstGeom" % NS_A, {"prst": "rect"})
    ET.SubElement(geom, "{%s}avLst" % NS_A)
    return p


def _cell_from_locator(root, locator):
    return _find_table_cell(root, locator)


_CAPTION_RE = re.compile(r"图\s*(\d+)")


def _caption_paragraph(text):
    p = ET.Element(W + "p")
    ppr = ET.SubElement(p, W + "pPr")
    ET.SubElement(ppr, W + "jc").set(W + "val", "center")
    p.append(_text_run(text))
    return p


def _text_run(text):
    r = ET.Element(W + "r")
    t = ET.SubElement(r, W + "t")
    t.set("{http://www.w3.org/XML/1998/namespace}space", "preserve")
    t.text = text
    return r


def _break_run():
    r = ET.Element(W + "r")
    ET.SubElement(r, W + "br")
    return r


def _normalize_captions(caption, count):
    if caption is None:
        return [None] * count
    if isinstance(caption, str):
        items = [caption] * count
    elif isinstance(caption, (list, tuple)):
        items = [str(x) for x in caption]
        if len(items) == 1:
            items = items * count
    else:
        raise ValueError("caption 必须是字符串或字符串列表")
    if len(items) != count:
        raise ValueError("caption 数量必须为 1 或等于图片数 %d" % count)
    return [x.strip() or None for x in items]


def _next_figure_number(root):
    text = "".join(t.text or "" for t in root.iter(W + "t"))
    numbers = [int(m.group(1)) for m in _CAPTION_RE.finditer(text)]
    return max(numbers, default=0) + 1


def _write_entries(path, entries):
    path = Path(path).resolve()
    fd, tmp_name = tempfile.mkstemp(prefix=".lab-report-img-", suffix=".docx",
                                    dir=str(path.parent))
    os.close(fd)
    tmp = Path(tmp_name)
    try:
        with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as zout:
            for info, data in entries:
                zout.writestr(info, data)
        with zipfile.ZipFile(tmp) as z:
            if z.testzip() is not None:
                raise ValueError("PNG 嵌入后的 docx 压缩包校验失败")
            ET.fromstring(z.read("word/document.xml"))
        os.replace(str(tmp), str(path))
    finally:
        if tmp.exists():
            tmp.unlink()


def embed_pngs(docx_path, contract, part_id, images, out_path=None, width_pt=280.0,
               caption=None, caption_number=None):
    """Append inline PNG images to a table cell / paragraph / textbox / content control.

    images: list of PNG paths. width_pt: default width for all.
    caption: optional text(s) without a figure number; a centered "图 N  文字"
    caption paragraph is appended after each image. caption_number defaults to
    one plus the highest existing leading "图 N" caption in the document.
    The input docx is not changed unless out_path is omitted (atomic in-place).
    """
    parts = {p["id"]: p for p in contract.get("parts", [])}
    if part_id not in parts:
        raise KeyError("part id 不存在：%s" % part_id)
    locator = parts[part_id].get("locator", {})
    kind = locator.get("kind")
    if kind not in ("table_cell", "body_paragraph", "textbox", "content_control"):
        raise ValueError("PNG 嵌入不支持这种 locator：%r" % locator)
    images = [Path(p) for p in images]
    if not images:
        raise ValueError("没有图片")
    for p in images:
        png_size(p)
    captions = _normalize_captions(caption, len(images))

    source = Path(docx_path)
    target = Path(out_path) if out_path else source
    target.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(source) as zf:
        parts_list = [(info, zf.read(info.filename)) for info in zf.infolist()]
    part_map = {info.filename: data for info, data in parts_list}
    if "word/_rels/document.xml.rels" not in part_map:
        raise ValueError("docx 缺少 word/_rels/document.xml.rels")
    if "[Content_Types].xml" not in part_map:
        raise ValueError("docx 缺少 [Content_Types].xml")
    root, original_doc = _read_root(source)
    body_paragraph = None
    if kind == "table_cell":
        container = _cell_from_locator(root, locator)
        insert_at = len(container)
    elif kind == "body_paragraph":
        body = root.find(W + "body")
        paragraphs = body.findall(W + "p")
        i = int(locator["paragraph_index"])
        if not (0 <= i < len(paragraphs)):
            raise ValueError("段落定位越界：%r" % locator)
        body_paragraph = paragraphs[i]
        container = None
        insert_at = None
    elif kind == "textbox":
        boxes = iter_textboxes(root)
        i = int(locator["textbox"])
        if not (0 <= i < len(boxes)):
            raise ValueError("文本框定位越界：%r" % locator)
        container = boxes[i]
        insert_at = len(container)
    else:
        sdts = block_content_controls(root)
        i = int(locator["sdt"])
        if not (0 <= i < len(sdts)):
            raise ValueError("内容控件定位越界：%r" % locator)
        container = sdts[i].find(W + "sdtContent")
        insert_at = len(container)

    media_nums = []
    for name in part_map:
        m = re.search(r"image(\d+)\.", name)
        if m:
            media_nums.append(int(m.group(1)))
    next_media = max(media_nums) + 1 if media_nums else 1

    wp_ns = "{%s}" % NS_WP
    a_ns = "{%s}" % NS_A
    pic_ns = "{%s}" % NS_PIC

    def max_id(*tags):
        values = [int(e.get("id")) for tag in tags for e in root.iter(tag)
                  if (e.get("id") or "").strip().isdigit()]
        return max(values, default=0)

    next_docpr = max_id(wp_ns + "docPr") + 1
    next_cnvpr = max_id(pic_ns + "cNvPr", a_ns + "cNvPr") + 1
    rels = ET.fromstring(part_map["word/_rels/document.xml.rels"])
    rids = [int(m.group(1)) for e in rels
            if (m := re.match(r"rId(\d+)", e.get("Id") or ""))]
    next_rid = max(rids) + 1
    ct = ET.fromstring(part_map["[Content_Types].xml"])
    if not any(e.get("Extension") == "png" for e in ct.findall("{%s}Default" % CT_NS)):
        ET.SubElement(ct, "{%s}Default" % CT_NS,
                      {"Extension": "png", "ContentType": "image/png"})

    media_names = []
    captions_used = []
    next_caption = int(caption_number) if caption_number is not None else _next_figure_number(root)
    for idx, png in enumerate(images):
        width = png_size(png)
        rid = "rId%d" % next_rid
        media_name = "image%d.png" % next_media
        ET.SubElement(rels, "{%s}Relationship" % NS_REL, {
            "Id": rid,
            "Type": "http://schemas.openxmlformats.org/officeDocument/2006/relationships/image",
            "Target": "media/" + media_name,
        })
        part_map["word/media/" + media_name] = png.read_bytes()
        para = make_image_paragraph(rid, next_docpr, next_cnvpr,
                                    "image_" + png.stem[:30], width_pt, width[0], width[1])
        if kind == "body_paragraph":
            body_paragraph.append(_break_run())
            for child in list(para):
                if child.tag == W + "r":
                    body_paragraph.append(child)
        else:
            container.insert(insert_at, para)
            insert_at += 1
        if captions[idx]:
            cap_text = captions[idx]
            if not re.match(r"^图\s*\d+", cap_text):
                cap_text = "图 %d  %s" % (next_caption, cap_text)
                next_caption += 1
            if kind == "body_paragraph":
                body_paragraph.append(_break_run())
                body_paragraph.append(_text_run(cap_text))
            else:
                container.insert(insert_at, _caption_paragraph(cap_text))
                insert_at += 1
            captions_used.append(cap_text)
        media_names.append(media_name)
        next_media += 1
        next_rid += 1
        next_docpr += 1
        next_cnvpr += 1

    part_map["word/document.xml"] = _serialize_document(root, original_doc)
    ET.register_namespace("", NS_REL)
    part_map["word/_rels/document.xml.rels"] = ET.tostring(
        rels, encoding="utf-8", xml_declaration=True)
    ET.register_namespace("", CT_NS)
    part_map["[Content_Types].xml"] = ET.tostring(
        ct, encoding="utf-8", xml_declaration=True)

    entries = [(info, part_map[info.filename]) for info, _ in parts_list]
    known = {i.filename for i, _ in parts_list}
    for name, data in part_map.items():
        if name not in known:
            info = zipfile.ZipInfo(name)
            info.compress_type = zipfile.ZIP_DEFLATED
            entries.append((info, data))
    _write_entries(target, entries)
    return {"docx": str(target), "part_id": part_id,
            "media": media_names, "count": len(images),
            "captions": captions_used}


def embed_figures(docx_path, contract, part_id, figures, out_path=None,
                  width_pt=280.0, caption_number=None):
    """Embed images after their slot labels (not appended to the cell end).

    ``figures``: [{"slot": "1.", "image": "fig1.png", "caption": "..."}, ...].
    A ``figure_policy`` on the part validates slots/count/order.  Each image is
    inserted immediately after its slot paragraph, with an optional caption
    paragraph, so "1. ... 2. ..." stays aligned to its picture.
    """
    import hashlib
    from .figure_policy import normalize_slot, policy_items

    parts = {p["id"]: p for p in contract.get("parts", [])}
    if part_id not in parts:
        raise KeyError("part id 不存在：%s" % part_id)
    part = parts[part_id]
    locator = part.get("locator") or {}
    if locator.get("kind") != "table_cell":
        raise ValueError("embed-figures 目前只支持 table_cell 图位")
    if not figures:
        raise ValueError("没有 figures")
    figures = [dict(f) for f in figures]
    policy = part.get("figure_policy") or {}
    expected = policy_items(policy)
    by_slot = {}
    for f in figures:
        key = normalize_slot(f.get("slot"))
        if not key or key in by_slot:
            raise ValueError("figures slot 为空或重复：%r" % f.get("slot"))
        if not f.get("image"):
            raise ValueError("figures[%s] 缺少 image" % f.get("slot"))
        by_slot[key] = f
    if expected:
        exp_keys = [normalize_slot(x["slot"]) for x in expected]
        if set(by_slot) != set(exp_keys):
            raise ValueError("figures slot 与 figure_policy 不一致：期望 %s，实际 %s" %
                             (exp_keys, list(by_slot)))
        ordered = []
        for item in expected:
            f = dict(by_slot[normalize_slot(item["slot"])])
            f["slot"] = item["slot"]
            if not f.get("caption"):
                f["caption"] = item.get("caption") or ""
            ordered.append(f)
    else:
        ordered = figures
    for f in ordered:
        png_size(Path(f["image"]))

    source = Path(docx_path)
    target = Path(out_path) if out_path else source
    target.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(source) as zf:
        parts_list = [(info, zf.read(info.filename)) for info in zf.infolist()]
    part_map = {info.filename: data for info, data in parts_list}
    if "word/_rels/document.xml.rels" not in part_map:
        raise ValueError("docx 缺少 word/_rels/document.xml.rels")
    if "[Content_Types].xml" not in part_map:
        raise ValueError("docx 缺少 [Content_Types].xml")
    root, original_doc = _read_root(source)
    container = _cell_from_locator(root, locator)
    if container.find(W + "tbl") is not None:
        raise ValueError("embed-figures 暂不支持含嵌套表格的单元格")

    # Locate slot paragraphs.  A slot paragraph starts with e.g. "1." and may
    # have a short inline caption after it; normalized slot token must be unique.
    def _paragraph_slot(p):
        text = "".join(t.text or "" for t in p.iter(W + "t")).strip()
        m = re.match(r"^\s*((?:\d{1,2}[.、．)）])|(?:[（(]\d{1,2}[)）])"
                     r"|(?:[一二三四五六七八九十]{1,3}[、.．]))\s*(.*)$", text)
        if not m:
            return None, text
        return m.group(1).strip(), m.group(2).strip()

    anchors = {}
    for p in container.findall(W + "p"):
        slot, rest = _paragraph_slot(p)
        if slot:
            key = normalize_slot(slot)
            if key in anchors:
                raise ValueError("单元格中 slot 标签重复：%r" % slot)
            anchors[key] = p
    for f in ordered:
        key = normalize_slot(f["slot"])
        if key not in anchors:
            raise ValueError("单元格中找不到 slot 标签：%r（先渲染题号标签）" %
                             f["slot"])

    media_nums = []
    for name in part_map:
        m = re.search(r"image(\d+)\.", name)
        if m:
            media_nums.append(int(m.group(1)))
    next_media = max(media_nums) + 1 if media_nums else 1
    wp_ns = "{%s}" % NS_WP
    a_ns = "{%s}" % NS_A
    pic_ns = "{%s}" % NS_PIC

    def max_id(*tags):
        values = [int(e.get("id")) for tag in tags for e in root.iter(tag)
                  if (e.get("id") or "").strip().isdigit()]
        return max(values, default=0)

    next_docpr = max_id(wp_ns + "docPr") + 1
    next_cnvpr = max_id(pic_ns + "cNvPr", a_ns + "cNvPr") + 1
    rels = ET.fromstring(part_map["word/_rels/document.xml.rels"])
    rids = [int(m.group(1)) for e in rels
            if (m := re.match(r"rId(\d+)", e.get("Id") or ""))]
    next_rid = max(rids) + 1
    ct = ET.fromstring(part_map["[Content_Types].xml"])
    if not any(e.get("Extension") == "png" for e in ct.findall("{%s}Default" % CT_NS)):
        ET.SubElement(ct, "{%s}Default" % CT_NS,
                      {"Extension": "png", "ContentType": "image/png"})

    media_names, media_sha, captions_used, placements = [], [], [], []
    next_caption = (int(caption_number) if caption_number is not None
                    else _next_figure_number(root))
    for f in ordered:
        png = Path(f["image"])
        width = png_size(png)
        rid = "rId%d" % next_rid
        media_name = "image%d.png" % next_media
        raw = png.read_bytes()
        ET.SubElement(rels, "{%s}Relationship" % NS_REL, {
            "Id": rid,
            "Type": "http://schemas.openxmlformats.org/officeDocument/2006/relationships/image",
            "Target": "media/" + media_name,
        })
        part_map["word/media/" + media_name] = raw
        para = make_image_paragraph(rid, next_docpr, next_cnvpr,
                                    "image_" + png.stem[:30], width_pt,
                                    width[0], width[1])
        anchor = anchors[normalize_slot(f["slot"])]
        pos = list(container).index(anchor)
        container.insert(pos + 1, para)
        insert_at = pos + 2
        cap_text = (f.get("caption") or "").strip()
        if cap_text:
            if not re.match(r"^图\s*\d+", cap_text):
                cap_text = "图 %d  %s" % (next_caption, cap_text)
                next_caption += 1
            container.insert(insert_at, _caption_paragraph(cap_text))
            captions_used.append(cap_text)
        media_names.append(media_name)
        media_sha.append(hashlib.sha256(raw).hexdigest())
        placements.append({"slot": f["slot"], "media": media_name,
                           "sha256": media_sha[-1],
                           "paragraph_index": list(container).index(anchor)})
        next_media += 1
        next_rid += 1
        next_docpr += 1
        next_cnvpr += 1

    part_map["word/document.xml"] = _serialize_document(root, original_doc)
    ET.register_namespace("", NS_REL)
    part_map["word/_rels/document.xml.rels"] = ET.tostring(
        rels, encoding="utf-8", xml_declaration=True)
    ET.register_namespace("", CT_NS)
    part_map["[Content_Types].xml"] = ET.tostring(
        ct, encoding="utf-8", xml_declaration=True)
    entries = [(info, part_map[info.filename]) for info, _ in parts_list]
    known = {i.filename for i, _ in parts_list}
    for name, data in part_map.items():
        if name not in known:
            info = zipfile.ZipInfo(name)
            info.compress_type = zipfile.ZIP_DEFLATED
            entries.append((info, data))
    _write_entries(target, entries)
    return {"docx": str(target), "part_id": part_id, "count": len(ordered),
            "slots": [f["slot"] for f in ordered], "media": media_names,
            "media_sha256": media_sha, "captions": captions_used,
            "placements": placements}
