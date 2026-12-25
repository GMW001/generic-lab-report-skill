# -*- coding: utf-8 -*-
import os
import json
import shutil
import subprocess
import sys
import time
import unittest
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from core.screenshots import (  # noqa: E402
    _parse_hotkey,
    _looks_blank_bgra,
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

    def test_blank_detection_for_auto_screen_fallback(self):
        self.assertTrue(_looks_blank_bgra(b"\x00" * (10 * 10 * 4), 10, 10))
        self.assertTrue(_looks_blank_bgra(b"\xff" * (10 * 10 * 4), 10, 10))
        varied = (b"\x00\x00\xff\xff" * 50) + (b"\xff\xff\x00\xff" * 50)
        self.assertFalse(_looks_blank_bgra(varied, 10, 10))

    def test_recipe_can_launch_own_window_and_clean_it_up(self):
        title = "lab-launched-window-" + uuid.uuid4().hex[:10]
        script = self.tmp / "window.py"
        script.write_text(
            "import tkinter as tk\n"
            "root = tk.Tk()\n"
            "root.title(%r)\n"
            "root.geometry('220x100+150+150')\n"
            "tk.Label(root, text='launch ok', bg='#336699', fg='white').pack()\n"
            "root.mainloop()\n" % title,
            encoding="utf-8")
        out = self.tmp / "launched.png"
        result = capture_recipe({
            "launch": [{"command": [sys.executable, str(script)],
                        "wait_for": title, "wait_timeout_s": 10,
                        "terminate": True}],
            "windows": [{"title_contains": title}],
        }, out)
        self.assertTrue(out.is_file())
        self.assertEqual(len(result["launch"]), 1)
        deadline = time.time() + 4
        while time.time() < deadline and any(w["title"] == title for w in list_windows()):
            time.sleep(0.1)
        self.assertFalse(any(w["title"] == title for w in list_windows()))

    def test_launch_wait_finishes_before_next_step(self):
        marker = self.tmp / "compiled.txt"
        marker_script = self.tmp / "mark.py"
        marker_script.write_text(
            "import pathlib, sys\npathlib.Path(sys.argv[1]).write_text('done', encoding='utf-8')\n",
            encoding="utf-8")
        title = "lab-wait-window-" + uuid.uuid4().hex[:10]
        window_script = self.tmp / "wait_window.py"
        window_script.write_text(
            "import tkinter as tk\n"
            "root = tk.Tk()\n"
            "root.title(%r)\n"
            "root.geometry('200x90+140+140')\n"
            "root.mainloop()\n" % title, encoding="utf-8")
        result = capture_recipe({
            "launch": [
                {"command": [sys.executable, str(marker_script), str(marker)], "wait": True},
                {"command": [sys.executable, str(window_script)],
                 "wait_for": title, "terminate": True},
            ],
            "windows": [{"title_contains": title}],
        }, self.tmp / "wait.png")
        self.assertTrue(marker.is_file())
        self.assertEqual(marker.read_text(encoding="utf-8"), "done")
        self.assertEqual(len(result["launch"]), 2)

    def test_recipe_actions_focus_hotkey_wait_file(self):
        title = "lab-hotkey-window-" + uuid.uuid4().hex[:10]
        marker = self.tmp / "hotkey-fired.txt"
        script = self.tmp / "hotkey_window.py"
        script.write_text(
            "import pathlib, sys, tkinter as tk\n"
            "root = tk.Tk()\n"
            "root.title(sys.argv[2])\n"
            "root.geometry('260x100+175+175')\n"
            "tk.Label(root, text='waiting hotkey').pack()\n"
            "root.bind('<Shift-F10>', lambda e: pathlib.Path(sys.argv[1]).write_text('ok'))\n"
            "root.mainloop()\n", encoding="utf-8")
        result = capture_recipe({
            "launch": [{"command": [sys.executable, str(script), str(marker), title],
                        "wait_for": title, "terminate": True}],
            "actions": [
                {"type": "focus", "title_contains": title},
                {"type": "hotkey", "keys": ["shift", "f10"]},
                {"type": "wait_file", "path": str(marker), "timeout_s": 8},
            ],
            "windows": [{"title_contains": title}],
        }, self.tmp / "hotkey.png")
        self.assertTrue(marker.is_file())
        self.assertEqual(marker.read_text(encoding="utf-8"), "ok")
        self.assertTrue((self.tmp / "hotkey.png").is_file())
        self.assertEqual(len(result["windows"]), 1)

    def test_hotkey_parser(self):
        self.assertEqual(_parse_hotkey("shift+f10"), [0x10, 0x79])
        self.assertEqual(_parse_hotkey(["ctrl", "shift", "F5"]), [0x11, 0x10, 0x74])
        with self.assertRaises(ValueError):
            _parse_hotkey("shift+not-a-key")

    def test_cli_screenshot_list_without_out(self):
        r = subprocess.run([
            sys.executable, str(ROOT / "core" / "cli.py"), "screenshot-list",
            "--title-contains", "a-window-title-that-cannot-exist-" + uuid.uuid4().hex,
        ], capture_output=True, text=True, encoding="utf-8", errors="replace")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(json.loads(r.stdout), [])

if __name__ == "__main__":
    unittest.main()
