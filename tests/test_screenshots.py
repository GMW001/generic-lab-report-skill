# -*- coding: utf-8 -*-
import os
import json
import shutil
import subprocess
import sys
import time
import unittest
import uuid
import ctypes
from unittest.mock import patch
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from core.screenshots import (  # noqa: E402
    _parse_hotkey,
    _looks_blank_bgra,
    _content_bbox_bgra,
    _content_coverage,
    _capture_window_data,
    _compose_overlay,
    _resize_rgb_rows,
    _focus_window,
    _run_actions,
    capture_recipe,
    capture_window_by_title,
    is_supported,
    list_windows,
)
from core.image_embed import png_size  # noqa: E402


def _can_take_foreground():
    """Check whether this process is allowed to focus its own test window.

    Windows foreground lock can block SetForegroundWindow when another app is
    active (e.g. during an interactive desktop session). The hotkey test then
    cannot be exercised reliably and should skip instead of failing.
    """
    import tkinter as tk
    title = "lab-focus-check-" + uuid.uuid4().hex[:10]
    root = tk.Tk()
    try:
        root.title(title)
        root.geometry("130x60+120+120")
        root.update()
        wins = [w for w in list_windows(title) if w["title"] == title]
        if not wins:
            return False
        _focus_window(wins[0]["hwnd"])
        fg = ctypes.windll.user32.GetForegroundWindow()
        return fg == wins[0]["hwnd"]
    finally:
        root.destroy()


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
            # 150% DPI: PrintWindow can return content in the top-left only
            # (black right/bottom).  The capture must auto-fallback to screen.
            self.assertGreaterEqual(result["content_coverage"], 0.88,
                                    result.get("capture_warning"))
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
            self.assertEqual(result["fit"]["mode"], "height")
            target = min(w["original_height"] for w in result["fit"]["windows"])
            self.assertEqual([w["height"] for w in result["windows"]], [target, target])
            self.assertLess(result["fit"]["windows"][0]["scale"], 1.0)
        finally:
            root.destroy()

    def test_horizontal_fit_crop_keeps_pixels_and_crops_taller_window(self):
        root, top, one, two = self._two_windows()
        try:
            out = self.tmp / "side_crop.png"
            result = capture_recipe({
                "windows": [{"name": "editor", "title_contains": one},
                            {"name": "output", "title_contains": two}],
                "layout": "horizontal", "gap_px": 8, "fit": "crop",
            }, out)
            self.assertEqual(result["fit"]["mode"], "crop")
            fit_windows = result["fit"]["windows"]
            target = min(w["original_height"] for w in fit_windows)
            self.assertEqual([w["height"] for w in result["windows"]], [target, target])
            self.assertEqual([w["width"] for w in result["windows"]],
                             [w["original_width"] for w in fit_windows])
            self.assertEqual(fit_windows[0]["cropped_bottom"],
                             fit_windows[0]["original_height"] - target)
            out_w = sum(w["original_width"] for w in fit_windows) + 8
            self.assertEqual(png_size(out), (out_w, target))
        finally:
            root.destroy()

    def test_horizontal_fit_height_scales_both_to_requested_height(self):
        root, top, one, two = self._two_windows()
        try:
            out = self.tmp / "side_fit_height.png"
            result = capture_recipe({
                "windows": [{"title_contains": one}, {"title_contains": two}],
                "layout": "horizontal", "gap_px": 8, "fit_height": 90,
            }, out)
            self.assertEqual(result["fit"]["target_height"], 90)
            self.assertEqual([w["height"] for w in result["windows"]], [90, 90])
            fit_windows = result["fit"]["windows"]
            scaled_w = [max(1, int(round(w["original_width"] * 90 /
                                         w["original_height"]))) for w in fit_windows]
            self.assertEqual([w["width"] for w in result["windows"]], scaled_w)
            self.assertEqual(png_size(out), (sum(scaled_w) + 8, 90))
        finally:
            root.destroy()

    def test_horizontal_fit_none_keeps_legacy_padding(self):
        root, top, one, two = self._two_windows()
        try:
            out = self.tmp / "side_none.png"
            result = capture_recipe({
                "windows": [{"title_contains": one}, {"title_contains": two}],
                "layout": "horizontal", "gap_px": 8, "fit": "none",
            }, out)
            self.assertNotIn("fit", result)
            original_h = [w["height"] for w in result["windows"]]
            self.assertGreater(original_h[0], original_h[1])
            self.assertEqual(png_size(out),
                             (sum(w["width"] for w in result["windows"]) + 8,
                              max(original_h)))
        finally:
            root.destroy()

    def test_resize_rgb_rows_keeps_shape_and_uniform_color(self):
        row = bytes([10, 20, 30]) * 4
        out = _resize_rgb_rows([row] * 3, 4, 3, 8, 6)
        self.assertEqual(len(out), 6)
        self.assertTrue(all(len(r) == 24 for r in out))
        self.assertTrue(all(r == bytes([10, 20, 30]) * 8 for r in out))

    def test_type_text_action_sets_clipboard_and_pastes_into_focused_control(self):
        with patch("core.screenshots._set_clipboard_text") as set_cb, \
                patch("core.screenshots._send_hotkey") as send:
            _run_actions({"actions": [
                {"type": "type_text", "text": "4\n刘雨昕 320\n"},
                {"type": "paste_text", "text": "0", "press_enter": True},
            ]})
        self.assertEqual([c.args[0] for c in set_cb.call_args_list],
                         ["4\n刘雨昕 320\n", "0\n"])
        self.assertEqual([c.args[0] for c in send.call_args_list],
                         [["ctrl", "v"], ["ctrl", "v"]])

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

    def test_recipe_overlays_result_window_on_program_interface(self):
        root, top, one, two = self._two_windows()
        try:
            out = self.tmp / "overlay.png"
            result = capture_recipe({
                "windows": [{"name": "program", "title_contains": one},
                            {"name": "result", "title_contains": two}],
                "layout": "overlay", "overlay_anchor": "bottom-right",
                "overlay_margin": 6,
            }, out)
            base_w, base_h = png_size(out)
            self.assertEqual(result["layout"], "overlay")
            self.assertEqual((base_w, base_h),
                             (result["windows"][0]["width"],
                              result["windows"][0]["height"]))
            ov = result["overlay"]
            expected_x = base_w - result["windows"][1]["width"] - 6
            expected_y = base_h - result["windows"][1]["height"] - 6
            self.assertEqual((ov["x"], ov["y"]), (expected_x, expected_y))
            self.assertEqual((ov["width"], ov["height"]),
                             (result["windows"][1]["width"],
                              result["windows"][1]["height"]))
        finally:
            root.destroy()

    def test_overlay_composite_replaces_only_result_rectangle(self):
        base_w, base_h = 300, 200
        front_w, front_h = 100, 50
        base_row = bytes([0x33, 0x66, 0x99]) * base_w
        front_row = bytes([0x99, 0x66, 0x33]) * front_w
        rows, meta = _compose_overlay(
            [base_row] * base_h, base_w, base_h,
            [front_row] * front_h, front_w, front_h,
            {"overlay_anchor": "top-left", "overlay_margin": 10})
        self.assertEqual((meta["x"], meta["y"], meta["width"], meta["height"]),
                         (10, 10, 100, 50))
        self.assertEqual(rows[9][10 * 3:110 * 3], base_row[10 * 3:110 * 3])
        self.assertEqual(rows[10][10 * 3:110 * 3], front_row)
        self.assertEqual(rows[59][10 * 3:110 * 3], front_row)
        self.assertEqual(rows[60][10 * 3:110 * 3], base_row[10 * 3:110 * 3])
        self.assertEqual(rows[20][:30], base_row[:30])
        self.assertEqual(rows[20][110 * 3:120 * 3], base_row[110 * 3:120 * 3])
        self.assertTrue(all(len(r) == base_w * 3 for r in rows))

    def test_recipe_overlay_position_is_configurable(self):
        root, top, one, two = self._two_windows()
        try:
            out = self.tmp / "overlay_positioned.png"
            result = capture_recipe({
                "windows": [{"title_contains": one}, {"title_contains": two}],
                "layout": "overlay", "overlay_position": [5, 7],
            }, out)
            self.assertEqual((result["overlay"]["x"], result["overlay"]["y"]), (5, 7))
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
        self.assertGreaterEqual(
            result["windows"][0]["content_coverage"], 0.88,
            result["windows"][0].get("capture_warning"))
        deadline = time.time() + 4
        while time.time() < deadline and any(w["title"] == title for w in list_windows()):
            time.sleep(0.1)
        self.assertFalse(any(w["title"] == title for w in list_windows()))

    def test_partial_printwindow_auto_falls_back_to_screen(self):
        """Reproduce DPI-clipped PrintWindow: 20% content must not be accepted."""
        width = height = 100
        partial = bytearray(width * height * 4)
        for y in range(40):
            for x in range(50):
                i = (y * width + x) * 4
                partial[i:i + 4] = b"\xff\xff\xff\xff"
        full = b"\xff" * (width * height * 4)
        self.assertLess(_content_coverage(bytes(partial), width, height), 0.88)
        self.assertEqual(_content_coverage(full, width, height), 1.0)
        self.assertEqual(_content_bbox_bgra(bytes(partial), width, height),
                         [0, 0, 50, 40])
        with patch("core.win_capture.grab_window", return_value=bytes(partial)), \
                patch("core.screenshots._capture_window_screen", return_value=full) as sc:
            shot = _capture_window_data(123, [0, 0, width, height], method="auto")
            self.assertTrue(shot["method_used"].startswith("screen(auto:partial_content_"))
            self.assertEqual(shot["fallback_reason"], "partial_content_0.20")
            self.assertEqual(shot["content_coverage"], 1.0)
            self.assertEqual(shot["data"], full)
            self.assertEqual(sc.call_count, 1)
        # explicit print must remain raw (no hidden fallback)
        with patch("core.win_capture.grab_window", return_value=bytes(partial)), \
                patch("core.screenshots._capture_window_screen", return_value=full) as sc:
            shot = _capture_window_data(123, [0, 0, width, height], method="print")
            self.assertEqual(shot["method_used"], "print")
            self.assertEqual(shot["fallback_reason"], None)
            self.assertEqual(shot["content_coverage"], 0.2)
            self.assertEqual(sc.call_count, 0)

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
        if not _can_take_foreground():
            self.skipTest("当前桌面前台窗口不允许测试进程抢占焦点；hotkey 实机用例需在前台可用环境运行")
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
