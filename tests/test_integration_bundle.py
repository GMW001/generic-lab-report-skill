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
                    "scripts/gui-workflow.py", "scripts/focus_window.py",
                    "scripts/next_actions.py", "scripts/ide_profile.py",
                    "scripts/image_diff.py", "scripts/target_locator.py",
                    "scripts/template_match.py",
                    "scripts/overlap_capture.py",
                    "recipes/pycharm_tk_gui.json",
                    "recipes/pycharm_console.json",
                    "recipes/vscode_python_gui.example.json",
                    "recipes/ide_profile.template.json",
                    "references/ide_profile.md",
                    "references/screenshot_pipeline.md",
                    "requirements-locator.txt",
                    "tests/test_ide_run_capture.py"):
            self.assertTrue((base / rel).is_file(), rel)
        self.assertEqual((base / "VERSION").read_text(encoding="ascii").strip(),
                         "0.6.0")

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

    def test_completion_next_actions_map_common_failures_to_commands(self):
        from core.next_actions import completion_next_actions
        acts = completion_next_actions([
            "figure_policy 要求真实图证，但未提供 --evidence manifest",
            "截图模式与 figure_policy 不一致：policy=ide_plus_gui，screenshot_mode=overlay",
        ])
        names = {a["action"] for a in acts}
        self.assertIn("define_figure_policy", names)
        self.assertIn("set_screenshot_mode", names)
        self.assertIn("capture_and_bundle_evidence", names)
        acts2 = completion_next_actions(["附录源码与 evidence.source_files[0] 不一致"])
        self.assertTrue(any(a["action"] == "sync_source" for a in acts2))


if __name__ == "__main__":
    unittest.main()
