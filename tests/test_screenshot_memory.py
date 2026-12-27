# -*- coding: utf-8 -*-
"""Screenshot memory + onboarding requirement tests (ticket 04)."""
import json
import os
import shutil
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from core.onboarding import (  # noqa: E402
    accept_draft,
    add_screenshot_requirement,
    answer_confirmation,
    approve_sample,
    create_draft,
    decide_screenshot_memory,
    finalize_draft,
    load_draft,
    pending_confirmations,
    reopen_profile,
    resolve_screenshot_requirements,
    save_draft,
    submit_sample,
)
from core.profile_store import ProfileStore  # noqa: E402
from core.usage import resolve_usage  # noqa: E402
from core.screenshot_memory import (  # noqa: E402
    memory_card,
    match_memory,
    resolve_adapter_descriptor,
)
from core.template_parser import inspect_template  # noqa: E402

SAMPLE = ROOT / "domains" / "pdsu-data-structures" / "assets" / "report_base.docx"


def _entry(adapter_id, software_id="pycharm", scene="tk_single_frame_overlap",
           status="verified", **extra):
    data = {
        "adapter_id": adapter_id,
        "adapter_kind": "script",
        "entry": "adapters/%s/adapter.py" % adapter_id.replace(".", "_"),
        "software_id": software_id,
        "software_label": "PyCharm" if software_id == "pycharm" else software_id,
        "scene": scene,
        "scene_label": "Tk GUI 单帧重叠" if scene == "tk_single_frame_overlap" else scene,
        "layout": "ide_plus_gui",
        "version": "1.0.0",
        "status": status,
        "verified_at": "2026-12-26T10:00:00+08:00",
        "verified_on": {"software_version": "2026.2.1", "os": "Windows 11", "dpi": 150},
        "reference_samples": ["samples/fig.png"],
        "known_limitations": ["仅 Windows 桌面"],
        "description": "PyCharm + Tk 单帧重叠",
    }
    data.update(extra)
    return data


class ScreenshotMemoryStoreTests(unittest.TestCase):
    def setUp(self):
        self.tmp = ROOT / "tests" / "_screenshot_memory_tmp"
        shutil.rmtree(self.tmp, ignore_errors=True)
        self.tmp.mkdir(parents=True)
        self.shared = self.tmp / "shared"
        self.local = self.tmp / "local"
        self.shared.mkdir()
        self.local.mkdir()
        self.roots = [("shared", self.shared), ("local", self.local)]
        self._write_index(self.shared, [
            _entry("pycharm.shared", status="verified"),
            _entry("codeblocks.console", software_id="codeblocks", scene="console",
                   layout="single_window"),
        ])
        self._write_index(self.local, [
            _entry("pycharm.local", status="candidate",
                   reference_samples=["samples/local.png"]),
        ])
        (self.shared / "adapters" / "pycharm_shared" / "adapter.py").parent.mkdir(
            parents=True, exist_ok=True)
        (self.shared / "adapters" / "pycharm_shared" / "adapter.py").write_text(
            "print('adapter')\n", encoding="utf-8")
        (self.shared / "samples").mkdir(exist_ok=True)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _write_index(self, root, entries):
        (root / "index.json").write_text(
            json.dumps({"schema_version": 1, "entries": entries}, ensure_ascii=False),
            encoding="utf-8")

    def test_matches_both_sources_sorted_and_cards_show_provenance(self):
        matches = match_memory("pycharm", "tk_single_frame_overlap", roots=self.roots)
        self.assertEqual([e["adapter_id"] for e in matches],
                         ["pycharm.shared", "pycharm.local"])
        self.assertEqual([e["source"] for e in matches], ["shared", "local"])
        card = memory_card(matches[0])
        self.assertEqual(card["source"], "shared")
        self.assertEqual(card["status"], "verified")
        self.assertEqual(card["adapter_id"], "pycharm.shared")
        for word in ("来源", "软件", "场景", "版本", "状态", "验证时间", "样张", "已知限制"):
            self.assertIn(word, card["card_text"])
        self.assertTrue(card["reference_samples"][0].endswith("samples\\fig.png")
                        or card["reference_samples"][0].endswith("samples/fig.png"))
        local_card = memory_card(matches[1])
        self.assertEqual(local_card["status_label"], "候选（未验证）")

    def test_find_by_scene_and_no_match(self):
        self.assertEqual(len(match_memory("codeblocks", "console", roots=self.roots)), 1)
        self.assertEqual(match_memory("pycharm", "console", roots=self.roots), [])
        self.assertEqual(match_memory("console", "pycharm", roots=self.roots), [])

    def test_resolve_adapter_descriptor_paths_without_store_keys(self):
        entry = match_memory("pycharm", "tk_single_frame_overlap", roots=self.roots)[0]
        desc = resolve_adapter_descriptor(entry)
        self.assertNotIn("_root", desc)
        self.assertNotIn("source", desc)
        self.assertTrue(Path(desc["entry"]).is_absolute())
        self.assertTrue(Path(desc["adapter_dir"]).is_absolute())
        self.assertEqual(desc["adapter_id"], "pycharm.shared")

    def test_missing_root_is_ignored(self):
        missing = self.tmp / "does-not-exist"
        matches = match_memory("pycharm", "tk_single_frame_overlap",
                               roots=[("local", missing)])
        self.assertEqual(matches, [])


class ScreenshotRequirementOnboardingTests(unittest.TestCase):
    def setUp(self):
        self.tmp = ROOT / "tests" / "_screenshot_requirements_tmp"
        shutil.rmtree(self.tmp, ignore_errors=True)
        self.tmp.mkdir(parents=True)
        self.profiles_root = self.tmp / "profiles"
        self.shared = self.tmp / "shared"
        self.local = self.tmp / "local"
        self.shared.mkdir()
        self.local.mkdir()
        self.roots = [("shared", self.shared), ("local", self.local)]
        (self.shared / "index.json").write_text(json.dumps({
            "schema_version": 1,
            "entries": [_entry("pycharm.shared")],
        }, ensure_ascii=False), encoding="utf-8")
        (self.local / "index.json").write_text(json.dumps({
            "schema_version": 1,
            "entries": [_entry("pycharm.local", status="candidate")],
        }, ensure_ascii=False), encoding="utf-8")
        self.region = next(r for r in inspect_template(SAMPLE)["regions"]
                           if r["type"] == "table_cell" and "实验设计方案" in r["text"])
        self.draft = create_draft(SAMPLE, "数据结构", "实验报告", user="测试",
                                  region_ids=[self.region["id"]])
        self.part = self.draft["contract"]["parts"][0]

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _add(self, **extra):
        data = {
            "part_id": self.part["id"], "slot": "1.",
            "software_id": "pycharm", "scene": "tk_single_frame_overlap",
            "layout": "ide_plus_gui", "description": "计算器 3+5=8",
        }
        data.update(extra)
        return add_screenshot_requirement(self.draft, **data)

    def _approve_sample(self):
        submit_sample(self.draft, {"sample": "示例样品"})
        approve_sample(self.draft)

    def test_requirement_comes_from_selected_part_and_resolve_shows_cards(self):
        req = self._add()
        self.assertEqual(req["requirement_id"], "sr_001")
        self.assertEqual(req["part_id"], self.part["id"])
        result = resolve_screenshot_requirements(self.draft, roots=self.roots)
        pending = result["pending_questions"]
        self.assertEqual(len(pending), 1)
        q = pending[0]
        self.assertEqual(q["target"], "screenshot_memory")
        self.assertEqual(q["requirement_id"], "sr_001")
        self.assertEqual(q["candidate_adapter_ids"],
                         ["pycharm.shared", "pycharm.local"])
        self.assertEqual(q["recommended_adapter_id"], "pycharm.shared")
        self.assertIn("pycharm.shared", q["question"])
        self.assertIn("共享库", q["question"])
        self.assertIn("本地记忆", q["question"])

    def test_user_can_select_non_recommended_memory_and_it_binds(self):
        self._add()
        resolve_screenshot_requirements(self.draft, roots=self.roots)
        req = decide_screenshot_memory(self.draft, "sr_001", "reuse",
                                       adapter_id="pycharm.local")
        self.assertEqual(req["memory_decision"], "reuse")
        self.assertEqual(req["adapter_id"], "pycharm.local")
        self.assertEqual(req["adapter_version"], "1.0.0")
        self.assertFalse(any(q.get("target") == "screenshot_memory"
                             for q in pending_confirmations(self.draft)))
        self._approve_sample()
        accepted = accept_draft(self.draft, use_recommendations=True)
        result = finalize_draft(accepted, self.profiles_root)
        stored = ProfileStore(self.profiles_root).load_profile(result["profile_id"])
        binding = stored["screenshot_bindings"]["bindings"][0]
        self.assertEqual(binding["decision"], "reuse")
        self.assertEqual(binding["adapter_id"], "pycharm.local")
        self.assertEqual(binding["slot"], "1.")
        self.assertTrue(stored["screenshot_bindings"]["all_decided"])
        self.assertEqual(stored["screenshot_bindings"]["requirements"][0]["part_id"],
                         self.part["id"])

    def test_no_match_enters_new_without_empty_reuse_question(self):
        self._add(software_id="pycharm", scene="tk_unknown_scene")
        result = resolve_screenshot_requirements(self.draft, roots=self.roots)
        self.assertEqual(result["pending_questions"], [])
        req = result["requirements"][0]
        self.assertEqual(req["memory_decision"], "new")
        self.assertEqual(req["status"], "needs_adaptation")
        self.assertEqual(req["decision_source"], "no_memory")
        self.assertFalse(any(q.get("target") == "screenshot_memory"
                             for q in pending_confirmations(self.draft)))

    def test_adapt_keeps_original_memory_unchanged_and_allows_new(self):
        self._add()
        resolve_screenshot_requirements(self.draft, roots=self.roots)
        before = (self.shared / "index.json").read_bytes()
        req = decide_screenshot_memory(self.draft, "sr_001", "adapt",
                                       adapter_id="pycharm.shared")
        self.assertEqual(req["memory_decision"], "adapt")
        self.assertEqual(req["base_adapter_id"], "pycharm.shared")
        self.assertIsNone(req["adapter_id"])
        self.assertEqual(req["status"], "needs_adaptation")
        self.assertEqual((self.shared / "index.json").read_bytes(), before)
        req2 = decide_screenshot_memory(self.draft, "sr_001", "new")
        self.assertEqual(req2["memory_decision"], "new")
        self.assertIsNone(req2["base_adapter_id"])

    def test_accept_blocks_on_unresolved_memory_choice_then_recommendation_works(self):
        self._add()
        resolve_screenshot_requirements(self.draft, roots=self.roots)
        self._approve_sample()
        with self.assertRaises(ValueError):
            accept_draft(self.draft)
        accepted = accept_draft(self.draft, use_recommendations=True)
        req = accepted["screenshot_requirements"][0]
        self.assertEqual(req["memory_decision"], "reuse")
        self.assertEqual(req["adapter_id"], "pycharm.shared")
        self.assertEqual(pending_confirmations(accepted), [])

    def test_finalized_profile_reuses_bindings_without_reasking(self):
        self._add()
        resolve_screenshot_requirements(self.draft, roots=self.roots)
        decide_screenshot_memory(self.draft, "sr_001", "reuse",
                                 adapter_id="pycharm.shared")
        self._approve_sample()
        accepted = accept_draft(self.draft, use_recommendations=True)
        result = finalize_draft(accepted, self.profiles_root)
        reopened = reopen_profile(result["profile_id"], self.profiles_root)
        self.assertEqual(len(reopened["screenshot_requirements"]), 1)
        self.assertEqual(reopened["screenshot_requirements"][0]["adapter_id"],
                         "pycharm.shared")
        # Later same-template use resolves the saved binding and does not put a
        # memory confirmation question in front of the user again.
        self.assertFalse(any(q.get("target") == "screenshot_memory"
                             for q in reopened.get("needs_confirmation", [])))
        used = resolve_usage(SAMPLE, self.profiles_root, "数据结构", "实验报告")
        self.assertEqual(used["status"], "matched")
        self.assertEqual(used["screenshot_bindings"]["bindings"][0]["adapter_id"],
                         "pycharm.shared")

    def test_requirement_only_for_selected_part(self):
        with self.assertRaises(ValueError):
            self._add(part_id="part_not_in_scope")

    def test_generic_answer_confirmation_handles_memory_choice(self):
        self._add()
        resolve_screenshot_requirements(self.draft, roots=self.roots)
        q = next(q for q in pending_confirmations(self.draft)
                 if q["target"] == "screenshot_memory")
        answered = answer_confirmation(self.draft, q["id"], "重新适配")
        self.assertEqual(answered["status"], "confirmed")
        req = self.draft["screenshot_requirements"][0]
        self.assertEqual(req["memory_decision"], "new")
        self.assertFalse(any(x.get("target") == "screenshot_memory"
                             for x in pending_confirmations(self.draft)))


class ScreenshotRequirementCliTests(unittest.TestCase):
    def setUp(self):
        self.tmp = ROOT / "tests" / "_screenshot_requirements_cli_tmp"
        shutil.rmtree(self.tmp, ignore_errors=True)
        self.tmp.mkdir(parents=True)
        self.local = self.tmp / "local-memory"
        self.local.mkdir()
        (self.local / "index.json").write_text(json.dumps({
            "schema_version": 1,
            "entries": [_entry("pycharm.localcli", status="verified")],
        }, ensure_ascii=False), encoding="utf-8")
        self.region = next(r for r in inspect_template(SAMPLE)["regions"]
                           if r["type"] == "table_cell" and "实验设计方案" in r["text"])
        self.draft_path = self.tmp / "draft.json"
        draft = create_draft(SAMPLE, "数据结构", "实验报告", user="测试",
                             region_ids=[self.region["id"]])
        save_draft(draft, self.draft_path)
        self.part_id = draft["contract"]["parts"][0]["id"]
        self.env = dict(os.environ,
                        LAB_REPORT_SCREENSHOT_MEMORY_ROOT=str(self.local))
        self.cli = [sys.executable, str(ROOT / "core" / "cli.py")]

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _run(self, *args):
        return subprocess.run(self.cli + list(args), capture_output=True,
                              text=True, encoding="utf-8", errors="replace",
                              env=self.env)

    def test_cli_register_resolve_and_decide(self):
        spec = self.tmp / "requirements.json"
        spec.write_text(json.dumps({"requirements": [{
            "part_id": self.part_id, "slot": "1.", "software_id": "pycharm",
            "software_label": "PyCharm", "scene": "tk_single_frame_overlap",
            "layout": "ide_plus_gui", "description": "计算器 3+5=8",
            "interaction_steps": ["输入 3+5", "按 ="],
        }]}, ensure_ascii=False), encoding="utf-8")
        r = self._run("screenshot-requirements", "--draft", str(self.draft_path),
                      "--spec", str(spec))
        self.assertEqual(r.returncode, 0, r.stderr)
        out = json.loads(r.stdout)
        self.assertEqual(out["added_requirement_ids"], ["sr_001"])
        self.assertEqual(len(out["pending_questions"]), 1)
        q = out["pending_questions"][0]
        self.assertEqual(q["requirement_id"], "sr_001")
        self.assertIn("pycharm.localcli", q["question"])
        # non-parameter extra requirement fields were preserved as params
        draft = load_draft(self.draft_path)
        self.assertEqual(draft["screenshot_requirements"][0]["params"]["interaction_steps"],
                         ["输入 3+5", "按 ="])
        r2 = self._run("screenshot-memory-decide", "--draft", str(self.draft_path),
                       "--requirement-id", "sr_001", "--decision", "reuse",
                       "--adapter-id", "pycharm.localcli")
        self.assertEqual(r2.returncode, 0, r2.stderr)
        saved = load_draft(self.draft_path)
        self.assertEqual(saved["screenshot_requirements"][0]["adapter_id"],
                         "pycharm.localcli")
        self.assertEqual(saved["screenshot_requirements"][0]["memory_decision"], "reuse")


if __name__ == "__main__":
    unittest.main()
