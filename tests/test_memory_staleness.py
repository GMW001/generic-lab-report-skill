# -*- coding: utf-8 -*-
"""Staleness detection, revalidation and no-silent-fallback tests (ticket 07)."""
import json
import shutil
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from core.onboarding import (  # noqa: E402
    add_screenshot_requirement,
    answer_confirmation,
    create_draft,
    decide_screenshot_memory,
    pending_confirmations,
    resolve_screenshot_requirements,
)
from core.screenshot_memory import (  # noqa: E402
    find_adapter,
    mark_memory_stale,
    memory_compatibility,
    revalidate_memory,
)
from core.template_parser import inspect_template  # noqa: E402

FIXTURE = ROOT / "tests" / "fixtures" / "screenshot_adapters" / "fixture_adapter.py"
SAMPLE = ROOT / "domains" / "pdsu-data-structures" / "assets" / "report_base.docx"


def _base_entry(**extra):
    data = {
        "adapter_id": "fixture.base",
        "adapter_kind": "script",
        "entry": str(FIXTURE),
        "software_id": "fixture_ide",
        "software_label": "Fixture IDE",
        "scene": "fixture_calc_overlap",
        "scene_label": "Fixture 单帧重叠",
        "layout": "ide_plus_gui",
        "version": "1.0.0",
        "status": "verified",
        "verified_at": "2026-12-27T09:00:00+08:00",
        "verified_on": {"software_version": "2026.2.1", "os": "Windows 11", "dpi": 150},
        "reference_samples": [],
        "reference_sample_sha256": "sample-old",
        "verification_history": [{"at": "2026-12-27T09:00:00+08:00",
                                  "kind": "initial"}],
    }
    data.update(extra)
    return data


class CompatibilityTests(unittest.TestCase):
    def test_unchanged_context_is_compatible_and_missing_context_is_unknown(self):
        entry = _base_entry()
        compat = memory_compatibility(entry, {
            "software_version": "2026.2.1", "os": "Windows 11", "dpi": 150,
            "reference_sample_sha256": "sample-old"})
        self.assertTrue(compat["compatible"])
        self.assertFalse(compat["needs_revalidation"])
        self.assertEqual(compat["reasons"], [])
        self.assertTrue(memory_compatibility(entry, {})["compatible"])

    def test_version_os_dpi_and_sample_changes_are_detected(self):
        entry = _base_entry()
        cases = [
            ({"software_version": "2026.3.0"}, "software_version_changed"),
            ({"os": "Windows 10"}, "os_changed"),
            ({"dpi": 120}, "dpi_changed"),
            ({"reference_sample_sha256": "sample-new"}, "reference_sample_changed"),
        ]
        for context, code in cases:
            compat = memory_compatibility(entry, context)
            self.assertFalse(compat["compatible"], context)
            self.assertTrue(compat["needs_revalidation"], context)
            self.assertIn(code, compat["reason_codes"], (context, compat))

    def test_version_compatibility_range_and_allowed_list(self):
        ranged = _base_entry(compatibility={"software_version_range": {
            "min": "2026.1.0", "max": "2026.9.0"}})
        self.assertTrue(memory_compatibility(ranged, {"software_version": "2026.2.1"})["compatible"])
        out = memory_compatibility(ranged, {"software_version": "2027.0.0"})
        self.assertIn("software_version_changed", out["reason_codes"])
        listed = _base_entry(compatibility={"software_versions": ["2026.2.1", "2026.2.2"],
                                            "os": ["Windows 11"], "dpi": [150]})
        self.assertTrue(memory_compatibility(listed, {"software_version": "2026.2.2"})["compatible"])
        bad = memory_compatibility(listed, {"software_version": "2026.2.3", "dpi": 100})
        self.assertIn("software_version_changed", bad["reason_codes"])
        self.assertIn("dpi_changed", bad["reason_codes"])

    def test_stale_and_ported_always_need_revalidation(self):
        for status in ("stale", "ported"):
            compat = memory_compatibility(_base_entry(status=status), {})
            self.assertTrue(compat["needs_revalidation"], status)
        self.assertIn("entry_stale", memory_compatibility(
            _base_entry(status="stale"), {})["reason_codes"])


class StalenessAndRevalidationTests(unittest.TestCase):
    def setUp(self):
        self.tmp = ROOT / "tests" / "_memory_staleness_tmp"
        shutil.rmtree(self.tmp, ignore_errors=True)
        self.tmp.mkdir(parents=True)
        self.local = self.tmp / "local"
        self.local.mkdir()
        self.roots = [("local", self.local)]
        (self.local / "index.json").write_text(json.dumps({
            "schema_version": 1, "entries": [_base_entry()],
        }, ensure_ascii=False), encoding="utf-8")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _context(self, **extra):
        ctx = {"software_version": "2026.2.1", "os": "Windows 11",
               "dpi": 150, "project_dir": str(self.tmp),
               "fixture_mode": "success"}
        ctx.update(extra)
        return ctx

    def test_mark_stale_preserves_verified_history(self):
        before = find_adapter("fixture.base", roots=self.roots)
        marked = mark_memory_stale(
            "fixture.base", version="1.0.0", memory_roots=self.roots,
            reasons=[{"code": "software_version_changed", "message": "2026.3.0"}])
        self.assertEqual(marked["status"], "stale")
        self.assertEqual(marked["previous_status"], "verified")
        self.assertEqual(marked["verified_at"], before["verified_at"])
        self.assertEqual(marked["verification_history"], before["verification_history"])
        self.assertIn("software_version_changed",
                      [r["code"] for r in marked["stale_reasons"]])
        stored = find_adapter("fixture.base", roots=self.roots)
        self.assertEqual(stored["status"], "stale")

    def test_revalidation_success_restores_verified_and_records_version(self):
        mark_memory_stale("fixture.base", memory_roots=self.roots,
                          reasons=[{"code": "software_version_changed",
                                    "message": "old"}])
        result = revalidate_memory(
            "fixture.base", memory_roots=self.roots,
            requirement={"part_id": "part_1", "slot": "1."},
            context=self._context(software_version="2026.3.0"),
            out_dir=self.tmp / "reval_ok", verified_by="测试用户")
        self.assertTrue(result["ok"], json.dumps(result, ensure_ascii=False)[:1200])
        self.assertTrue(result["revalidated"])
        entry = find_adapter("fixture.base", roots=self.roots)
        self.assertEqual(entry["status"], "verified")
        self.assertEqual(entry["verified_on"]["software_version"], "2026.3.0")
        self.assertEqual(entry["verified_by"], "测试用户")
        self.assertEqual(entry["stale_reasons"], [])
        self.assertTrue(entry["last_revalidated_at"])
        self.assertTrue(any(h.get("kind") == "revalidation"
                            for h in entry["verification_history"]))
        self.assertTrue((self.tmp / "reval_ok" / "run.json").is_file())

    def test_revalidation_failure_keeps_stale_and_returns_next_actions(self):
        mark_memory_stale("fixture.base", memory_roots=self.roots,
                          reasons=[{"code": "dpi_changed", "message": "old"}])
        result = revalidate_memory(
            "fixture.base", memory_roots=self.roots,
            requirement={"part_id": "part_1", "slot": "1."},
            context=self._context(fixture_mode="gate_fail"),
            out_dir=self.tmp / "reval_fail", verified_by="测试用户")
        self.assertFalse(result["ok"])
        self.assertFalse(result["revalidated"])
        self.assertEqual(result["error_code"], "verification_failed")
        self.assertTrue(result["next_actions"])
        entry = find_adapter("fixture.base", roots=self.roots)
        self.assertEqual(entry["status"], "stale")
        self.assertIn("revalidation_failed",
                      [r["code"] for r in entry["stale_reasons"]])
        self.assertFalse(entry.get("last_revalidated_at"))

    def test_revalidation_can_promote_candidate(self):
        (self.local / "index.json").write_text(json.dumps({
            "schema_version": 1,
            "entries": [_base_entry(status="candidate", verified_on={})],
        }, ensure_ascii=False), encoding="utf-8")
        result = revalidate_memory(
            "fixture.base", memory_roots=self.roots,
            requirement={"part_id": "part_1", "slot": "1."},
            context=self._context(software_version="2026.2.1"),
            out_dir=self.tmp / "reval_candidate", verified_by="测试用户")
        self.assertTrue(result["ok"], result.get("error"))
        self.assertEqual(find_adapter("fixture.base", roots=self.roots)["status"],
                         "verified")


class StaleMemoryOnboardingTests(unittest.TestCase):
    def setUp(self):
        self.tmp = ROOT / "tests" / "_memory_staleness_onboarding_tmp"
        shutil.rmtree(self.tmp, ignore_errors=True)
        self.tmp.mkdir(parents=True)
        self.local = self.tmp / "local"
        self.local.mkdir()
        self.roots = [("local", self.local)]
        (self.local / "index.json").write_text(json.dumps({
            "schema_version": 1, "entries": [_base_entry()],
        }, ensure_ascii=False), encoding="utf-8")
        self.region = next(r for r in inspect_template(SAMPLE)["regions"]
                           if r["type"] == "table_cell" and "实验设计方案" in r["text"])
        self.draft = create_draft(SAMPLE, "数据结构", "实验报告", user="测试",
                                  region_ids=[self.region["id"]])
        self.part = self.draft["contract"]["parts"][0]
        self._add()

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _add(self, **params):
        base = {"software_version": "2026.3.0", "os": "Windows 11", "dpi": 150,
                "fixture_mode": "success", "project_dir": str(self.tmp)}
        base.update(params)
        return add_screenshot_requirement(
            self.draft, part_id=self.part["id"], slot="1.",
            software_id="fixture_ide", scene="fixture_calc_overlap",
            layout="ide_plus_gui", description="fixture", params=base)

    def test_mismatch_marks_local_memory_stale_blocks_reuse_and_offers_adapt(self):
        result = resolve_screenshot_requirements(self.draft, roots=self.roots)
        entry = find_adapter("fixture.base", roots=self.roots)
        self.assertEqual(entry["status"], "stale")
        q = result["pending_questions"][0]
        self.assertEqual(q["recommended_adapter_id"], None)
        self.assertIn("重新适配", q["recommendation"])
        self.assertIn("需复验", q["question"])
        self.assertTrue(any(c.get("needs_revalidation")
                            for c in result["requirements"][0]["candidates"]))
        with self.assertRaises(ValueError):
            decide_screenshot_memory(self.draft, "sr_001", "reuse",
                                     adapter_id="fixture.base")
        # Accepting the recommendation re-adapts instead of silently using stale.
        answered = answer_confirmation(self.draft, q["id"])
        self.assertEqual(answered["status"], "confirmed")
        req = self.draft["screenshot_requirements"][0]
        self.assertEqual(req["memory_decision"], "new")
        self.assertIsNone(req["adapter_id"])

    def test_revalidate_then_refresh_allows_reuse(self):
        resolve_screenshot_requirements(self.draft, roots=self.roots)
        self.assertEqual(find_adapter("fixture.base", roots=self.roots)["status"],
                         "stale")
        req = self.draft["screenshot_requirements"][0]
        result = revalidate_memory(
            "fixture.base", memory_roots=self.roots, requirement=req,
            context=dict(req.get("params") or {}),
            out_dir=self.tmp / "revalidate", verified_by="测试用户")
        self.assertTrue(result["ok"], result.get("error"))
        self.assertEqual(find_adapter("fixture.base", roots=self.roots)["status"],
                         "verified")
        refreshed = resolve_screenshot_requirements(self.draft, roots=self.roots)
        q = refreshed["pending_questions"][0]
        self.assertEqual(q["recommended_adapter_id"], "fixture.base")
        self.assertNotIn("需复验", q["question"])
        req = decide_screenshot_memory(self.draft, "sr_001", "reuse",
                                       adapter_id="fixture.base")
        self.assertEqual(req["status"], "adapter_selected")
        self.assertEqual(req["adapter_version"], "1.0.0")


if __name__ == "__main__":
    unittest.main()
