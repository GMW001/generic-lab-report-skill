# -*- coding: utf-8 -*-
import json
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
    get_setting_items,
    save_draft,
    set_setting,
    set_setting_by_index,
    submit_sample,
)
from core.profile_store import ProfileStore  # noqa: E402
from core.template_parser import inspect_template  # noqa: E402

SAMPLE = ROOT / "domains" / "pdsu-data-structures" / "assets" / "report_base.docx"


def _with_approved_sample(draft):
    submit_sample(draft, {"sample": "示例样品"})
    approve_sample(draft)
    return draft


class SettingEditTests(unittest.TestCase):
    def setUp(self):
        self.tmp = ROOT / "tests" / "_settings_tmp"
        shutil.rmtree(self.tmp, ignore_errors=True)
        self.tmp.mkdir(parents=True)
        c = inspect_template(SAMPLE)
        self.regions = [
            next(r for r in c["regions"] if "实验设计方案" in r["text"]),
            next(r for r in c["regions"] if "实验小结" in r["text"]),
        ]
        self.parts = make_parts(c, [r["id"] for r in self.regions])
        self.draft = create_draft(SAMPLE, "数据结构", "实验报告", user="测试",
                                  region_ids=[r["id"] for r in self.regions])
        accept_typography_recommendation(self.draft)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_setting_items_are_numbered_in_summary_order(self):
        items = get_setting_items(self.draft)
        self.assertEqual([x["index"] for x in items], list(range(1, 8)))
        self.assertEqual(items[0]["key"], "fill_scope")
        self.assertEqual(items[0]["label"], "填充范围")
        self.assertEqual(items[4]["key"], "screenshot")
        self.assertEqual(items[6]["key"], "screenshot_mode")
        self.assertIn("1. 填充范围：全部可填区域", "\n".join(self.draft["summary_lines"]))

    def test_screenshot_mode_choice(self):
        set_setting(self.draft, "screenshot_mode", "单窗截图")
        self.assertEqual(self.draft["settings"]["screenshot_mode"]["value"], "single_window")
        self.assertEqual(self.draft["settings"]["screenshot_mode"]["display"],
                         "同软件运行截图（在编程软件内运行，代码 + 软件自己的 Run 输出同窗）")
        self.assertIn("7. 截图方式：同软件运行截图", "\n".join(self.draft["summary_lines"]))
        set_setting(self.draft, "screenshot_mode", "existing")
        self.assertEqual(self.draft["settings"]["screenshot_mode"]["value"], "existing_file")
        with self.assertRaises(ValueError):
            set_setting(self.draft, "screenshot_mode", "bogus")

    def test_set_fill_scope_by_index_updates_summary_and_final_profile(self):
        set_setting_by_index(self.draft, 1, "只填第 2 部分", note="用户只填实验小结")
        self.assertEqual(self.draft["settings"]["fill_scope"]["value"],
                         [self.parts[1]["id"]])
        self.assertEqual(self.draft["settings"]["fill_scope"]["display"], "只填第 2 部分")
        summary = "\n".join(self.draft["summary_lines"])
        self.assertIn("1. 填充范围：只填第 2 部分", summary)
        saved = finalize_draft(accept_draft(_with_approved_sample(self.draft)),
                               self.tmp / "profiles")
        stored = ProfileStore(self.tmp / "profiles").load_profile(saved["profile_id"])
        self.assertEqual(stored["fill_scope"]["mode"], "selected")
        self.assertEqual(stored["fill_scope"]["part_ids"], [self.parts[1]["id"]])
        self.assertEqual(stored["change_log"][-1]["key"], "fill_scope")

    def test_set_asset_option_and_change_log(self):
        before = self.draft["settings"]["screenshot"]["value"]
        set_setting(self.draft, "screenshot", "自动生成", note="用户确认需要截图")
        self.assertEqual(self.draft["settings"]["screenshot"]["value"], "auto")
        self.assertEqual(self.draft["settings"]["screenshot"]["display"], "自动生成")
        self.assertEqual(self.draft["settings"]["screenshot"]["status"], "user_confirmed")
        self.assertIn("5. 运行截图：自动生成", "\n".join(self.draft["summary_lines"]))
        change = self.draft["setting_changes"][-1]
        self.assertEqual(change["old_value"], before)
        self.assertEqual(change["new_value"], "auto")
        saved = finalize_draft(accept_draft(_with_approved_sample(self.draft)),
                               self.tmp / "profiles2")
        stored = ProfileStore(self.tmp / "profiles2").load_profile(saved["profile_id"])
        self.assertEqual(stored["assets_options"]["screenshot"]["value"], "auto")

    def test_invalid_fill_scope_raises(self):
        with self.assertRaises(ValueError):
            set_setting(self.draft, "fill_scope", "只填第 99 部分")

    def test_cli_settings_and_set_setting(self):
        draft_path = self.tmp / "draft.json"
        save_draft(self.draft, draft_path)
        cli = [sys.executable, str(ROOT / "core" / "cli.py")]
        r = subprocess.run(cli + ["settings", str(draft_path)], capture_output=True,
                           text=True, encoding="utf-8", errors="replace")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(len(json.loads(r.stdout)), 7)
        r = subprocess.run(cli + ["set-setting", str(draft_path), "--index", "1",
                                  "--value", "只填第 2 部分"],
                           capture_output=True, text=True, encoding="utf-8",
                           errors="replace")
        self.assertEqual(r.returncode, 0, r.stderr)
        out = json.loads(r.stdout)
        self.assertEqual(out["setting"]["value"], [self.parts[1]["id"]])


if __name__ == "__main__":
    unittest.main()
