# -*- coding: utf-8 -*-
"""Tests for the VS Code + Tk single-frame adapter (ticket 11).

The default suite never launches VS Code: it covers the adapter script
contract through the real ``run_adapter`` entry, structured failure paths
(including launch diagnostics and environment sanitizing), window selection,
VS Code product/version probing, default-build-task provisioning, the
automatic pixel review, a fixture that passes the existing ``verify.py
--require-review`` gate, and the real Win32 process-exit observation.

The live VS Code smoke is opt-in via ``LAB_REPORT_RUN_LIVE_VSCODE_TK=1`` and
is documented in ``adapters/vscode_tk/SMOKE.md``.  In the ticket-11 authoring
session that smoke could not run because the DSH tool shell is a Low-integrity
Electron-blocked session; the adapter therefore stays ``candidate``.
"""
import hashlib
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from core.screenshot_adapters import (  # noqa: E402
    build_adapter_request,
    run_adapter,
)

ADAPTER_DIR = ROOT / "adapters" / "vscode_tk"
ADAPTER_SCRIPT = ADAPTER_DIR / "adapter.py"
DEMO_DIR = ADAPTER_DIR / "demo" / "tk_calculator"
VERIFY_SCRIPT = (ROOT / "integrations" / "ide-run-capture" / "scripts"
                 / "verify.py")


def _load_adapter_module():
    spec = importlib.util.spec_from_file_location("vscode_tk_adapter_under_test",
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
        "adapter_id": "vscode.tk_single_frame_overlap",
        "adapter_kind": "script",
        "entry": "adapter.py",
        "adapter_dir": str(ADAPTER_DIR),
        "software_id": "vscode",
        "software_label": "VS Code",
        "scene": "tk_single_frame_overlap",
        "layout": "ide_plus_gui",
        "version": "0.1.0",
    }
    data.update(overrides)
    return data


def _requirement(**overrides):
    data = {
        "software_id": "vscode",
        "scene": "tk_single_frame_overlap",
        "layout": "ide_plus_gui",
        "part_id": "part_001",
        "slot": "1.",
        "description": "计算器 3+5=8",
    }
    data.update(overrides)
    return data


class VscodeTkAdapterContractTests(unittest.TestCase):
    """Contract + failure paths through the real ticket-01 runner (no VS Code)."""

    def setUp(self):
        self.tmp = ROOT / "tests" / "_vscode_tk_adapter_tmp"
        shutil.rmtree(self.tmp, ignore_errors=True)
        self.tmp.mkdir(parents=True)
        self.project = self.tmp / "project"
        self.project.mkdir()
        (self.project / "main.py").write_text(
            "print('adapter test project; never launched by the default suite')\n",
            encoding="utf-8")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _run(self, name, *, context=None, requirement=None, descriptor=None,
             **kwargs):
        out_dir = self.tmp / name
        result = run_adapter(
            _descriptor() if descriptor is None else descriptor,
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

    # ---- descriptor / metadata / memory entry ---------------------------
    def test_descriptor_demo_profile_and_memory_are_candidate(self):
        descriptor = _read_json(ADAPTER_DIR / "descriptor.json")
        self.assertEqual(descriptor["adapter_id"],
                         "vscode.tk_single_frame_overlap")
        self.assertEqual(descriptor["adapter_kind"], "script")
        self.assertEqual(descriptor["software_id"], "vscode")
        self.assertEqual(descriptor["software_label"], "VS Code")
        self.assertEqual(descriptor["scene"], "tk_single_frame_overlap")
        self.assertEqual(descriptor["layout"], "ide_plus_gui")
        self.assertEqual(descriptor["entry"], "adapter.py")
        self.assertEqual(descriptor["status"], "candidate")
        self.assertEqual(descriptor["version"], "0.1.0")
        self.assertTrue((ADAPTER_DIR / descriptor["entry"]).is_file())
        self.assertEqual((ROOT / descriptor["adapter_dir"]).resolve(),
                         ADAPTER_DIR.resolve())
        self.assertTrue((ADAPTER_DIR / "vscode_profile.json").is_file())
        self.assertTrue(descriptor["known_limitations"])
        self.assertIn("未完成", descriptor["known_limitations"][0])

        # The config/keybinding never claims verified before a real smoke.
        profile = _read_json(ADAPTER_DIR / "vscode_profile.json")
        self.assertIs(profile["verified"], False)
        self.assertEqual(profile["ide_kind"], "vscode")
        self.assertEqual(profile["run_hotkey"], ["ctrl", "shift", "b"])
        self.assertEqual(profile["layout"], "ide_plus_gui")

        # Candidate memory entry: relative to screenshot_memory/builtin,
        # status candidate, no reference samples without a real smoke.
        memory = _read_json(ADAPTER_DIR / "memory-entry.candidate.json")
        self.assertEqual(memory["adapter_id"],
                         "vscode.tk_single_frame_overlap")
        self.assertEqual(memory["software_id"], "vscode")
        self.assertEqual(memory["scene"], "tk_single_frame_overlap")
        self.assertEqual(memory["layout"], "ide_plus_gui")
        self.assertEqual(memory["status"], "candidate")
        self.assertIs(memory["verified"], False)
        self.assertIsNone(memory["verified_on"])
        self.assertFalse(memory["smoke_tested_on"]["verified"])
        self.assertIs(memory["smoke_tested_on"]["live_smoke_ran"], False)
        self.assertEqual(memory["reference_samples"], [])
        builtin_root = ROOT / "screenshot_memory" / "builtin"
        self.assertEqual((builtin_root / memory["adapter_dir"]).resolve(),
                         ADAPTER_DIR.resolve())
        self.assertTrue((ADAPTER_DIR / memory["entry"]).is_file())

        # Demo scene is self-consistent (title / app_titles / click labels).
        scene = _read_json(DEMO_DIR / "adapter_scene.json")
        layout = _read_json(DEMO_DIR / "ui_layout.json")
        self.assertTrue(scene["app_titles"])
        self.assertEqual(scene["app_titles"], ["VS Code Tk 计算器"])
        self.assertEqual(layout["title"], "VS Code Tk 计算器")
        labels = {b[0] for b in layout["buttons"]}
        for step in scene["interactions"]:
            for click in step.get("clicks") or []:
                self.assertIn(click, labels)
        self.assertEqual(scene["primary_shot"], "result")
        tasks = _read_json(DEMO_DIR / ".vscode" / "tasks.json")
        self.assertTrue(adapter.tasks_has_default_build(tasks))

    def test_blocked_acceptance_is_honest_no_fake_smoke(self):
        blocked = ADAPTER_DIR / "acceptance" / "blocked_2026-12-27"
        self.assertTrue(blocked.is_dir())
        self.assertTrue((blocked / "diagnostics.json").is_file())
        diag = _read_json(blocked / "diagnostics.json")
        self.assertIs(diag["smoke_completed"], False)
        self.assertIs(diag["verified"], False)
        result = _read_json(blocked / "launch_attempt" / "result.json")
        self.assertIs(result["ok"], False)
        self.assertEqual(result["error_code"], "ide_launch_blocked_electron")
        self.assertIs(result["evidence"]["run_json"], None)
        self.assertEqual(result["evidence"]["figures"], [])
        # No fabricated figure/verification exists for this adapter.
        self.assertEqual(list(ADAPTER_DIR.glob("acceptance/**/fig_*.png")), [])
        self.assertEqual(list(ADAPTER_DIR.glob("acceptance/**/run.json")), [])
        self.assertFalse((ADAPTER_DIR / "acceptance" /
                          "smoke_2026-12-27").exists())

    def test_build_request_is_pure_and_request_is_accepted(self):
        request = build_adapter_request(
            _descriptor(), _requirement(),
            {"project_dir": str(self.project), "input_text": "3+5"},
            self.tmp / "somewhere")
        self.assertEqual(request["adapter_id"],
                         "vscode.tk_single_frame_overlap")
        self.assertEqual(request["adapter_kind"], "script")
        self.assertIn("requirement", request)
        self.assertIn("context", request)
        self.assertEqual(request["out_dir"],
                         str((self.tmp / "somewhere").resolve()))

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
            "profile_settings": {"ide_exe": str(self.tmp / "no_vscode.exe")},
        }
        result, out_dir = self._run("no_ide", context=context)
        self._assert_structured_failure(result, "ide_not_found")
        self.assertIn("no_vscode.exe", result["error"])
        raw = _read_json(out_dir / "result.json")
        self.assertEqual(raw["error_code"], "ide_not_found")
        self.assertTrue(raw["next_actions"])

    def test_explicit_code_cmd_is_resolved_to_sibling_code_exe(self):
        fake = self.tmp / "Fake VS Code"
        (fake / "bin").mkdir(parents=True)
        (fake / "Code.exe").write_bytes(b"MZ")
        (fake / "bin" / "code.cmd").write_text("@echo off\n", encoding="utf-8")
        path, source = adapter.find_vscode_exe(
            {"ide_exe": str(fake / "bin" / "code.cmd")})
        self.assertEqual(path, (fake / "Code.exe").resolve())
        self.assertIn("resolved Code.exe", source)
        with self.assertRaises(adapter.AdapterError) as ctx:
            adapter.find_vscode_exe(
                {"ide_exe": str(self.tmp / "missing" / "code.cmd")})
        self.assertEqual(ctx.exception.error_code, "ide_not_found")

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
            requirement=_requirement(software_id="pycharm"),
            context={"project_dir": str(self.project)})
        self._assert_structured_failure(result, "requirement_mismatch",
                                        expect_adapter_timings=False)

    def test_direct_invocation_rejects_wrong_identity(self):
        out_dir = self.tmp / "direct_identity"
        out_dir.mkdir()
        request = {
            "schema_version": 1, "request_id": "x",
            "adapter_id": "vscode.tk_single_frame_overlap",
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
            timeout=90)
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
            timeout=90)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        payload = _read_json(out_dir / "result.json")
        self.assertIs(payload["ok"], False)
        self.assertEqual(payload["error_code"], "invalid_request")

    def test_reuse_without_window_is_structured_ide_window_missing(self):
        project = self.tmp / "vscode_tk_no_window_project"
        shutil.copytree(DEMO_DIR, project)
        context = {
            "project_dir": str(project),
            "profile_settings": {
                "launch_mode": "reuse",
                "manage_tasks_json": False,
                "python_executable": sys.executable,
            },
        }
        result, out_dir = self._run("reuse_missing", context=context)
        self._assert_structured_failure(result, "ide_window_missing")
        self.assertIn("launch_mode=reuse", result["error"])
        actions = {a["action"] for a in result["next_actions"]}
        self.assertIn("open_ide_project", actions)

    def test_unexpected_launcher_failure_is_structured_and_diagnosed(self):
        where = Path(os.environ.get("SystemRoot", r"C:\Windows")) / \
            "System32" / "where.exe"
        if not where.is_file():
            self.skipTest("where.exe unavailable; launcher-failure path needs a stub")
        project = self.tmp / "launch_failure_project"
        shutil.copytree(DEMO_DIR, project)
        out_dir = self.tmp / "launch_failure"
        result = run_adapter(
            _descriptor(), _requirement(),
            {"project_dir": str(project),
             "profile_settings": {
                 "ide_exe": str(where),
                 "launch_timeout_s": 2.0,
                 "wait_app_timeout_s": 2.0,
                 "isolated_profile_root": str(self.tmp / "profile"),
             }},
            out_dir, timeout_s=90.0)
        self.assertIs(result["ok"], False)
        self.assertIn(result["error_code"],
                      ("ide_launch_failed", "ide_window_missing"))
        self.assertTrue(result["next_actions"])
        raw = _read_json(out_dir / "result.json")
        diag = raw["details"]["launch_diagnostics"]
        self.assertEqual(diag["exe"], str(where))
        self.assertFalse(diag["window_found"])
        self.assertIn("integrity", diag)
        self.assertIn("env_removed", diag)
        self.assertTrue((out_dir / "_vscode_launch_stderr.log").is_file())
        log = _read_json(out_dir / "adapter_log.json")
        self.assertIn("launch_command", log)
        self.assertIn("launch_diagnostics", log)
        # The Electron pollution must be stripped for the child process.
        if any(k.upper() == "ELECTRON_RUN_AS_NODE" for k in os.environ):
            self.assertIn("ELECTRON_RUN_AS_NODE", log["env_removed"])


class VscodeTkAdapterHelperTests(unittest.TestCase):
    @unittest.skipUnless(sys.platform == "win32", "Windows shared capture")
    def test_capture_script_uses_shared_bbox_for_vscode_raw_window(self):
        from tempfile import TemporaryDirectory
        from types import SimpleNamespace
        from unittest.mock import patch

        # VS Code invokes this shared script with the capture bridge, not its
        # own raw-window pixel implementation.
        spec = importlib.util.spec_from_file_location(
            "vscode_shared_capture", VERIFY_SCRIPT.with_name("run_and_capture.py"))
        script = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(script)
        self.assertIs(script.win_ui, adapter.win_ui)
        self.assertIs(adapter._call_script, adapter._pc._call_script)

        frame = bytes((16, 32, 64, 0)) * 12
        backend = sys.modules["win_capture"]

        def save_png(_data, _w, _h, path):
            return Path(path).write_bytes(b"mock capture")

        with TemporaryDirectory() as tmp, \
                patch.object(backend, "grab_window", return_value=frame), \
                patch.object(backend, "save_png", side_effect=save_png), \
                patch.object(script.win_ui, "_window_rect", return_value=(0, 0, 4, 3)), \
                patch.object(script.win_ui, "get_dpi_for_window", return_value=144), \
                patch.object(script.win_ui, "_user32", return_value=SimpleNamespace()), \
                patch.object(script.win_ui, "_content_bbox_bgra",
                             wraps=script.win_ui._content_bbox_bgra) as bbox:
            result = script._capture("app", 101, Path(tmp), "vscode")
        bbox.assert_called_once_with(frame, 4, 3)
        self.assertEqual(result["content_bbox"], [0, 0, 4, 3])
        self.assertEqual(result["method"], "printwindow")

    """Pure resolution/geometry/probe/diagnostics/auto-review helpers."""

    def setUp(self):
        self.tmp = ROOT / "tests" / "_vscode_tk_helper_tmp"
        shutil.rmtree(self.tmp, ignore_errors=True)
        self.tmp.mkdir(parents=True)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    # ---- settings / steps ------------------------------------------------
    def test_settings_merge_precedence_and_overlap(self):
        scene = {"settings": {"wait_app_timeout_s": 7,
                              "overlap": {"min_ratio": 0.6}}}
        context = {"profile_settings": {"wait_app_timeout_s": 9,
                                        "overlap": {"margin": 10},
                                        "launch_timeout_s": 33},
                   "ide_exe": "X:/Code.exe"}
        settings = adapter.resolve_settings(context, scene)
        self.assertEqual(settings["wait_app_timeout_s"], 9)
        self.assertEqual(settings["launch_timeout_s"], 33)
        self.assertEqual(settings["ide_exe"], "X:/Code.exe")
        self.assertEqual(settings["overlap"]["min_ratio"], 0.6)
        self.assertEqual(settings["overlap"]["margin"], 10)
        self.assertEqual(settings["overlap"]["placement"], "auto")
        self.assertEqual(settings["run_hotkey"], ["ctrl", "shift", "b"])
        self.assertEqual(settings["launch_mode"], "auto")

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
        self.assertEqual(ctx.exception.error_code,
                         "interaction_target_not_found")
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
        window_rect = [180, 105, 1044, 944]     # 864 x 839
        client_area = (192, 152, 840, 780)      # client origin + size
        button_map = adapter.button_map_from_layout(layout, window_rect,
                                                    client_area)
        self.assertEqual(set(button_map), {b[0] for b in layout["buttons"]})
        grid = layout["grid"]
        expected_x = 192 + (grid["left"] + 2 * grid["col_step"]
                            + grid["width"] / 2.0) * 840 - 180
        expected_y = 152 + (grid["top"] + 2 * grid["row_step"]
                            + grid["height"] / 2.0) * 780 - 105
        self.assertEqual(button_map["3"],
                         [int(round(expected_x)), int(round(expected_y))])
        for dx, dy in button_map.values():
            self.assertGreater(dx, 0)
            self.assertGreater(dy, 0)
        roi = adapter.display_roi_from_layout(layout, window_rect, client_area)
        self.assertEqual(len(roi), 4)
        self.assertGreater(roi[2], 600)
        self.assertGreater(roi[3], 80)

    # ---- VS Code product/version probe ----------------------------------
    def test_read_vscode_info_versioned_layout(self):
        install = self.tmp / "Microsoft VS Code"
        version_dir = install / "4fe60c8b1c"
        (version_dir / "resources" / "app").mkdir(parents=True)
        exe = install / "Code.exe"
        exe.write_bytes(b"MZ")
        (version_dir / "resources" / "app" / "product.json").write_text(
            json.dumps({"nameLong": "Visual Studio Code",
                        "version": "1.127.0",
                        "commit": "4fe60c8b1cdac1c4c174f2fb180d0d758272d713",
                        "date": "2026-06-30T10:52:33+02:00"}),
            encoding="utf-8")
        info = adapter.read_vscode_info(exe)
        self.assertTrue(info["exists"])
        self.assertEqual(info["version"], "1.127.0")
        self.assertEqual(info["layout_type"], "versioned")
        self.assertEqual(info["product"], "Visual Studio Code")
        self.assertEqual(adapter.software_version_label(info),
                         "1.127.0 (4fe60c8b1c)")
        missing = adapter.read_vscode_info(self.tmp / "nope.exe")
        self.assertIsNone(adapter.software_version_label(missing))

    def test_read_vscode_info_flat_layout(self):
        install = self.tmp / "flat-vscode"
        (install / "resources" / "app").mkdir(parents=True)
        exe = install / "Code.exe"
        exe.write_bytes(b"MZ")
        (install / "resources" / "app" / "product.json").write_text(
            json.dumps({"nameLong": "Visual Studio Code", "version": "1.99.0",
                        "commit": "abcdef1234567890"}), encoding="utf-8")
        info = adapter.read_vscode_info(exe)
        self.assertEqual(info["version"], "1.99.0")
        self.assertEqual(info["layout_type"], "flat")
        self.assertEqual(info["product"], "Visual Studio Code")

    # ---- environment sanitizing / integrity / launch classification -----
    def test_sanitize_launch_env_strips_electron_pollutants_only(self):
        base = {"ELECTRON_RUN_AS_NODE": "1", "ELECTRON_NO_ASAR": "1",
                "VSCODE_DEV": "1", "PATH": "C:/x", "TEMP": "C:/tmp",
                "USERPROFILE": "C:/Users/x"}
        clean, removed = adapter.sanitize_launch_env(base)
        self.assertEqual(removed, ["ELECTRON_NO_ASAR", "ELECTRON_RUN_AS_NODE",
                                   "VSCODE_DEV"])
        for key in ("ELECTRON_RUN_AS_NODE", "ELECTRON_NO_ASAR", "VSCODE_DEV"):
            self.assertNotIn(key, clean)
        self.assertEqual(clean["PATH"], "C:/x")
        self.assertEqual(clean["USERPROFILE"], "C:/Users/x")
        # Pure: the input mapping is not mutated.
        self.assertEqual(base["ELECTRON_RUN_AS_NODE"], "1")
        # A clean env passes through unchanged.
        clean2, removed2 = adapter.sanitize_launch_env({"PATH": "C:/x"})
        self.assertEqual(removed2, [])
        self.assertEqual(clean2, {"PATH": "C:/x"})

    def test_current_integrity_level_is_known_label(self):
        level = adapter.current_integrity_level()
        self.assertIn(level, ("untrusted", "low", "medium", "high", "system",
                              "unknown"))
        if os.name == "nt":
            self.assertNotEqual(level, "unknown")

    def test_classify_launch_failure_low_integrity_is_not_ide_not_found(self):
        code, message, actions, details = adapter.classify_launch_failure({
            "exit_code": 2147483651, "stderr_tail": "",
            "integrity": "low", "env_removed": ["ELECTRON_RUN_AS_NODE"],
            "process_alive": False, "window_found": False,
            "exe": "D:/x/Code.exe", "timeout_s": 25,
        })
        self.assertEqual(code, "ide_launch_blocked_electron")
        self.assertNotEqual(code, "ide_not_found")
        self.assertIn("0x80000003", message)
        self.assertIn("low", message)
        self.assertIn("不是 VS Code 未安装", message)
        action_names = {a["action"] for a in actions}
        self.assertIn("run_in_normal_desktop_session", action_names)
        self.assertIn("reuse_existing_window", action_names)
        self.assertIn("do_not_bypass_sandbox", action_names)
        self.assertEqual(details["launch_diagnostics"]["integrity"], "low")

    def test_classify_launch_failure_mojo_named_pipe_denied(self):
        stderr = (
            "[44944:1227/135359.684:ERROR:third_party\\crashpad\\crashpad\\client"
            "\\crashpad_client_win.cc:421] OpenProcess: 拒绝访问。 (0x5)\n"
            "[44944:1227/135359.786:FATAL:mojo\\public\\cpp\\platform\\"
            "platform_channel.cc:108] Check failed: . : 拒绝访问。 (0x5)\n")
        code, message, actions, _details = adapter.classify_launch_failure({
            "exit_code": 4294930433, "stderr_tail": stderr,
            "integrity": "low", "process_alive": False,
            "window_found": False, "exe": "D:/x/Code.exe",
        })
        self.assertEqual(code, "ide_launch_blocked_electron")
        self.assertIn("Mojo", message)
        self.assertIn("不是 VS Code 未安装", message)
        self.assertTrue(actions)

    def test_classify_launch_failure_generic_and_window_missing(self):
        code, message, actions, _details = adapter.classify_launch_failure({
            "exit_code": 3, "stderr_tail": "boom", "integrity": "medium",
            "process_alive": False, "window_found": False,
        })
        self.assertEqual(code, "ide_launch_failed")
        self.assertIn("boom", message)
        self.assertTrue(actions)

        code, message, _actions, _details = adapter.classify_launch_failure({
            "exit_code": None, "stderr_tail": "", "integrity": "medium",
            "process_alive": True, "window_found": False,
            "timeout_s": 25, "pid": 1234,
        })
        self.assertEqual(code, "ide_window_missing")
        self.assertIn("25", message)

    # ---- window matching -------------------------------------------------
    def test_select_vscode_window_prefers_project_file_and_rejects_other_apps(self):
        windows = [
            {"hwnd": 1, "title": "tk_calculator - Visual Studio Code",
             "class_name": "Chrome_WidgetWin_1", "pid": 10,
             "rect": [0, 0, 1600, 1000], "process_image": "Code.exe"},
            {"hwnd": 2, "title": "main.py - tk_calculator - Visual Studio Code",
             "class_name": "Chrome_WidgetWin_1", "pid": 11,
             "rect": [100, 100, 1800, 1100], "process_image": "Code.exe"},
            {"hwnd": 3, "title": "tk_calculator notes - Notepad",
             "class_name": "Notepad", "pid": 12,
             "rect": [0, 0, 1600, 1000], "process_image": "notepad.exe"},
            {"hwnd": 4, "title": "tk_calculator - Google Chrome",
             "class_name": "Chrome_WidgetWin_1", "pid": 13,
             "rect": [0, 0, 1600, 1000], "process_image": "chrome.exe"},
            {"hwnd": 5, "title": "main.py - tk_calculator - Visual Studio Code",
             "class_name": "Chrome_WidgetWin_1", "pid": 14,
             "rect": [0, 0, 300, 200], "process_image": "Code.exe"},
            {"hwnd": 6, "title": "other_project - Visual Studio Code",
             "class_name": "Chrome_WidgetWin_1", "pid": 15,
             "rect": [0, 0, 1600, 1000], "process_image": "Code.exe"},
            {"hwnd": 7, "title": "tk_calculator - Visual Studio Code",
             "class_name": "Chrome_WidgetWin_1", "pid": 16,
             "rect": [0, 0, 1600, 1000], "process_image": "evil.exe"},
        ]
        picked = adapter.select_vscode_window(windows, "tk_calculator",
                                              file_name="main.py")
        self.assertEqual(picked["hwnd"], 2)
        self.assertTrue(picked["_matched_file"])
        # require_file filters out the project-only window.
        only_project = [w for w in windows if w["hwnd"] in (1, 3, 4, 5, 6, 7)]
        self.assertIsNone(adapter.select_vscode_window(
            only_project, "tk_calculator", file_name="main.py",
            require_file=True))
        # Type classification when the process image is unknown: Chromium class
        # is accepted, a Classic Notepad window is not.
        no_image = [
            {"hwnd": 20, "title": "tk_calculator - Notepad",
             "class_name": "Notepad", "pid": 20,
             "rect": [0, 0, 1600, 1000]},
            {"hwnd": 21, "title": "tk_calculator - Visual Studio Code",
             "class_name": "Chrome_WidgetWin_1", "pid": 21,
             "rect": [0, 0, 1600, 1000]},
        ]
        self.assertEqual(adapter.select_vscode_window(
            no_image, "tk_calculator")["hwnd"], 21)
        self.assertIsNone(adapter.select_vscode_window(
            no_image[:1], "tk_calculator"))
        # Title hints can override a customized window.title.
        custom = [{"hwnd": 30, "title": "My Lab - VS Code",
                   "class_name": "Chrome_WidgetWin_1", "pid": 30,
                   "rect": [0, 0, 1600, 1000],
                   "process_image": "Code.exe"}]
        self.assertEqual(adapter.select_vscode_window(
            custom, "tk_calculator", title_hints=["My Lab"])["hwnd"], 30)

    # ---- default build task provisioning --------------------------------
    def _tasks_run(self, project, settings):
        out_dir = self.tmp / "tasks_out"
        out_dir.mkdir(exist_ok=True)
        run = adapter.AdapterRun({"requirement": {}, "context": {}}, out_dir)
        run.project_dir = project
        run.entry_rel = "main.py"
        run.context = {}
        run.settings = adapter.resolve_settings(settings, {})
        run._resolve_python_and_tasks()
        return run

    def test_managed_tasks_json_is_written_then_restored(self):
        project = self.tmp / "tasks_project"
        shutil.copytree(DEMO_DIR, project)
        tasks_path = project / ".vscode" / "tasks.json"
        baseline = tasks_path.read_bytes()
        run = self._tasks_run(project, {})
        try:
            payload = _read_json(tasks_path)
            self.assertTrue(adapter.tasks_has_default_build(payload))
            task = payload["tasks"][0]
            self.assertEqual(task["command"], sys.executable)
            self.assertEqual(task["args"], [str(project / "main.py")])
            self.assertIs(run._tasks_managed, True)
            self.assertEqual(run.log["tasks_json"]["managed"], True)
        finally:
            run._restore_tasks_json()
        self.assertIs(run.tasks_restored, True)
        self.assertEqual(tasks_path.read_bytes(), baseline)

    def test_managed_tasks_json_removes_file_it_created(self):
        project = self.tmp / "tasks_project_new"
        shutil.copytree(DEMO_DIR, project)
        tasks_path = project / ".vscode" / "tasks.json"
        tasks_path.unlink()
        tasks_path.parent.rmdir()
        run = self._tasks_run(project, {})
        self.assertTrue(tasks_path.is_file())
        run._restore_tasks_json()
        self.assertIs(run.tasks_restored, True)
        self.assertFalse(tasks_path.exists())
        self.assertFalse(tasks_path.parent.exists())

    def test_unmanaged_tasks_json_must_have_default_build_task(self):
        project = self.tmp / "tasks_project_unmanaged"
        shutil.copytree(DEMO_DIR, project)
        tasks_path = project / ".vscode" / "tasks.json"
        tasks_path.write_text(json.dumps({
            "version": "2.0.0",
            "tasks": [{"label": "not-default", "type": "process",
                       "command": "python", "args": ["main.py"]}]}),
            encoding="utf-8")
        with self.assertRaises(adapter.AdapterError) as ctx:
            self._tasks_run(project, {"manage_tasks_json": False})
        self.assertEqual(ctx.exception.error_code, "tasks_config_missing")
        self.assertTrue(ctx.exception.next_actions)
        # With manage_tasks_json=true the adapter writes a valid default task.
        run = self._tasks_run(project, {"manage_tasks_json": True})
        try:
            self.assertTrue(adapter.tasks_has_default_build(_read_json(tasks_path)))
        finally:
            run._restore_tasks_json()

    def test_tasks_payload_and_default_build_detection(self):
        payload = adapter.build_tasks_payload(
            "tk run", r"C:\py\python.exe", r"C:\proj\main.py", r"C:\proj")
        self.assertEqual(payload["version"], "2.0.0")
        task = payload["tasks"][0]
        self.assertEqual(task["type"], "process")
        self.assertEqual(task["command"], r"C:\py\python.exe")
        self.assertEqual(task["args"], [r"C:\proj\main.py"])
        self.assertEqual(task["options"]["cwd"], r"C:\proj")
        self.assertEqual(task["group"], {"kind": "build", "isDefault": True})
        self.assertTrue(adapter.tasks_has_default_build(payload))
        self.assertTrue(adapter.tasks_has_default_build(
            _read_json(DEMO_DIR / ".vscode" / "tasks.json")))
        self.assertFalse(adapter.tasks_has_default_build(
            {"tasks": [{"label": "x", "group": "build"}]}))
        self.assertFalse(adapter.tasks_has_default_build(
            {"tasks": [{"label": "x", "group": {"kind": "test",
                                                "isDefault": True}}]}))
        self.assertFalse(adapter.tasks_has_default_build({"tasks": []}))
        self.assertFalse(adapter.tasks_has_default_build(None))

    def test_resolve_python_executable_probes_tk(self):
        try:
            import tkinter  # noqa: F401
        except Exception:
            self.skipTest("tkinter unavailable in this interpreter")
        info = adapter.resolve_python_executable({}, {})
        self.assertEqual(Path(info["executable"]).resolve(),
                         Path(sys.executable).resolve())
        self.assertEqual(info["source"], "adapter_interpreter")
        self.assertTrue(info["version"])
        self.assertTrue(info["tk"])
        with self.assertRaises(adapter.AdapterError) as ctx:
            adapter.resolve_python_executable(
                {"python_executable": str(self.tmp / "nope" / "python.exe")}, {})
        self.assertEqual(ctx.exception.error_code, "python_runtime_missing")

    # ---- capture failure mapping ----------------------------------------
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
        self.assertTrue(any("tasks" in a["hint"] for a in actions))

        other = {"returncode": 2, "timed_out": False, "stderr": "boom",
                 "data": None}
        code, _message, _actions, _details = adapter.classify_capture_failure(
            other, self.tmp, "start")
        self.assertEqual(code, "run_failed")

    # ---- automatic pixel review + single-frame evidence fixture ----------
    def _write_evidence(self, *, blank_app=False, obstruction=False,
                        composite_override=None):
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
        for i in range(22):  # fake IDE code lines / terminal output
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
        rng = np.random.default_rng(11)
        noise = rng.integers(0, 10, size=(height, width, 1), dtype=np.uint8)
        array2 = np.clip(np.asarray(image, dtype=np.int16) + noise, 0, 255)
        image = Image.fromarray(array2.astype(np.uint8))
        figure = out_dir / "fig_result.png"
        image.save(str(figure), format="PNG")
        source = out_dir / "raw_overlap_result.png"
        shutil.copyfile(figure, source)
        # Distinct raw IDE/app captures (verify rejects identical raw SHA).
        ide_img = image.copy()
        ImageDraw.Draw(ide_img).rectangle([0, 0, 640, 10], fill=(10, 10, 10))
        ide_img.save(str(out_dir / "raw_ide_start.png"), format="PNG")
        app_region = image.crop((150, 50, 470, 370))
        app_region.save(str(out_dir / "raw_app_result.png"), format="PNG")
        final_img = ide_img.copy()
        ImageDraw.Draw(final_img).rectangle([0, 380, 640, 400],
                                            fill=(20, 200, 90))
        final_img.save(str(out_dir / "raw_ide_final_exit.png"), format="PNG")
        # Also a separate source file to hash into the manifest.
        source_py = out_dir / "main.py"
        source_py.write_text("print('fixture')\n", encoding="utf-8")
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
            "shot": "result",
            "inputs": [
                {"role": "ide", "path": "raw_ide_start.png",
                 "sha256": _sha(out_dir / "raw_ide_start.png"),
                 "label": "IDE 代码+终端（实拍）"},
                {"role": "app", "path": "raw_app_result.png",
                 "sha256": _sha(out_dir / "raw_app_result.png"),
                 "label": "真实 GUI 运行窗口（实拍）"}],
        }
        if composite_override:
            composite.update(composite_override)
        run = {
            "schema_version": 1, "kind": "gui", "layout": "ide_plus_gui",
            "run_id": "fixture-run", "shot_name": "result",
            "composites": [composite],
            "captures": [
                {"role": "ide", "path": "raw_ide_start.png",
                 "sha256": _sha(out_dir / "raw_ide_start.png")},
                {"role": "app", "path": "raw_app_result.png",
                 "sha256": _sha(out_dir / "raw_app_result.png")},
                {"role": "ide", "path": "raw_ide_final_exit.png",
                 "sha256": _sha(out_dir / "raw_ide_final_exit.png")},
            ],
            "states": [{"shot_name": "result", "captures": [
                {"role": "app", "path": "raw_app_result.png"}]}],
            "run": {"started_at": "2026-12-27T13:00:00+08:00",
                    "exit_code": 0, "exit_code_observed": True,
                    "exit_code_source": "win32_process_exit"},
            "cleanup": {"temp_files_removed": True,
                        "user_files_restored": True},
            "source_files": [{"path": str(source_py),
                              "sha256": _sha(source_py)}],
            "interactions": [{
                "step": "点击 =", "shot": "result", "actual": "画面变化",
                "pass": True, "evidence": "raw_app_result.png"}],
            "visual_review": {
                "reviewed": True, "code_visible": True, "gui_visible": True,
                "overlap_confirmed": True, "review_type": "automatic_pixel_check",
                "reviewer": "fixture"},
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

    def test_auto_visual_check_rejects_obstruction_and_tamper(self):
        out_dir, run = self._write_evidence(obstruction=True)
        check = adapter.auto_visual_check(out_dir, run, "result")
        self.assertIs(check["ok"], False)
        self.assertTrue(any("obstructions" in e for e in check["errors"]))
        out2, run2 = self._write_evidence()
        fig = out2 / "fig_result.png"
        fig.write_bytes(fig.read_bytes() + b"tamper")
        check = adapter.auto_visual_check(out2, run2, "result")
        self.assertIs(check["ok"], False)
        self.assertTrue(any("SHA" in e or "source_frame" in e
                            for e in check["errors"]))

    def test_build_figures_crosschecks_single_frame_structure(self):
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
        self.assertEqual(fig["source_frame_sha256"], fig["sha256"])
        self.assertIs(fig["overlap"]["app_above_ide"], True)
        self.assertEqual(fig["overlap"]["overlap_ratio"], 1.0)
        self.assertEqual(fig["overlap"]["obstructions"], [])

    def _run_verify(self, out_dir, run, name="run.json"):
        path = out_dir / name
        path.write_text(json.dumps(run, ensure_ascii=False), encoding="utf-8")
        out = out_dir / ("verification_%s.json" % name)
        proc = subprocess.run(
            [sys.executable, str(VERIFY_SCRIPT), "--manifest", str(path),
             "--out", str(out), "--require-review"],
            capture_output=True, text=True, encoding="utf-8",
            errors="replace", timeout=90)
        return proc, _read_json(out) if out.is_file() else None

    def test_single_frame_fixture_passes_existing_verify_require_review(self):
        out_dir, run = self._write_evidence()
        self.assertIs(adapter.auto_visual_check(out_dir, run, "result")["ok"],
                      True)
        proc, report = self._run_verify(out_dir, run)
        self.assertEqual(proc.returncode, 0, proc.stderr or proc.stdout)
        self.assertIs(report["ok"], True, report.get("errors"))
        self.assertIs(report["checks"]["overlap_single_frame_confirmed"], True)
        self.assertIs(report["checks"]["exit_code_zero_and_observed"], True)
        self.assertIs(report["checks"]["gui_interactions_verified"], True)
        self.assertIs(report["checks"]["cleanup_acknowledged"], True)

    def test_horizontal_composite_fixture_is_rejected_by_verify(self):
        out_dir, run = self._write_evidence(
            composite_override={"single_frame": False, "composite": True})
        proc, report = self._run_verify(out_dir, run)
        self.assertNotEqual(proc.returncode, 0)
        self.assertIs(report["ok"], False)
        self.assertTrue(any("横向拼接" in e or "single_frame" in e
                            for e in report["errors"]), report["errors"])

    # ---- Win32 process exit observation ---------------------------------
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


@unittest.skipUnless(os.environ.get("LAB_REPORT_RUN_LIVE_VSCODE_TK") == "1",
                     "live VS Code smoke: set LAB_REPORT_RUN_LIVE_VSCODE_TK=1 "
                     "in a normal Medium-integrity desktop session")
class VscodeTkLiveSmokeTests(unittest.TestCase):
    """Opt-in real VS Code + Tk smoke through the ticket-01 runner.

    Not run (and not claimed) in the ticket-11 authoring session: the DSH tool
    shell was Low integrity and Electron could not start.  See SMOKE.md.
    """

    def setUp(self):
        self.tmp = ROOT / "tests" / "_vscode_tk_live_tmp"
        shutil.rmtree(self.tmp, ignore_errors=True)
        self.tmp.mkdir(parents=True)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_live_demo_runs_to_gate_passing_single_frame_evidence(self):
        out_dir = self.tmp / "live"
        tasks_path = DEMO_DIR / ".vscode" / "tasks.json"
        baseline = tasks_path.read_bytes()
        result = run_adapter(
            _descriptor(), _requirement(),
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
        self.assertEqual(run["run"]["run_method"], "vscode_default_build_task")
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
        # The managed .vscode/tasks.json is restored after the run.
        self.assertEqual(tasks_path.read_bytes(), baseline)


if __name__ == "__main__":
    unittest.main()
