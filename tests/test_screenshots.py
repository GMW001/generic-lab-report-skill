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
    capture_recipe,
    capture_window_by_title,
    is_supported,
    list_windows,
)
from core.image_embed import png_size  # noqa: E402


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

    def _two_windows(self):
        import tkinter as tk
        suffix = uuid.uuid4().hex[:10]
        one, two = "lab-recipe-editor-" + suffix, "lab-recipe-output-" + suffix
        root = tk.Tk()
        root.title(one)
        root.geometry("200x100+80+80")
        root.configure(bg="#336699")
        top = tk.Toplevel(root)
        top.title(two)
        top.geometry("160x80+340+80")
        top.configure(bg="#996633")
        root.update()
        top.update()
        return root, top, one, two

    def test_recipe_captures_two_windows_and_composes_horizontally(self):
        root, top, one, two = self._two_windows()
        try:
            out = self.tmp / "paired.png"
            result = capture_recipe({
                "windows": [{"name": "editor", "title_contains": one},
                            {"name": "output", "title_contains": two}],
                "layout": "horizontal", "gap_px": 8,
            }, out)
            self.assertTrue(out.is_file())
            self.assertEqual(result["layout"], "horizontal")
            self.assertEqual(len(result["windows"]), 2)
            width, height = png_size(out)
            self.assertEqual(width, sum(w["width"] for w in result["windows"]) + 8)
            self.assertEqual(height, max(w["height"] for w in result["windows"]))
        finally:
            root.destroy()

    def test_recipe_crop_and_vertical_layout(self):
        root, top, one, two = self._two_windows()
        try:
            out = self.tmp / "cropped.png"
            result = capture_recipe({
                "windows": [
                    {"title_contains": one, "crop": [0, 0, 50, 40]},
                    {"title_contains": two, "crop": {"x": 0, "y": 0, "w": 60, "h": 30}},
                ],
                "layout": "vertical", "gap_px": 6,
            }, out)
            self.assertEqual([w["width"] for w in result["windows"]], [50, 60])
            self.assertEqual([w["height"] for w in result["windows"]], [40, 30])
            self.assertEqual(png_size(out), (60, 40 + 30 + 6))
        finally:
            root.destroy()


if __name__ == "__main__":
    unittest.main()
