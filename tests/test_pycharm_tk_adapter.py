# -*- coding: utf-8 -*-
"""Tests for the PyCharm + Tk single-frame adapter (ticket 09).

The default suite never needs a desktop or a real PyCharm: it covers the
adapter script contract through the real ``run_adapter`` entry, structured
failure paths, request/settings/step resolution, runtime button-map geometry,
the automatic pixel review and the real Win32 process-exit observation.
A complete live PyCharm smoke is opt-in via ``LAB_REPORT_RUN_LIVE_PYCHARM_TK=1``
and is documented in ``adapters/pycharm_tk/SMOKE.md``.
"""
import hashlib
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from core.screenshot_adapters import (  # noqa: E402
    build_adapter_request,
    run_adapter,
)

ADAPTER_DIR = ROOT / "adapters" / "pycharm_tk"
ADAPTER_SCRIPT = ADAPTER_DIR / "adapter.py"
DEMO_DIR = ADAPTER_DIR / "demo" / "tk_calculator"


def _load_adapter_module():
    spec = importlib.util.spec_from_file_location("pycharm_tk_adapter_under_test",
                                                  str(ADAPTER_SCRIPT))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


adapter = _load_adapter_module()


def _sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def _read_json(path):
    return json.loads(Path(path).read_text(encoding="utf-8-sig"))


def _descriptor(**overrides):
    data = {
        "adapter_id": "pycharm.tk_single_frame_overlap",
        "adapter_kind": "script",
        "entry": "adapter.py",
        "adapter_dir": str(ADAPTER_DIR),
        "software_id": "pycharm",
        "software_label": "PyCharm",
        "scene": "tk_single_frame_overlap",
        "layout": "ide_plus_gui",
        "version": "0.1.0",
    }
    data.update(overrides)
    return data


def _requirement(**overrides):
    data = {
        "software_id": "pycharm",
        "scene": "tk_single_frame_overlap",
        "layout": "ide_plus_gui",
        "part_id": "part_001",
        "slot": "1.",
        "description": "计算器 3+5=8",
    }
    data.update(overrides)
    return data


class PyCharmTkAdapterContractTests(unittest.TestCase):
    """Contract + failure paths through the real ticket-01 runner (no desktop)."""

    def setUp(self):
        self.tmp = ROOT / "tests" / "_pycharm_tk_adapter_tmp"
        shutil.rmtree(self.tmp, ignore_errors=True)
        self.tmp.mkdir(parents=True)
        self.project = self.tmp / "project"
        self.project.mkdir()
        (self.project / "main.py").write_text(
            "print('adapter test project; never launched by the default suite')\n",
            encoding="utf-8")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    # ---- helpers ---------------------------------------------------------
    def _run(self, name, *, context=None, requirement=None, adapter=None,
             **kwargs):
        out_dir = self.tmp / name
        result = run_adapter(
            _descriptor() if adapter is None else adapter,
            _requirement() if requirement is None else requirement,
            {} if context is None else context,
            out_dir, **kwargs)
        return result, out_dir

    def _assert_structured_failure(self, result, code,
                                   expect_adapter_timings=True):
        self.assertIs(result["ok"], False, result)
        self.assertEqual(result["status"], "failed")
        self.assertEqual(result["error_code"], code, result.get("error"))
        self.assertIsInstance(result["error"], str)
        self.assertTrue(result["error"].strip())
        self.assertIsInstance(result["next_actions"], list)
        self.assertTrue(result["next_actions"], result)
        for item in result["next_actions"]:
            self.assertIsInstance(item, dict)
            self.assertTrue(item.get("action"))
            self.assertTrue(item.get("hint"))
        for key in ("ok", "status", "error", "error_code", "next_actions",
                    "evidence", "adapter_id", "software_id", "scene",
                    "timings"):
            self.assertIn(key, result)
        self.assertIn("total_ms", result["timings"])
        self.assertIn("adapter_ms", result["timings"]["stages"])
        if expect_adapter_timings:
            self.assertIsNotNone(result["timings"].get("adapter"),
                                 result["timings"])

    # ---- descriptor / request contract ----------------------------------
    def test_descriptor_and_demo_scene_match_contract(self):
        descriptor = _read_json(ADAPTER_DIR / "descriptor.json")
        self.assertEqual(descriptor["adapter_id"],
                         "pycharm.tk_single_frame_overlap")
        self.assertEqual(descriptor["adapter_kind"], "script")
        self.assertEqual(descriptor["software_id"], "pycharm")
        self.assertEqual(descriptor["scene"], "tk_single_frame_overlap")
        self.assertEqual(descriptor["layout"], "ide_plus_gui")
        self.assertEqual(descriptor["entry"], "adapter.py")
        self.assertEqual(descriptor["status"], "candidate")
        self.assertTrue((ADAPTER_DIR / descriptor["entry"]).is_file())
        self.assertTrue((ADAPTER_DIR / "pycharm_profile.json").is_file())
        queue = [DEMO_DIR]
        while queue:
            current = queue.pop()
            for child in current.iterdir():
                if child.is_dir():
                    queue.append(child)
        scene = _read_json(DEMO_DIR / "adapter_scene.json")
        self.assertTrue(scene["app_titles"])
        layout = _read_json(DEMO_DIR / "ui_layout.json")
        labels = {b[0] for b in layout["buttons"]}
        for step in scene["interactions"]:
            for click in step.get("clicks") or []:
                self.assertIn(click, labels)
        self.assertIn("result", scene["primary_shot"])

    def test_build_request_is_pure_and_request_is_accepted(self):
        request = build_adapter_request(
            _descriptor(), _requirement(),
            {"project_dir": str(self.project), "input_text": "3+5"},
            self.tmp / "somewhere")
        self.assertEqual(request["adapter_id"], "pycharm.tk_single_frame_overlap")
        self.assertEqual(request["adapter_kind"], "script")
        self.assertIn("requirement", request)
        self.assertIn("context", request)
        self.assertEqual(request["out_dir"], str((self.tmp / "somewhere").resolve()))

    # ---- failure paths (real adapter subprocess, no IDE) ----------------
    def test_missing_project_is_structured_failure(self):
        missing = self.tmp / "does-not-exist"
        result, out_dir = self._run(
            "no_project", context={"project_dir": str(missing)})
        self._assert_structured_failure(result, "project_not_found")
        self.assertIn(str(missing), result["error"])
        self.assertEqual(result["details"]["adapter"]["project_dir"],
                         str(missing))
        self.assertTrue((out_dir / "result.json").is_file())
        self.assertIs(_read_json(out_dir / "result.json")["ok"], False)
        self.assertTrue((out_dir / "adapter_log.json").is_file())

    def test_missing_explicit_ide_exe_is_structured_failure(self):
        context = {
            "project_dir": str(self.project),
            "interaction_steps": [{"shot": "s1", "clicks": ["3"]}],
            "app_titles": ["Dummy Tk"],
            "profile_settings": {"ide_exe": str(self.tmp / "no_pycharm.exe")},
        }
        result, out_dir = self._run("no_ide", context=context)
        self._assert_structured_failure(result, "ide_not_found")
        self.assertIn("no_pycharm.exe", result["error"])
        self.assertIn("ide_exe", result["details"].get("adapter", {})
                      or result["details"])

    def test_missing_source_file_is_structured_failure(self):
        context = {
            "project_dir": str(self.project),
            "source_files": ["missing_demo.py"],
        }
        result, _out = self._run("no_source", context=context)
        self._assert_structured_failure(result, "source_file_not_found")
        self.assertIn("missing_demo.py", result["error"])

    def test_no_interactions_is_structured_failure(self):
        context = {"project_dir": str(self.project)}
        result, _out = self._run("no_interactions", context=context)
        self._assert_structured_failure(result, "interactions_required")

    def test_bad_layout_file_is_structured_failure(self):
        context = {
            "project_dir": str(self.project),
            "ui_layout": "nope_layout.json",
            "interaction_steps": [{"shot": "s1", "clicks": ["3"]}],
        }
        result, _out = self._run("bad_layout", context=context)
        self._assert_structured_failure(result, "scene_config_invalid")

    def test_requirement_mismatch_is_rejected_by_runner_before_launch(self):
        result, _out = self._run(
            "mismatch",
            requirement=_requirement(software_id="vscode"),
            context={"project_dir": str(self.project)})
        self._assert_structured_failure(result, "requirement_mismatch",
                                        expect_adapter_timings=False)

    def test_direct_invocation_rejects_wrong_identity(self):
        out_dir = self.tmp / "direct_identity"
        out_dir.mkdir()
        request = {
            "schema_version": 1, "request_id": "x",
            "adapter_id": "pycharm.tk_single_frame_overlap",
            "adapter_kind": "script",
            "requirement": _requirement(scene="other_scene"),
            "context": {"project_dir": str(self.project)},
            "out_dir": str(out_dir),
        }
        request_path = out_dir / "_adapter_request.json"
        request_path.write_text(json.dumps(request, ensure_ascii=False),
                                encoding="utf-8")
        proc = subprocess.run(
            [sys.executable, str(ADAPTER_SCRIPT), "--request", str(request_path),
             "--out-dir", str(out_dir)],
            capture_output=True, text=True, encoding="utf-8", errors="replace",
            timeout=60)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        payload = _read_json(out_dir / "result.json")
        self.assertIs(payload["ok"], False)
        self.assertEqual(payload["error_code"], "invalid_request")
        self.assertTrue(payload["next_actions"])

    def test_bad_request_json_returns_structured_error(self):
        out_dir = self.tmp / "bad_request"
        out_dir.mkdir()
        bad = out_dir / "bad.json"
        bad.write_text("{not json", encoding="utf-8")
        proc = subprocess.run(
            [sys.executable, str(ADAPTER_SCRIPT), "--request", str(bad),
             "--out-dir", str(out_dir)],
            capture_output=True, text=True, encoding="utf-8", errors="replace",
            timeout=60)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        payload = _read_json(out_dir / "result.json")
        self.assertIs(payload["ok"], False)
        self.assertEqual(payload["error_code"], "invalid_request")


class PyCharmTkAdapterHelperTests(unittest.TestCase):
    def test_explicit_isolated_launch_skips_standard_attempt(self):
        from types import SimpleNamespace
        from unittest.mock import Mock, patch
        isolated = Mock(return_value={"hwnd": 1})
        session = SimpleNamespace(settings={"launch_profile": "isolated"},
                                  log={}, _launch_isolated=isolated)
        with patch.object(adapter, "_launch_pycharm") as standard:
            window, mode = adapter.AdapterRun._launch_ide(session, "demo")
        standard.assert_not_called()
        isolated.assert_called_once_with("demo")
        self.assertEqual((window, mode), ({"hwnd": 1}, "isolated"))
        self.assertEqual(session.log["launch_attempts"][0]["reason"], "explicit_profile")

    def test_native_bbox_matches_fallback_in_both_sampling_modes(self):
        win_ui = adapter.win_ui
        for width, height in ((17, 13), (1101, 911)):
            with self.subTest(size=(width, height)):
                data = bytearray(width * height * 4)
                for x, y, channel, value in ((2, 4, 0, 11), (8, 8, 1, 12),
                                              (16, 12, 2, 10), (5, 9, 2, 255),
                                              (0, 0, 3, 255)):
                    data[(y * width + x) * 4 + channel] = value
                frame = bytes(data)
                self.assertEqual(win_ui._content_bbox_bgra(frame, width, height),
                                 win_ui._content_bbox_python(frame, width, height))

    """Pure resolution/geometry/auto-review helpers (no desktop)."""

    def setUp(self):
        self.tmp = ROOT / "tests" / "_pycharm_tk_helper_tmp"
        shutil.rmtree(self.tmp, ignore_errors=True)
        self.tmp.mkdir(parents=True)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    # ---- settings / steps ------------------------------------------------
    def test_settings_merge_precedence_and_overlap(self):
        scene = {"settings": {"wait_app_timeout_s": 7,
                              "overlap": {"min_ratio": 0.6}}}
        context = {"profile_settings": {"wait_app_timeout_s": 9,
                                        "overlap": {"margin": 10}},
                   "ide_exe": "X:/pycharm64.exe"}
        settings = adapter.resolve_settings(context, scene)
        self.assertEqual(settings["wait_app_timeout_s"], 9)
        self.assertEqual(settings["ide_exe"], "X:/pycharm64.exe")
        self.assertEqual(settings["overlap"]["min_ratio"], 0.6)
        self.assertEqual(settings["overlap"]["margin"], 10)
        self.assertEqual(settings["overlap"]["placement"], "auto")

    def test_derive_steps_from_input_text(self):
        layout = _read_json(DEMO_DIR / "ui_layout.json")
        steps = adapter.derive_steps_from_input("3+5", layout)
        self.assertEqual([s["shot"] for s in steps],
                         ["input_1_3", "input_2_plus", "input_3_5", "result"])
        self.assertEqual([s["clicks"][0] for s in steps],
                         ["3", "+", "5", "="])
        explicit = adapter.derive_steps_from_input("3+5=", layout)
        self.assertEqual(len(explicit), 3)
        self.assertIsNone(adapter.derive_steps_from_input("3+x", layout))
        self.assertIsNone(adapter.derive_steps_from_input("", layout))

    def test_resolve_interactions_precedence_and_validation(self):
        layout = _read_json(DEMO_DIR / "ui_layout.json")
        scene = {"interactions": [{"shot": "default", "clicks": ["3"]}]}
        steps, source, _warn = adapter.resolve_interactions({}, scene, layout)
        self.assertEqual(source, "scene.default_interactions")
        self.assertEqual(steps[0]["shot"], "default")
        steps, source, _warn = adapter.resolve_interactions(
            {"input_text": "3+5"}, scene, layout)
        self.assertEqual(source, "derived_from_input_text")
        self.assertEqual(steps[-1]["shot"], "result")
        steps, source, _warn = adapter.resolve_interactions(
            {"interaction_steps": [{"shot": "custom", "clicks": ["5"],
                                    "expect_change": True}]}, scene, layout)
        self.assertEqual(source, "context.interaction_steps")
        self.assertEqual(steps[0]["shot"], "custom")
        with self.assertRaises(adapter.AdapterError) as ctx:
            adapter.resolve_interactions(
                {"interaction_steps": [{"shot": "bad", "clicks": ["no_such"]}]},
                scene, layout)
        self.assertEqual(ctx.exception.error_code, "interaction_target_not_found")
        with self.assertRaises(adapter.AdapterError) as ctx:
            adapter.resolve_interactions({}, {}, None)
        self.assertEqual(ctx.exception.error_code, "interactions_required")

    def test_normalize_steps_dedupes_shots_and_keeps_defaults(self):
        steps = adapter.normalize_steps([
            {"clicks": ["3"]},
            {"shot": "step1", "keys": ["Return"], "expect_change": False},
            {"shot": "step1", "type_text": "abc"},
        ])
        self.assertEqual([s["shot"] for s in steps],
                         ["step1", "step1_2", "step1_3"])
        self.assertTrue(steps[0]["expect_change"])
        self.assertFalse(steps[1]["expect_change"])
        self.assertEqual(steps[1]["keys"], ["Return"])
        self.assertEqual(steps[2]["type_text"], "abc")
        with self.assertRaises(adapter.AdapterError):
            adapter.normalize_steps([{"shot": "empty"}])

    # ---- geometry --------------------------------------------------------
    def test_button_map_from_proportional_layout(self):
        layout = _read_json(DEMO_DIR / "ui_layout.json")
        # window rect (with title bar) and a 1.5x scaled client area.
        window_rect = [180, 105, 1044, 944]     # 864 x 839
        client_area = (192, 152, 840, 780)      # client origin + size
        button_map = adapter.button_map_from_layout(layout, window_rect,
                                                    client_area)
        self.assertEqual(set(button_map), {b[0] for b in layout["buttons"]})
        grid = layout["grid"]
        # button "3" is row 2, col 2
        expected_x = 192 + (grid["left"] + 2 * grid["col_step"]
                            + grid["width"] / 2.0) * 840 - 180
        expected_y = 152 + (grid["top"] + 2 * grid["row_step"]
                            + grid["height"] / 2.0) * 780 - 105
        self.assertEqual(button_map["3"], [int(round(expected_x)),
                                           int(round(expected_y))])
        for dx, dy in button_map.values():
            self.assertGreater(dx, 0)
            self.assertGreater(dy, 0)
        roi = adapter.display_roi_from_layout(layout, window_rect, client_area)
        self.assertEqual(len(roi), 4)
        self.assertGreater(roi[2], 600)
        self.assertGreater(roi[3], 80)

    def test_pycharm_product_info_parsing(self):
        install = self.tmp / "PyCharm 2026.2.1"
        (install / "bin").mkdir(parents=True)
        exe = install / "bin" / "pycharm64.exe"
        exe.write_bytes(b"MZ")
        (install / "product-info.json").write_text(json.dumps({
            "name": "PyCharm", "version": "2026.2.1",
            "buildNumber": "262.9437.214",
            "dataDirectoryName": "PyCharm2026.2"}), encoding="utf-8")
        info = adapter.read_pycharm_info(exe)
        self.assertEqual(info["version"], "2026.2.1")
        self.assertEqual(info["build"], "262.9437.214")
        self.assertEqual(info["data_dir"], "PyCharm2026.2")
        self.assertEqual(adapter.software_version_label(info),
                         "2026.2.1 (262.9437.214)")
        missing = adapter.read_pycharm_info(self.tmp / "nope.exe")
        self.assertIsNone(adapter.software_version_label(missing))

    # ---- failure classification -----------------------------------------
    def test_classify_capture_failure_maps_overlap_and_gui_window(self):
        overlap = {"returncode": 2, "timed_out": False, "stderr": "",
                   "data": {"error_code": "overlap_capture_failed",
                            "error": "overlap_ratio too low",
                            "overlap_detail": {"overlap_ratio": 0.1}}}
        code, message, actions, details = adapter.classify_capture_failure(
            overlap, self.tmp, "start")
        self.assertEqual(code, "overlap_failed")
        self.assertIn("overlap_ratio", message)
        self.assertTrue(actions)
        self.assertEqual(details["overlap_detail"]["overlap_ratio"], 0.1)

        gui = {"returncode": 2, "timed_out": False, "stderr": "",
               "data": {"error_code": "gui_window_not_found",
                        "error": "no GUI window"}}
        code, message, actions, details = adapter.classify_capture_failure(
            gui, self.tmp, "start")
        self.assertEqual(code, "gui_window_not_found")
        self.assertTrue(any("app_titles" in a["hint"] for a in actions))

        other = {"returncode": 2, "timed_out": False, "stderr": "boom",
                 "data": None}
        code, _message, _actions, _details = adapter.classify_capture_failure(
            other, self.tmp, "start")
        self.assertEqual(code, "run_failed")

    # ---- automatic pixel review + evidence assembly ---------------------
    def _write_evidence(self, *, blank_app=False, obstruction=False):
        out_dir = self.tmp / "evidence"
        out_dir.mkdir(exist_ok=True)
        try:
            import numpy as np
            from PIL import Image, ImageDraw
        except Exception as exc:  # pragma: no cover
            self.skipTest("Pillow/numpy unavailable: %s" % exc)
        width, height = 640, 400
        array = np.zeros((height, width, 3), dtype=np.uint8)
        array[:, :] = (28, 36, 54)
        image = Image.fromarray(array)
        draw = ImageDraw.Draw(image)
        for i in range(22):  # fake IDE code lines / run panel
            draw.rectangle([20, 12 + i * 16, 180 + (i * 37) % 360, 20 + i * 16],
                       fill=(90 + i * 5, 140 - i * 3, 190))
        draw.rectangle([320, 40, 620, 370], fill=(30, 46, 40))
        for i in range(8):
            draw.rectangle([336, 60 + i * 30, 560, 72 + i * 30],
                           fill=(140, 220, 170))
        app_rect = [150, 50, 470, 320]   # inside crop [0,0,640,400]
        if blank_app:
            draw.rectangle([150, 50, 470, 320], fill=(200, 205, 210))
        else:
            draw.rectangle([150, 50, 470, 320], fill=(236, 240, 244))
            draw.rectangle([150, 50, 470, 78], fill=(40, 70, 110))
            for row in range(4):
                for col in range(4):
                    x0 = 170 + col * 72
                    y0 = 100 + row * 50
                    draw.rectangle([x0, y0, x0 + 58, y0 + 38],
                                   fill=(252, 252, 248), outline=(60, 70, 80))
                    draw.text((x0 + 24, y0 + 12), str(row * 4 + col),
                              fill=(20, 20, 20))
        figure = out_dir / "fig_result.png"
        image.save(str(figure), format="PNG")
        source = out_dir / "raw_overlap_result.png"
        shutil.copyfile(figure, source)
        (out_dir / "raw_ide_start.png").write_bytes(figure.read_bytes())
        (out_dir / "raw_app_result.png").write_bytes(figure.read_bytes())
        (out_dir / "raw_ide_final_exit.png").write_bytes(figure.read_bytes())
        overlap = {
            "ok": True, "auto_verified": True, "single_frame": True,
            "app_above_ide": True, "overlap_ratio": 1.0, "min_ratio": 0.5,
            "obstructions": ([{"title": "obstruction"}] if obstruction else []),
            "crop": [0, 0, width, height],
            "app_rect": app_rect, "ide_rect": [0, 0, width, height],
            "reason": "ok",
        }
        composite = {
            "path": str(figure), "sha256": _sha(figure),
            "width": width, "height": height, "layout": "ide_plus_gui",
            "composite": False, "single_frame": True,
            "overlap_confirmed": True, "auto_verified": True,
            "overlap": overlap, "crop": [0, 0, width, height],
            "source_frame": str(source),
            "source_frame_sha256": _sha(source),
            "shot": "result", "inputs": [
                {"role": "ide", "path": "raw_ide_start.png",
                 "label": "IDE 代码+运行面板（实拍）"},
                {"role": "app", "path": "raw_app_result.png",
                 "label": "真实 GUI 运行窗口（实拍）"}],
        }
        run = {
            "kind": "gui", "layout": "ide_plus_gui",
            "composites": [composite],
            "captures": [
                {"role": "ide", "path": "raw_ide_start.png"},
                {"role": "app", "path": "raw_app_result.png"},
                {"role": "ide", "path": "raw_ide_final_exit.png"},
            ],
            "states": [{"shot_name": "result"}],
        }
        return out_dir, run

    def test_auto_visual_check_passes_for_visible_overlap(self):
        out_dir, run = self._write_evidence()
        check = adapter.auto_visual_check(out_dir, run, "result")
        self.assertIs(check["ok"], True, check["errors"])
        self.assertIs(check["code_visible"], True)
        self.assertIs(check["gui_visible"], True)
        self.assertEqual(check["checks"]["final_exit_capture"],
                         "raw_ide_final_exit.png")

    def test_auto_visual_check_rejects_blank_app_region(self):
        out_dir, run = self._write_evidence(blank_app=True)
        check = adapter.auto_visual_check(out_dir, run, "result")
        self.assertIs(check["ok"], False)
        self.assertIs(check["gui_visible"], False)
        self.assertTrue(any("gui_visible" in e for e in check["errors"]))

    def test_auto_visual_check_rejects_obstruction_and_secondary_edit(self):
        out_dir, run = self._write_evidence(obstruction=True)
        check = adapter.auto_visual_check(out_dir, run, "result")
        self.assertIs(check["ok"], False)
        self.assertTrue(any("obstructions" in e for e in check["errors"]))
        run2_out, run2 = self._write_evidence()
        # Mutate the figure bytes after the manifest recorded its SHA.
        fig = run2_out / "fig_result.png"
        fig.write_bytes(fig.read_bytes() + b"tamper")
        check = adapter.auto_visual_check(run2_out, run2, "result")
        self.assertIs(check["ok"], False)
        self.assertTrue(any("SHA" in e or "source_frame" in e
                            for e in check["errors"]))

    def test_build_figures_crosschecks_run_composites(self):
        out_dir, run = self._write_evidence()
        (out_dir / "run.json").write_text(
            json.dumps(run, ensure_ascii=False), encoding="utf-8")
        figures = adapter.build_figures(out_dir, run, "1.")
        self.assertEqual(len(figures), 1)
        fig = figures[0]
        self.assertEqual(fig["path"], "fig_result.png")
        self.assertEqual(fig["sha256"], _sha(out_dir / "fig_result.png"))
        self.assertEqual(fig["slot"], "1.")
        self.assertIs(fig["single_frame"], True)
        self.assertIs(fig["composite"], False)
        self.assertIs(fig["overlap_confirmed"], True)
        self.assertIs(fig["auto_verified"], True)
        self.assertEqual(fig["source_frame"], "raw_overlap_result.png")
        self.assertIs(fig["overlap"]["app_above_ide"], True)
        self.assertEqual(fig["overlap"]["overlap_ratio"], 1.0)
        self.assertEqual(fig["overlap"]["obstructions"], [])

    # ---- real Win32 process exit observation ----------------------------
    @unittest.skipUnless(os.name == "nt", "Win32 process observation")
    def test_reads_real_process_exit_code(self):
        code = 7
        proc = subprocess.Popen(
            [sys.executable, "-c",
             "import time, sys; time.sleep(0.4); sys.exit(%d)" % code])
        handle = adapter._open_process(proc.pid)
        self.assertTrue(handle, "OpenProcess failed")
        try:
            exited, observed, _wait_rc = adapter._wait_and_exit_code(handle, 8000)
            self.assertTrue(exited)
            self.assertEqual(observed, code)
        finally:
            adapter._close_handle(handle)
            proc.wait(timeout=10)

    @unittest.skipUnless(os.name == "nt", "Win32 process observation")
    def test_zero_exit_is_observed_honestly(self):
        proc = subprocess.Popen(
            [sys.executable, "-c", "import time; time.sleep(0.2)"])
        handle = adapter._open_process(proc.pid)
        self.assertTrue(handle)
        try:
            exited, observed, _wait_rc = adapter._wait_and_exit_code(handle, 8000)
        finally:
            adapter._close_handle(handle)
            proc.wait(timeout=10)
        self.assertTrue(exited)
        self.assertEqual(observed, 0)


@unittest.skipUnless(os.environ.get("LAB_REPORT_RUN_LIVE_PYCHARM_TK") == "1",
                     "live PyCharm smoke: set LAB_REPORT_RUN_LIVE_PYCHARM_TK=1")
class PyCharmTkLiveSmokeTests(unittest.TestCase):
    """Opt-in real PyCharm + Tk smoke through the ticket-01 runner."""

    def setUp(self):
        self.tmp = ROOT / "tests" / "_pycharm_tk_live_tmp"
        shutil.rmtree(self.tmp, ignore_errors=True)
        self.tmp.mkdir(parents=True)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_live_demo_runs_to_gate_passing_single_frame_evidence(self):
        out_dir = self.tmp / "live"
        result = run_adapter(
            _descriptor(),
            _requirement(),
            {"project_dir": str(DEMO_DIR), "input_text": "3+5",
             "profile_settings": {"wait_app_timeout_s": 30.0,
                                  "launch_timeout_s": 150.0}},
            out_dir,
            timeout_s=600.0, verify_timeout_s=90.0, require_review=True)
        self.assertIs(result["ok"], True,
                      "%s | %s" % (result.get("error_code"),
                                   result.get("error")))
        run = _read_json(out_dir / "run.json")
        self.assertEqual(run["run"]["exit_code"], 0)
        self.assertIs(run["run"]["exit_code_observed"], True)
        self.assertEqual(run["run"]["exit_code_source"], "win32_process_exit")
        self.assertGreaterEqual(len(run["interactions"]), 4)
        self.assertTrue(all(i["pass"] for i in run["interactions"]))
        for comp in run["composites"]:
            self.assertIs(comp["single_frame"], True)
            self.assertIs(comp["composite"], False)
            self.assertIs(comp["overlap_confirmed"], True)
            self.assertIs(comp["overlap"]["auto_verified"], True)
            self.assertIs(comp["overlap"]["app_above_ide"], True)
            self.assertEqual(comp["overlap"]["obstructions"], [])
            self.assertEqual(comp["overlap"]["overlap_ratio"], 1.0)
            self.assertEqual(comp["sha256"], comp["source_frame_sha256"])
        self.assertIs(_read_json(out_dir / "verification.json")["ok"], True)
        primary = [c for c in run["composites"] if c["shot"] == "result"]
        self.assertEqual(len(primary), 1)
        self.assertTrue((out_dir / "fig_result.png").is_file())
        self.assertTrue((out_dir / "raw_ide_final_exit.png").is_file())


if __name__ == "__main__":
    unittest.main()
