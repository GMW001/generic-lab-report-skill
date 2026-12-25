# -*- coding: utf-8 -*-
import base64
import json
import shutil
import sys
import unittest
from pathlib import Path
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from core.contract_tools import make_parts  # noqa: E402
from core.image_embed import embed_pngs  # noqa: E402
from core.renderer import render_document  # noqa: E402
from core.template_parser import inspect_template  # noqa: E402
from core.validators import verify_render  # noqa: E402

ONE_PX_PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII="
)


def _build_complex_template(path):
    from docx import Document
    from docx.oxml import parse_xml
    from docx.oxml.ns import nsdecls
    doc = Document()
    doc.add_paragraph("主标题")
    table = doc.add_table(rows=2, cols=2)
    table.cell(0, 0).text = "左上单元格"
    table.cell(0, 1).text = "右上外层"
    inner = table.cell(0, 1).add_table(rows=1, cols=2)
    inner.cell(0, 0).text = "内层甲"
    inner.cell(0, 1).text = "内层乙"
    table.cell(1, 0).text = "左下"
    table.cell(1, 1).text = "右下"
    doc.sections[0].header.paragraphs[0].text = "页眉提示"
    doc.sections[0].footer.paragraphs[0].text = "页脚提示"
    body = doc.element.body
    sdt = parse_xml(
        "<w:sdt %s><w:sdtPr><w:alias w:val=\"ctl\"/></w:sdtPr>"
        "<w:sdtContent><w:p><w:r><w:t>内容控件提示</w:t></w:r></w:p></w:sdtContent></w:sdt>"
        % nsdecls("w"))
    body.insert(len(body) - 1, sdt)
    txbx = parse_xml(
        "<w:p %s><w:r><w:pict><w:txbxContent><w:p><w:r><w:t>文本框提示</w:t></w:r></w:p>"
        "</w:txbxContent></w:pict></w:r></w:p>" % nsdecls("w"))
    body.insert(len(body) - 1, txbx)
    inline = parse_xml(
        "<w:p %s><w:r><w:t>前缀</w:t></w:r>"
        "<w:sdt><w:sdtPr><w:alias w:val=\"inline\"/></w:sdtPr>"
        "<w:sdtContent><w:r><w:t>内联控件提示</w:t></w:r></w:sdtContent></w:sdt>"
        "<w:r><w:t>后缀</w:t></w:r></w:p>" % nsdecls("w"))
    body.insert(len(body) - 1, inline)
    doc.save(str(path))


class StructuralSupportTests(unittest.TestCase):
    def setUp(self):
        self.tmp = ROOT / "tests" / "_structure_tmp"
        shutil.rmtree(self.tmp, ignore_errors=True)
        self.tmp.mkdir(parents=True)
        self.template = self.tmp / "complex.docx"
        _build_complex_template(self.template)
        self.contract = inspect_template(self.template)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _find(self, contract, **conditions):
        for r in contract["regions"]:
            if all(r.get(k) == v for k, v in conditions.items()):
                return r
        return None

    def test_inspect_finds_nested_table_textbox_sdt_header_footer(self):
        types = {r["type"] for r in self.contract["regions"]}
        for needed in ("nested_table_cell", "textbox", "content_control",
                       "inline_content_control",
                       "header_footer_paragraph", "table_cell", "body_paragraph"):
            self.assertIn(needed, types)
        nested = next(r for r in self.contract["regions"]
                      if r["type"] == "nested_table_cell" and r["text"] == "内层甲")
        self.assertTrue(nested["locator"].get("nested"))
        self.assertTrue(any(r["text"] == "文本框提示" for r in self.contract["regions"]))
        self.assertTrue(any(r["text"] == "内容控件提示" for r in self.contract["regions"]))
        self.assertTrue(any(r["text"] == "内联控件提示" for r in self.contract["regions"]))
        self.assertTrue(any(r["text"] == "页眉提示" for r in self.contract["regions"]))
        self.assertTrue(any(r["text"] == "页脚提示" for r in self.contract["regions"]))
        # Textbox text must not be duplicated in the host body paragraph region.
        self.assertFalse(any(r["type"] == "body_paragraph" and "文本框提示" in r["text"]
                             for r in self.contract["regions"]))
        self.assertTrue(any(r["type"] == "body_paragraph" and r["text"] == "前缀后缀"
                            for r in self.contract["regions"]))
        json.dumps(self.contract, ensure_ascii=False)

    def test_render_supports_all_new_locator_kinds_and_verify(self):
        nested = next(r for r in self.contract["regions"]
                      if r["type"] == "nested_table_cell" and r["text"] == "内层甲")
        txbx = next(r for r in self.contract["regions"] if r["type"] == "textbox")
        sdt = next(r for r in self.contract["regions"] if r["type"] == "content_control")
        inline = next(r for r in self.contract["regions"]
                      if r["type"] == "inline_content_control")
        header = next(r for r in self.contract["regions"]
                      if r["type"] == "header_footer_paragraph" and "header" in r["locator"]["part"])
        footer = next(r for r in self.contract["regions"]
                      if r["type"] == "header_footer_paragraph" and "footer" in r["locator"]["part"])
        targets = [nested, txbx, sdt, inline, header, footer]
        parts = make_parts(self.contract, [r["id"] for r in targets])
        self.contract["parts"] = parts
        content = {
            parts[0]["id"]: ["内层已替换"],
            parts[1]["id"]: ["文本框已替换"],
            parts[2]["id"]: ["内容控件已替换"],
            parts[3]["id"]: ["内联已替换", "第二行"],
            parts[4]["id"]: ["页眉已替换"],
            parts[5]["id"]: ["页脚已替换"],
        }
        out = self.tmp / "rendered.docx"
        stats = render_document(self.template, out, self.contract, parts, content)
        self.assertEqual(stats["written_part_ids"], [p["id"] for p in parts])
        after = inspect_template(out)
        by_loc = {json.dumps(r["locator"], sort_keys=True, ensure_ascii=False): r
                  for r in after["regions"]}
        for target, expected in zip(targets, ["内层已替换", "文本框已替换",
                                              "内容控件已替换", "内联已替换\n第二行",
                                              "页眉已替换", "页脚已替换"]):
            key = json.dumps(target["locator"], sort_keys=True, ensure_ascii=False)
            self.assertIn(key, by_loc)
            self.assertEqual(by_loc[key]["text"], expected)
        unchanged = next(r for r in after["regions"] if r["text"] == "左上单元格")
        self.assertIsNotNone(unchanged)
        report = verify_render(self.template, out, self.contract,
                               selected_ids=[p["id"] for p in parts])
        self.assertTrue(report["ok"], report["errors"])
        with ZipFile(out) as zf:
            self.assertIn("内层已替换", zf.read("word/document.xml").decode("utf-8"))

    def test_nested_table_image_and_caption(self):
        nested = next(r for r in self.contract["regions"]
                      if r["type"] == "nested_table_cell" and r["text"] == "内层乙")
        parts = make_parts(self.contract, [nested["id"]])
        self.contract["parts"] = parts
        png = self.tmp / "one.png"
        png.write_bytes(ONE_PX_PNG)
        out = self.tmp / "nested_image.docx"
        result = embed_pngs(self.template, self.contract, parts[0]["id"], [png],
                            out_path=out, caption="内层插图", caption_number=1)
        self.assertEqual(result["captions"], ["图 1  内层插图"])
        after = inspect_template(out)
        target = next(r for r in after["regions"]
                      if r["locator"] == nested["locator"])
        self.assertIn("图 1  内层插图", target["text"])
        with ZipFile(out) as zf:
            self.assertIn("word/media/image1.png", zf.namelist())


if __name__ == "__main__":
    unittest.main()
