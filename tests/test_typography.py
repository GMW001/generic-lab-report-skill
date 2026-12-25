# -*- coding: utf-8 -*-
import shutil
import sys
import unittest
from pathlib import Path
from zipfile import ZipFile
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from core.contract_tools import make_parts  # noqa: E402
from core.ooxml import W  # noqa: E402
from core.renderer import render_document  # noqa: E402
from core.template_parser import inspect_template  # noqa: E402

SAMPLE = ROOT / "domains" / "pdsu-data-structures" / "assets" / "report_base.docx"


def _cell_paragraphs(path, locator):
    with ZipFile(path) as zf:
        root = ET.fromstring(zf.read("word/document.xml"))
    table = root.find(W + "body").findall(W + "tbl")[locator["table"]]
    row = table.findall(W + "tr")[locator["row"]]
    cell = row.findall(W + "tc")[locator["cell"]]
    return cell.findall(W + "p")


class TypographyApplyTests(unittest.TestCase):
    def setUp(self):
        self.tmp = ROOT / "tests" / "_typography_tmp"
        shutil.rmtree(self.tmp, ignore_errors=True)
        self.tmp.mkdir(parents=True)
        self.contract = inspect_template(SAMPLE)
        self.region = next(r for r in self.contract["regions"]
                           if r["type"] == "table_cell" and "实验设计方案" in r["text"])
        self.parts = make_parts(self.contract, [self.region["id"]])
        self.pid = self.parts[0]["id"]
        self.out = self.tmp / "styled.docx"
        self.spec = {
            "heading": {"size_pt": 14, "bold": True, "alignment": "center"},
            "body": {
                "east_asia_font": "黑体", "latin_font": "Arial",
                "size_pt": 12, "line_spacing_pt": 22, "line_rule": "exact",
                "first_line_chars": 2, "alignment": "both",
                "space_before_pt": 0, "space_after_pt": 0,
            },
        }

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _render(self, typography):
        render_document(SAMPLE, self.out, self.contract, self.parts,
                        {self.pid: ["一、设计思想", "正文第一段。"]},
                        typography=typography)

    def test_heading_and_body_overrides_are_written(self):
        self._render(self.spec)
        ps = _cell_paragraphs(self.out, self.region["locator"])
        self.assertEqual(len(ps), 2)
        h_rpr = ps[0].find(W + "r").find(W + "rPr")
        self.assertEqual(h_rpr.find(W + "sz").get(W + "val"), "28")
        self.assertIsNotNone(h_rpr.find(W + "b"))
        self.assertEqual(ps[0].find(W + "pPr").find(W + "jc").get(W + "val"), "center")

        ppr = ps[1].find(W + "pPr")
        self.assertEqual(ppr.find(W + "jc").get(W + "val"), "both")
        self.assertEqual(ppr.find(W + "spacing").get(W + "line"), "440")
        self.assertEqual(ppr.find(W + "spacing").get(W + "lineRule"), "exact")
        self.assertEqual(ppr.find(W + "ind").get(W + "firstLineChars"), "200")
        rpr = ps[1].find(W + "r").find(W + "rPr")
        rf = rpr.find(W + "rFonts")
        self.assertEqual(rf.get(W + "eastAsia"), "黑体")
        self.assertEqual(rf.get(W + "ascii"), "Arial")
        self.assertEqual(rf.get(W + "hAnsi"), "Arial")
        self.assertEqual(rpr.find(W + "sz").get(W + "val"), "24")

    def test_inherit_template_leaves_styles_untouched(self):
        self._render("inherit_template")
        inherited = self.out.read_bytes()
        out2 = self.tmp / "no_typo.docx"
        render_document(SAMPLE, out2, self.contract, self.parts,
                        {self.pid: ["一、设计思想", "正文第一段。"]},
                        typography=None)
        self.assertEqual(inherited, out2.read_bytes())

    def test_invalid_typography_field_is_rejected(self):
        with self.assertRaises(ValueError):
            self._render({"body": {"no_such_field": 1}})

    def test_profile_typography_artifact_marks_custom(self):
        from core.onboarding import (accept_draft, accept_typography_recommendation,
                                     approve_sample, create_draft,
                                     finalize_draft, set_setting, submit_sample)
        from core.profile_store import ProfileStore
        d = create_draft(SAMPLE, "数据结构", "实验报告", user="测试",
                         region_ids=[self.region["id"]])
        accept_typography_recommendation(d)
        set_setting(d, "typography", self.spec)
        self.assertEqual(d["settings"]["typography"]["value"], self.spec)
        self.assertEqual(d["settings"]["typography"]["display"], "自定义字体行距")
        submit_sample(d, {"sample": "示例"})
        approve_sample(d)
        saved = finalize_draft(accept_draft(d), self.tmp / "profiles")
        typ = ProfileStore(self.tmp / "profiles").load_profile(saved["profile_id"])["typography"]
        self.assertEqual(typ["mode"], "custom")
        self.assertEqual(typ["overrides"], self.spec)


if __name__ == "__main__":
    unittest.main()
