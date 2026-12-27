# -*- coding: utf-8 -*-
"""Unified screenshot adapter entry tests (ticket 01).

Covers the public ``run_adapter`` entry, the request contract, script fixture
success/failure modes, timeout/non-zero/malformed output, stale-output
protection and the existing verify + bundle/evidence gates.  No real IDE, no
real desktop/CUA and no real screenshot are involved.
"""
import hashlib
import json
import shutil
import subprocess
import sys
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from core.image_embed import png_size  # noqa: E402
from core.screenshot_adapters import (  # noqa: E402
    REQUEST_FILENAME,
    AdapterContractError,
    build_adapter_request,
    run_adapter,
)

FIXTURE_DIR = ROOT / "tests" / "fixtures" / "screenshot_adapters"
FIXTURE_ADAPTER = FIXTURE_DIR / "fixture_adapter.py"
VERIFY_SCRIPT = (ROOT / "integrations" / "ide-run-capture" / "scripts"
                 / "verify.py")
BUNDLE_SCRIPT = (ROOT / "integrations" / "ide-run-capture" / "scripts"
                 / "bundle_evidence.py")


def _sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def _read_json(path):
    return json.loads(Path(path).read_text(encoding="utf-8-sig"))


def _dir_snapshot(path):
    path = Path(path)
    snapshot = {}
    for item in sorted(path.rglob("*")):
        rel = item.relative_to(path).as_posix()
        snapshot[rel] = "dir" if item.is_dir() else _sha(item)
    return snapshot


class ScreenshotAdapterTests(unittest.TestCase):
    def setUp(self):
        self.tmp = ROOT / "tests" / "_screenshot_adapters_tmp"
        shutil.rmtree(self.tmp, ignore_errors=True)
        self.tmp.mkdir(parents=True)
        self.project = self.tmp / "project"
        self.project.mkdir()
        (self.project / "demo.py").write_text(
            "print('fixture project file; the adapter must not touch it')\n",
            encoding="utf-8")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    # ---- helpers ---------------------------------------------------------
    def _adapter(self, **overrides):
        data = {
            "adapter_id": "fixture.ide_plus_gui_calc",
            "adapter_kind": "script",
            "entry": str(FIXTURE_ADAPTER),
            "software_id": "fixture_ide",
            "software_label": "Fixture IDE",
            "scene": "fixture_calc_overlap",
            "layout": "ide_plus_gui",
            "version": "1.0.0",
        }
        data.update(overrides)
        return data

    def _requirement(self, **overrides):
        data = {
            "software_id": "fixture_ide",
            "scene": "fixture_calc_overlap",
            "layout": "ide_plus_gui",
            "part_id": "part_001",
            "slot": "1.",
            "description": "计算器 3+5=8",
        }
        data.update(overrides)
        return data

    def _context(self, **overrides):
        data = {
            "project_dir": str(self.project),
            "source_files": [str(self.project / "demo.py")],
            "input_text": "3+5",
            "interaction_steps": ["输入 3 + 5", "按 ="],
            "profile_settings": {"fixture": True},
        }
        data.update(overrides)
        return data

    def _run(self, name, *, adapter=None, requirement=None, context=None,
             **kwargs):
        out_dir = self.tmp / name
        result = run_adapter(
            self._adapter() if adapter is None else adapter,
            self._requirement() if requirement is None else requirement,
            self._context() if context is None else context,
            out_dir,
            **kwargs)
        return result, out_dir

    def _assert_failure(self, result, error_code):
        self.assertIs(result["ok"], False)
        self.assertEqual(result["status"], "failed")
        self.assertEqual(result["error_code"], error_code)
        self.assertIsInstance(result["error"], str)
        self.assertTrue(result["error"].strip())
        self.assertIsInstance(result["next_actions"], list)
        self.assertTrue(result["next_actions"], result)
        for action in result["next_actions"]:
            self.assertIsInstance(action, dict)
            self.assertTrue(action.get("action"))
            self.assertTrue(action.get("hint"))
        for key in ("ok", "status", "error", "error_code", "next_actions",
                    "evidence", "adapter_id", "software_id", "scene",
                    "timings"):
            self.assertIn(key, result)
        self.assertIn("total_ms", result["timings"])
        self.assertIn("adapter_ms", result["timings"]["stages"])

    def _snapshot_outside(self, out_dir):
        """Hash files under self.tmp that are NOT inside out_dir."""
        out_dir = Path(out_dir).resolve()
        snapshot = {}
        for item in sorted(self.tmp.rglob("*")):
            if not item.is_file():
                continue
            try:
                item.resolve().relative_to(out_dir)
            except ValueError:
                pass
            else:
                continue
            snapshot[item.relative_to(self.tmp).as_posix()] = _sha(item)
        return snapshot

    # ---- pure request building ------------------------------------------
    def test_build_adapter_request_is_pure_and_out_dir_authoritative(self):
        adapter = self._adapter()
        requirement = self._requirement(fixture_mode="success")
        context = self._context()
        context["output_dir"] = str(self.tmp / "somewhere_else")
        requirement_before = json.loads(json.dumps(requirement))
        context_before = json.loads(json.dumps(context))
        out_dir = self.tmp / "request_pure" / "nested"

        request = build_adapter_request(adapter, requirement, context,
                                        out_dir)

        self.assertFalse(out_dir.exists(), "pure builder must not create dirs")
        self.assertEqual(request["schema_version"], 1)
        self.assertEqual(request["adapter_id"], adapter["adapter_id"])
        self.assertEqual(request["adapter_kind"], "script")
        self.assertTrue(request["request_id"])
        self.assertEqual(request["out_dir"], str(out_dir.resolve()))
        self.assertEqual(request["requirement"], requirement)
        self.assertEqual(request["context"]["output_dir"],
                         str(out_dir.resolve()))
        self.assertEqual(request["context"]["project_dir"],
                         str(self.project))
        self.assertEqual(request["context"]["input_text"], "3+5")
        # Inputs are not mutated; request owns deep copies.
        self.assertEqual(requirement, requirement_before)
        self.assertEqual(context, context_before)
        request["requirement"]["slot"] = "9."
        request["context"]["project_dir"] = "changed"
        self.assertEqual(requirement["slot"], "1.")
        self.assertEqual(context["project_dir"], str(self.project))
        # A fresh request gets a fresh id; adapter identity fills gaps.
        again = build_adapter_request(adapter, requirement, context, out_dir)
        self.assertNotEqual(again["request_id"], request["request_id"])
        partial = {"slot": "2.", "description": "x"}
        filled = build_adapter_request(adapter, partial, None, out_dir)
        self.assertEqual(filled["requirement"]["software_id"], "fixture_ide")
        self.assertEqual(filled["requirement"]["scene"],
                         "fixture_calc_overlap")
        self.assertEqual(filled["requirement"]["layout"], "ide_plus_gui")
        self.assertEqual(filled["requirement"]["slot"], "2.")
        self.assertEqual(filled["context"], {"output_dir": str(out_dir.resolve())})
        with self.assertRaises(AdapterContractError) as ctx:
            build_adapter_request(adapter, {}, self._context(), out_dir)
        self.assertEqual(ctx.exception.error_code, "invalid_request")
        self.assertFalse(out_dir.exists())

    # ---- success path ----------------------------------------------------
    def test_success_end_to_end_through_existing_verify(self):
        requirement = self._requirement(fixture_mode="success")
        context = self._context()
        out_dir = self.tmp / "success"
        fixture_before = _dir_snapshot(FIXTURE_DIR)
        outside_before = self._snapshot_outside(out_dir)

        result = run_adapter(self._adapter(), requirement, context, out_dir)

        self.assertIs(result["ok"], True)
        self.assertEqual(result["status"], "success")
        self.assertIsNone(result["error"])
        self.assertIsNone(result["error_code"])
        self.assertEqual(result["next_actions"], [])
        self.assertEqual(result["adapter_id"], "fixture.ide_plus_gui_calc")
        self.assertEqual(result["adapter_kind"], "script")
        self.assertEqual(result["software_id"], "fixture_ide")
        self.assertEqual(result["scene"], "fixture_calc_overlap")
        self.assertEqual(result["layout"], "ide_plus_gui")
        self.assertEqual(result["slot"], "1.")
        self.assertEqual(result["part_id"], "part_001")
        self.assertTrue(result["request_id"])
        self.assertEqual(result["request_path"], REQUEST_FILENAME)
        self.assertEqual(result["out_dir"], str(out_dir.resolve()))
        self.assertEqual(result["warnings"], [])
        self.assertEqual(result["software_version"], "fixture-1.0")

        # timings: total + adapter execution + verify stage + adapter stages
        timings = result["timings"]
        self.assertEqual(set(timings["stages"]),
                         {"prepare_ms", "adapter_ms", "verify_ms"})
        self.assertGreater(timings["stages"]["adapter_ms"], 0)
        self.assertGreater(timings["stages"]["verify_ms"], 0)
        self.assertGreaterEqual(timings["total_ms"],
                                timings["stages"]["adapter_ms"])
        self.assertIn("total_ms", timings["adapter"])
        self.assertIn("stages", timings["adapter"])

        # the request file written for the script adapter
        request = _read_json(out_dir / REQUEST_FILENAME)
        self.assertEqual(request["adapter_id"], "fixture.ide_plus_gui_calc")
        self.assertEqual(request["adapter_kind"], "script")
        self.assertEqual(request["request_id"], result["request_id"])
        self.assertEqual(request["requirement"], requirement)
        self.assertEqual(request["out_dir"], str(out_dir.resolve()))
        self.assertEqual(request["context"]["output_dir"],
                         str(out_dir.resolve()))
        self.assertEqual(request["context"]["project_dir"],
                         str(self.project))
        self.assertEqual(request["context"]["source_files"],
                         [str(self.project / "demo.py")])
        self.assertEqual(request["context"]["input_text"], "3+5")

        # the fixture really read the request (echoes request_id/slot/source)
        run = _read_json(out_dir / "run.json")
        self.assertIs(run["fixture"], True)
        self.assertEqual(run["kind"], "gui")
        self.assertEqual(run["layout"], "ide_plus_gui")
        self.assertEqual(run["fixture_meta"]["request_id"],
                         result["request_id"])
        self.assertEqual(run["fixture_meta"]["slot"], "1.")
        source = (out_dir / "fixture_source.py").read_text(encoding="utf-8")
        self.assertIn("3+5", source)
        self.assertIn("fixture_calc_overlap", source)
        self.assertIn("计算器 3+5=8", source)

        # evidence artifacts: real PNGs with real contents
        raw_ide = out_dir / "raw_ide.png"
        raw_app = out_dir / "raw_app.png"
        raw_overlap = out_dir / "raw_overlap_calc.png"
        fig = out_dir / "fig_calc.png"
        for path in (raw_ide, raw_app, raw_overlap, fig):
            self.assertTrue(path.is_file(), path.name)
            self.assertGreaterEqual(path.stat().st_size, 2000, path.name)
            width, height = png_size(path)
            self.assertGreaterEqual(width, 200)
            self.assertGreaterEqual(height, 150)
        self.assertEqual(fig.read_bytes(), raw_overlap.read_bytes())
        self.assertEqual(_sha(fig), _sha(raw_overlap))
        self.assertNotEqual(_sha(raw_ide), _sha(raw_app))
        self.assertNotEqual(_sha(fig), _sha(raw_ide))
        self.assertNotEqual(_sha(fig), _sha(raw_app))

        # canonical evidence: relative paths, SHA bound to files + run.json
        evidence = result["evidence"]
        self.assertEqual(evidence["run_json"], "run.json")
        self.assertEqual(evidence["verification"], "verification.json")
        self.assertEqual(len(evidence["figures"]), 1)
        figure = evidence["figures"][0]
        self.assertEqual(figure["slot"], "1.")
        self.assertEqual(figure["path"], "fig_calc.png")
        self.assertEqual(figure["sha256"], _sha(fig))
        self.assertIs(figure["single_frame"], True)
        self.assertIs(figure["composite"], False)
        self.assertIs(figure["overlap_confirmed"], True)
        overlap = figure["overlap"]
        self.assertIs(overlap["ok"], True)
        self.assertIs(overlap["auto_verified"], True)
        self.assertIs(overlap["app_above_ide"], True)
        self.assertEqual(overlap["obstructions"], [])
        self.assertGreaterEqual(overlap["overlap_ratio"],
                                overlap["min_ratio"])
        self.assertGreaterEqual(overlap["min_ratio"], 0.5)
        self.assertEqual(figure["source_frame"], "raw_overlap_calc.png")
        self.assertEqual(figure["source_frame_sha256"], _sha(raw_overlap))
        for rel in (evidence["run_json"], evidence["verification"],
                    figure["path"], figure["source_frame"]):
            self.assertFalse(Path(rel).is_absolute(), rel)
            self.assertNotIn("..", Path(rel).parts, rel)
            self.assertTrue((out_dir / rel).is_file(), rel)
        for composite in run["composites"]:
            self.assertEqual(composite["sha256"],
                             _sha(out_dir / composite["path"]))
            self.assertEqual(composite["overlap_confirmed"], True)
            self.assertEqual(composite["auto_verified"], True)
        for capture in run["captures"]:
            self.assertEqual(capture["sha256"],
                             _sha(out_dir / capture["path"]))

        # the existing verify.py report written by the runner
        report = _read_json(out_dir / "verification.json")
        self.assertIs(report["ok"], True)
        self.assertEqual(report["errors"], [])
        self.assertEqual(report["warnings"], [])
        self.assertIs(report["checks"]["overlap_single_frame_confirmed"], True)
        self.assertIs(report["checks"]["raw_captures_present"], True)
        self.assertIs(report["checks"]["gui_interactions_verified"], True)
        self.assertEqual(report["summary"]["overlap_single_frame"], 1)
        self.assertEqual(Path(report["manifest"]),
                         (out_dir / "run.json").resolve())

        # fixture evidence also passes the verifier directly, independently
        independent = subprocess.run(
            [sys.executable, str(VERIFY_SCRIPT), "--manifest",
             str(out_dir / "run.json"), "--require-review"],
            capture_output=True, text=True, encoding="utf-8", errors="replace")
        self.assertEqual(independent.returncode, 0, independent.stderr)
        independent_report = json.loads(independent.stdout)
        self.assertIs(independent_report["ok"], True)
        self.assertEqual(independent_report["errors"], [])

        # no writes outside out_dir (fixture dir / project / tmp siblings)
        self.assertEqual(_dir_snapshot(FIXTURE_DIR), fixture_before)
        self.assertEqual(self._snapshot_outside(out_dir), outside_before)
        self.assertFalse((out_dir / "result.json").exists())
        self.assertFalse((out_dir / "__pycache__").exists())
        expected = {"_adapter_request.json", "run.json", "verification.json",
                    "raw_ide.png", "raw_app.png", "raw_overlap_calc.png",
                    "fig_calc.png", "fixture_source.py"}
        self.assertTrue(expected <= {p.name for p in out_dir.iterdir()})

    def test_result_json_channel_is_read(self):
        requirement = self._requirement(fixture_mode="success",
                                        fixture_channel="file")
        result, out_dir = self._run("file_channel", requirement=requirement)
        self.assertIs(result["ok"], True)
        self.assertTrue((out_dir / "result.json").is_file())
        raw = _read_json(out_dir / "result.json")
        self.assertIs(raw["ok"], True)
        self.assertEqual(raw["adapter_id"], result["adapter_id"])
        self.assertEqual(raw["evidence"]["run_json"], "run.json")
        self.assertEqual(result["evidence"]["figures"][0]["sha256"],
                         _sha(out_dir / "fig_calc.png"))

    def test_script_command_list_is_supported(self):
        adapter = self._adapter()
        adapter.pop("entry")
        adapter["command"] = [sys.executable, "-u", str(FIXTURE_ADAPTER)]
        result, out_dir = self._run("command_list", adapter=adapter)
        self.assertIs(result["ok"], True)
        self.assertEqual(result["adapter_id"], "fixture.ide_plus_gui_calc")
        request = _read_json(out_dir / REQUEST_FILENAME)
        self.assertEqual(request["requirement"]["slot"], "1.")
        self.assertEqual(request["context"]["output_dir"],
                         str(out_dir.resolve()))

    def test_strict_verify_and_require_review_flag(self):
        strict_result, strict_dir = self._run(
            "strict", requirement=self._requirement(fixture_mode="success"),
            strict=True)
        self.assertIs(strict_result["ok"], True)
        strict_report = _read_json(strict_dir / "verification.json")
        self.assertIs(strict_report["strict"], True)
        self.assertEqual(strict_report["warnings"], [])

        # default: --require-review rejects a run without visual_review
        unreviewed, out1 = self._run(
            "no_review_default",
            requirement=self._requirement(fixture_mode="no_review"))
        self._assert_failure(unreviewed, "verification_failed")
        report1 = _read_json(out1 / "verification.json")
        self.assertIs(report1["ok"], False)
        self.assertTrue(any("visual_review" in err
                            for err in report1["errors"]), report1["errors"])
        self.assertEqual(unreviewed["evidence"]["verification"],
                         "verification.json")

        # require_review=False lets verify's warning-only path pass
        allowed, out2 = self._run(
            "no_review_allowed",
            requirement=self._requirement(fixture_mode="no_review"),
            require_review=False)
        self.assertIs(allowed["ok"], True)
        report2 = _read_json(out2 / "verification.json")
        self.assertIs(report2["ok"], True)
        self.assertTrue(any("visual_review" in warning
                            for warning in report2["warnings"]),
                        report2["warnings"])

    # ---- failure paths ---------------------------------------------------
    def test_malformed_json_is_failure(self):
        for name, extra in (("stdout", {}),
                            ("file", {"fixture_channel": "file"})):
            with self.subTest(channel=name):
                requirement = self._requirement(fixture_mode="malformed_json",
                                                **extra)
                result, out_dir = self._run("malformed_" + name,
                                            requirement=requirement)
                self._assert_failure(result, "adapter_malformed_json")
                self.assertEqual(result["adapter_id"],
                                 "fixture.ide_plus_gui_calc")
                self.assertTrue(
                    result["details"].get("stdout_excerpt")
                    or result["details"].get("result_json_excerpt"))
                self.assertFalse((out_dir / "verification.json").exists())
                self.assertFalse((out_dir / "run.json").exists())

    def test_missing_output_is_failure_and_stale_result_is_not_reused(self):
        result, out_dir = self._run(
            "missing_output",
            requirement=self._requirement(fixture_mode="missing_output"))
        self._assert_failure(result, "adapter_no_output")
        self.assertFalse((out_dir / "result.json").exists())
        self.assertFalse((out_dir / "verification.json").exists())

        # A pre-existing success-shaped result.json must be removed, not read.
        stale_dir = self.tmp / "stale_result"
        stale_dir.mkdir()
        (stale_dir / "result.json").write_text(json.dumps({
            "ok": True, "status": "success",
            "evidence": {"run_json": "run.json", "figures": [
                {"path": "fig_calc.png"}]},
        }), encoding="utf-8")
        result2, _ = self._run(
            "stale_result",
            requirement=self._requirement(fixture_mode="missing_output"))
        self._assert_failure(result2, "adapter_no_output")
        self.assertFalse((stale_dir / "result.json").exists())
        self.assertFalse((stale_dir / "verification.json").exists())

    def test_nonzero_exit_cannot_be_success(self):
        result, out_dir = self._run(
            "nonzero", requirement=self._requirement(fixture_mode="nonzero"))
        self._assert_failure(result, "adapter_exit_nonzero")
        self.assertEqual(result["details"]["returncode"], 3)
        self.assertEqual(result["adapter_id"], "fixture.ide_plus_gui_calc")
        self.assertFalse((out_dir / "verification.json").exists())
        self.assertEqual(result["evidence"],
                         {"run_json": None, "figures": [],
                          "verification": None})
        # even though the adapter wrote valid evidence before exiting 3
        self.assertTrue((out_dir / "run.json").is_file())
        self.assertTrue((out_dir / "fig_calc.png").is_file())

    def test_gate_fail_is_verification_failed_with_existing_verify(self):
        result, out_dir = self._run(
            "gate_fail",
            requirement=self._requirement(fixture_mode="gate_fail"))
        self._assert_failure(result, "verification_failed")
        report = _read_json(out_dir / "verification.json")
        self.assertIs(report["ok"], False)
        self.assertTrue(report["errors"])
        self.assertTrue(any(
            token in error
            for error in report["errors"]
            for token in ("overlap", "遮挡", "app_above_ide", "覆盖率")),
            report["errors"])
        self.assertIs(result["details"]["verification"]["ok"], False)
        self.assertEqual(result["evidence"]["verification"],
                         "verification.json")
        self.assertEqual(result["evidence"]["figures"], [])
        self.assertTrue(result["next_actions"])
        run = _read_json(out_dir / "run.json")
        self.assertEqual(run["composites"][0]["overlap"]["overlap_ratio"], 0.1)

        # fixture_mode in context (not requirement) also works; an empty PNG
        # is rejected by the same existing verifier.
        context = self._context(fixture_mode="gate_fail",
                                fixture_gate_fail="empty_png")
        result2, out2 = self._run("gate_fail_empty_png", context=context)
        self._assert_failure(result2, "verification_failed")
        report2 = _read_json(out2 / "verification.json")
        self.assertIs(report2["ok"], False)
        self.assertTrue(any("PNG" in error for error in report2["errors"]),
                        report2["errors"])

    def test_missing_raw_image_is_rejected(self):
        result, out_dir = self._run(
            "missing_image",
            requirement=self._requirement(fixture_mode="missing_image"))
        self._assert_failure(result, "verification_failed")
        report = _read_json(out_dir / "verification.json")
        self.assertTrue(any("raw_app" in error for error in report["errors"]),
                        report["errors"])
        self.assertFalse((out_dir / "raw_app.png").exists())
        self.assertIs(result["details"]["verification"]["ok"], False)

    def test_timeout_is_structured_failure(self):
        started = time.perf_counter()
        result, out_dir = self._run(
            "timeout",
            requirement=self._requirement(fixture_mode="timeout",
                                          fixture_sleep_s=10),
            timeout_s=0.4)
        elapsed = time.perf_counter() - started
        self._assert_failure(result, "adapter_timeout")
        self.assertLess(elapsed, 8.0, "timeout must kill the adapter promptly")
        self.assertEqual(result["details"]["timeout_s"], 0.4)
        self.assertGreaterEqual(result["timings"]["stages"]["adapter_ms"], 250)
        self.assertFalse((out_dir / "run.json").exists())
        self.assertFalse((out_dir / "verification.json").exists())
        self.assertTrue((out_dir / REQUEST_FILENAME).is_file())

    def test_missing_entry_or_command_is_adapter_not_found(self):
        result, _ = self._run(
            "missing_entry",
            adapter=self._adapter(entry=str(self.tmp / "does_not_exist.py")))
        self._assert_failure(result, "adapter_not_found")
        self.assertEqual(result["adapter_id"], "fixture.ide_plus_gui_calc")

        adapter = self._adapter()
        adapter.pop("entry")
        adapter["command"] = ["lab-fixture-no-such-executable-xyz"]
        result2, _ = self._run("missing_command", adapter=adapter)
        self._assert_failure(result2, "adapter_not_found")
        self.assertEqual(result2["details"]["argv"][0],
                         "lab-fixture-no-such-executable-xyz")

    def test_invalid_requests_and_descriptors_are_structured(self):
        cases = [
            ("empty_requirement", self._adapter(), {},
             self._context(), {}, "invalid_request"),
            ("nonmapping_requirement", self._adapter(), ["x"],
             self._context(), {}, "invalid_request"),
            ("requirement_no_identity",
             self._adapter(software_id=None, scene=None, layout=None),
             {"slot": "1."}, self._context(), {}, "invalid_request"),
            ("nonmapping_context", self._adapter(), self._requirement(),
             "bad", {}, "invalid_request"),
            ("unserializable_requirement", self._adapter(),
             self._requirement(extra=object()), self._context(), {},
             "invalid_request"),
            ("software_mismatch", self._adapter(),
             self._requirement(software_id="other_ide"), self._context(), {},
             "requirement_mismatch"),
            ("adapter_id_mismatch", self._adapter(),
             self._requirement(adapter_id="other.adapter"), self._context(),
             {}, "requirement_mismatch"),
            ("missing_adapter_id",
             {key: value for key, value in self._adapter().items()
              if key != "adapter_id"},
             self._requirement(), self._context(), {}, "invalid_adapter"),
            ("bad_command_type", self._adapter(command=123, entry=None),
             self._requirement(), self._context(), {}, "invalid_adapter"),
            ("missing_entry_and_command",
             {key: value for key, value in self._adapter().items()
              if key != "entry"},
             self._requirement(), self._context(), {}, "invalid_adapter"),
            ("unknown_kind", self._adapter(adapter_kind="declarative_recipe"),
             self._requirement(), self._context(), {},
             "unsupported_adapter_kind"),
            ("zero_timeout", self._adapter(), self._requirement(),
             self._context(), {"timeout_s": 0}, "invalid_request"),
            ("bad_verify_timeout", self._adapter(), self._requirement(),
             self._context(), {"verify_timeout_s": -1}, "invalid_request"),
        ]
        for name, adapter, requirement, context, kwargs, code in cases:
            with self.subTest(case=name):
                out_dir = self.tmp / ("invalid_" + name)
                result = run_adapter(adapter, requirement, context, out_dir,
                                     **kwargs)
                self._assert_failure(result, code)
                if name == "missing_adapter_id":
                    self.assertIsNone(result["adapter_id"])
                else:
                    self.assertEqual(result["adapter_id"],
                                     "fixture.ide_plus_gui_calc")
        empty_out = run_adapter(self._adapter(), self._requirement(),
                                self._context(), "")
        self._assert_failure(empty_out, "invalid_request")

    def test_adapter_reported_failure_propagates_code_and_actions(self):
        result, out_dir = self._run(
            "adapter_failure",
            requirement=self._requirement(fixture_mode="adapter_failure"))
        self._assert_failure(result, "fixture_refused")
        self.assertIn("refused", result["error"])
        self.assertEqual(result["next_actions"][0]["action"], "fixture_retry")
        self.assertEqual(result["details"]["adapter_error_code"],
                         "fixture_refused")
        self.assertFalse((out_dir / "verification.json").exists())

    def test_incomplete_or_invalid_adapter_result_is_rejected(self):
        for mode in ("missing_evidence_field", "invalid_result"):
            with self.subTest(mode=mode):
                result, out_dir = self._run(
                    "invalid_" + mode,
                    requirement=self._requirement(fixture_mode=mode))
                self._assert_failure(result, "adapter_invalid_result")
                self.assertEqual(result["adapter_id"],
                                 "fixture.ide_plus_gui_calc")
                self.assertFalse((out_dir / "verification.json").exists())

    def test_missing_evidence_and_escaping_paths_are_rejected(self):
        result, out_dir = self._run(
            "missing_evidence",
            requirement=self._requirement(fixture_mode="missing_evidence"))
        self._assert_failure(result, "evidence_missing")
        self.assertEqual(result["details"]["field"],
                         "result.evidence.run_json")
        self.assertFalse((out_dir / "run.json").exists())
        self.assertFalse((out_dir / "verification.json").exists())

        result2, out2 = self._run(
            "unsafe_path",
            requirement=self._requirement(fixture_mode="unsafe_path"))
        self._assert_failure(result2, "evidence_path_invalid")
        self.assertFalse((self.tmp / "outside_run.json").exists())
        self.assertFalse((self.tmp / "outside_fig.png").exists())
        self.assertFalse((out2 / "verification.json").exists())

    def test_stale_outputs_are_never_reused(self):
        first, out_dir = self._run(
            "stale", requirement=self._requirement(fixture_mode="success"))
        self.assertIs(first["ok"], True)
        old_run_sha = _sha(out_dir / "run.json")

        stale, _ = self._run(
            "stale",
            requirement=self._requirement(fixture_mode="stale_output"))
        self._assert_failure(stale, "stale_output")
        self.assertFalse((out_dir / "verification.json").exists())
        self.assertEqual(_sha(out_dir / "run.json"), old_run_sha)

    # ---- existing bundle + lab evidence gate -----------------------------
    def test_fixture_evidence_passes_bundle_and_lab_evidence_gate(self):
        from docx import Document

        from core.contract_tools import make_parts
        from core.image_embed import embed_figures
        from core.renderer import render_document
        from core.template_parser import inspect_template
        from core.validators import verify_render

        result, out_dir = self._run(
            "gate_bundle", requirement=self._requirement(fixture_mode="success"))
        self.assertIs(result["ok"], True, result.get("error"))
        run = _read_json(out_dir / "run.json")

        # ---- bundle_evidence.py (existing) consumes the fixture run.json ---
        template = self.tmp / "gate_template.docx"
        doc = Document()
        doc.add_paragraph("通用实验报告")
        table = doc.add_table(rows=2, cols=1)
        cell = table.cell(0, 0)
        cell.paragraphs[0].text = "五、实验结果（包括设计效果、测试数据、运行结果等）"
        cell.add_paragraph("")
        cell.add_paragraph("")
        cell = table.cell(1, 0)
        cell.paragraphs[0].text = "七、附录（包括作品、流程图、源程序及命令清单等）"
        cell.add_paragraph("")
        cell.add_paragraph("")
        doc.save(str(template))
        contract = inspect_template(template)
        cells = [region for region in contract["regions"]
                 if region["type"] == "table_cell"]
        parts = make_parts(contract, [region["id"] for region in cells])
        for part in parts:
            part["write_mode"] = "after_first"
        results_part, appendix_part = parts
        results_part["figure_policy"] = {
            "kind": "screenshots",
            "required": True,
            "allow_prose": False,
            "layout": "ide_plus_gui",
            "items": [{"slot": "1.", "caption": "Fixture 计算器单帧重叠"}],
            "reference": {"source": "fixture adapter",
                          "note": "合成测试证据，仅用于契约测试"},
            "source_part_ids": [appendix_part["id"]],
        }
        results_part["content_kind"] = "figure_slots"
        contract["parts"] = parts

        spec = {
            "run_id": run["run_id"],
            "figures": [{
                "slot": "1.",
                "part_id": results_part["id"],
                "run_json": "run.json",
                "composite": "fig_calc.png",
            }],
        }
        spec_path = out_dir / "bundle_spec.json"
        spec_path.write_text(json.dumps(spec, ensure_ascii=False, indent=2),
                             encoding="utf-8")
        index_path = out_dir / "report_evidence.json"
        bundle = subprocess.run(
            [sys.executable, str(BUNDLE_SCRIPT), "--spec", str(spec_path),
             "--out", str(index_path)],
            capture_output=True, text=True, encoding="utf-8", errors="replace")
        self.assertEqual(bundle.returncode, 0, bundle.stderr)
        index = _read_json(index_path)
        self.assertEqual(index["kind"], "gui")
        self.assertEqual(index["run_id"], run["run_id"])
        self.assertEqual(len(index["figures"]), 1)
        bundled = index["figures"][0]
        self.assertEqual(bundled["slot"], "1.")
        self.assertEqual(bundled["layout"], "ide_plus_gui")
        self.assertIs(bundled["single_frame"], True)
        self.assertIs(bundled["overlap_confirmed"], True)
        self.assertIs(bundled["exit_code_observed"], True)
        self.assertEqual(bundled["overlap"]["overlap_ratio"], 1.0)
        self.assertEqual(bundled["composite"]["sha256"], _sha(out_dir / "fig_calc.png"))
        self.assertEqual(bundled["raw_ide"]["sha256"], _sha(out_dir / "raw_ide.png"))
        self.assertEqual(bundled["raw_app"]["sha256"], _sha(out_dir / "raw_app.png"))
        self.assertIs(index["cleanup"]["temp_files_removed"], True)
        self.assertTrue(index["source_files"])

        # ---- render + embed the exact bundled composite, then lab gate ----
        settings = {"screenshot": {"value": "auto"},
                    "screenshot_mode": {"value": "ide_plus_gui"},
                    "flowchart": {"value": "off"}}
        source_text = (out_dir / "fixture_source.py").read_text(
            encoding="utf-8")
        content = {
            results_part["id"]: ["1."],
            appendix_part["id"]: source_text.splitlines(),
        }
        selected = [part["id"] for part in parts]
        labels = self.tmp / "gate_labels.docx"
        render_document(template, labels, contract, parts, content,
                        selected_ids=selected)
        final = self.tmp / "gate_final.docx"
        embed_figures(labels, contract, results_part["id"],
                      [{"slot": "1.",
                        "image": str(out_dir / "fig_calc.png")}],
                      out_path=final)
        report = verify_render(template, final, contract,
                               selected_ids=selected, content=content,
                               settings=settings, evidence=index_path)
        self.assertIs(report["ok"], True, report.get("errors"))
        self.assertIs(report["checks"]["figure_evidence_valid"], True)
        self.assertIs(report["checks"]["figure_media_matches"], True)
        self.assertIs(report["checks"]["overlap_single_frame_confirmed"], True)


if __name__ == "__main__":
    unittest.main()
