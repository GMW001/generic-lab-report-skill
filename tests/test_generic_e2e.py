# -*- coding: utf-8 -*-
import shutil
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from core.onboarding import (  # noqa: E402
    accept_draft,
    add_confirmation,
    answer_confirmation,
    approve_sample,
    create_draft,
    finalize_draft,
    get_setting_items,
    pending_confirmations,
    render_sample_preview,
    set_setting,
    submit_sample,
)
from core.renderer import render_document  # noqa: E402
from core.template_parser import inspect_template  # noqa: E402
from core.usage import resolve_usage  # noqa: E402
from core.validators import verify_render  # noqa: E402

GENERIC = ROOT / "tests" / "fixtures" / "generic_chemistry_template.docx"


class GenericChemistryEndToEnd(unittest.TestCase):
    """A non-data-structures template goes through the whole generic lifecycle."""

    def setUp(self):
        self.tmp = ROOT / "tests" / "_generic_e2e_tmp"
        shutil.rmtree(self.tmp, ignore_errors=True)
        self.tmp.mkdir(parents=True)
        self.root = self.tmp / "profiles"
        self.contract = inspect_template(GENERIC)
        self.cells = [r for r in self.contract["regions"] if r["type"] == "table_cell"]
        self.ids = [r["id"] for r in self.cells]

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_full_lifecycle_and_partial_reuse(self):
        self.assertEqual(resolve_usage(GENERIC, self.root)["status"], "no_profile")
        draft = create_draft(GENERIC, "无机化学", "实验报告", user="tester",
                             region_ids=self.ids,
                             write_modes={rid: "after_first" for rid in self.ids})
        parts = draft["contract"]["parts"]
        self.assertEqual(len(parts), 4)
        self.assertEqual(parts[3]["prompt_aspects"],
                         ["收获", "心得体会", "注意事项", "存在问题及解决办法", "建议"])
        self.assertEqual([x["key"] for x in get_setting_items(draft)],
                         ["fill_scope", "numbering", "typography", "writing_style",
                          "screenshot", "flowchart", "screenshot_mode"])
        tq = next(q for q in pending_confirmations(draft) if q["target"] == "typography")
        self.assertIn("字体", tq["question"])
        self.assertIn("行间距", tq["question"])
        answer_confirmation(draft, tq["id"])

        # A low-confidence question bound to a setting applies on answer.
        set_setting(draft, "screenshot", "auto")
        qid = add_confirmation(draft, "画面也许不需要截图？", "不需要截图",
                               target="screenshot")
        q = answer_confirmation(draft, qid)
        self.assertEqual(q["answer"], "不需要截图")
        self.assertEqual(draft["settings"]["screenshot"]["value"], "off")

        # Custom typography is stored in the draft.
        set_setting(draft, "typography", {
            "body": {"size_pt": 10.5, "line_spacing_pt": 20, "first_line_chars": 2}
        })

        sample = {
            parts[0]["id"]: "掌握滴定操作和终点判定依据。",
            parts[1]["id"]: "中和反应按等物质的量进行。",
            parts[2]["id"]: "记录初读数与终读数，并计算待测浓度。",
            parts[3]["id"]: "掌握了滴定操作，对指示剂选择有了进一步体会。需要注意终点判断与读数误差。现有误差偏大的问题，可通过重复实验和规范操作解决。建议后续增加空白对照。",
        }
        submit_sample(draft, sample)
        preview = self.tmp / "sample_preview.docx"
        rendered = render_sample_preview(draft, preview)
        self.assertEqual(rendered["written_part_ids"], [p["id"] for p in parts])
        preview_report = verify_render(GENERIC, preview, draft["contract"],
                                       selected_ids=list(sample.keys()))
        self.assertTrue(preview_report["ok"], preview_report["errors"])
        self.assertEqual(draft["sample"]["preview_path"], str(preview.resolve()))

        approve_sample(draft)
        accepted = accept_draft(draft)
        saved = finalize_draft(accepted, self.root)
        self.assertEqual(saved["manifest"]["course"], "无机化学")
        self.assertEqual(saved["manifest"]["profile_version"], 1)

        used = resolve_usage(GENERIC, self.root, "无机化学", "实验报告")
        self.assertEqual(used["status"], "matched")
        self.assertIn("本次使用《generic_chemistry_template》", used["usage_line"])
        self.assertIn("填充范围：全部", used["usage_line"])
        self.assertIn("截图：不生成", used["usage_line"])
        self.assertEqual(used["default_part_ids"], [p["id"] for p in parts])

        # Next run: only parts 3 and 4; unselected regions must remain untouched.
        used2 = resolve_usage(GENERIC, self.root, "无机化学", "实验报告",
                              request="只填第 3、4 部分")
        self.assertEqual(used2["selected_part_ids"], [parts[2]["id"], parts[3]["id"]])
        final = {
            parts[2]["id"]: "记录初读数与终读数，并计算待测浓度。",
            parts[3]["id"]: "掌握了滴定操作，对指示剂选择有了进一步体会。需要注意终点判断与读数误差。现有误差偏大的问题，可通过重复实验和规范操作解决。建议后续增加空白对照。",
        }
        out = self.tmp / "final.docx"
        render_document(GENERIC, out, used2["contract"], parts, final,
                        selected_ids=used2["selected_part_ids"],
                        typography=used2["settings"]["typography"]["value"])
        report = verify_render(GENERIC, out, used2["contract"],
                               selected_ids=used2["selected_part_ids"])
        self.assertTrue(report["ok"], report["errors"])
        after = inspect_template(out)
        by_loc = {str(r["locator"]): r for r in after["regions"]}
        for i in (0, 1):
            self.assertEqual(by_loc[str(self.cells[i]["locator"])]["text"],
                             self.cells[i]["text"])
        self.assertTrue(by_loc[str(self.cells[2]["locator"])]["text"].startswith("三、数据记录与处理\n"))
        self.assertTrue(by_loc[str(self.cells[3]["locator"])]["text"].startswith("四、实验小结"))


if __name__ == "__main__":
    unittest.main()
