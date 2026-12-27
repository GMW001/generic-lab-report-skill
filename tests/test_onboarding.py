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

from core.onboarding import (  # noqa: E402
    accept_draft,
    add_confirmation,
    answer_confirmation,
    approve_sample,
    create_draft,
    describe_template_format,
    finalize_draft,
    load_draft,
    lookup_profiles,
    pending_confirmations,
    render_sample_preview,
    request_sample_revision,
    save_draft,
    set_setting,
    submit_sample,
)
from core.profile_store import ProfileStore  # noqa: E402
from core.template_parser import inspect_template  # noqa: E402

SAMPLE = ROOT / "domains" / "pdsu-data-structures" / "assets" / "report_base.docx"


def _with_approved_sample(draft):
    _accept_typography(draft)
    submit_sample(draft, {"sample": "示例样品"})
    approve_sample(draft)
    return draft


def _accept_typography(draft):
    for q in pending_confirmations(draft):
        if q.get("target") == "typography":
            return answer_confirmation(draft, q["id"])
    return None


class OnboardingTests(unittest.TestCase):
    def setUp(self):
        self.tmp = ROOT / "tests" / "_onboarding_tmp"
        shutil.rmtree(self.tmp, ignore_errors=True)
        self.tmp.mkdir(parents=True)
        self.profiles_root = self.tmp / "profiles"
        self.region = next(r for r in inspect_template(SAMPLE)["regions"]
                           if r["type"] == "table_cell" and "实验设计方案" in r["text"])

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_draft_does_not_become_profile_until_accepted(self):
        before = lookup_profiles(SAMPLE, self.profiles_root, "数据结构", "实验报告")
        self.assertEqual(before["matches"], [])
        draft = create_draft(SAMPLE, "数据结构", "实验报告", user="测试",
                             region_ids=[self.region["id"]])
        self.assertEqual(draft["status"], "draft")
        self.assertEqual(len(draft["contract"]["parts"]), 1)
        self.assertIn("候选可填部分", "\n".join(draft["summary_lines"]))
        with self.assertRaises(ValueError):
            finalize_draft(draft, self.profiles_root)
        self.assertFalse(self.profiles_root.exists())

    def test_save_accept_finalize_profile(self):
        draft = create_draft(SAMPLE, "数据结构", "实验报告", user="测试",
                             region_ids=[self.region["id"]])
        draft_path = self.tmp / "draft.json"
        save_draft(draft, draft_path)
        loaded = _with_approved_sample(load_draft(draft_path))
        accepted = accept_draft(loaded)
        self.assertEqual(accepted["status"], "accepted")
        result = finalize_draft(accepted, self.profiles_root)
        folder = Path(result["profile_dir"])
        for name in ("template_contract.json", "fill_scope.json", "typography.json",
                     "assets_options.json", "formal_preferences.json", "settings.json",
                     "manifest.json", "style_card.md", "feedback.jsonl", "template.docx"):
            self.assertTrue((folder / name).is_file(), name)
        self.assertEqual((folder / "template.docx").read_bytes(), SAMPLE.read_bytes())
        stored = ProfileStore(self.profiles_root).load_profile(result["profile_id"])
        self.assertEqual(stored["template_contract"]["parts"][0]["label"], "{{四_实验设计方案}}")
        self.assertEqual(stored["manifest"]["course"], "数据结构")
        self.assertEqual(stored["fill_scope"]["mode"], "all")
        after = lookup_profiles(SAMPLE, self.profiles_root, "数据结构", "实验报告")
        self.assertEqual(len(after["matches"]), 1)
        self.assertEqual(after["matches"][0]["id"], result["profile_id"])

    def test_lookup_uses_fingerprint_not_original_hash(self):
        draft = create_draft(SAMPLE, "数据结构", "实验报告", user="测试",
                             region_ids=[self.region["id"]])
        _with_approved_sample(draft)
        draft = accept_draft(draft)
        result = finalize_draft(draft, self.profiles_root)
        # A byte-changed zip (e.g. metadata) still has the same text/table fingerprint.
        renamed = self.tmp / "renamed_template.docx"
        shutil.copy2(SAMPLE, renamed)
        found = lookup_profiles(renamed, self.profiles_root, "数据结构", "实验报告")
        self.assertEqual(found["matches"][0]["id"], result["profile_id"])

    def test_cli_draft_accept_finalize_lookup(self):
        env = dict(os.environ, LAB_REPORT_PROFILES_ROOT=str(self.profiles_root))
        cli = [sys.executable, str(ROOT / "core" / "cli.py")]
        draft = self.tmp / "cli-draft.json"
        sample = self.tmp / "cli-sample.json"
        sample.write_text(json.dumps({"sample": "示例样品"}, ensure_ascii=False),
                          encoding="utf-8")
        steps = [
            ["draft", str(SAMPLE), "--course", "数据结构", "--report-type", "实验报告",
             "--user", "测试", "--ids", self.region["id"], "--out", str(draft)],
            ["sample", str(draft), str(sample)],
            ["approve-sample", str(draft)],
            ["accept", str(draft), "--use-recommendations"],
            ["finalize", str(draft)],
            ["lookup", str(SAMPLE), "--course", "数据结构", "--report-type", "实验报告"],
        ]
        for i, step in enumerate(steps):
            r = subprocess.run(cli + step, capture_output=True, text=True, encoding="utf-8",
                               errors="replace", env=env)
            self.assertEqual(r.returncode, 0, "%s: %s" % (i, r.stderr))
            if i == len(steps) - 1:
                found = json.loads(r.stdout)
                self.assertEqual(len(found["matches"]), 1)
        self.assertTrue((self.profiles_root / "index.json").is_file())

    def test_cli_draft_outputs_format_description_and_fill_scope_question(self):
        draft = self.tmp / "cli-format-draft.json"
        r = subprocess.run(
            [sys.executable, str(ROOT / "core" / "cli.py"), "draft", str(SAMPLE),
             "--course", "数据结构", "--report-type", "实验报告", "--user", "测试",
             "--out", str(draft)],
            capture_output=True, text=True, encoding="utf-8", errors="replace")
        self.assertEqual(r.returncode, 0, r.stderr)
        out = json.loads(r.stdout)
        fmt = out["format_description"]
        self.assertIn("字体", fmt["display"])
        self.assertIn("行距", fmt["display"])
        targets = {q["target"] for q in out["pending_confirmations"]}
        self.assertIn("fill_scope", targets)
        q = next(q for q in out["pending_confirmations"]
                 if q["target"] == "fill_scope")
        self.assertIn("填充哪些部分", q["question"])

    def test_automatic_parts_selection_needs_confirmation(self):
        draft = create_draft(SAMPLE, "数据结构", "实验报告", user="测试")
        pending = pending_confirmations(draft)
        self.assertEqual(len(pending), 3)
        self.assertEqual({q["target"] for q in pending},
                         {"parts", "fill_scope", "typography"})
        self.assertIn("需你确认", "\n".join(draft["summary_lines"]))
        _with_approved_sample(draft)
        with self.assertRaises(ValueError):
            accept_draft(draft)
        accepted = accept_draft(draft, use_recommendations=True)
        self.assertEqual(pending_confirmations(accepted), [])
        self.assertEqual(accepted["needs_confirmation"][0]["status"], "confirmed")
        self.assertEqual(accepted["needs_confirmation"][0]["resolution"],
                         "accepted_recommendation")

    def test_first_learning_describes_format_and_asks_fill_scope(self):
        draft = create_draft(SAMPLE, "数据结构", "实验报告", user="测试")
        fmt = describe_template_format(draft)
        self.assertTrue(fmt["display"])
        for word in ("字体", "字号", "行距"):
            self.assertIn(word, fmt["display"])
        q = next(q for q in pending_confirmations(draft)
                 if q.get("target") == "fill_scope")
        self.assertIn("填充哪些部分", q["question"])
        self.assertIn("不填", q["question"])
        self.assertEqual(q["setting_value"], "all")
        fillable = [p for p in draft["contract"]["parts"] if p.get("fillable", True)]
        self.assertGreater(len(fillable), 1)
        chosen = fillable[0]
        answer_confirmation(draft, q["id"],
                            "只填第 %s 部分" % chosen["display_no"])
        self.assertEqual(draft["settings"]["fill_scope"]["value"], [chosen["id"]])
        self.assertFalse(any(q["target"] == "fill_scope"
                             for q in pending_confirmations(draft)))

    def test_fill_scope_can_exclude_parts_and_records_not_filled(self):
        draft = create_draft(SAMPLE, "数据结构", "实验报告", user="测试")
        q = next(q for q in pending_confirmations(draft)
                 if q.get("target") == "fill_scope")
        fillable = [p for p in draft["contract"]["parts"] if p.get("fillable", True)]
        excluded = fillable[-1]
        answer_confirmation(draft, q["id"],
                            "不填第 %s 部分，其余都填" % excluded["display_no"])
        value = draft["settings"]["fill_scope"]["value"]
        self.assertIsInstance(value, list)
        self.assertNotIn(excluded["id"], value)
        self.assertEqual(len(value), len(fillable) - 1)
        _with_approved_sample(draft)
        accepted = accept_draft(draft, use_recommendations=True)
        result = finalize_draft(accepted, self.profiles_root)
        stored = ProfileStore(self.profiles_root).load_profile(result["profile_id"])
        self.assertEqual(stored["fill_scope"]["mode"], "selected")
        self.assertIn(excluded["id"], stored["fill_scope"]["not_filled_part_ids"])
        self.assertNotIn(excluded["id"], stored["fill_scope"]["part_ids"])

    def test_typography_question_asks_font_size_and_line_spacing(self):
        draft = create_draft(SAMPLE, "数据结构", "实验报告", user="测试",
                             region_ids=[self.region["id"]])
        q = next(q for q in pending_confirmations(draft)
                 if q.get("target") == "typography")
        self.assertIn("字体", q["question"])
        self.assertIn("字号", q["question"])
        self.assertIn("行间距", q["question"])
        self.assertEqual(q["setting_value"], "inherit_template")
        answered = answer_confirmation(draft, q["id"])
        self.assertEqual(answered["status"], "confirmed")
        self.assertEqual(answered["answer"], "沿用模板字体、字号和行间距")
        self.assertEqual(draft["settings"]["typography"]["value"], "inherit_template")
        self.assertEqual(pending_confirmations(draft), [])

    def test_typography_custom_reply_can_be_applied_after_recording(self):
        draft = create_draft(SAMPLE, "数据结构", "实验报告", user="测试",
                             region_ids=[self.region["id"]])
        q = next(q for q in pending_confirmations(draft)
                 if q.get("target") == "typography")
        answered = answer_confirmation(draft, q["id"], "我想换成宋体小四，1.5 倍行距")
        self.assertEqual(answered["resolution"], "user_answer")
        self.assertFalse(answered["setting_applied"])
        set_setting(draft, "typography", {"body": {"east_asia_font": "宋体",
                                                   "size_pt": 12}})
        self.assertEqual(draft["settings"]["typography"]["value"]["body"]["east_asia_font"],
                         "宋体")

    def test_answer_confirmation_records_decision_and_updates_summary(self):
        draft = create_draft(SAMPLE, "数据结构", "实验报告", user="测试",
                             region_ids=[self.region["id"]])
        _accept_typography(draft)
        qid = add_confirmation(draft, "截图不确定？", "不生成截图",
                               target="screenshot", impact="截图默认")
        self.assertEqual(qid, "q2")
        self.assertIn("Q2：截图不确定？", "\n".join(draft["summary_lines"]))
        q = answer_confirmation(draft, qid, "生成截图")
        self.assertEqual(q["status"], "confirmed")
        self.assertEqual(q["answer"], "生成截图")
        self.assertEqual(q["resolution"], "user_answer")
        self.assertEqual(draft["settings"]["screenshot"]["value"], "auto")
        self.assertTrue(q["setting_applied"])
        self.assertNotIn("需你确认", "\n".join(draft["summary_lines"]))

    def test_accept_confirmation_recommendation_applies_setting(self):
        draft = create_draft(SAMPLE, "数据结构", "实验报告", user="测试",
                             region_ids=[self.region["id"]])
        set_setting(draft, "screenshot", "auto")
        qid = add_confirmation(draft, "截图是否保留？", "不需要截图", target="screenshot")
        q = answer_confirmation(draft, qid)  # accept recommendation
        self.assertEqual(q["resolution"], "accepted_recommendation")
        self.assertEqual(q["answer"], "不需要截图")
        self.assertEqual(q["applied_value"], "off")
        self.assertEqual(draft["settings"]["screenshot"]["value"], "off")
        self.assertIn("5. 运行截图：不生成", "\n".join(draft["summary_lines"]))

    def test_setting_change_invalidates_approved_sample(self):
        draft = create_draft(SAMPLE, "数据结构", "实验报告", user="测试",
                             region_ids=[self.region["id"]])
        _accept_typography(draft)
        submit_sample(draft, {"sample": "按旧设置的样品"})
        approve_sample(draft)
        set_setting(draft, "screenshot", "auto")
        self.assertEqual(draft["sample"]["status"], "stale")
        with self.assertRaises(ValueError):
            accept_draft(draft)
        s = submit_sample(draft, {"sample": "按新设置的样品"})
        self.assertEqual((s["revision"], s["status"]), (2, "pending"))
        approve_sample(draft)
        self.assertEqual(accept_draft(draft)["status"], "accepted")

    def test_recommendation_that_changes_setting_requires_new_sample(self):
        draft = create_draft(SAMPLE, "数据结构", "实验报告", user="测试",
                             region_ids=[self.region["id"]])
        _accept_typography(draft)
        submit_sample(draft, {"sample": "按旧设置的样品"})
        approve_sample(draft)
        add_confirmation(draft, "是否需要截图？", "自动生成截图",
                         target="screenshot", setting_value="auto")
        with self.assertRaises(ValueError):
            accept_draft(draft, use_recommendations=True)

    def test_pending_confirmation_blocks_finalize(self):
        draft = create_draft(SAMPLE, "数据结构", "实验报告", user="测试",
                             region_ids=[self.region["id"]])
        add_confirmation(draft, "待确认", "推荐")
        _with_approved_sample(draft)
        # Even a wrongly marked accepted draft with a pending question is blocked.
        draft["status"] = "accepted"
        draft["accepted_at"] = "2026-12-25T00:00:00+08:00"
        with self.assertRaises(ValueError):
            finalize_draft(draft, self.profiles_root)
        self.assertFalse(self.profiles_root.exists())

    def test_accept_requires_approved_sample(self):
        draft = create_draft(SAMPLE, "数据结构", "实验报告", user="测试",
                             region_ids=[self.region["id"]])
        _accept_typography(draft)
        with self.assertRaises(ValueError):
            accept_draft(draft)
        submit_sample(draft, {"sample": "第一版样品"})
        with self.assertRaises(ValueError):
            accept_draft(draft)
        approve_sample(draft)
        self.assertEqual(accept_draft(draft)["status"], "accepted")

    def test_sample_revision_feedback_and_finalize(self):
        draft = create_draft(SAMPLE, "数据结构", "实验报告", user="测试",
                             region_ids=[self.region["id"]])
        _accept_typography(draft)
        s1 = submit_sample(draft, {"sample": "第一版样品"})
        self.assertEqual((s1["revision"], s1["status"]), (1, "pending"))
        request_sample_revision(draft, "句子再短一些")
        self.assertEqual(draft["sample"]["status"], "revision_requested")
        self.assertEqual(draft["sample"]["feedback"][-1]["text"], "句子再短一些")
        s2 = submit_sample(draft, {"sample": "第二版样品"})
        self.assertEqual((s2["revision"], s2["status"]), (2, "pending"))
        approve_sample(draft)
        saved = finalize_draft(accept_draft(draft), self.profiles_root)
        folder = Path(saved["profile_dir"])
        lines = (folder / "feedback.jsonl").read_text(encoding="utf-8").splitlines()
        self.assertEqual(len(lines), 1)
        self.assertIn("句子再短一些", json.loads(lines[0])["text"])

    def test_sample_preview_renders_docx_from_part_content(self):
        draft = create_draft(SAMPLE, "数据结构", "实验报告", user="测试",
                             region_ids=[self.region["id"]])
        pid = draft["contract"]["parts"][0]["id"]
        submit_sample(draft, {pid: ["预览标题", "预览正文。"]})
        out = self.tmp / "sample_preview.docx"
        result = render_sample_preview(draft, out)
        self.assertTrue(out.is_file())
        self.assertEqual(result["written_part_ids"], [pid])
        after = inspect_template(out)
        target = next(r for r in after["regions"] if r["locator"] == self.region["locator"])
        self.assertEqual(target["text"], "预览标题\n预览正文。")
        self.assertEqual(draft["sample"]["preview_path"], str(out.resolve()))
        self.assertTrue(draft["sample"]["preview_rendered_at"])

    def test_sample_preview_requires_part_mapping(self):
        draft = create_draft(SAMPLE, "数据结构", "实验报告", user="测试",
                             region_ids=[self.region["id"]])
        submit_sample(draft, "只有一段纯文本")
        with self.assertRaises(ValueError):
            render_sample_preview(draft, self.tmp / "bad.docx")


if __name__ == "__main__":
    unittest.main()
