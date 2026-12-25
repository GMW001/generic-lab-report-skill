# -*- coding: utf-8 -*-
import json
import shutil
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from core.contract_tools import make_parts  # noqa: E402
from core.pipeline import generate_report  # noqa: E402
from core.template_parser import inspect_template  # noqa: E402

GENERIC = ROOT / "tests" / "fixtures" / "generic_chemistry_template.docx"


class PipelineTests(unittest.TestCase):
    def setUp(self):
        self.tmp = ROOT / "tests" / "_pipeline_tmp"
        shutil.rmtree(self.tmp, ignore_errors=True)
        self.tmp.mkdir(parents=True)
        self.contract = inspect_template(GENERIC)
        cells = [r for r in self.contract["regions"] if r["type"] == "table_cell"]
        self.parts = make_parts(self.contract, [r["id"] for r in cells])
        for part in self.parts:
            part["write_mode"] = "after_first"
        self.contract["parts"] = self.parts
        ids = [p["id"] for p in self.parts]
        self.content = {
            ids[0]: "掌握滴定操作和终点判定依据。",
            ids[1]: "中和反应按等物质的量进行。",
            ids[2]: "记录初读数与终读数，并计算待测浓度。",
            ids[3]: "掌握了滴定操作，对指示剂选择有了进一步体会。需要注意终点判断与读数误差。现有误差偏大的问题，可通过重复实验和规范操作解决。建议后续增加空白对照。",
        }

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_pipeline_audits_deais_renders_verifies_and_writes_manifest(self):
        out = self.tmp / "final.docx"
        report = generate_report(GENERIC, self.contract, self.content, out,
                                 typography={"body": {"size_pt": 10.5}},
                                 audit=True, deai=True)
        self.assertTrue(report["ok"], report.get("verify", {}).get("errors"))
        self.assertEqual(report["status"], "passed")
        self.assertTrue(out.is_file())
        self.assertEqual(report["content_audit"]["ok"], True)
        self.assertIn("deai", report)
        manifest = self.tmp / "final.manifest.json"
        self.assertTrue(manifest.is_file())
        stored = json.loads(manifest.read_text(encoding="utf-8"))
        self.assertEqual(stored["status"], "passed")
        self.assertEqual(stored["selected_part_ids"], [p["id"] for p in self.parts])

    def test_audit_error_blocks_render_but_writes_manifest(self):
        content = dict(self.content)
        content[self.parts[0]["id"]] = "{{待填写}}"
        out = self.tmp / "blocked.docx"
        report = generate_report(GENERIC, self.contract, content, out, audit=True)
        self.assertEqual(report["status"], "blocked_audit")
        self.assertFalse(report["ok"])
        self.assertFalse(out.exists())
        manifest = json.loads((self.tmp / "blocked.manifest.json").read_text(encoding="utf-8"))
        self.assertEqual(manifest["status"], "blocked_audit")

    def test_verify_failure_reports_without_raising(self):
        target = self.parts[0]
        contract = dict(self.contract, parts=[dict(target, write_mode="replace")])
        content = {target["id"]: "1.记录初读数。2.计算浓度。"}
        out = self.tmp / "bad_numbering.docx"
        report = generate_report(GENERIC, contract, content, out)
        self.assertEqual(report["status"], "verify_failed")
        self.assertFalse(report["ok"])
        self.assertFalse(report["verify"]["checks"]["numbered_items_own_paragraph"])
        self.assertTrue(out.is_file())


if __name__ == "__main__":
    unittest.main()
