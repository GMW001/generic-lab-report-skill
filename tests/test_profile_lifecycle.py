# -*- coding: utf-8 -*-
import shutil
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from core.onboarding import (  # noqa: E402
    accept_draft,
    accept_typography_recommendation,
    approve_sample,
    create_draft,
    finalize_draft,
    reopen_profile,
    set_setting,
    submit_sample,
)
from core.profile_store import ProfileStore  # noqa: E402
from core.template_parser import inspect_template  # noqa: E402
from core.usage import resolve_usage  # noqa: E402

SAMPLE = ROOT / "domains" / "pdsu-data-structures" / "assets" / "report_base.docx"


class ProfileLifecycleTests(unittest.TestCase):
    def setUp(self):
        self.tmp = ROOT / "tests" / "_profile_lifecycle_tmp"
        shutil.rmtree(self.tmp, ignore_errors=True)
        self.tmp.mkdir(parents=True)
        self.root = self.tmp / "profiles"
        c = inspect_template(SAMPLE)
        self.region = next(r for r in c["regions"]
                           if r["type"] == "table_cell" and "实验设计方案" in r["text"])

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _make_profile(self, user):
        draft = create_draft(SAMPLE, "数据结构", "实验报告", user=user,
                             region_ids=[self.region["id"]])
        accept_typography_recommendation(draft)
        submit_sample(draft, {"sample": "示例"})
        approve_sample(draft)
        return finalize_draft(accept_draft(draft), self.root)

    def test_ambiguous_and_explicit_profile_selection(self):
        a = self._make_profile("alice")
        b = self._make_profile("bob")
        used = resolve_usage(SAMPLE, self.root, "数据结构", "实验报告")
        self.assertEqual(used["status"], "ambiguous")
        self.assertEqual(len(used["matches"]), 2)
        chosen = resolve_usage(SAMPLE, self.root, "数据结构", "实验报告",
                               profile_id=b["profile_id"])
        self.assertEqual(chosen["status"], "matched")
        self.assertEqual(chosen["profile_id"], b["profile_id"])
        missing = resolve_usage(SAMPLE, self.root, profile_id="nobody/missing")
        self.assertEqual(missing["status"], "profile_missing")
        self.assertEqual(a["profile_id"], "alice/" + inspect_template(SAMPLE)["structure_fingerprint"])

    def test_reopen_profile_edit_and_refinalize_creates_new_version(self):
        saved = self._make_profile("alice")
        draft = reopen_profile(saved["profile_id"], self.root)
        self.assertEqual(draft["status"], "draft")
        self.assertEqual(draft["profile_version"], 2)
        self.assertEqual(draft["reopened_from"], saved["profile_id"])
        self.assertIn("候选可填部分", "\n".join(draft["summary_lines"]))
        set_setting(draft, "screenshot", "auto")
        submit_sample(draft, {"sample": "修改后的样品"})
        approve_sample(draft)
        saved2 = finalize_draft(accept_draft(draft), self.root)
        self.assertEqual(saved2["profile_id"], saved["profile_id"])
        self.assertEqual(saved2["manifest"]["profile_version"], 2)
        stored = ProfileStore(self.root).load_profile(saved["profile_id"])
        self.assertEqual(stored["assets_options"]["screenshot"]["value"], "auto")
        self.assertEqual(stored["manifest"]["profile_version"], 2)

    def test_delete_profile(self):
        saved = self._make_profile("alice")
        store = ProfileStore(self.root)
        self.assertEqual(len(store.load_index()), 1)
        entry = store.delete_profile(saved["profile_id"])
        self.assertEqual(entry["id"], saved["profile_id"])
        self.assertEqual(store.load_index(), [])
        with self.assertRaises(FileNotFoundError):
            store.load_profile(saved["profile_id"])

    def test_history_backup_and_rollback(self):
        saved = self._make_profile("alice")
        store = ProfileStore(self.root)
        self.assertEqual(store.list_history(saved["profile_id"]), [])
        draft = reopen_profile(saved["profile_id"], self.root)
        set_setting(draft, "screenshot", "auto")
        submit_sample(draft, {"sample": "修改后的样品"})
        approve_sample(draft)
        finalize_draft(accept_draft(draft), self.root)
        self.assertEqual(store.list_history(saved["profile_id"]), [1])
        self.assertEqual(store.load_profile(saved["profile_id"])["assets_options"]["screenshot"]["value"], "auto")
        manifest = store.rollback_profile(saved["profile_id"], 1)
        self.assertEqual(manifest["profile_version"], 1)
        loaded = store.load_profile(saved["profile_id"])
        self.assertEqual(loaded["assets_options"]["screenshot"]["value"], "off")
        self.assertEqual(store.load_index()[0]["profile_version"], 1)
        with self.assertRaises(FileNotFoundError):
            store.rollback_profile(saved["profile_id"], 99)


if __name__ == "__main__":
    unittest.main()
