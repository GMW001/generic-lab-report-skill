# -*- coding: utf-8 -*-
import json
import os
import shutil
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from core.contract_tools import make_parts  # noqa: E402
from core.onboarding import (  # noqa: E402
    accept_draft,
    accept_typography_recommendation,
    approve_sample,
    create_draft,
    finalize_draft,
    submit_sample,
)
from core.profile_store import ProfileStore  # noqa: E402
from core.template_parser import inspect_template  # noqa: E402
from core.usage import resolve_usage, set_default_scope  # noqa: E402

SAMPLE = ROOT / "domains" / "pdsu-data-structures" / "assets" / "report_base.docx"


class UsageTests(unittest.TestCase):
    def setUp(self):
        self.tmp = ROOT / "tests" / "_usage_tmp"
        shutil.rmtree(self.tmp, ignore_errors=True)
        self.tmp.mkdir(parents=True)
        self.root = self.tmp / "profiles"
        contract = inspect_template(SAMPLE)
        self.regions = [
            next(r for r in contract["regions"] if "实验设计方案" in r["text"]),
            next(r for r in contract["regions"] if "实验小结" in r["text"]),
        ]
        self.parts = make_parts(contract, [r["id"] for r in self.regions])
        draft = create_draft(SAMPLE, "数据结构", "实验报告", user="测试",
                             region_ids=[r["id"] for r in self.regions])
        accept_typography_recommendation(draft)
        submit_sample(draft, {"sample": "示例样品"})
        approve_sample(draft)
        self.saved = finalize_draft(accept_draft(draft), self.root)
        self.profile_id = self.saved["profile_id"]

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_resolve_usage_returns_banner_and_default_parts(self):
        used = resolve_usage(SAMPLE, self.root, "数据结构", "实验报告")
        self.assertEqual(used["status"], "matched")
        self.assertEqual(used["default_part_ids"], [p["id"] for p in self.parts])
        self.assertEqual(used["selected_part_ids"], used["default_part_ids"])
        self.assertTrue(used["usage_line"].startswith("本次使用《"))
        self.assertIn("填充范围：全部", used["usage_line"])
        self.assertIn("截图：不生成", used["usage_line"])
        self.assertEqual(used["contract"]["parts"][0]["display_no"], 1)
        self.assertEqual(used["profile_version"], 1)
        self.assertIn("档案版本 v1", used["parameter_report"])
        self.assertIn("fill_scope=all", used["parameter_report"])
        self.assertIn("字体：", used["parameter_report"])
        self.assertIn("宋体", used["parameter_report"])
        self.assertIn("小四（12pt", used["parameter_report"])
        self.assertIn("固定值 20 磅", used["parameter_report"])
        self.assertNotIn("? + ?", used["parameter_report"])

    def test_this_run_request_does_not_change_default(self):
        used = resolve_usage(SAMPLE, self.root, "数据结构", "实验报告",
                             request="只填第 2 部分")
        self.assertEqual(used["selected_part_ids"], [self.parts[1]["id"]])
        self.assertEqual(used["default_part_ids"], [p["id"] for p in self.parts])
        self.assertIn("默认填充：全部；本次填充：第 2 部分", used["usage_line"])
        stored = ProfileStore(self.root).load_profile(self.profile_id)
        self.assertEqual(stored["fill_scope"]["mode"], "all")

    def test_set_default_scope_is_persisted_and_used_next_time(self):
        result = set_default_scope(SAMPLE, "只填第 2 部分", self.root,
                                   "数据结构", "实验报告")
        self.assertEqual(result["fill_scope"]["mode"], "selected")
        self.assertEqual(result["fill_scope"]["part_ids"], [self.parts[1]["id"]])
        used = resolve_usage(SAMPLE, self.root, "数据结构", "实验报告")
        self.assertEqual(used["selected_part_ids"], [self.parts[1]["id"]])
        self.assertIn("填充范围：第 2 部分", used["usage_line"])
        set_default_scope(SAMPLE, "全部", self.root, "数据结构", "实验报告")
        used2 = resolve_usage(SAMPLE, self.root, "数据结构", "实验报告")
        self.assertEqual(used2["selected_part_ids"], [p["id"] for p in self.parts])

    def test_no_profile_or_wrong_course(self):
        with tempfile_empty_profile_root(self.tmp / "empty") as root:
            used = resolve_usage(SAMPLE, root, "数据结构", "实验报告")
            self.assertEqual(used["status"], "no_profile")
            self.assertEqual(used["matches"], [])
        self.assertEqual(resolve_usage(SAMPLE, self.root, "数据库", "实验报告")["status"],
                         "no_profile")

    def test_cli_use_and_set_default(self):
        env = dict(os.environ, LAB_REPORT_PROFILES_ROOT=str(self.root))
        cli = [sys.executable, str(ROOT / "core" / "cli.py")]
        r = subprocess.run(cli + ["use", str(SAMPLE), "--course", "数据结构",
                                  "--report-type", "实验报告", "--only", "只填第 2 部分"],
                           capture_output=True, text=True, encoding="utf-8",
                           errors="replace", env=env)
        self.assertEqual(r.returncode, 0, r.stderr)
        used = json.loads(r.stdout)
        self.assertEqual(used["status"], "matched")
        self.assertEqual(used["selected_part_ids"], [self.parts[1]["id"]])
        r = subprocess.run(cli + ["set-default", str(SAMPLE), "--course", "数据结构",
                                  "--report-type", "实验报告", "--request", "只填第 2 部分"],
                           capture_output=True, text=True, encoding="utf-8",
                           errors="replace", env=env)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(json.loads(r.stdout)["fill_scope"]["mode"], "selected")
        stored = ProfileStore(self.root).load_profile(self.profile_id)
        self.assertEqual(stored["fill_scope"]["part_ids"], [self.parts[1]["id"]])


class tempfile_empty_profile_root:
    """Small explicit context manager (tempfile.TemporaryDirectory ACL quirk on this host)."""
    def __init__(self, path):
        self.path = Path(path)

    def __enter__(self):
        shutil.rmtree(self.path, ignore_errors=True)
        self.path.mkdir(parents=True)
        return self.path

    def __exit__(self, *args):
        shutil.rmtree(self.path, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
