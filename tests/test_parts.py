# -*- coding: utf-8 -*-
import json
import shutil
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from core.onboarding import (  # noqa: E402
    accept_draft,
    accept_typography_recommendation,
    add_part,
    approve_sample,
    create_draft,
    get_part_items,
    remove_part,
    save_draft,
    set_part,
    set_setting,
    submit_sample,
)
from core.template_parser import inspect_template  # noqa: E402

SAMPLE = ROOT / "domains" / "pdsu-data-structures" / "assets" / "report_base.docx"


class PartEditTests(unittest.TestCase):
    def setUp(self):
        self.tmp = ROOT / "tests" / "_parts_tmp"
        shutil.rmtree(self.tmp, ignore_errors=True)
        self.tmp.mkdir(parents=True)
        c = inspect_template(SAMPLE)
        self.regions = [
            next(r for r in c["regions"] if "实验设计方案" in r["text"]),
            next(r for r in c["regions"] if "实验小结" in r["text"]),
        ]
        self.draft = create_draft(SAMPLE, "数据结构", "实验报告", user="测试",
                                  region_ids=[self.regions[0]["id"]])
        accept_typography_recommendation(self.draft)
        self.part1 = self.draft["contract"]["parts"][0]["id"]

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_add_set_and_remove_parts(self):
        part2 = add_part(self.draft, self.regions[1]["id"])
        self.assertEqual((part2["id"], part2["display_no"]), ("part_002", 2))
        self.assertEqual(len(get_part_items(self.draft)), 2)
        set_part(self.draft, part2["id"], label="实验小结", display_no=3,
                 aliases="总结, 心得")
        self.assertEqual(part2["label"], "实验小结")
        self.assertEqual(part2["display_no"], 3)
        self.assertEqual(part2["aliases"], ["总结", "心得"])
        self.assertIn("3.实验小结", "\n".join(self.draft["summary_lines"]))
        set_setting(self.draft, "fill_scope", "只填第 3 部分")
        self.assertEqual(self.draft["settings"]["fill_scope"]["value"], [part2["id"]])
        remove_part(self.draft, self.part1)
        self.assertEqual([p["id"] for p in get_part_items(self.draft)], [part2["id"]])
        self.assertEqual(self.draft["settings"]["fill_scope"]["value"], [part2["id"]])
        with self.assertRaises(ValueError):
            add_part(self.draft, self.regions[1]["id"])

    def test_removing_selected_part_falls_back_to_all_remaining(self):
        add_part(self.draft, self.regions[1]["id"])
        set_setting(self.draft, "fill_scope", "只填第 1 部分")
        remove_part(self.draft, self.part1)
        self.assertEqual(self.draft["settings"]["fill_scope"]["value"], "all")
        self.assertIn("全部可填区域", self.draft["settings"]["fill_scope"]["display"])
        self.assertEqual(self.draft["contract"]["parts"][0]["display_no"], 2)

    def test_duplicate_display_no_rejected(self):
        part2 = add_part(self.draft, self.regions[1]["id"], display_no=5)
        with self.assertRaises(ValueError):
            set_part(self.draft, self.part1, display_no=5)
        with self.assertRaises(ValueError):
            add_part(self.draft, self.regions[1]["id"], display_no=7)

    def test_part_change_invalidates_sample(self):
        submit_sample(self.draft, {"sample": "旧样"})
        approve_sample(self.draft)
        set_part(self.draft, self.part1, label="改名后的部分")
        self.assertEqual(self.draft["sample"]["status"], "stale")
        with self.assertRaises(ValueError):
            accept_draft(self.draft)
        submit_sample(self.draft, {"sample": "新样"})
        approve_sample(self.draft)
        self.assertEqual(accept_draft(self.draft)["status"], "accepted")

    def test_cli_part_commands(self):
        path = self.tmp / "draft.json"
        save_draft(self.draft, path)
        cli = [sys.executable, str(ROOT / "core" / "cli.py")]
        r = subprocess.run(cli + ["part-list", str(path)], capture_output=True, text=True,
                           encoding="utf-8", errors="replace")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(json.loads(r.stdout)[0]["id"], self.part1)
        r = subprocess.run(cli + ["part-add", str(path), "--region-id", self.regions[1]["id"],
                                  "--label", "实验小结", "--aliases", "总结,心得"],
                           capture_output=True, text=True, encoding="utf-8", errors="replace")
        self.assertEqual(r.returncode, 0, r.stderr)
        added = json.loads(r.stdout)["part"]
        self.assertEqual(added["display_no"], 2)
        r = subprocess.run(cli + ["part-set", str(path), "--id", added["id"],
                                  "--label", "小结", "--display-no", "4"],
                           capture_output=True, text=True, encoding="utf-8", errors="replace")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(json.loads(r.stdout)["part"]["label"], "小结")
        r = subprocess.run(cli + ["part-remove", str(path), "--id", added["id"]],
                           capture_output=True, text=True, encoding="utf-8", errors="replace")
        self.assertEqual(r.returncode, 0, r.stderr)


if __name__ == "__main__":
    unittest.main()
