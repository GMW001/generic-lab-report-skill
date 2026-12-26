# -*- coding: utf-8 -*-
"""Ensure the report distribution actually contains the bundled capture sub-skill."""
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


class IntegrationBundleTests(unittest.TestCase):
    def test_capture_subskill_is_bundled_with_scripts_recipes_and_tests(self):
        base = ROOT / "integrations" / "ide-run-capture"
        for rel in ("SKILL.md", "README.md", "VERSION",
                    "scripts/probe_env.py", "scripts/run_and_capture.py",
                    "scripts/bundle_evidence.py", "scripts/verify.py",
                    "recipes/pycharm_tk_gui.json",
                    "recipes/pycharm_console.json",
                    "tests/test_ide_run_capture.py"):
            self.assertTrue((base / rel).is_file(), rel)
        self.assertEqual((base / "VERSION").read_text(encoding="ascii").strip(),
                         "0.2.0")

    def test_report_docs_use_bundled_relative_path_not_local_absolute_path(self):
        for rel in ("SKILL.md", "README.md", "docs/figure_evidence.md"):
            text = (ROOT / rel).read_text(encoding="utf-8")
            self.assertIn("integrations/ide-run-capture", text, rel)
            self.assertNotIn("D:/AI/DeepSeekWorkSpace/ide-run-capture", text, rel)

    def test_ide_plus_gui_apply_points_to_bundled_capture_script(self):
        from core.screenshot_apply import apply_screenshot
        with self.assertRaises(ValueError) as ctx:
            apply_screenshot("nonexistent.docx", {"parts": []}, "part_001",
                             "ide_plus_gui")
        message = str(ctx.exception)
        self.assertIn("integrations", message)
        self.assertIn("run_and_capture.py", message)


if __name__ == "__main__":
    unittest.main()
