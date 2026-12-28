# -*- coding: utf-8 -*-
"""Adapter lifecycle: candidate -> verified, adapt copies, version pinning (ticket 06)."""
import json
import shutil
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from core.first_report import (  # noqa: E402
    confirm_first_complete_report,
    reject_first_complete_report,
    run_first_complete_report,
)
from core.onboarding import (  # noqa: E402
    accept_draft,
    add_screenshot_requirement,
    answer_confirmation,
    bind_adapted_adapter,
    create_draft,
    decide_screenshot_memory,
    finalize_draft,
    pending_confirmations,
    resolve_screenshot_requirements,
    set_setting,
)
from core.profile_store import ProfileStore  # noqa: E402
from core.screenshot_memory import (  # noqa: E402
    derive_candidate,
    find_adapter,
    register_candidate,
    verify_candidate,
)
from core.template_parser import inspect_template  # noqa: E402

FIXTURE = ROOT / "tests" / "fixtures" / "screenshot_adapters" / "fixture_adapter.py"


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
        "verified_on": {"software_version": "fixture-1.0", "os": "Windows", "dpi": 150},
        "reference_samples": [],
        "known_limitations": [],
    }
    data.update(extra)
    return data


def _build_template(path):
    from docx import Document
    doc = Document()
    doc.add_paragraph("通用实验报告")
    table = doc.add_table(rows=2, cols=1)
    cell = table.cell(0, 0)
    cell.paragraphs[0].text = "五、实验结果（包括设计效果、测试数据、运行结果等）"
    cell.add_paragraph("")
    cell = table.cell(1, 0)
    cell.paragraphs[0].text = "六、实验总结"
    cell.add_paragraph("此部分保持模板原样，不应被本次填充改动。")
    doc.save(str(path))


class AdapterLifecycleUnitTests(unittest.TestCase):
    def setUp(self):
        self.tmp = ROOT / "tests" / "_adapter_lifecycle_unit_tmp"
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

    def test_adapt_creates_candidate_without_touching_base(self):
        before = (self.local / "index.json").read_bytes()
        candidate = derive_candidate("fixture.base", memory_roots=self.roots,
                                     version="1.1.0")
        self.assertEqual(candidate["status"], "candidate")
        self.assertNotEqual(candidate["adapter_id"], "fixture.base")
        self.assertEqual(candidate["version"], "1.1.0")
        self.assertEqual(candidate["provenance"]["derived_from"], "fixture.base")
        base = find_adapter("fixture.base", roots=self.roots)
        self.assertEqual(base["status"], "verified")
        self.assertEqual(base["verified_at"], "2026-12-27T09:00:00+08:00")
        # The base entry remains in the index; the candidate was appended.
        rows = json.loads((self.local / "index.json").read_text(encoding="utf-8"))["entries"]
        self.assertEqual(len(rows), 2)
        self.assertNotEqual((self.local / "index.json").read_bytes(), before)
        self.assertEqual(len([r for r in rows if r["adapter_id"] == "fixture.base"]), 1)
        self.assertEqual(len([r for r in rows if r["adapter_id"] == candidate["adapter_id"]]), 1)

    def test_cli_derives_candidate_without_file(self):
        run = subprocess.run(
            [sys.executable, str(ROOT / "core" / "cli.py"),
             "screenshot-memory-register", "--base", "fixture.base",
             "--new-adapter-id", "fixture.derived", "--version", "1.1.0",
             "--memory-root", str(self.local)],
            capture_output=True, text=True, encoding="utf-8")
        self.assertEqual(run.returncode, 0, run.stderr or run.stdout)
        entry = json.loads(run.stdout)["entry"]
        self.assertEqual(entry["adapter_id"], "fixture.derived")
        self.assertEqual(entry["status"], "candidate")
        self.assertEqual(find_adapter("fixture.base", roots=self.roots)["status"], "verified")

    def test_duplicate_candidate_collision_is_refused(self):
        derive_candidate("fixture.base", new_adapter_id="fixture.adapt",
                         version="1.1.0", memory_roots=self.roots)
        with self.assertRaises(ValueError):
            derive_candidate("fixture.base", new_adapter_id="fixture.adapt",
                             version="1.1.0", memory_roots=self.roots)
        with self.assertRaises(ValueError):
            register_candidate(_base_entry(adapter_id="fixture.base", status="candidate"),
                               memory_roots=self.roots)

    def test_verify_candidate_promotes_and_keeps_history(self):
        cand = derive_candidate("fixture.base", memory_roots=self.roots)
        promoted = verify_candidate(
            cand["adapter_id"], version=cand["version"], memory_roots=self.roots,
            verified_by="测试用户", report_sha="a" * 64, report_path="report.docx",
            evidence_index="evidence.json", verified_on={"software_version": "fixture-2.0"})
        self.assertEqual(promoted["status"], "verified")
        self.assertEqual(promoted["verified_by"], "测试用户")
        self.assertEqual(promoted["verification_report_sha256"], "a" * 64)
        self.assertEqual(len(promoted["verification_history"]), 1)
        stored = find_adapter(cand["adapter_id"], roots=self.roots)
        self.assertEqual(stored["status"], "verified")
        self.assertEqual(stored["verified_on"]["software_version"], "fixture-2.0")
        # Base entry still intact and independent.
        self.assertEqual(find_adapter("fixture.base", roots=self.roots)["status"], "verified")
        # Idempotent for already verified.
        again = verify_candidate(cand["adapter_id"], version=cand["version"],
                                 memory_roots=self.roots, verified_by="x",
                                 report_sha="b" * 64)
        self.assertEqual(again["status"], "verified")
        self.assertEqual(again["verification_report_sha256"], "a" * 64)

    def test_ported_cannot_be_promoted_by_plain_confirmation(self):
        (self.local / "index.json").write_text(json.dumps({
            "schema_version": 1,
            "entries": [_base_entry(adapter_id="fixture.ported",
                                    status="ported")],
        }, ensure_ascii=False), encoding="utf-8")
        with self.assertRaises(ValueError):
            verify_candidate("fixture.ported", memory_roots=self.roots,
                             verified_by="测试用户", report_sha="a" * 64)
        self.assertEqual(find_adapter("fixture.ported", roots=self.roots)["status"], "ported")

    def test_version_pinning_returns_the_requested_revision(self):
        register_candidate(_base_entry(version="2.0.0", status="candidate"),
                           memory_roots=self.roots)
        old = find_adapter("fixture.base", version="1.0.0", roots=self.roots)
        new = find_adapter("fixture.base", version="2.0.0", roots=self.roots)
        self.assertEqual(old["status"], "verified")
        self.assertEqual(new["status"], "candidate")
        self.assertEqual(find_adapter("fixture.base", roots=self.roots)["version"], "1.0.0")

    def test_builtin_candidate_promotes_to_local_verified_without_mutating_builtin(self):
        builtin = self.tmp / "builtin"
        (builtin / "adapters" / "fixture").mkdir(parents=True)
        shutil.copy2(FIXTURE, builtin / "adapters" / "fixture" / "adapter.py")
        (builtin / "samples").mkdir()
        (builtin / "samples" / "fig.png").write_bytes(b"sample")
        (builtin / "index.json").write_text(json.dumps({
            "schema_version": 1,
            "entries": [_base_entry(
                adapter_id="fixture.builtin_candidate",
                entry="adapter.py", adapter_dir="adapters/fixture",
                status="candidate", version="0.1.0",
                reference_samples=["samples/fig.png"])],
        }, ensure_ascii=False), encoding="utf-8")
        builtin_before = (builtin / "index.json").read_bytes()
        roots = [("builtin", builtin), ("local", self.local)]
        promoted = verify_candidate(
            "fixture.builtin_candidate", version="0.1.0", memory_roots=roots,
            verified_by="测试用户", report_sha="c" * 64)
        self.assertEqual(promoted["status"], "verified")
        self.assertEqual((builtin / "index.json").read_bytes(), builtin_before)
        self.assertEqual(find_adapter("fixture.builtin_candidate",
                                      roots=[("builtin", builtin)])["status"],
                         "candidate")
        found = find_adapter("fixture.builtin_candidate", version="0.1.0",
                             roots=roots)
        self.assertEqual(found["source"], "local")
        self.assertEqual(found["status"], "verified")
        self.assertTrue(Path(found["entry"]).is_absolute())
        self.assertTrue(Path(found["adapter_dir"]).is_absolute())
        self.assertTrue(Path(found["reference_samples"][0]).is_absolute())
        self.assertTrue(Path(found["entry"]).is_file())


class AdapterLifecycleEndToEndTests(unittest.TestCase):
    def setUp(self):
        self.tmp = ROOT / "tests" / "_adapter_lifecycle_e2e_tmp"
        shutil.rmtree(self.tmp, ignore_errors=True)
        self.tmp.mkdir(parents=True)
        self.profiles_root = self.tmp / "profiles"
        self.local = self.tmp / "local"
        self.local.mkdir()
        self.roots = [("local", self.local)]
        (self.local / "index.json").write_text(json.dumps({
            "schema_version": 1, "entries": [_base_entry()],
        }, ensure_ascii=False), encoding="utf-8")
        self.template = self.tmp / "template.docx"
        _build_template(self.template)
        self.region = next(r for r in inspect_template(self.template)["regions"]
                           if r["type"] == "table_cell" and "实验结果" in r["text"])
        self.draft = create_draft(self.template, "数据结构", "实验报告", user="测试",
                                  region_ids=[self.region["id"]], first_learning=True)
        self.part = self.draft["contract"]["parts"][0]
        self.part["content_kind"] = "figure_slots"
        self.part["figure_policy"] = {
            "kind": "screenshots", "required": True, "allow_prose": False,
            "layout": "ide_plus_gui",
            "items": [{"slot": "1.", "caption": "计算结果"}],
        }
        self.part["write_mode"] = "after_first"
        set_setting(self.draft, "screenshot", "auto")
        set_setting(self.draft, "screenshot_mode", "ide_plus_gui")
        set_setting(self.draft, "flowchart", "off")
        for q in list(pending_confirmations(self.draft)):
            if q.get("target") == "screenshot_mode":
                answer_confirmation(self.draft, q["id"], "ide_plus_gui")
        tq = next(q for q in pending_confirmations(self.draft)
                  if q.get("target") == "typography")
        answer_confirmation(self.draft, tq["id"])
        add_screenshot_requirement(
            self.draft, part_id=self.part["id"], slot="1.",
            software_id="fixture_ide", scene="fixture_calc_overlap",
            layout="ide_plus_gui", software_label="Fixture IDE",
            description="计算器 3+5=8",
            params={"fixture_mode": "success"})
        resolve_screenshot_requirements(self.draft, roots=self.roots)
        decide_screenshot_memory(self.draft, "sr_001", "adapt",
                                 adapter_id="fixture.base")
        self.candidate = derive_candidate("fixture.base",
                                          new_adapter_id="fixture.base.adapted",
                                          version="1.1.0",
                                          memory_roots=self.roots)
        bind_adapted_adapter(self.draft, "sr_001", "fixture.base.adapted",
                             adapter_version="1.1.0", memory_roots=self.roots)
        self.report_path = self.tmp / "完整报告.docx"
        self.content = {self.part["id"]: ["1."]}
        self.evidence_dir = self.tmp / "evidence"

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _run(self):
        return run_first_complete_report(
            self.draft, self.content, self.report_path,
            evidence_dir=self.evidence_dir, memory_roots=self.roots,
            context={"project_dir": str(self.tmp), "fixture_mode": "success"})

    def _status(self, adapter_id, version="1.1.0"):
        return find_adapter(adapter_id, version=version, roots=self.roots)["status"]

    def test_candidate_promotes_only_after_first_report_confirmation(self):
        base_before = find_adapter("fixture.base", roots=self.roots)
        result = self._run()
        self.assertTrue(result["ok"], result.get("error"))
        self.assertEqual(result["first_report"]["adapter_bindings"][0]["adapter_id"],
                         "fixture.base.adapted")
        self.assertEqual(self._status("fixture.base.adapted"), "candidate")
        # Rejecting keeps candidate and leaves gate unconfirmed.
        reject_first_complete_report(self.draft, "修改后再确认")
        self.assertEqual(self._status("fixture.base.adapted"), "candidate")
        with self.assertRaises(ValueError):
            confirm_first_complete_report(self.draft, confirmed_by="测试用户")
        # Regenerate and confirm; candidate becomes verified, base untouched.
        again = self._run()
        self.assertTrue(again["ok"], again.get("error"))
        rec = confirm_first_complete_report(
            self.draft, confirmed_by="测试用户", memory_roots=self.roots,
            note="已看完整报告")
        self.assertEqual(rec["status"], "confirmed")
        self.assertTrue(any(p.get("result") == "promoted_verified"
                            for p in rec.get("promotions", [])))
        candidate = find_adapter("fixture.base.adapted", version="1.1.0",
                                 roots=self.roots)
        self.assertEqual(candidate["status"], "verified")
        self.assertEqual(candidate["verified_by"], "测试用户")
        self.assertEqual(candidate["verification_report_sha256"],
                         again["report_sha256"])
        self.assertEqual(candidate["verification_report_path"], str(self.report_path))
        self.assertTrue(candidate["verified_at"])
        base_after = find_adapter("fixture.base", roots=self.roots)
        self.assertEqual(base_after["verified_at"], base_before["verified_at"])
        self.assertEqual(base_after["status"], "verified")
        # Profile binding pins the adapted adapter + version.
        accepted = accept_draft(self.draft)
        saved = finalize_draft(accepted, self.profiles_root)
        stored = ProfileStore(self.profiles_root).load_profile(saved["profile_id"])
        binding = stored["screenshot_bindings"]["bindings"][0]
        self.assertEqual(binding["adapter_id"], "fixture.base.adapted")
        self.assertEqual(binding["adapter_version"], "1.1.0")
        self.assertEqual(binding["decision"], "adapt")
        self.assertEqual(stored["first_run_confirmation"]["status"], "confirmed")
        # A later candidate/version does not change the old binding.
        verify_candidate("fixture.base.adapted", version="1.1.0",
                         memory_roots=self.roots, verified_by="测试用户",
                         report_sha="x" * 64)
        newer = derive_candidate("fixture.base.adapted", new_adapter_id="fixture.base.adapted.v2",
                                 version="2.0.0", memory_roots=self.roots)
        self.assertEqual(newer["status"], "candidate")
        self.assertEqual(stored["screenshot_bindings"]["bindings"][0]["adapter_version"],
                         "1.1.0")
        self.assertEqual(find_adapter("fixture.base.adapted", version="1.1.0",
                                      roots=self.roots)["status"], "verified")

    def test_binding_rejects_wrong_software_scene_or_non_candidate(self):
        with self.assertRaises(ValueError):
            bind_adapted_adapter(self.draft, "sr_001", "fixture.base",  # already verified
                                 memory_roots=self.roots)
        # A candidate with another scene cannot be bound.
        other = derive_candidate("fixture.base", new_adapter_id="fixture.other",
                                 version="1.0.0", memory_roots=self.roots,
                                 overrides={"scene": "another_scene"})
        with self.assertRaises(ValueError):
            bind_adapted_adapter(self.draft, "sr_001", other["adapter_id"],
                                 memory_roots=self.roots)


if __name__ == "__main__":
    unittest.main()
