# -*- coding: utf-8 -*-
import shutil
import json
import os
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from core.onboarding import create_draft, get_setting_items, save_draft  # noqa: E402
from core.parameter_report import (  # noqa: E402
    draft_parameter_report,
    font_size_label,
    line_spacing_label,
    resolve_typography_hints,
    typography_report_lines,
)
from core.settings_resolver import resolve_defaults  # noqa: E402
from core.template_parser import inspect_template  # noqa: E402

SAMPLE = ROOT / "domains" / "pdsu-data-structures" / "assets" / "report_base.docx"


class ParameterReportTests(unittest.TestCase):
    def setUp(self):
        self.tmp = ROOT / "tests" / "_param_report_tmp"
        shutil.rmtree(self.tmp, ignore_errors=True)
        self.tmp.mkdir(parents=True)
        self.contract = inspect_template(SAMPLE)
        self.region = next(r for r in self.contract["regions"]
                           if r["type"] == "table_cell" and "实验设计方案" in r["text"])

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_font_size_names_and_line_spacing_units(self):
        self.assertEqual(font_size_label("12.0pt"), "小四（12pt）")
        self.assertEqual(font_size_label(10.5), "五号（10.5pt）")
        self.assertEqual(font_size_label(15.0), "小三（15pt）")
        self.assertEqual(line_spacing_label("400/exact"), "固定值 20 磅")
        self.assertEqual(line_spacing_label("360/auto"), "1.5 倍行距")
        self.assertEqual(line_spacing_label("400/atLeast"), "最小值 20 磅")
        self.assertEqual(line_spacing_label({"line_spacing_pt": 20, "line_rule": "exact"}),
                         "固定值 20 磅")

    def test_template_hints_resolve_question_mark_fonts(self):
        hints = self.contract["typography_hints"]
        self.assertIn("font_defaults", hints)
        resolved = resolve_typography_hints(hints, SAMPLE)
        self.assertNotIn("?", resolved["font_text"])
        # pdsu template: 宋体 + 小四 + 固定值 20 磅
        self.assertIn("宋体", resolved["font_text"])
        self.assertEqual(resolved["size_text"], "小四（12pt）")
        self.assertEqual(resolved["line_spacing_text"], "固定值 20 磅")

    def test_defaults_and_question_use_human_typography(self):
        defaults = resolve_defaults(self.contract)
        display = defaults["settings"]["typography"]["display"]
        self.assertNotIn("? + ?", display)
        self.assertIn("小四（12pt）", display)
        self.assertIn("固定值 20 磅", display)
        draft = create_draft(SAMPLE, "数据结构", "实验报告", user="测试",
                             region_ids=[self.region["id"]])
        summary = "\n".join(draft["summary_lines"])
        self.assertIn("宋体", summary)
        self.assertIn("固定值 20 磅", summary)
        self.assertNotIn("? + ?", summary)
        typo = next(x for x in get_setting_items(draft)
                    if x["key"] == "typography")
        self.assertIn("宋体", typo["display"])
        self.assertNotIn("? + ?", typo["display"])

    def test_draft_parameter_report_is_plain_chinese(self):
        draft = create_draft(SAMPLE, "数据结构", "实验报告", user="测试",
                             region_ids=[self.region["id"]])
        report = draft_parameter_report(draft)
        text = report["text"]
        self.assertIn("本次使用：", text)
        self.assertIn("课程/类型：数据结构 / 实验报告", text)
        self.assertIn("填充范围：", text)
        self.assertIn("fill_scope=all", text)
        self.assertIn("字体：", text)
        self.assertIn("宋体", text)
        self.assertIn("字号：小四（12pt", text)
        self.assertIn("行距：固定值 20 磅", text)
        self.assertIn("档案版本", text)
        self.assertNotIn("? + ?", text)
        self.assertNotIn("360/auto", text)
        self.assertIn("未写入正式档案", text)
        self.assertTrue(report["lines"])

    def test_custom_typography_is_reported_with_units(self):
        lines = typography_report_lines({"body": {
            "east_asia_font": "宋体", "size_pt": 12,
            "line_spacing_pt": 20, "line_rule": "exact"}})
        joined = "\n".join(lines)
        self.assertIn("正文", joined)
        self.assertIn("宋体", joined)
        self.assertIn("小四（12pt）", joined)
        self.assertIn("固定值 20 磅", joined)

    def test_cli_params_report_draft_readable_output(self):
        draft = create_draft(SAMPLE, "数据结构", "实验报告", user="测试",
                             region_ids=[self.region["id"]])
        path = self.tmp / "draft.json"
        save_draft(draft, path)
        r = subprocess.run([sys.executable, str(ROOT / "core" / "cli.py"),
                            "params-report", "--draft", str(path)],
                           capture_output=True, text=True, encoding="utf-8",
                           env=dict(os.environ, PYTHONIOENCODING="gbk", PYTHONUTF8="0"))
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("本次使用：", r.stdout)
        self.assertIn("字体：", r.stdout)
        self.assertIn("小四（12pt", r.stdout)
        self.assertIn("固定值 20 磅", r.stdout)
        self.assertNotIn("? + ?", r.stdout)


if __name__ == "__main__":
    unittest.main()
