# -*- coding: utf-8 -*-
"""Offline tests for ide-run-capture helpers; no real IDE/window is opened."""
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys
import unittest

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS = ROOT / "scripts"
sys.path.insert(0, str(SCRIPTS))

import win_ui  # noqa: E402
import verify  # noqa: E402

try:
    from PIL import Image
except Exception:  # pragma: no cover
    Image = None


def _sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def _make_image(path, width, height, hue):
    """Create a clearly non-blank gradient image (PNG bytes > 2 KB)."""
    if Image is None:
        return False
    img = Image.new("RGB", (width, height))
    px = img.load()
    for y in range(height):
        for x in range(width):
            px[x, y] = ((x * 255 // max(1, width - 1) + hue) % 256,
                        (y * 255 // max(1, height - 1) + hue * 2) % 256,
                        ((x + y) * 127 // max(1, width + height - 2) + hue * 3) % 256)
    img.save(path, "PNG")
    return True


class HotkeyTests(unittest.TestCase):
    def test_parse_hotkey(self):
        self.assertEqual(win_ui.parse_hotkey("shift+f10"), [0x10, 0x79])
        self.assertEqual(win_ui.parse_hotkey(["ctrl", "shift", "n"]),
                         [0x11, 0x10, ord("N")])
        with self.assertRaises(ValueError):
            win_ui.parse_hotkey("not-a-key")

    def test_partial_black_bbox_is_detected_as_dpi_clipping(self):
        # Simulate the 200% DPI bug: 512x672 physical bitmap, only 256x336
        # top-left painted by a DPI-unaware Tk PrintWindow; rest pure black.
        w, h = 512, 672
        data = bytearray(w * h * 4)
        for y in range(336):
            for x in range(256):
                i = (y * w + x) * 4
                data[i:i + 4] = bytes((180, 120, 60, 255))
        bbox = win_ui._content_bbox_bgra(bytes(data), w, h)
        self.assertEqual(bbox, [0, 0, 256, 336])
        coverage = win_ui._bbox_coverage(bbox, w, h)
        self.assertLess(coverage, 0.30)
        self.assertLess(coverage, 0.88)  # capture_window would trigger screen fallback


@unittest.skipIf(Image is None, "Pillow 未安装；compose_evidence 需要 Pillow")
class ComposeAndVerifyTests(unittest.TestCase):
    def setUp(self):
        self.tmp = ROOT / "tests" / "_compose_tmp"
        shutil.rmtree(self.tmp, ignore_errors=True)
        self.tmp.mkdir(parents=True)
        self.ide = self.tmp / "raw_ide.png"
        self.app = self.tmp / "raw_app.png"
        self.ide2 = self.tmp / "raw_app_after.png"
        _make_image(self.ide, 900, 600, 10)
        _make_image(self.app, 460, 300, 80)
        _make_image(self.ide2, 460, 300, 150)
        self.src = self.tmp / "demo.py"
        self.src.write_text("print('demo')\n", encoding="utf-8")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _compose(self, out, manifest=None, ide=None, app=None):
        args = [sys.executable, str(SCRIPTS / "compose_evidence.py"),
                "--ide-image", str(ide or self.ide),
                "--app-image", str(app or self.app),
                "--ide-crop", "0,0,900,600",
                "--ide-height", "450", "--app-height", "300",
                "--out", str(out)]
        if manifest:
            args += ["--manifest", str(manifest)]
        r = subprocess.run(args, capture_output=True, text=True, encoding="utf-8",
                           errors="replace")
        self.assertEqual(r.returncode, 0, r.stderr)
        return json.loads(r.stdout)

    def _manifest(self, with_composite=True):
        manifest = {
            "schema_version": 1, "kind": "gui", "shot_name": "calc",
            "run": {"hotkey": ["shift", "f10"], "started_at": "2026-12-26T18:00:00+08:00",
                    "capture_only": False, "exit_code": 0, "exit_code_observed": True},
            "captures": [
                {"role": "ide", "path": self.ide.name, "sha256": _sha(self.ide)},
                {"role": "app", "path": self.app.name, "sha256": _sha(self.app)},
            ],
            "composites": [],
            "interactions": [
                {"step": "Tab + Space 点击 3 + 5", "expected": "显示 3 + 5 = 8",
                 "actual": "显示 3 + 5 = 8", "pass": True,
                 "evidence": self.app.name},
                {"step": "退出后读 Run 面板", "expected": "退出码 0",
                 "actual": "进程已结束，退出代码为 0", "pass": True,
                 "evidence": self.ide.name},
            ],
            "cleanup": {"temp_files_removed": True, "user_files_restored": True},
            "source_files": [{"path": str(self.src), "sha256": _sha(self.src)}],
        }
        mp = self.tmp / "run.json"
        mp.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
        if with_composite:
            out = self.tmp / "fig_calc.png"
            self._compose(out, manifest=mp)
        return mp

    def test_compose_keeps_raw_and_records_hashes(self):
        out = self.tmp / "fig.png"
        before = _sha(self.ide), _sha(self.app)
        rec = self._compose(out)
        self.assertTrue(out.is_file())
        self.assertEqual(before, (_sha(self.ide), _sha(self.app)))
        self.assertTrue(rec["composite"])
        self.assertIn("实拍", rec["inputs"][0]["label"])
        self.assertIn("实拍", rec["inputs"][1]["label"])
        self.assertEqual(len(rec["inputs"]), 2)
        sidecar = out.with_suffix(out.suffix + ".json")
        self.assertTrue(sidecar.is_file())
        self.assertEqual(json.loads(sidecar.read_text(encoding="utf-8"))["sha256"],
                         _sha(out))

    def test_verify_passes_complete_gui_manifest(self):
        mp = self._manifest()
        report = verify.verify_manifest(mp)
        self.assertTrue(report["ok"], report["errors"])
        self.assertTrue(report["checks"]["raw_captures_present"])
        self.assertTrue(report["checks"]["composites_present"])
        self.assertTrue(report["checks"]["exit_code_zero_and_observed"])
        self.assertTrue(report["checks"]["gui_interactions_verified"])
        self.assertTrue(report["checks"]["cleanup_acknowledged"])

    def test_verify_rejects_unobserved_exit_and_missing_interactions(self):
        mp = self._manifest()
        m = json.loads(mp.read_text(encoding="utf-8"))
        m["run"]["exit_code"] = None
        m["run"]["exit_code_observed"] = False
        m["interactions"] = []
        mp.write_text(json.dumps(m, ensure_ascii=False), encoding="utf-8")
        report = verify.verify_manifest(mp)
        self.assertFalse(report["ok"])
        joined = "\n".join(report["errors"])
        self.assertIn("exit_code", joined)
        self.assertIn("interactions", joined)

    def test_verify_rejects_same_image_for_both_roles(self):
        mp = self._manifest()
        m = json.loads(mp.read_text(encoding="utf-8"))
        m["captures"][1]["path"] = self.ide.name
        m["captures"][1]["sha256"] = _sha(self.ide)
        m["composites"][0]["inputs"][1]["path"] = str(self.ide)
        m["composites"][0]["inputs"][1]["sha256"] = _sha(self.ide)
        mp.write_text(json.dumps(m, ensure_ascii=False), encoding="utf-8")
        report = verify.verify_manifest(mp)
        self.assertFalse(report["ok"])
        self.assertTrue(any("SHA 相同" in e for e in report["errors"]))

    def test_verify_rejects_missing_cleanup_and_tampered_hash(self):
        mp = self._manifest()
        m = json.loads(mp.read_text(encoding="utf-8"))
        m["cleanup"] = {"temp_files_removed": False, "user_files_restored": True}
        m["captures"][0]["sha256"] = "0" * 64
        mp.write_text(json.dumps(m, ensure_ascii=False), encoding="utf-8")
        report = verify.verify_manifest(mp)
        self.assertFalse(report["ok"])
        joined = "\n".join(report["errors"])
        self.assertIn("SHA-256 与 manifest 不一致", joined)
        self.assertIn("temp_files_removed", joined)

    def test_verify_rejects_missing_composite_for_gui(self):
        mp = self._manifest(with_composite=False)
        report = verify.verify_manifest(mp)
        self.assertFalse(report["ok"])
        self.assertTrue(any("合成图" in e for e in report["errors"]))

    def test_verify_cli_exit_codes(self):
        good = self._manifest()
        r = subprocess.run([sys.executable, str(SCRIPTS / "verify.py"),
                            "--manifest", str(good)],
                           capture_output=True, text=True, encoding="utf-8",
                           errors="replace")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertTrue(json.loads(r.stdout)["ok"])
        bad = self.tmp / "bad.json"
        bad.write_text("{}", encoding="utf-8")
        r2 = subprocess.run([sys.executable, str(SCRIPTS / "verify.py"),
                             "--manifest", str(bad)],
                            capture_output=True, text=True, encoding="utf-8",
                            errors="replace")
        self.assertEqual(r2.returncode, 2)


@unittest.skipIf(Image is None, "Pillow 未安装")
class BundleEvidenceTests(unittest.TestCase):
    def setUp(self):
        self.tmp = ROOT / "tests" / "_bundle_tmp"
        shutil.rmtree(self.tmp, ignore_errors=True)
        self.tmp.mkdir(parents=True)
        self.evidence = self.tmp / "evidence"
        self.evidence.mkdir()
        _make_image(self.evidence / "raw_ide.png", 800, 500, 20)
        _make_image(self.evidence / "raw_app.png", 460, 300, 80)
        _make_image(self.evidence / "fig.png", 900, 500, 140)
        self.run = {
            "schema_version": 1, "kind": "gui", "run_id": "run-1",
            "layout": "ide_plus_gui", "run": {
                "hotkey": ["shift", "f10"], "started_at": "2026-12-26T18:00:00+08:00",
                "capture_only": False, "exit_code": 0, "exit_code_observed": True,
            },
            "captures": [
                {"role": "ide", "path": str(self.evidence / "raw_ide.png")},
                {"role": "app", "path": str(self.evidence / "raw_app.png")},
            ],
            "interactions": [
                {"step": "Tab+Space", "pass": True,
                 "evidence": str(self.evidence / "raw_app.png")},
            ],
            "visual_review": {"reviewed": True, "code_visible": True,
                              "gui_visible": True},
            "cleanup": {"temp_files_removed": True, "user_files_restored": True},
            "source_files": [],
        }
        (self.evidence / "run.json").write_text(
            json.dumps(self.run, ensure_ascii=False, indent=2), encoding="utf-8")
        self.spec = {
            "run_id": "run-1",
            "figures": [{
                "slot": "1.", "part_id": "part_018", "task": "1",
                "run_json": "run.json", "composite": "fig.png",
            }],
        }
        (self.evidence / "spec.json").write_text(
            json.dumps(self.spec, ensure_ascii=False, indent=2), encoding="utf-8")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_bundle_builds_report_evidence_index_and_requires_review(self):
        out = self.evidence / "index.json"
        r = subprocess.run(
            [sys.executable, str(SCRIPTS / "bundle_evidence.py"),
             "--spec", str(self.evidence / "spec.json"), "--out", str(out)],
            capture_output=True, text=True, encoding="utf-8", errors="replace")
        self.assertEqual(r.returncode, 0, r.stderr)
        idx = json.loads(out.read_text(encoding="utf-8"))
        self.assertEqual(idx["schema_version"], 2)
        self.assertEqual(idx["figures"][0]["slot"], "1.")
        self.assertEqual(idx["figures"][0]["layout"], "ide_plus_gui")
        composite = (out.parent / idx["figures"][0]["composite"]["path"]).resolve()
        self.assertTrue(composite.is_file())
        # unreviewed run must not be silently bundled for final delivery
        bad = json.loads(json.dumps(self.run))
        bad["visual_review"] = {"reviewed": False, "code_visible": False,
                                "gui_visible": False}
        bad_path = self.evidence / "run_bad.json"
        bad_path.write_text(json.dumps(bad, ensure_ascii=False), encoding="utf-8")
        spec2 = json.loads(json.dumps(self.spec))
        spec2["figures"][0]["run_json"] = "run_bad.json"
        spec2_path = self.evidence / "spec_bad.json"
        spec2_path.write_text(json.dumps(spec2, ensure_ascii=False), encoding="utf-8")
        r2 = subprocess.run(
            [sys.executable, str(SCRIPTS / "bundle_evidence.py"),
             "--spec", str(spec2_path), "--out", str(self.evidence / "bad_index.json")],
            capture_output=True, text=True, encoding="utf-8", errors="replace")
        self.assertEqual(r2.returncode, 2)
        self.assertIn("visual_review", r2.stderr)


class ProbeAndPlanTests(unittest.TestCase):
    def setUp(self):
        self.tmp = ROOT / "tests" / "_probe_tmp"
        shutil.rmtree(self.tmp, ignore_errors=True)
        self.tmp.mkdir(parents=True)
        self.project = self.tmp / "dedicated_project"
        self.project.mkdir()
        (self.project / "demo.py").write_text("print('x')\n", encoding="utf-8")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_probe_env_reports_python_tk_and_project(self):
        r = subprocess.run(
            [sys.executable, str(SCRIPTS / "probe_env.py"),
             "--project", str(self.project), "--python", sys.executable],
            capture_output=True, text=True, encoding="utf-8", errors="replace",
            timeout=90)
        self.assertIn(r.returncode, (0, 2))
        data = json.loads(r.stdout)
        self.assertTrue(data["project"]["exists"])
        self.assertIn("demo.py", data["project"]["py_files"])
        self.assertTrue(any(p["ok"] for p in data["python"]))
        self.assertIn("cua_note", data)

    def test_run_and_capture_dry_run_reads_tk_recipe(self):
        r = subprocess.run(
            [sys.executable, str(SCRIPTS / "run_and_capture.py"),
             "--project", str(self.project), "--file", "demo.py",
             "--recipe", str(ROOT / "recipes" / "pycharm_tk_gui.json"),
             "--out-dir", str(self.tmp / "evidence"), "--dry-run"],
            capture_output=True, text=True, encoding="utf-8", errors="replace")
        self.assertEqual(r.returncode, 0, r.stderr)
        data = json.loads(r.stdout)
        self.assertTrue(data["dry_run"])
        self.assertEqual(data["plan"]["kind"], "gui")
        self.assertIn("Canvas 图形绘制", data["plan"]["app_titles"])
        self.assertTrue(data["plan"]["capture_app"])


if __name__ == "__main__":
    unittest.main()
