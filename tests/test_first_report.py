# -*- coding: utf-8 -*-
"""First complete-report gate tests (ticket 05)."""
import hashlib
import json
import shutil
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
import sys
sys.path.insert(0, str(ROOT))

from core.first_report import (  # noqa: E402
    confirm_first_complete_report,
    first_report_status,
    reject_first_complete_report,
    run_first_complete_report,
)
from core.onboarding import (  # noqa: E402
    accept_draft,
    add_screenshot_requirement,
    answer_confirmation,
    approve_sample,
    create_draft,
    decide_screenshot_memory,
    finalize_draft,
    pending_confirmations,
    resolve_screenshot_requirements,
    save_draft,
    set_setting,
    submit_sample,
)
from core.profile_store import ProfileStore  # noqa: E402
from core.template_parser import inspect_template  # noqa: E402

FIXTURE = ROOT / "tests" / "fixtures" / "screenshot_adapters" / "fixture_adapter.py"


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


class FirstCompleteReportTests(unittest.TestCase):
    def setUp(self):
        self.tmp = ROOT / "tests" / "_first_report_tmp"
        shutil.rmtree(self.tmp, ignore_errors=True)
        self.tmp.mkdir(parents=True)
        self.profiles_root = self.tmp / "profiles"
        self.local_memory = self.tmp / "memory-local"
        self.local_memory.mkdir()
        self.template = self.tmp / "template.docx"
        _build_template(self.template)
        regions = [r for r in inspect_template(self.template)["regions"]
                   if r["type"] == "table_cell"]
        self.results_region = next(r for r in regions if "实验结果" in r["text"])
        self.keep_region = next(r for r in regions if "实验总结" in r["text"])
        self.results_id = self.results_region["id"]
        self.keep_id = self.keep_region["id"]
        (self.local_memory / "index.json").write_text(json.dumps({
            "schema_version": 1,
            "entries": [{
                "adapter_id": "fixture.first_report.adapter",
                "adapter_kind": "script",
                "entry": str(FIXTURE),
                "software_id": "fixture_ide",
                "software_label": "Fixture IDE",
                "scene": "fixture_calc_overlap",
                "scene_label": "Fixture 单帧重叠",
                "layout": "ide_plus_gui",
                "version": "1.0.0",
                "status": "verified",
                "verified_at": "2026-12-27T10:00:00+08:00",
                "verified_on": {"software_version": "fixture-1.0",
                                "os": "Windows", "dpi": 150},
                "reference_samples": [],
                "known_limitations": ["fixture 合成证据，仅测试用"],
            }],
        }, ensure_ascii=False), encoding="utf-8")
        self.roots = [("local", self.local_memory)]
        self.draft = create_draft(
            self.template, "数据结构", "实验报告", user="测试",
            region_ids=[self.results_id], first_learning=True)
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
        self.assertEqual(len(pending_confirmations(self.draft)), 1)
        decide_screenshot_memory(self.draft, "sr_001", "reuse",
                                 adapter_id="fixture.first_report.adapter")
        self.content = {self.part["id"]: ["1."]}
        self.report_path = self.tmp / "实验报告-完整.docx"
        self.evidence_dir = self.tmp / "evidence"

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _run(self):
        return run_first_complete_report(
            self.draft, self.content, self.report_path,
            evidence_dir=self.evidence_dir, memory_roots=self.roots,
            context={"project_dir": str(self.tmp), "fixture_mode": "success"})

    def test_complete_report_requires_explicit_confirmation_and_binds_artifacts(self):
        result = self._run()
        self.assertTrue(result["ok"], json.dumps(result, ensure_ascii=False)[:2500])
        self.assertEqual(result["status"], "pending_confirmation")
        self.assertTrue(self.report_path.is_file())
        self.assertTrue(result["report_sha256"])
        self.assertTrue(Path(result["evidence_index"]).is_file())
        self.assertTrue(any((self.tmp / "evidence").rglob("fig_calc.png")))
        # The complete report is real content + embedded figure, not sample.
        out_regions = inspect_template(self.report_path)["regions"]
        locator = self.part.get("locator")
        results_text = "\n".join(r.get("text", "") for r in out_regions
                                 if r.get("locator") == locator)
        self.assertIn("五、实验结果", results_text)
        self.assertIn("1.", results_text)
        self.assertTrue(any(r.get("media_refs") for r in out_regions
                            if r.get("locator") == locator))
        # Unselected part remains untouched (the words from the template).
        out_text = "\n".join(r.get("text", "") for r in out_regions)
        self.assertIn("保持模板原样", out_text)
        # Before confirmation, first-learning accept/finalize is blocked.
        with self.assertRaises(ValueError):
            accept_draft(self.draft)
        with self.assertRaises(ValueError):
            finalize_draft(self.draft, self.profiles_root)
        self.assertEqual(first_report_status(self.draft)["status"],
                         "pending_confirmation")
        manifest = json.loads(Path(result["manifest"]).read_text(encoding="utf-8"))
        self.assertEqual(manifest["status"], "passed")
        self.assertTrue(manifest["ok"])
        self.assertTrue(manifest["complete"])
        with self.assertRaises(ValueError):
            confirm_first_complete_report(self.draft, confirmed_by="")
        rec = confirm_first_complete_report(
            self.draft, confirmed_by="测试用户", note="已看完整报告")
        self.assertEqual(rec["status"], "confirmed")
        self.assertEqual(rec["confirmed_by"], "测试用户")
        self.assertTrue(rec["confirmed_at"])
        self.assertEqual(rec["report_sha256"], result["report_sha256"])
        accepted = accept_draft(self.draft)  # no sample needed: complete report confirmed
        self.assertEqual(accepted["status"], "accepted")
        saved = finalize_draft(accepted, self.profiles_root)
        stored = ProfileStore(self.profiles_root).load_profile(saved["profile_id"])
        self.assertEqual(stored["first_run_confirmation"]["status"], "confirmed")
        self.assertEqual(stored["first_run_confirmation"]["confirmed_by"], "测试用户")
        self.assertEqual(stored["first_run_confirmation"]["report_sha256"],
                         result["report_sha256"])
        self.assertEqual(stored["screenshot_bindings"]["bindings"][0]["decision"], "reuse")

    def test_reject_and_hash_mismatch_keep_gate_unconfirmed(self):
        result = self._run()
        self.assertTrue(result["ok"], result.get("error"))
        rec = reject_first_complete_report(self.draft, "图注太长，请重新生成",
                                           rejected_by="测试用户")
        self.assertEqual(rec["status"], "rejected")
        self.assertEqual(rec["revision"], 1)
        self.assertEqual(rec["feedback"][-1]["text"], "图注太长，请重新生成")
        with self.assertRaises(ValueError):
            confirm_first_complete_report(self.draft, confirmed_by="测试用户")
        with self.assertRaises(ValueError):
            accept_draft(self.draft)
        # Regenerate; then a tampered/different report cannot be confirmed.
        again = self._run()
        self.assertTrue(again["ok"], again.get("error"))
        self.assertEqual(self.draft["first_report"]["status"], "pending_confirmation")
        # Rejection history survives a regeneration.
        self.assertEqual(self.draft["first_report"]["revision"], 1)
        self.assertEqual(self.draft["first_report"]["feedback"][-1]["text"],
                         "图注太长，请重新生成")
        self.assertEqual(self.draft["first_report"]["rejected_by"], "测试用户")
        self.report_path.write_bytes(self.report_path.read_bytes() + b"tamper")
        with self.assertRaises(ValueError):
            confirm_first_complete_report(self.draft, confirmed_by="测试用户")
        self.assertEqual(self.draft["first_report"]["status"], "pending_confirmation")

    def test_sample_flow_cannot_substitute_for_first_complete_report(self):
        # A visibly pending sample path is not enough for a first-learning draft.
        draft = create_draft(
            self.template, "数据结构", "实验报告", user="测试",
            region_ids=[self.keep_id], first_learning=True)
        for q in list(pending_confirmations(draft)):
            if q.get("target") in ("typography", "screenshot_mode"):
                answer_confirmation(draft, q["id"])
        submit_sample(draft, {"sample": "示例样品"})
        approve_sample(draft)
        with self.assertRaises(ValueError):
            accept_draft(draft)
        self.assertIn("首次完整报告", str(self._raised_message(accept_draft, draft)))

    def test_heading_replace_is_blocked_and_after_first_preserves_heading(self):
        self.part["write_mode"] = "replace"
        blocked = self._run()
        self.assertFalse(blocked["ok"])
        self.assertEqual(blocked["error_code"], "heading_would_be_replaced")
        self.assertTrue(blocked["next_actions"])
        self.assertEqual(blocked["details"]["conflicts"][0]["part_id"],
                         self.part["id"])
        self.assertFalse(self.report_path.exists())
        self.assertNotIn("first_report", self.draft)
        self.part["write_mode"] = "after_first"
        ok = self._run()
        self.assertTrue(ok["ok"], ok.get("error"))
        regions = inspect_template(self.report_path)["regions"]
        text = "\n".join(r.get("text", "") for r in regions
                         if r.get("locator") == self.part.get("locator"))
        self.assertIn("五、实验结果", text)
        self.assertIn("1.", text)

    def test_draft_edit_invalidates_pending_and_accepted_reports(self):
        self.assertTrue(self._run()["ok"])
        set_setting(self.draft, "numbering", "word_auto")
        self.assertEqual(self.draft["first_report"]["status"], "stale")
        with self.assertRaises(ValueError):
            confirm_first_complete_report(self.draft, confirmed_by="测试用户")
        self.assertTrue(self._run()["ok"])
        confirm_first_complete_report(self.draft, confirmed_by="测试用户")
        accepted = accept_draft(self.draft)
        set_setting(accepted, "numbering", "template_order")
        self.assertEqual(accepted["first_report"]["status"], "stale")
        self.assertTrue(accepted["first_report"]["report_sha256"])
        with self.assertRaises(ValueError):
            finalize_draft(accepted, self.profiles_root)

    def _cli(self, *args):
        run = subprocess.run(
            [sys.executable, str(ROOT / "core" / "cli.py"), *map(str, args)],
            capture_output=True, text=True, encoding="utf-8")
        return run, json.loads(run.stdout) if run.stdout.lstrip().startswith("{") else {}

    def test_reuse_plan_reruns_bound_adapter_without_updating_profile(self):
        self.assertTrue(self._run()["ok"])
        confirm_first_complete_report(self.draft, confirmed_by="测试用户")
        profile = finalize_draft(accept_draft(self.draft), self.profiles_root)
        plan = self.tmp / "use.json"
        cmd, _ = self._cli("use", self.template, "--profile-id", profile["profile_id"],
                           "--profiles-root", self.profiles_root, "--out", plan)
        self.assertEqual(cmd.returncode, 0, cmd.stderr)
        observed = json.loads(plan.read_text(encoding="utf-8"))
        content = self.tmp / "content.json"
        content.write_text(json.dumps(self.content), encoding="utf-8")
        context = self.tmp / "context.json"
        context.write_text(json.dumps({"by_requirement": {"sr_001": {
            "project_dir": str(self.tmp), "fixture_mode": "success"}}}), encoding="utf-8")
        args = ("first-report-run", "--use-plan", plan, "--content", content,
                "--out", self.tmp / "reused.docx", "--memory-root", self.local_memory)
        missing, _ = self._cli(*args)
        self.assertEqual(missing.returncode, 2)
        cmd, result = self._cli(*args, "--context", context)
        self.assertEqual(cmd.returncode, 0, cmd.stderr or str(result))
        self.assertEqual(result["status"], "passed")
        self.assertNotIn("first_report", result)
        self.assertNotEqual(result["evidence_index"], self.draft["first_report"]["evidence_index"])
        stored = ProfileStore(self.profiles_root).load_profile(profile["profile_id"])
        self.assertEqual(observed["profile_version"], stored["manifest"]["profile_version"])

    def test_partial_run_does_not_require_assets_for_unselected_parts(self):
        from unittest.mock import patch
        from core.onboarding import add_part
        part = add_part(self.draft, self.keep_id)
        set_setting(self.draft, "fill_scope", [part["id"]])
        part["write_mode"] = "after_first"
        # Allow writing this selected fixture section (normally a template hint).
        part["structure_hints"] = {"template_supplied_candidate": False}
        part["label"] = "实验总结"
        with patch("core.first_report.run_adapter") as adapter:
            result = run_first_complete_report(
                self.draft, {part["id"]: ["本次实验采用独立校验步骤。"]},
                self.report_path, evidence_dir=self.evidence_dir)
        self.assertTrue(result["ok"], result)
        adapter.assert_not_called()
        self.assertEqual(self.draft["settings"]["screenshot"]["value"], "auto")

    def test_cli_first_report_embeds_and_checks_flowchart(self):
        draft = self.draft
        draft["screenshot_requirements"] = []
        part_id = self.part["id"]
        self.part.pop("figure_policy")
        self.part["content_kind"] = "prose"
        self.part["label"] = "流程图"
        set_setting(draft, "screenshot", "off")
        set_setting(draft, "flowchart", "auto")
        draft_path = self.tmp / "draft.json"
        save_draft(draft, draft_path)
        content = self.tmp / "content.json"
        content.write_text(json.dumps({part_id: ["程序读取输入并输出计算结果。"]}), encoding="utf-8")
        spec = self.tmp / "flowchart.json"
        spec.write_text(json.dumps({"nodes": [
            {"id": "start", "text": "开始", "shape": "terminal"},
            {"id": "end", "text": "结束", "shape": "terminal"}],
            "edges": [{"from": "start", "to": "end"}]}), encoding="utf-8")
        args = ("first-report-run", "--draft", draft_path, "--content", content,
                "--out", self.report_path)
        cmd, result = self._cli(*args)
        self.assertEqual(cmd.returncode, 2)
        self.assertEqual(result["error_code"], "flowchart_spec_required")
        self.assertFalse(self.report_path.exists())
        cmd, result = self._cli(*args, "--flowchart", "unselected=" + str(spec))
        self.assertEqual(cmd.returncode, 2)
        self.assertEqual(result["error_code"], "invalid_flowchart_target")
        cmd, result = self._cli(*args, "--flowchart", part_id + "=" + str(spec))
        self.assertEqual(cmd.returncode, 0, cmd.stderr or str(result))
        self.assertTrue(result["verification"]["checks"]["flowchart_assets_present"])
        self.assertEqual(result["status"], "pending_confirmation")

    def _raised_message(self, fn, *args, **kwargs):
        try:
            fn(*args, **kwargs)
        except ValueError as exc:
            return exc
        self.fail("expected ValueError")


if __name__ == "__main__":
    unittest.main()
