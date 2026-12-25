# -*- coding: utf-8 -*-
import os
import shutil
import sys
import unittest
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from core.screenshots import (  # noqa: E402
    capture_window_by_title,
    is_supported,
    list_windows,
)


@unittest.skipUnless(os.name == "nt", "window capture is Windows-only")
class ScreenshotTests(unittest.TestCase):
    def setUp(self):
        self.tmp = ROOT / "tests" / "_screenshot_tmp"
        shutil.rmtree(self.tmp, ignore_errors=True)
        self.tmp.mkdir(parents=True)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_list_windows_does_not_capture(self):
        self.assertTrue(is_supported())
        rows = list_windows()
        self.assertIsInstance(rows, list)
        for row in rows[:5]:
            self.assertIn("hwnd", row)
            self.assertIn("title", row)

    def test_capture_own_test_window_by_unique_title(self):
        import tkinter as tk
        title = "lab-report-capture-" + uuid.uuid4().hex[:10]
        root = tk.Tk()
        try:
            root.title(title)
            root.geometry("240x120+100+100")
            root.update()
            out = self.tmp / "own_window.png"
            result = capture_window_by_title(title, out)
            self.assertTrue(out.is_file())
            self.assertTrue(out.read_bytes().startswith(b"\x89PNG"))
            self.assertGreater(result["width"], 0)
            self.assertGreater(result["height"], 0)
            self.assertTrue(any(w["title"] == title for w in list_windows(title)))
        finally:
            root.destroy()

    def test_missing_window_raises_lookup_error(self):
        with self.assertRaises(LookupError):
            capture_window_by_title("a-window-title-that-does-not-exist-" + uuid.uuid4().hex,
                                    self.tmp / "none.png")


if __name__ == "__main__":
    unittest.main()
