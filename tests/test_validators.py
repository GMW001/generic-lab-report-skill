# -*- coding: utf-8 -*-
import shutil
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from core.contract_tools import make_parts  # noqa: E402
from core.renderer import render_document  # noqa: E402
from core.template_parser import inspect_template  # noqa: E402
from core.validators import verify_render  # noqa: E402

SAMPLE = ROOT / "domains" / "pdsu-data-structures" / "assets" / "report_base.docx"


class ValidatorTests(unittest.TestCase):
    def setUp(self):
        self.tmp = ROOT / "tests" / "_validator_tmp"
        shutil.rmtree(self.tmp, ignore_errors=True)
        self.tmp.mkdir(parents=True)
        self.contract = inspect_template(SAMPLE)
        self.region = next(r for r in self.contract["regions"]
                           if r["type"] == "table_cell" and "实验设计方案" in r["text"])
        self.parts = make_parts(self.contract, [self.region["id"]])
        self.pid = self.parts[0]["id"]
        self.contract["parts"] = self.parts

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _render(self, content, name="out.docx"):
        out = self.tmp / name
        render_document(SAMPLE, out, self.contract, self.parts, {self.pid: content})
        return out

    def test_valid_render_passes(self):
        out = self._render("1.init：初始化顺序表。\n2.len：返回 length。")
        result = verify_render(SAMPLE, out, self.contract)
        self.assertTrue(result["ok"], result["errors"])
        self.assertTrue(all(result["checks"].values()))

    def test_inline_numbered_items_fail(self):
        out = self._render("1.init：初始化顺序表。 2.len：返回 length。", "inline.docx")
        result = verify_render(SAMPLE, out, self.contract)
        self.assertFalse(result["ok"])
        self.assertFalse(result["checks"]["numbered_items_own_paragraph"])
        self.assertEqual(result["numbering_issues"][0]["markers"], ["1", "2"])

    def test_unselected_change_is_detected(self):
        out = self._render("已填写内容。")
        result = verify_render(SAMPLE, out, self.contract, selected_ids=[])
        self.assertFalse(result["ok"])
        self.assertFalse(result["checks"]["unselected_regions_unchanged"])

    def test_placeholder_in_selected_region_fails(self):
        out = self._render("{{等待补充}}", "placeholder.docx")
        result = verify_render(SAMPLE, out, self.contract)
        self.assertFalse(result["ok"])
        self.assertFalse(result["checks"]["no_placeholder_in_selected"])
        self.assertTrue(result["checks"]["numbered_items_own_paragraph"])


if __name__ == "__main__":
    unittest.main()
