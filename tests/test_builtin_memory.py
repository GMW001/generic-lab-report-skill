# -*- coding: utf-8 -*-
"""Builtin screenshot memory index sanity (ticket 10 / 04 integration)."""
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from core.screenshot_memory import (  # noqa: E402
    match_memory,
    memory_card,
    resolve_adapter_descriptor,
)


class BuiltinMemoryTests(unittest.TestCase):
    def test_codeblocks_ported_entries_are_discoverable_and_honest(self):
        for scene in ("console_compact", "console_overlap"):
            matches = match_memory("codeblocks17", scene)
            self.assertEqual(len(matches), 1, scene)
            entry = matches[0]
            self.assertEqual(entry["source"], "builtin")
            self.assertEqual(entry["status"], "ported")
            self.assertEqual(entry["version"], "1.0.0-ported")
            self.assertIsNone(entry.get("verified_at"))
            self.assertFalse(entry.get("verified"))
            card = memory_card(entry)
            self.assertEqual(card["status"], "ported")
            self.assertIn("未在新契约", card["status_label"])
            desc = resolve_adapter_descriptor(entry)
            self.assertTrue(Path(desc["entry"]).is_file())
            self.assertTrue(Path(desc["entry"]).name.endswith("screenshot_codeblocks_adapter.py"))

    def test_no_false_verified_codeblocks_memory(self):
        for entry in match_memory("codeblocks17", "console_compact"):
            self.assertNotEqual(entry["status"], "verified")

    def test_pycharm_and_vscode_candidates_are_discoverable_but_not_verified(self):
        for software in ("pycharm", "vscode"):
            matches = match_memory(software, "tk_single_frame_overlap")
            self.assertEqual(len(matches), 1, software)
            entry = matches[0]
            self.assertEqual(entry["source"], "builtin")
            self.assertEqual(entry["status"], "candidate")
            self.assertEqual(entry["version"], "0.1.0")
            self.assertIsNone(entry.get("verified_at"))
            self.assertFalse(entry.get("verified"))
            card = memory_card(entry)
            self.assertEqual(card["status"], "candidate")
            desc = resolve_adapter_descriptor(entry)
            self.assertTrue(Path(desc["entry"]).is_file())


if __name__ == "__main__":
    unittest.main()
