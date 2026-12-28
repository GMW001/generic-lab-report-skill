"""Declarative workflow contract tests; desktop APIs are mocked in unit tests."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from core import screenshot_workflow as workflow
from core.screenshot_adapters import run_adapter
from core.screenshot_declarative import (
    compile_declarative_recipe, DeclarativeRecipeError, register_declarative_recipe_runner,
)
from core.screenshot_memory import register_candidate, resolve_adapter_descriptor
from core.first_report import _bundle_evidence

ROOT = Path(__file__).resolve().parents[1]
FRAME = ROOT / "adapters/pycharm_tk/acceptance/smoke_2026-12-27/raw_app_result.png"
BASE = FRAME.with_name("raw_ide_final_exit.png")
FIG = FRAME.with_name("fig_result.png")


@unittest.skipUnless(os.name == "nt", "Windows executable path contract")
class WorkflowTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.descriptor = {"adapter_id": "local.example", "adapter_kind": "declarative_recipe",
                           "software_id": "example", "scene": "test", "layout": "single_window",
                           "recipe": {"windows": [{"title_contains": "Target"}],
                                      "workflow": {"command": [sys.executable], "steps": []}}}
        self.context = {"source_files": [__file__]}
        self.requirement = {"software_id": "example", "scene": "test", "layout": "single_window",
                            "slot": "1.", "part_id": "part_001"}
        self.app = {"title": "Target", "hwnd": 10, "pid": 123}
        self.ui = Mock()
        self.ui.list_windows.return_value = [self.app, {**self.app, "pid": 999, "hwnd": 99}]
        self.ui.get_window.return_value = self.app
        self.ui.get_foreground_window.return_value = 10
        self.ui.focus_window.return_value = True
        self.proc = Mock(pid=123, returncode=None)
        self.proc.poll.side_effect = lambda: self.proc.returncode

        def wait(timeout):
            self.proc.returncode = 0
            return 0

        self.proc.wait.side_effect = wait
        register_declarative_recipe_runner()

    def _run(self, task=None):
        def fake_capture(recipe, path, raw_dir=None, screen_guard=None):
            if raw_dir is not None:
                records = []
                for i, img in enumerate((BASE, FRAME)):
                    raw = Path(raw_dir) / f"raw_{i}.png"
                    raw.write_bytes(img.read_bytes())
                    records.append({"method_used": "print", "raw_path": str(raw)})
                Path(path).write_bytes(FIG.read_bytes())
                return {"windows": records, "overlay": {"x": 20, "y": 20, "width": 400, "height": 300}}
            Path(path).write_bytes((BASE if recipe["windows"][0]["hwnd"] == 20 else FRAME).read_bytes())
            return {"windows": [{"method_used": "print"}]}
        overlap = SimpleNamespace(OverlapError=RuntimeError,
                                  _zorder_windows=lambda: [{"hwnd": 10, "rect": [0, 0, 500, 500]}])
        def capture_overlap(base, hwnd, directory, shot):
            figure = directory / "fig_result.png"
            source = directory / "raw_overlap_result.png"
            for path in (figure, source):
                path.write_bytes(FIG.read_bytes())
            return {"source_frame": str(source), "source_frame_sha256": workflow._hash(source),
                    "overlap": {"ok": True, "auto_verified": True, "app_above_ide": True,
                                "overlap_ratio": 0.9, "min_ratio": 0.5, "obstructions": []}}
        overlap.capture_overlap = Mock(side_effect=capture_overlap)
        self.overlap = overlap
        def raw_probe(_hwnd, path, **kwargs):
            path.write_bytes(FRAME.read_bytes())
            return {}
        self.ui.capture_window.side_effect = raw_probe
        with patch.object(workflow, "_shared_tools", return_value=(
                     self.ui, overlap, Mock(), Mock(compare_files=lambda *a, **kw: {"changed": True}))),                 patch.object(workflow.subprocess, "Popen", side_effect=self._popen),                 patch.object(workflow.screenshots, "_capture_recipe_impl", side_effect=fake_capture),                 patch.object(workflow, "_review", return_value={
                    "reviewed": True, "code_visible": True, "gui_visible": True,
                    "overlap_confirmed": True}):
            if task:
                return task()
            return run_adapter(self.descriptor, self.requirement, self.context,
                               self.root / "out", timeout_s=2, require_review=True, strict=True)

    def _popen(self, *args, **kwargs):
        # Only mock launch of the target. Run the real verify.py subprocess.
        if kwargs.get("shell") is False and args[0] == [sys.executable]:
            return self.proc
        return self.real_popen(*args, **kwargs)

    real_popen = staticmethod(subprocess.Popen)

    def _double(self, layout):
        self.descriptor["layout"] = self.requirement["layout"] = layout
        self.descriptor["recipe"]["windows"].insert(0, {"title_contains": "Base"})
        self.descriptor["recipe"]["workflow"]["steps"] = [{"action": "hotkey", "keys": ["space"]}]
        self.ui.list_windows.side_effect = lambda title: (
            [self.app] if title == "Target" else [{"title": "Base", "hwnd": 20, "pid": 777}])

    def test_registration_and_single_window_real_verifier_and_bundler(self):
        entry = register_candidate(self.descriptor, root=self.root / "memory")
        self.descriptor = resolve_adapter_descriptor(entry)
        result = self._run()
        self.assertTrue(result["ok"], result)
        out = self.root / "out"
        manifest = json.loads((out / "run.json").read_text(encoding="utf-8"))
        self.assertEqual(manifest["run"]["exit_code_source"], "windows_spawned_process_wait")
        self.ui.close_window.assert_called_once()
        figure = result["evidence"]["figures"][0]["path"]
        spec = self.root / "spec.json"
        spec.write_text(json.dumps({"figures": [{"slot": "1.", "run_json": str(out / "run.json"),
                                                "composite": str(out / figure)}]}), encoding="utf-8")
        index, error = _bundle_evidence(spec, self.root / "index.json")
        self.assertIsNone(error)
        self.assertIsNone(index["figures"][0]["raw_app"])
        self.assertEqual(index["figures"][0]["layout"], "single_window")

    def test_multiframe_is_not_overlap(self):
        for mode in ("overlay", "side_by_side"):
            with self.subTest(layout=mode):
                self._double(mode)
                result = self._run()
                self.assertTrue(result["ok"], result)
                self.assertFalse(result["evidence"]["figures"][0]["single_frame"])
                self.assertFalse(result["evidence"]["figures"][0]["overlap_confirmed"])
                self.overlap.capture_overlap.assert_not_called()
                self.proc.returncode = None
                self.descriptor["recipe"]["windows"].pop(0)

    def test_overlap_uses_shared_capture_and_strict_verify(self):
        self._double("ide_plus_gui")
        result = self._run()
        self.assertTrue(result["ok"], result)
        self.overlap.capture_overlap.assert_called_once()
        self.assertTrue(result["evidence"]["figures"][0]["overlap_confirmed"])

    def test_no_focus_does_not_send_input_or_verify(self):
        self.ui.focus_window.return_value = False
        result = self._run()
        self.assertEqual(result["error_code"], "focus_failed")
        self.ui.send_hotkey.assert_not_called()
        self.assertFalse((self.root / "out/run.json").exists())

    def test_exit_timeout_is_not_success(self):
        self.proc.wait.side_effect = subprocess.TimeoutExpired([sys.executable], 1)
        result = self._run()
        self.assertEqual(result["error_code"], "exit_unobserved")
        self.assertFalse((self.root / "out/run.json").exists())

    def test_new_recipe_first_report_full_gate_and_local_promotion(self):
        try:
            from docx import Document
        except ImportError:
            self.skipTest("test fixture requires python-docx")
        from core.first_report import run_first_complete_report, confirm_first_complete_report
        from core.onboarding import (
            create_draft, pending_confirmations, answer_confirmation, set_setting,
            add_screenshot_requirement, resolve_screenshot_requirements, bind_adapted_adapter,
            set_part, accept_draft, finalize_draft,
        )
        from core.template_parser import inspect_template
        template = self.root / "template.docx"
        document = Document()
        cell = document.add_table(rows=1, cols=1).cell(0, 0)
        cell.paragraphs[0].text = "实验结果"
        cell.add_paragraph("")
        document.save(template)
        regions = inspect_template(template)["regions"]
        region = next(r for r in regions if r["type"] == "table_cell")
        draft = create_draft(template, "测试", "实验报告", region_ids=[region["id"]], first_learning=True)
        for q in pending_confirmations(draft):
            answer_confirmation(draft, q["id"])
        set_setting(draft, "screenshot", "auto")
        set_setting(draft, "screenshot_mode", "single_window")
        set_setting(draft, "flowchart", "off")
        part = draft["contract"]["parts"][0]["id"]
        set_part(draft, part, write_mode="after_first", content_kind="figure_slots",
                    figure_policy={"required": True, "layout": "single_window",
                                   "items": [{"slot": "1."}]})
        row = add_screenshot_requirement(draft, part, "1.", "example", "test", "single_window")
        roots = [("local", self.root / "memory")]
        resolve_screenshot_requirements(draft, roots=roots)
        entry = register_candidate(self.descriptor, root=self.root / "memory")
        bind_adapted_adapter(draft, row["requirement_id"], entry["adapter_id"],
                             memory_roots=roots)
        out = self.root / "report.docx"
        result = self._run(lambda: run_first_complete_report(
            draft, {part: ["1."]}, out, context=self.context,
            memory_roots=roots, adapter_timeout_s=5))
        self.assertEqual(result["status"], "pending_confirmation", result)
        self.assertTrue(result["verification"]["ok"])
        with self.assertRaises(ValueError):
            accept_draft(draft)
        confirm_first_complete_report(draft, out, confirmed_by="测试用户", memory_roots=roots)
        saved = finalize_draft(accept_draft(draft), self.root / "profiles")
        self.assertTrue(saved["profile_id"])

    def test_nonzero_target_exit_cannot_pass_verify(self):
        self.proc.wait.side_effect = None
        self.proc.wait.return_value = 17
        result = self._run()
        self.assertEqual(result["error_code"], "run_exit_nonzero")
        self.assertFalse((self.root / "out/run.json").exists())

    def test_rejects_declared_results_and_mismatched_window_count(self):
        req = {"requirement": self.requirement, "context": self.context,
               "out_dir": str(self.root)}
        with self.assertRaises(DeclarativeRecipeError):
            compile_declarative_recipe({**self.descriptor, "evidence": {"exit_code": 0}}, req)
        with self.assertRaises(DeclarativeRecipeError):
            compile_declarative_recipe({**self.descriptor, "layout": "ide_plus_gui"}, req)


if __name__ == "__main__":
    unittest.main()
