# -*- coding: utf-8 -*-
"""CLI integration for the unified screenshot adapter contract (ticket 01)."""
import json
import shutil
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
FIXTURE = ROOT / "tests" / "fixtures" / "screenshot_adapters" / "fixture_adapter.py"
CLI = ROOT / "core" / "cli.py"


class ScreenshotAdapterCliTests(unittest.TestCase):
    def setUp(self):
        self.tmp = ROOT / "tests" / "_screenshot_adapter_cli_tmp"
        shutil.rmtree(self.tmp, ignore_errors=True)
        self.tmp.mkdir(parents=True)
        self.adapter = {
            "adapter_id": "fixture.ide_plus_gui_calc",
            "adapter_kind": "script",
            "entry": str(FIXTURE),
            "software_id": "fixture_ide",
            "software_label": "Fixture IDE",
            "scene": "fixture_calc_overlap",
            "layout": "ide_plus_gui",
            "version": "1.0.0",
        }
        self.requirement = {
            "software_id": "fixture_ide",
            "scene": "fixture_calc_overlap",
            "layout": "ide_plus_gui",
            "part_id": "part_001",
            "slot": "1.",
            "description": "计算器 3+5=8",
        }
        self.context = {"project_dir": str(self.tmp), "source_files": []}

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _write(self, name, payload):
        path = self.tmp / name
        path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
        return path

    def _run(self, requirement=None, out="evidence", extra=None):
        adapter = self._write("adapter.json", self.adapter)
        requirement = self._write("requirement.json",
                                  requirement or self.requirement)
        context = self._write("context.json", self.context)
        argv = [sys.executable, str(CLI), "screenshot-adapter-run",
                "--adapter", str(adapter), "--requirement", str(requirement),
                "--context", str(context), "--out-dir", str(self.tmp / out)]
        argv.extend(extra or [])
        return subprocess.run(argv, capture_output=True, text=True,
                              encoding="utf-8", errors="replace")

    def test_cli_success_runs_fixture_adapter_through_existing_gate(self):
        proc = self._run()
        self.assertEqual(proc.returncode, 0, proc.stderr)
        result = json.loads(proc.stdout)
        self.assertTrue(result["ok"])
        self.assertEqual(result["status"], "success")
        self.assertEqual(result["adapter_id"], "fixture.ide_plus_gui_calc")
        self.assertEqual(result["evidence"]["run_json"], "run.json")
        self.assertEqual(len(result["evidence"]["figures"]), 1)
        self.assertTrue((self.tmp / "evidence" / "verification.json").is_file())
        self.assertTrue((self.tmp / "evidence" / "fig_calc.png").is_file())
        self.assertIn("timings", result)

    def test_cli_failure_is_structured_nonzero_exit(self):
        bad = dict(self.requirement, fixture_mode="gate_fail")
        proc = self._run(requirement=bad, out="evidence_fail")
        self.assertEqual(proc.returncode, 2, proc.stderr)
        result = json.loads(proc.stdout)
        self.assertFalse(result["ok"])
        self.assertEqual(result["error_code"], "verification_failed")
        self.assertTrue(result["error"])
        self.assertTrue(result["next_actions"])


if __name__ == "__main__":
    unittest.main()
