# -*- coding: utf-8 -*-
import json
import shutil
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from core.assets import embed_flowchart, render_flowchart  # noqa: E402
from core.contract_tools import make_parts  # noqa: E402
from core.template_parser import inspect_template  # noqa: E402

GENERIC = ROOT / "tests" / "fixtures" / "generic_chemistry_template.docx"

SPEC = {
    "nodes": [
        {"id": "start", "text": "开始", "shape": "terminal"},
        {"id": "work", "text": "处理数据", "shape": "process"},
        {"id": "end", "text": "结束", "shape": "terminal"},
    ],
    "edges": [
        {"from": "start", "to": "work"},
        {"from": "work", "to": "end"},
    ],
}


class AssetTests(unittest.TestCase):
    def setUp(self):
        self.tmp = ROOT / "tests" / "_assets_tmp"
        shutil.rmtree(self.tmp, ignore_errors=True)
        self.tmp.mkdir(parents=True)
        self.spec = self.tmp / "flow.json"
        self.spec.write_text(json.dumps(SPEC, ensure_ascii=False), encoding="utf-8")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_render_flowchart_svg_and_png(self):
        svg = self.tmp / "flow.svg"
        png = self.tmp / "flow.png"
        result = render_flowchart(self.spec, svg_path=svg, png_path=png)
        self.assertTrue(svg.is_file())
        self.assertTrue(png.is_file())
        self.assertTrue(png.read_bytes().startswith(b"\x89PNG"))
        self.assertIn("<svg", svg.read_text(encoding="utf-8")[:2000])
        self.assertEqual(result["png"], str(png))

    def test_embed_flowchart_into_table_cell(self):
        contract = inspect_template(GENERIC)
        cells = [r for r in contract["regions"] if r["type"] == "table_cell"]
        parts = make_parts(contract, [r["id"] for r in cells])
        contract["parts"] = parts
        target = parts[1]  # 二、实验原理 (table 0 row 1 cell 0)
        out = self.tmp / "with_chart.docx"
        before = GENERIC.read_bytes()
        result = embed_flowchart(GENERIC, contract, target["id"], self.spec, out)
        self.assertTrue(out.is_file())
        self.assertEqual(GENERIC.read_bytes(), before)
        self.assertEqual(result["part_id"], target["id"])
        after = inspect_template(out)
        region = next(r for r in after["regions"] if r["locator"] == target["locator"])
        self.assertIn("开始", region["text"])
        self.assertIn("结束", region["text"])
        self.assertNotEqual(region["text"], cells[1]["text"])

    def test_embed_rejects_body_paragraph_target(self):
        contract = inspect_template(GENERIC)
        body = next(r for r in contract["regions"] if r["type"] == "body_paragraph")
        parts = make_parts(contract, [body["id"]])
        contract["parts"] = parts
        with self.assertRaises(ValueError):
            embed_flowchart(GENERIC, contract, parts[0]["id"], self.spec,
                            self.tmp / "out.docx")


if __name__ == "__main__":
    unittest.main()
