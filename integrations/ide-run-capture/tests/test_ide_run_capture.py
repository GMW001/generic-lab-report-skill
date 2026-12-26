# -*- coding: utf-8 -*-
"""Offline tests for ide-run-capture helpers; no real IDE/window is opened."""
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys
import time
import unittest

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS = ROOT / "scripts"
sys.path.insert(0, str(SCRIPTS))

import win_ui  # noqa: E402
import verify  # noqa: E402
import next_actions  # noqa: E402
import workflow_utils  # noqa: E402
import run_and_capture  # noqa: E402
import ide_profile  # noqa: E402
import image_diff  # noqa: E402
import template_match  # noqa: E402
import target_locator  # noqa: E402
import overlap_capture  # noqa: E402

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

    def test_next_actions_are_structured_for_known_failure_modes(self):
        acts = next_actions.actions_for_error("exit code 5 permission denied")
        self.assertTrue(any(a["action"] == "relaunch_ide_via_cua" for a in acts))
        acts = next_actions.actions_for_error("没有出现独立 Go to File 弹窗")
        self.assertTrue(any(a["action"] == "open_file_cli" for a in acts))
        acts = next_actions.actions_for_error("无法聚焦 PyCharm")
        self.assertTrue(any(a["action"] == "focus_restore" for a in acts))
        acts = next_actions.actions_for_error("visual_review 未完成")
        self.assertTrue(any(a["action"] == "fill_human_fields" for a in acts))


@unittest.skipIf(Image is None, "Pillow 未安装；compose_evidence 需要 Pillow")
class ComposeAndVerifyTests(unittest.TestCase):
    def setUp(self):
        self.tmp = ROOT / "tests" / "_compose_tmp"
        shutil.rmtree(self.tmp, ignore_errors=True)
        self.tmp.mkdir(parents=True)
        self.ide = self.tmp / "raw_ide.png"
        self.app = self.tmp / "raw_app.png"
        self.ide2 = self.tmp / "raw_app_after.png"
        self.overlap = self.tmp / "fig_calc.png"
        _make_image(self.ide, 900, 600, 10)
        _make_image(self.app, 460, 300, 80)
        _make_image(self.ide2, 460, 300, 150)
        _make_image(self.overlap, 900, 600, 200)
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
                "--out", str(out), "--allow-side-by-side"]
        if manifest:
            args += ["--manifest", str(manifest)]
        r = subprocess.run(args, capture_output=True, text=True, encoding="utf-8",
                           errors="replace")
        self.assertEqual(r.returncode, 0, r.stderr)
        return json.loads(r.stdout)

    def _manifest(self, with_composite=True):
        manifest = {
            "schema_version": 1, "kind": "gui", "shot_name": "calc",
            "layout": "ide_plus_gui",
            "run": {"hotkey": ["shift", "f10"], "started_at": "2026-12-26T18:00:00+08:00",
                    "capture_only": False, "exit_code": 0, "exit_code_observed": True},
            "captures": [
                {"role": "ide", "path": self.ide.name, "sha256": _sha(self.ide)},
                {"role": "app", "path": self.app.name, "sha256": _sha(self.app)},
            ],
            "composites": [],
            "states": [{
                "shot_name": "calc",
                "captures": [
                    {"role": "ide", "path": self.ide.name, "sha256": _sha(self.ide)},
                    {"role": "app", "path": self.app.name, "sha256": _sha(self.app)},
                ],
            }],
            "overlap_confirmed": True,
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
        if with_composite:
            from PIL import Image
            # raw_overlap is the untouched single frame; fig is a byte copy
            # (crop of the same screen frame).  No panel composition.
            raw_overlap = self.tmp / "raw_overlap_calc.png"
            Image.open(self.overlap).save(raw_overlap, "PNG")
            self.overlap.write_bytes(raw_overlap.read_bytes())
            overlap_meta = {
                "ok": True, "auto_verified": True, "single_frame": True,
                "app_above_ide": True, "obstructions": [], "reason": "ok",
                "overlap_ratio": 1.0, "min_ratio": 0.5,
                "crop": [0, 0, 900, 600],
                "ide_rect": [0, 0, 900, 600],
                "app_rect": [200, 150, 660, 450],
            }
            manifest["composites"] = [{
                "path": self.overlap.name, "sha256": _sha(self.overlap),
                "width": 900, "height": 600,
                "layout": "ide_plus_gui", "composite": False,
                "single_frame": True, "overlap_confirmed": True,
                "auto_verified": True, "overlap": overlap_meta,
                "crop": [0, 0, 900, 600],
                "source_frame": raw_overlap.name,
                "source_frame_sha256": _sha(raw_overlap),
                "shot": "calc",
                "inputs": [
                    {"role": "ide", "path": self.ide.name, "sha256": _sha(self.ide),
                     "label": "IDE 代码+运行面板（实拍）"},
                    {"role": "app", "path": self.app.name, "sha256": _sha(self.app),
                     "label": "真实 GUI 运行窗口（实拍）"},
                ],
            }]
        mp.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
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
        self.assertTrue(report["checks"]["overlap_single_frame_confirmed"])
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
        self.assertTrue(any("单帧重叠" in e for e in report["errors"]))

    def test_verify_rejects_legacy_side_by_side_and_compose_requires_explicit_flag(self):
        # default compose must refuse to silently create horizontal panels
        r = subprocess.run(
            [sys.executable, str(SCRIPTS / "compose_evidence.py"),
             "--ide-image", str(self.ide), "--app-image", str(self.app),
             "--out", str(self.tmp / "legacy.png")],
            capture_output=True, text=True, encoding="utf-8", errors="replace")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("不再默认横向拼接", r.stderr)
        # explicit legacy output is still rejected by the GUI verifier
        mp = self._manifest()
        m = json.loads(mp.read_text(encoding="utf-8"))
        rec = self._compose(self.tmp / "legacy.png")
        m["composites"] = [rec]
        mp.write_text(json.dumps(m, ensure_ascii=False), encoding="utf-8")
        report = verify.verify_manifest(mp)
        self.assertFalse(report["ok"])
        self.assertTrue(any("横向拼接" in e or "单帧" in e for e in report["errors"]))

    def test_verify_rejects_obstructed_or_unconfirmed_overlap(self):
        mp = self._manifest()
        m = json.loads(mp.read_text(encoding="utf-8"))
        m["composites"][0]["overlap"]["obstructions"] = [
            {"hwnd": 9, "title": "Notepad", "class_name": "Notepad"}
        ]
        m["composites"][0]["overlap"]["overlap_ratio"] = 0.2
        mp.write_text(json.dumps(m, ensure_ascii=False), encoding="utf-8")
        report = verify.verify_manifest(mp)
        self.assertFalse(report["ok"])
        joined = "\n".join(report["errors"])
        self.assertIn("遮挡窗口", joined)
        self.assertIn("覆盖率", joined)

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

    def test_gui_workflow_finalize_human_fields_and_verify(self):
        mp = self._manifest()
        r = subprocess.run(
            [sys.executable, str(SCRIPTS / "gui-workflow.py"),
             "--finalize", "--out-dir", str(self.tmp),
             "--exit-code", "0", "--code-visible", "--gui-visible", "--cleanup-ok"],
            capture_output=True, text=True, encoding="utf-8", errors="replace",
            timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr + r.stdout[-1000:])
        data = json.loads(r.stdout)
        self.assertTrue(data["ok"])
        m = json.loads(mp.read_text(encoding="utf-8"))
        self.assertEqual(m["run"]["exit_code"], 0)
        self.assertTrue(m["run"]["exit_code_observed"])
        self.assertTrue(m["visual_review"]["reviewed"])
        self.assertTrue(m["visual_review"]["overlap_confirmed"])
        self.assertEqual(m["overlap_confirmed"], True)
        self.assertTrue(m["cleanup"]["temp_files_removed"])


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
        shutil.copyfile(self.evidence / "fig.png", self.evidence / "raw_overlap.png")
        overlap_meta = {
            "ok": True, "auto_verified": True, "single_frame": True,
            "app_above_ide": True, "obstructions": [], "reason": "ok",
            "overlap_ratio": 1.0, "min_ratio": 0.5,
            "crop": [0, 0, 900, 500],
        }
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
            "composites": [{
                "path": str(self.evidence / "fig.png"),
                "sha256": _sha(self.evidence / "fig.png"),
                "layout": "ide_plus_gui", "composite": False,
                "single_frame": True, "overlap_confirmed": True,
                "auto_verified": True, "overlap": overlap_meta,
                "source_frame": "raw_overlap.png",
                "source_frame_sha256": _sha(self.evidence / "raw_overlap.png"),
                "shot": "calc",
                "inputs": [
                    {"role": "ide", "path": "raw_ide.png", "label": "IDE（实拍）"},
                    {"role": "app", "path": "raw_app.png", "label": "GUI（实拍）"},
                ],
            }],
            "states": [{
                "shot_name": "calc",
                "captures": [{"role": "ide", "path": "raw_ide.png"},
                             {"role": "app", "path": "raw_app.png"}],
            }],
            "overlap_confirmed": True,
            "interactions": [
                {"step": "Tab+Space", "pass": True,
                 "evidence": str(self.evidence / "raw_app.png")},
            ],
            "visual_review": {"reviewed": True, "code_visible": True,
                              "gui_visible": True, "overlap_confirmed": True},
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
        self.assertTrue(idx["figures"][0]["single_frame"])
        self.assertTrue(idx["figures"][0]["overlap_confirmed"])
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


class RunCaptureMergeTests(unittest.TestCase):
    def test_capture_only_state_automatically_merges_into_run_json(self):
        existing = {
            "run_id": "run-1",
            "captures": [
                {"role": "ide", "path": "raw_ide_start.png", "sha256": "i1"},
                {"role": "app", "path": "raw_app_start.png", "sha256": "a1"},
            ],
            "states": [{"shot_name": "start", "captures": []}],
        }
        result = {
            "shot_name": "calc35", "recorded_at": "2026-12-26T19:00:00+08:00",
            "captures": [
                {"role": "ide", "path": "raw_ide_calc35.png", "sha256": "i2"},
                {"role": "app", "path": "raw_app_calc35.png", "sha256": "a2"},
            ],
            "app": {"hwnd": 2}, "ide": {"hwnd": 1},
            "sha_unchanged_from_prev_shot": False,
            "change_detection": {"method": "roi_tolerance", "changed": True},
            "stability": {"stable": True, "frames": 3},
        }
        merged = run_and_capture.merge_capture_state(existing, result, "capture_calc35.json")
        self.assertEqual(len(merged["captures"]), 4)
        self.assertEqual([s["shot_name"] for s in merged["states"]], ["start", "calc35"])
        self.assertFalse(merged["sha_unchanged_from_prev_shot"])
        self.assertTrue(merged["change_detection"]["changed"])
        self.assertTrue(merged["stability"]["stable"])
        self.assertIn("capture_calc35.json", merged["capture_files"])
        # re-merging the same captures must be idempotent for captures (no dupes)
        run_and_capture.merge_capture_state(merged, result, "capture_calc35.json")
        self.assertEqual(len(merged["captures"]), 4)


class ImageDiffStabilityTests(unittest.TestCase):
    def setUp(self):
        self.tmp = ROOT / "tests" / "_diff_tmp"
        shutil.rmtree(self.tmp, ignore_errors=True)
        self.tmp.mkdir(parents=True)
        if Image is None:
            self.skipTest("Pillow 未安装")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _base(self, name, boxes=()):
        from PIL import ImageDraw
        img = Image.new("RGB", (120, 90), (245, 245, 245))
        d = ImageDraw.Draw(img)
        for box, color in boxes:
            d.rectangle(box, fill=color)
        path = self.tmp / name
        img.save(path, "PNG")
        return path

    def test_roi_ignore_tolerance_and_diff_image(self):
        before = self._base("before.png")
        # main change: 8x8 block at (60,45); caret blinks at (10,10)
        after = self._base("after.png", [
            ((60, 45, 67, 52), (10, 10, 10)),
            ((10, 10, 11, 15), (0, 0, 0)),
        ])
        full = image_diff.compare_files(before, after)
        self.assertTrue(full["changed"])
        self.assertEqual(full["changed_pixels"], 64 + 12)
        mask = image_diff.compare_files(
            before, after, ignore=[[5, 5, 20, 20]],
            max_diff_pixels=10)
        self.assertEqual(mask["changed_pixels"], 64)
        self.assertTrue(mask["changed"])
        roi = image_diff.compare_files(
            before, after, roi=[55, 40, 20, 20], diff_out=self.tmp / "diff.png")
        self.assertTrue(roi["changed"])
        self.assertEqual(roi["changed_pixels"], 64)
        self.assertTrue(Path(roi["diff_path"]).is_file())
        self.assertEqual(roi["roi"], [55, 40, 20, 20])
        # miss ROI: the only changes are outside this region -> no change
        outside = image_diff.compare_files(before, after, roi=[0, 35, 50, 20])
        self.assertFalse(outside["changed"])
        # tolerance budget absorbs the 64-pixel change
        tolerant = image_diff.compare_files(
            before, after, max_diff_pixels=80, max_diff_ratio=1.0)
        self.assertFalse(tolerant["changed"])
        # whole-image low threshold still catches the brightness change
        tolerant2 = image_diff.compare_files(
            before, after, threshold=0.9, max_diff_pixels=0)
        self.assertTrue(tolerant2["changed"])

    def test_size_mismatch_is_changed_not_success(self):
        before = self._base("s1.png")
        after = self._base("s2.png")
        small = self.tmp / "s3.png"
        with Image.open(after) as im:
            im.resize((100, 80)).save(small)
        res = image_diff.compare_files(before, small)
        self.assertTrue(res["size_mismatch"])
        self.assertTrue(res["changed"])

    def test_wait_for_stable_and_timeout(self):
        a = self._base("a.png")
        b = self._base("b.png", [((10, 10, 30, 30), (0, 0, 0))])
        frames = [a, b, b]
        seen = []

        def capture(i):
            seen.append(i)
            return str(frames[min(i, len(frames) - 1)])

        st = image_diff.wait_for_stable(
            capture, timeout=1.0, interval=0.005,
            threshold=0.1, max_diff_pixels=10, max_diff_ratio=0.001)
        self.assertTrue(st["stable"])
        self.assertEqual(st["frames"], 3)
        self.assertEqual(len(seen), 3)
        self.assertFalse(st["last_diff"]["changed"])

        def always_changing(i):
            return str(a if i % 2 == 0 else b)

        to = image_diff.wait_for_stable(
            always_changing, timeout=0.04, interval=0.01,
            threshold=0.1, max_diff_pixels=10, max_diff_ratio=0.001)
        self.assertFalse(to["stable"])
        self.assertTrue(to["timeout"])
        self.assertGreaterEqual(to["frames"], 2)


class TargetLocatorTests(unittest.TestCase):
    def setUp(self):
        self.tmp = ROOT / "tests" / "_loc_tmp"
        shutil.rmtree(self.tmp, ignore_errors=True)
        self.tmp.mkdir(parents=True)
        if Image is None:
            self.skipTest("Pillow 未安装")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_template_match_and_screen_translation(self):
        from PIL import ImageDraw
        bg = Image.new("RGB", (160, 110), (242, 242, 242))
        d = ImageDraw.Draw(bg)
        d.rectangle((30, 40, 57, 58), fill=(30, 90, 180))
        d.rectangle((34, 44, 44, 49), fill=(250, 220, 30))
        d.rectangle((48, 44, 53, 54), fill=(240, 70, 70))
        image = self.tmp / "app.png"
        bg.save(image)
        tpl = self.tmp / "btn.png"
        bg.crop((29, 39, 59, 60)).save(tpl)
        m = template_match.match(image, tpl, threshold=0.9)
        self.assertGreater(m["score"], 0.99)
        self.assertEqual(m["bbox"], [29, 39, 30, 21])
        self.assertEqual(m["center"], [44, 49])
        res = target_locator.locate(
            {"by": "template", "path": str(tpl), "threshold": 0.9},
            [1000, 500, 1160, 610], {}, app_image=str(image))
        self.assertEqual(res["method"], "template")
        self.assertEqual((res["x"], res["y"]), (1044, 549))

    def test_ocr_chain_and_old_button_map(self):
        image = self.tmp / "app.png"
        Image.new("RGB", (160, 110), (255, 255, 255)).save(image)

        def fake_ocr(path):
            return [
                ([[20, 30], [80, 30], [80, 50], [20, 50]], "3 + 5", 0.95),
                ([[90, 30], [130, 30], [130, 50], [90, 50]], "退出", 0.88),
            ]

        res = target_locator.locate(
            {"by": "ocr", "text": "3+5", "min_confidence": 0.8},
            [100, 200, 260, 310], {}, app_image=str(image),
            ocr_engine=fake_ocr)
        self.assertEqual(res["method"], "ocr")
        self.assertEqual((res["x"], res["y"]), (150, 240))
        old = target_locator.locate("clear", [100, 200, 900, 700],
                                    {"clear": [10, 20]})
        self.assertEqual((old["x"], old["y"], old["method"]),
                         (110, 220, "button_map"))
        # chain: UIA unavailable/empty -> OCR -> button_map
        chain = {"try": [
            {"by": "uia", "name": "不存在", "timeout": 0},
            {"by": "ocr", "text": "3+5", "min_confidence": 0.8},
            {"by": "button", "name": "clear"},
        ]}
        chained = target_locator.locate(
            chain, [100, 200, 260, 310], {"clear": [10, 20]},
            app_image=str(image), ocr_engine=fake_ocr)
        self.assertEqual(chained["method"], "ocr")
        self.assertEqual(chained["attempts"][0]["ok"], False)
        self.assertEqual(chained["attempts"][1]["ok"], True)

    def test_uia_fake_backend(self):
        class Rect:
            left, top, right, bottom = 1100, 560, 1200, 590

        class Ctrl:
            def __init__(self, name="", aid="", ctype="", children=()):
                self.Name, self.AutomationId, self.ControlTypeName = name, aid, ctype
                self.BoundingRectangle = Rect()
                self._children = list(children)

            def GetChildren(self):
                return self._children

        root = Ctrl("win", "", "WindowControl", [
            Ctrl("3 + 5", "btnCalc", "ButtonControl"),
        ])

        class FakeAuto:
            @staticmethod
            def ControlFromHandle(hwnd):
                return root

        res = target_locator.locate(
            {"by": "uia", "name": "3 + 5", "control_type": "Button"},
            [1000, 500, 1200, 700], {}, hwnd=123, uia_module=FakeAuto)
        self.assertEqual(res["method"], "uia")
        self.assertEqual((res["x"], res["y"]), (1150, 575))
        self.assertEqual(res["detail"]["automation_id"], "btnCalc")


class OverlapCaptureTests(unittest.TestCase):
    def test_geometry_requires_app_above_ide_and_no_obstruction(self):
        ide = {"hwnd": 1, "title": "IDE", "class_name": "TkTopLevel",
               "rect": [0, 0, 900, 600], "topmost": False}
        app = {"hwnd": 2, "title": "App", "class_name": "TkTopLevel",
               "rect": [150, 100, 550, 400], "topmost": False}
        blocker = {"hwnd": 3, "title": "Notepad", "class_name": "Notepad",
                   "rect": [100, 80, 700, 500], "topmost": False}
        blocked = overlap_capture.evaluate_overlap(1, 2, windows=[blocker, app, ide])
        self.assertFalse(blocked["ok"])
        self.assertIn("obstruction", blocked["reason"])
        self.assertEqual([x["title"] for x in blocked["obstructions"]], ["Notepad"])
        ok = overlap_capture.evaluate_overlap(1, 2, windows=[app, ide])
        self.assertTrue(ok["ok"], ok)
        self.assertEqual(ok["overlap_ratio"], 1.0)
        self.assertEqual(ok["crop"], [0, 0, 900, 600])  # xywh, not ltrb
        below = overlap_capture.evaluate_overlap(1, 2, windows=[ide, app])
        self.assertFalse(below["ok"])
        self.assertIn("app_not_above_ide", below["reason"])
        # app moved mostly outside IDE → union crop and low ratio
        outside_app = dict(app, rect=[700, 450, 1100, 750])
        low = overlap_capture.evaluate_overlap(1, 2, windows=[outside_app, ide])
        self.assertFalse(low["ok"])
        self.assertIn("overlap_ratio_too_low", low["reason"])
        self.assertEqual(low["crop"], [0, 0, 1100, 750])

    def test_live_single_frame_overlap_normalizes_topmost_blocker(self):
        import tkinter as tk
        import uuid
        suffix = uuid.uuid4().hex[:8]
        root = tk.Tk()
        root.title("overlap-ide-" + suffix)
        root.geometry("760x520+80+90")
        root.configure(bg="#1e293b")
        tk.Label(root, text="IDE CODE AREA", fg="white", bg="#1e293b",
                 font=("Consolas", 20)).pack(pady=60)
        app = tk.Toplevel(root)
        app.title("overlap-app-" + suffix)
        app.geometry("360x260+230+170")
        app.configure(bg="#e2e8f0")
        tk.Label(app, text="3 + 5 = 8", fg="#166534", bg="#e2e8f0",
                 font=("Microsoft YaHei", 20)).pack(expand=True)
        blocker = tk.Toplevel(root)
        blocker.title("overlap-blocker-" + suffix)
        blocker.geometry("520x300+300+210")
        blocker.configure(bg="#f5deb3")
        tk.Label(blocker, text="OTHER WINDOW", bg="#f5deb3").pack(expand=True)
        blocker.attributes("-topmost", True)
        blocker.lift()
        blocker.focus_force()
        try:
            root.update()
            time.sleep(0.5)
            root.update()
            wins = win_ui.list_windows()
            ide_w = [w for w in wins if w["title"] == root.title()][0]
            app_w = [w for w in wins if w["title"] == app.title()][0]
            before = overlap_capture.evaluate_overlap(ide_w["hwnd"], app_w["hwnd"])
            self.assertFalse(before["ok"])
            out_dir = ROOT / "tests" / "_overlap_tmp"
            shutil.rmtree(out_dir, ignore_errors=True)
            out_dir.mkdir()
            try:
                res = overlap_capture.capture_overlap(
                    ide_w["hwnd"], app_w["hwnd"], out_dir, "live")
                self.assertTrue(res["ok"], res)
                ov = res["overlap"]
                self.assertTrue(ov["auto_verified"])
                self.assertTrue(ov["app_above_ide"])
                self.assertEqual(ov["obstructions"], [])
                self.assertGreaterEqual(ov["overlap_ratio"], 0.5)
                self.assertTrue(Path(res["figure_path"]).is_file())
                self.assertEqual(res["figure_sha256"], res["source_frame_sha256"])
                self.assertEqual(_sha(res["figure_path"]), _sha(res["source_frame"]))
                self.assertTrue(Path(res["source_frame"]).is_file())
                self.assertGreaterEqual(res["width"], 300)
                self.assertGreaterEqual(res["height"], 200)
            finally:
                shutil.rmtree(out_dir, ignore_errors=True)
        finally:
            root.destroy()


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
        self.assertIn("permission_probe", data)
        self.assertIn("ok", data["permission_probe"])

    def test_run_and_capture_dry_run_reads_tk_recipe(self):
        r = subprocess.run(
            [sys.executable, str(SCRIPTS / "run_and_capture.py"),
             "--project", str(self.project), "--file", "demo.py",
             "--recipe", str(ROOT / "recipes" / "pycharm_tk_gui.json"),
             "--out-dir", str(self.tmp / "evidence"), "--dry-run",
             "--wait-stable"],
            capture_output=True, text=True, encoding="utf-8", errors="replace")
        self.assertEqual(r.returncode, 0, r.stderr)
        data = json.loads(r.stdout)
        self.assertTrue(data["dry_run"])
        self.assertEqual(data["plan"]["kind"], "gui")
        self.assertIn("Canvas 图形绘制", data["plan"]["app_titles"])
        self.assertTrue(data["plan"]["capture_app"])
        self.assertTrue(data["plan"]["wait_stable"])

    def test_gui_workflow_dry_run_and_click_resolution(self):
        import json as _json
        inter = self.tmp / "interactions.json"
        buttons = self.tmp / "buttons.json"
        inter.write_text(_json.dumps([
            {"shot": "calc35", "label": "输入 3+5",
             "clicks": ["clear", "3", "+", "5"]},
        ], ensure_ascii=False), encoding="utf-8")
        buttons.write_text(_json.dumps({
            "clear": [10, 20], "3": [30, 40], "+": [50, 60], "5": [70, 80],
        }), encoding="utf-8")
        r = subprocess.run(
            [sys.executable, str(SCRIPTS / "gui-workflow.py"),
             "--project", str(self.project), "--file", "demo.py",
             "--profile", str(ROOT / "recipes" / "pycharm_tk_gui.json"),
             "--out-dir", str(self.tmp / "workflow_out"),
             "--interactions", str(inter), "--button-map", str(buttons),
             "--dry-run"],
            capture_output=True, text=True, encoding="utf-8", errors="replace")
        self.assertEqual(r.returncode, 0, r.stderr)
        data = json.loads(r.stdout)
        self.assertTrue(data["dry_run"])
        self.assertEqual(data["plan"]["button_map"]["3"], [30, 40])
        self.assertTrue(data["plan"]["wait_stable"])
        self.assertIn("uia", data["plan"]["target_modes"])
        self.assertIn("ocr", data["plan"]["target_modes"])
        # Relative button_map offsets are resolved against window rect.
        self.assertEqual(
            workflow_utils.resolve_click("3", [100, 200, 900, 700], {"3": [30, 40]}),
            (130, 240))
        self.assertEqual(workflow_utils.resolve_click([375, 480], [100, 200, 900, 700], {}),
                         (375, 480))

    def test_profiles_are_generic_not_pycharm_only(self):
        project = str(self.project)
        file = "demo.py"
        pycharm = ide_profile.load(ROOT / "recipes" / "pycharm_tk_gui.json")
        vscode = ide_profile.load(ROOT / "recipes" / "vscode_python_gui.example.json")
        self.assertEqual(pycharm["ide_kind"], "pycharm")
        self.assertEqual(vscode["ide_kind"], "vscode")
        pcmd = ide_profile.build_open_command(pycharm, "pycharm64.exe", project, file)
        self.assertEqual(pcmd, ["pycharm64.exe", project,
                                str(Path(project) / file)])
        vcmd = ide_profile.build_open_command(vscode, "code.cmd", project, file)
        self.assertEqual(vcmd, ["code.cmd", "--reuse-window",
                                str(Path(project) / file)])
        hints = ide_profile.title_hints(vscode, project, file)
        self.assertIn("Visual Studio Code", hints)
        self.assertIn(Path(project).name, hints)
        errors, warnings = ide_profile.validate_profile(vscode)
        self.assertEqual(errors, [])
        self.assertTrue(any("尚未实机" in w for w in warnings))
        # unknown non-PyCharm profile without open_args must not silently use PyCharm args
        with self.assertRaises(ValueError):
            ide_profile.build_open_command(
                {"ide_kind": "clion", "name": "clion"}, "clion64.exe", project, file)

    def test_launch_env_strips_electron_node_mode(self):
        import os
        env = ide_profile.launch_env({
            "ELECTRON_RUN_AS_NODE": "1", "PATH": os.environ.get("PATH", ""),
            "VSCODE_DEV": "1",
        })
        self.assertNotIn("ELECTRON_RUN_AS_NODE", env)
        self.assertNotIn("VSCODE_DEV", env)
        self.assertIn("PATH", env)


if __name__ == "__main__":
    unittest.main()
