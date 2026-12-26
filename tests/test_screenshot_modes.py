# -*- coding: utf-8 -*-
import json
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

    def test_five_choices_include_same_app_default(self):
        ids = [c["id"] for c in screenshot_choices()]
        self.assertEqual(ids, ["single_window", "ide_plus_gui", "overlay",
                               "side_by_side", "full_screen", "existing_file"])
        self.assertEqual(ids[0], "single_window")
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
        self.assertEqual(question["setting_value"], "single_window")
        self.assertIn("在编程软件内运行", question["question"])
        answer_confirmation(draft, question["id"])
        self.assertEqual(draft["settings"]["screenshot_mode"]["value"], "single_window")
        self.assertIn("在编程软件内运行", draft["settings"]["screenshot_mode"]["display"])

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
        self.assertEqual(draft["settings"]["screenshot_mode"]["value"], "single_window")
        self.assertIsNone(ensure_screenshot_mode_question(draft))

    def test_overlay_aliases_are_accepted(self):
        from core.onboarding import set_setting
        generic = ROOT / "tests" / "fixtures" / "generic_chemistry_template.docx"
        c = inspect_template(generic)
        region_ids = [r["id"] for r in c["regions"] if r["type"] == "table_cell"]
        draft = create_draft(generic, "化学", "实验报告", user="测试", region_ids=region_ids)
        for text in ("叠窗截图", "运行结果在程序界面上面", "overlay", "浮窗"):
            set_setting(draft, "screenshot_mode", text)
            self.assertEqual(draft["settings"]["screenshot_mode"]["value"], "overlay")
        for text in ("同软件运行截图", "IDE内运行", "in_app_run"):
            set_setting(draft, "screenshot_mode", text)
            self.assertEqual(draft["settings"]["screenshot_mode"]["value"], "single_window")

    def test_gui_template_recommends_ide_plus_gui_and_accepts_alias(self):
        from docx import Document
        path = self.tmp / "gui_template.docx"
        doc = Document()
        doc.add_paragraph("使用 Tkinter 实现计算器，并提交运行结果截图。")
        doc.save(str(path))
        c = inspect_template(path)
        draft = create_draft(path, "可视化程序设计", "实验报告", user="测试",
                             region_ids=[r["id"] for r in c["regions"]])
        question = next(q for q in pending_confirmations(draft)
                        if q.get("target") == "screenshot_mode")
        self.assertEqual(question["setting_value"], "ide_plus_gui")
        answer_confirmation(draft, question["id"])
        self.assertEqual(draft["settings"]["screenshot_mode"]["value"], "ide_plus_gui")
        self.assertIn("GUI 单帧重叠", draft["settings"]["screenshot_mode"]["display"])
        for text in ("GUI实拍", "ide_plus_gui", "代码+GUI"):
            set_setting(draft, "screenshot_mode", text)
            self.assertEqual(draft["settings"]["screenshot_mode"]["value"], "ide_plus_gui")

    def test_in_app_run_template_is_valid_generic_recipe(self):
        path = ROOT / "adapters" / "in_app_run.template.json"
        data = json.loads(path.read_text(encoding="utf-8"))
        self.assertEqual([w["name"] for w in data["windows"]], ["ide"])
        kinds = [a["type"] for a in data["actions"]]
        self.assertIn("focus", kinds)
        self.assertIn("hotkey", kinds)
        self.assertIn("type_text", kinds)
        self.assertIn("_pycharm_verified", data)


if __name__ == "__main__":
    unittest.main()
