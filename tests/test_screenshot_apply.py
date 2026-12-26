# -*- coding: utf-8 -*-
import base64
import json
import shutil
import subprocess
import sys
import unittest
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from core.contract_tools import make_parts  # noqa: E402
from core.screenshot_apply import apply_screenshot  # noqa: E402
from core.screenshots import list_windows  # noqa: E402
from core.template_parser import inspect_template  # noqa: E402

GENERIC = ROOT / "tests" / "fixtures" / "generic_chemistry_template.docx"
ONE_PX_PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII="
)


@unittest.skipUnless(sys.platform == "win32", "window capture is Windows-only")
class ScreenshotApplyTests(unittest.TestCase):
    def setUp(self):
        self.tmp = ROOT / "tests" / "_shot_apply_tmp"
        shutil.rmtree(self.tmp, ignore_errors=True)
        self.tmp.mkdir(parents=True)
        self.contract = inspect_template(GENERIC)
        cells = [r for r in self.contract["regions"] if r["type"] == "table_cell"]
        self.parts = make_parts(self.contract, [r["id"] for r in cells])
        self.contract["parts"] = self.parts
        self.docx = self.tmp / "report.docx"
        shutil.copy2(GENERIC, self.docx)
        self.image = self.tmp / "existing.png"
        self.image.write_bytes(ONE_PX_PNG)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_existing_file_mode_embeds_without_capture(self):
        out = self.tmp / "with_existing.docx"
        before = self.docx.read_bytes()
        result = apply_screenshot(self.docx, self.contract, self.parts[2]["id"],
                                  "existing_file", out_path=out,
                                  images=[self.image])
        self.assertEqual(result["mode"], "existing_file")
        self.assertTrue(Path(result["docx"]).is_file())
        self.assertEqual(self.docx.read_bytes(), before)
        self.assertEqual(result["embed"]["count"], 1)

    def test_single_window_mode_captures_then_embeds(self):
        import tkinter as tk
        title = "lab-apply-window-" + uuid.uuid4().hex[:10]
        root = tk.Tk()
        try:
            root.title(title)
            root.geometry("260x120+120+120")
            tk.Label(root, text="code + output", bg="#336699", fg="white").pack()
            root.update()
            recipe = self.tmp / "recipe.json"
            recipe.write_text(json.dumps(
                {"windows": [{"title_contains": title}]},
                ensure_ascii=False), encoding="utf-8")
            out = self.tmp / "with_shot.docx"
            shot = self.tmp / "shot.png"
            result = apply_screenshot(
                self.docx, self.contract, self.parts[2]["id"],
                "single_window", out_path=out,
                recipe=json.loads(recipe.read_text(encoding="utf-8")),
                image_out=shot)
            self.assertTrue(out.is_file())
            self.assertTrue(shot.is_file())
            self.assertEqual(result["capture"]["layout"], "single")
            self.assertEqual(result["embed"]["count"], 1)
        finally:
            root.destroy()

    def test_overlay_mode_puts_result_window_over_program_interface(self):
        import tkinter as tk
        suffix = uuid.uuid4().hex[:10]
        one, two = "lab-apply-program-" + suffix, "lab-apply-result-" + suffix
        root = tk.Tk()
        top = tk.Toplevel(root)
        try:
            root.title(one)
            root.geometry("300x180+120+120")
            root.configure(bg="#336699")
            top.title(two)
            top.geometry("170x100+460+140")
            top.configure(bg="#996633")
            root.update()
            top.update()
            out = self.tmp / "with_overlay.docx"
            shot = self.tmp / "overlay_shot.png"
            result = apply_screenshot(
                self.docx, self.contract, self.parts[2]["id"], "overlay",
                out_path=out,
                recipe={"windows": [{"title_contains": one},
                                    {"title_contains": two}]},
                image_out=shot)
            self.assertTrue(out.is_file())
            self.assertTrue(shot.is_file())
            self.assertEqual(result["mode"], "overlay")
            self.assertEqual(result["capture"]["layout"], "overlay")
            self.assertTrue(result["capture"]["overlay"]["height"] > 0)
            self.assertEqual(result["embed"]["count"], 1)
        finally:
            root.destroy()

    def test_side_by_side_mode_uses_default_height_fit(self):
        import tkinter as tk
        suffix = uuid.uuid4().hex[:10]
        one, two = "lab-apply-side-editor-" + suffix, "lab-apply-side-output-" + suffix
        root = tk.Tk()
        top = tk.Toplevel(root)
        try:
            root.title(one)
            root.geometry("340x220+100+100")
            root.configure(bg="#336699")
            top.title(two)
            top.geometry("220x130+480+120")
            top.configure(bg="#996633")
            root.update()
            top.update()
            out = self.tmp / "with_side_by_side.docx"
            shot = self.tmp / "side_shot.png"
            result = apply_screenshot(
                self.docx, self.contract, self.parts[2]["id"], "side_by_side",
                out_path=out,
                recipe={"windows": [{"title_contains": one},
                                    {"title_contains": two}]},
                image_out=shot)
            self.assertTrue(out.is_file())
            self.assertEqual(result["capture"]["layout"], "horizontal")
            self.assertEqual(result["capture"]["fit"]["mode"], "height")
            heights = [w["height"] for w in result["capture"]["windows"]]
            self.assertEqual(len(set(heights)), 1)
            self.assertEqual(result["embed"]["count"], 1)
        finally:
            root.destroy()

    def test_unset_mode_rejected(self):
        with self.assertRaises(ValueError):
            apply_screenshot(self.docx, self.contract, self.parts[0]["id"], "unset")

    def test_side_by_side_requires_two_windows(self):
        recipe = {"windows": [{"title_contains": "does-not-matter"}]}
        with self.assertRaises(ValueError):
            apply_screenshot(self.docx, self.contract, self.parts[0]["id"],
                             "side_by_side", images=[self.image], recipe=recipe)

    def test_overlay_requires_two_windows(self):
        recipe = {"windows": [{"title_contains": "does-not-matter"}]}
        with self.assertRaises(ValueError):
            apply_screenshot(self.docx, self.contract, self.parts[0]["id"],
                             "overlay", recipe=recipe)

    def test_cli_screenshot_apply_existing_file(self):
        contract_path = self.tmp / "contract.json"
        contract_path.write_text(json.dumps(self.contract, ensure_ascii=False), encoding="utf-8")
        out = self.tmp / "cli_out.docx"
        r = subprocess.run([
            sys.executable, str(ROOT / "core" / "cli.py"), "screenshot-apply",
            "--docx", str(self.docx), "--contract", str(contract_path),
            "--part", self.parts[2]["id"], "--mode", "existing_file",
            "--image", str(self.image), "--out", str(out),
        ], capture_output=True, text=True, encoding="utf-8", errors="replace")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertTrue(out.is_file())
        self.assertEqual(json.loads(r.stdout)["mode"], "existing_file")


if __name__ == "__main__":
    unittest.main()
