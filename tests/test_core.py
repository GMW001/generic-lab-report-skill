# -*- coding: utf-8 -*-
import json
import shutil
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from core.template_parser import inspect_template
from core.settings_resolver import resolve_defaults
from core.fill_planner import resolve_fill_request
from core.profile_store import ProfileStore

SAMPLE = ROOT / "domains" / "pdsu-data-structures" / "assets" / "report_base.docx"


class TemplateCoreTests(unittest.TestCase):
    def test_inspect_template_structure(self):
        c = inspect_template(SAMPLE)
        self.assertEqual(len(c["structure_fingerprint"]), 16)
        self.assertEqual(c["summary"]["tables"], 3)
        texts = "\n".join(r["text"] for r in c["regions"])
        self.assertIn("实验设计方案", texts)
        ids = [r["id"] for r in c["regions"]]
        self.assertEqual(len(ids), len(set(ids)))
        json.dumps(c, ensure_ascii=False)

    def test_fingerprint_is_stable(self):
        a = inspect_template(SAMPLE)["structure_fingerprint"]
        b = inspect_template(SAMPLE)["structure_fingerprint"]
        self.assertEqual(a, b)

    def test_defaults_are_available(self):
        c = inspect_template(SAMPLE)
        d = resolve_defaults(c)
        self.assertEqual(d["settings"]["fill_scope"]["value"], "all")
        self.assertEqual(d["settings"]["writing_style"]["value"], "academic")
        self.assertIn("summary_lines", d)
        self.assertIsInstance(d["needs_confirmation"], list)

    def test_fill_planner_uses_confirmed_display_numbers(self):
        parts = [
            {"id": "a", "display_no": 1, "label": "目的", "aliases": [], "fillable": True},
            {"id": "b", "display_no": 2, "label": "方案", "aliases": [], "fillable": True},
            {"id": "c", "display_no": 3, "label": "小结", "aliases": ["总结"], "fillable": True},
        ]
        self.assertEqual(resolve_fill_request("只填第1、3部分", parts), ["a", "c"])
        self.assertEqual(resolve_fill_request("只填小结", parts), ["c"])
        self.assertEqual(resolve_fill_request("全部", parts), ["a", "b", "c"])
        with self.assertRaises(ValueError):
            resolve_fill_request("只填第9部分", parts)

    def test_profile_store(self):
        tmp = ROOT / "tests" / "_profile_tmp"
        shutil.rmtree(tmp, ignore_errors=True)
        tmp.mkdir(parents=True)
        try:
            store = ProfileStore(Path(tmp) / "profiles")
            store.save_profile("u/db", {
                "course": "数据库", "report_type": "课程设计",
                "structure_fingerprint": "abc123"
            }, {"template_contract": {"x": 1}})
            self.assertEqual(store.find(fingerprint="abc123")[0]["course"], "数据库")
            self.assertTrue((Path(tmp) / "profiles" / "u" / "db" / "template_contract.json").exists())
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
