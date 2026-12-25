# -*- coding: utf-8 -*-
import shutil
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from core.onboarding import (  # noqa: E402
    answer_confirmation,
    create_draft,
    ensure_screenshot_mode_question,
    pending_confirmations,
    set_setting,
)
from core.screenshots import screenshot_choices  # noqa: E402
from core.template_parser import inspect_template  # noqa: E402


class ScreenshotModeChoiceTests(unittest.TestCase):
    def setUp(self):
        self.tmp = ROOT / "tests" / "_shot_mode_tmp"
        shutil.rmtree(self.tmp, ignore_errors=True)
        self.tmp.mkdir(parents=True)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_four_choices(self):
        ids = [c["id"] for c in screenshot_choices()]
        self.assertEqual(ids, ["single_window", "side_by_side", "full_screen", "existing_file"])
        self.assertTrue(all(c["description"] for c in screenshot_choices()))

    def test_template_with_screenshot_creates_mode_question(self):
        from docx import Document
        path = self.tmp / "shot_template.docx"
        doc = Document()
        doc.add_paragraph("一、实验过程（需附运行截图）")
        doc.add_paragraph("请插入运行结果截图。")
        doc.save(str(path))
        c = inspect_template(path)
        region_ids = [r["id"] for r in c["regions"]]
        draft = create_draft(path, "数据结构", "实验报告", user="测试",
                             region_ids=region_ids)
        self.assertEqual(draft["settings"]["screenshot"]["value"], "auto")
        qs = pending_confirmations(draft)
        question = next(q for q in qs if q.get("target") == "screenshot_mode")
        self.assertEqual(question["setting_value"], "side_by_side")
        answer_confirmation(draft, question["id"])
        self.assertEqual(draft["settings"]["screenshot_mode"]["value"], "side_by_side")

    def test_ensure_question_when_screenshot_enabled_later(self):
        generic = ROOT / "tests" / "fixtures" / "generic_chemistry_template.docx"
        c = inspect_template(generic)
        region_ids = [r["id"] for r in c["regions"] if r["type"] == "table_cell"]
        draft = create_draft(generic, "化学", "实验报告", user="测试", region_ids=region_ids)
        self.assertEqual(draft["settings"]["screenshot"]["value"], "off")
        self.assertIsNone(ensure_screenshot_mode_question(draft))
        set_setting(draft, "screenshot", "auto")
        qid = ensure_screenshot_mode_question(draft)
        self.assertIsNotNone(qid)
        self.assertEqual(ensure_screenshot_mode_question(draft), qid)
        self.assertTrue(any(q["target"] == "screenshot_mode" for q in pending_confirmations(draft)))
        answer_confirmation(draft, qid)
        self.assertEqual(draft["settings"]["screenshot_mode"]["value"], "side_by_side")
        self.assertIsNone(ensure_screenshot_mode_question(draft))


if __name__ == "__main__":
    unittest.main()
