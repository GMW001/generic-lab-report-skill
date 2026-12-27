# -*- coding: utf-8 -*-
"""Shared publication, sanitisation, export/import tests (ticket 08)."""
import copy
import hashlib
import json
import shutil
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from core.memory_sharing import (  # noqa: E402
    export_memory_package,
    import_memory_package,
    preview_publication,
    publish_to_shared,
)
from core.screenshot_memory import find_adapter, load_entries, match_memory  # noqa: E402

FIXTURE = ROOT / "tests" / "fixtures" / "screenshot_adapters" / "fixture_adapter.py"


def _sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


class MemorySharingTests(unittest.TestCase):
    def setUp(self):
        self.tmp = ROOT / "tests" / "_memory_sharing_tmp"
        shutil.rmtree(self.tmp, ignore_errors=True)
        self.tmp.mkdir(parents=True)
        self.local = self.tmp / "local"
        self.local.mkdir()
        adapter_dir = self.local / "adapters" / "fixture"
        adapter_dir.mkdir(parents=True)
        shutil.copy2(FIXTURE, adapter_dir / "adapter.py")
        samples = self.local / "samples"
        samples.mkdir()
        (samples / "fig.png").write_bytes(
            b"\x89PNG\r\n\x1a\n" + b"fixture-sample-bytes")
        self.entry = {
            "adapter_id": "fixture.publish",
            "adapter_kind": "script",
            "entry": "adapter.py",
            "adapter_dir": "adapters/fixture",
            "software_id": "fixture_ide",
            "software_label": "Fixture IDE",
            "scene": "fixture_calc_overlap",
            "scene_label": "Fixture 单帧重叠",
            "layout": "ide_plus_gui",
            "version": "1.0.0",
            "status": "verified",
            "verified_at": "2026-12-27T09:00:00+08:00",
            "verified_by": "测试用户",
            "verified_on": {"software_version": "fixture-1.0", "os": "Windows",
                            "dpi": 150},
            "reference_samples": ["samples/fig.png"],
            "reference_sample_sha256": "old-sample-hash",
            "known_limitations": ["仅测试用"],
            "description": "fixture 适配器（发布测试）",
            "verification_history": [{
                "at": "2026-12-27T09:00:00+08:00", "kind": "initial",
                "report_sha256": "a" * 64,
                "report_path": "C:\\Users\\alice\\report.docx",
            }],
            "verification_report_path": "C:\\Users\\alice\\report.docx",
        }
        self._write_index([self.entry])
        self.roots = [("local", self.local)]
        self.shared = self.tmp / "shared"

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _write_index(self, entries, root=None):
        root = Path(root or self.local)
        (root / "index.json").write_text(json.dumps({
            "schema_version": 1, "entries": entries,
        }, ensure_ascii=False), encoding="utf-8")

    def test_preview_is_sanitized_and_does_not_write_without_confirmation(self):
        preview = preview_publication("fixture.publish", memory_roots=self.roots)
        self.assertFalse(preview["shared_write_performed"])
        self.assertTrue(preview["requires_user_confirmation"])
        clean = preview["entry"]
        self.assertEqual(clean["adapter_dir"], "adapters/fixture_publish")
        self.assertEqual(clean["entry"], "adapter.py")
        self.assertNotIn("verification_report_path", clean)
        self.assertNotIn("C:\\Users\\alice", json.dumps(clean, ensure_ascii=False))
        self.assertIn("adapters/fixture_publish/adapter.py", preview["files"])
        self.assertIn("samples/fig.png", preview["files"])
        self.assertIn("memory.md", preview["files"])
        # Without explicit user confirmation, nothing is written.
        result = publish_to_shared("fixture.publish", self.shared,
                                   memory_roots=self.roots, user_confirmed=False)
        self.assertFalse(result["ok"])
        self.assertFalse(result["published"])
        self.assertEqual(result["error_code"], "user_confirmation_required")
        self.assertFalse(self.shared.exists())

    def test_confirmed_publication_writes_shared_sanitized_entry_and_preserves_local(self):
        local_before = (self.local / "index.json").read_bytes()
        result = publish_to_shared("fixture.publish", self.shared,
                                   memory_roots=self.roots, user_confirmed=True)
        self.assertTrue(result["ok"], result)
        self.assertEqual((self.local / "index.json").read_bytes(), local_before)
        shared_index = json.loads((self.shared / "index.json").read_text(encoding="utf-8"))
        self.assertEqual(len(shared_index["entries"]), 1)
        shared_entry = shared_index["entries"][0]
        self.assertEqual(shared_entry["status"], "verified")
        self.assertEqual(shared_entry["adapter_dir"], "adapters/fixture_publish")
        self.assertNotIn("C:\\Users\\alice", json.dumps(shared_entry, ensure_ascii=False))
        self.assertTrue((self.shared / "adapters/fixture_publish/adapter.py").is_file())
        self.assertTrue((self.shared / "samples/fig.png").is_file())
        self.assertTrue((self.shared / "memory.md").is_file())
        self.assertTrue((self.shared / "publications").is_dir())
        # Both sources remain visible; shared publication did not overwrite local.
        all_entries = load_entries([("shared", self.shared), ("local", self.local)])
        self.assertEqual(len(all_entries), 2)
        self.assertEqual({e["adapter_id"] for e in all_entries}, {"fixture.publish"})
        self.assertEqual({e["source"] for e in all_entries}, {"shared", "local"})
        local_entry = find_adapter("fixture.publish",
                                   roots=[("local", self.local)])
        self.assertEqual(local_entry["verification_report_path"],
                         "C:\\Users\\alice\\report.docx")
        # Publishing the same version again is refused.
        again = publish_to_shared("fixture.publish", self.shared,
                                  memory_roots=self.roots, user_confirmed=True)
        self.assertFalse(again["ok"])
        self.assertEqual(again["error_code"], "already_published")

    def test_sensitive_path_or_account_in_entry_or_adapter_is_rejected(self):
        bad = copy.deepcopy(find_adapter("fixture.publish", roots=self.roots))
        bad["description"] = "路径 C:\\Users\\alice\\project，账号 wxid_secret"
        with self.assertRaises(ValueError):
            publish_to_shared(bad, self.shared, memory_roots=self.roots,
                              user_confirmed=True)
        self.assertFalse(self.shared.exists())
        # A leaky adapter script is also caught before any write.
        (self.local / "adapters/fixture/adapter.py").write_text(
            "SECRET = r'C:\\Users\\alice\\secret.txt'\n", encoding="utf-8")
        with self.assertRaises(ValueError):
            preview_publication("fixture.publish", memory_roots=self.roots)
        self.assertFalse(self.shared.exists())

    def test_candidate_or_stale_cannot_publish_and_ui_is_not_auto(self):
        candidate = copy.deepcopy(self.entry)
        candidate["status"] = "candidate"
        result = publish_to_shared(candidate, self.shared, memory_roots=self.roots,
                                   user_confirmed=True)
        self.assertFalse(result["ok"])
        self.assertEqual(result["error_code"], "only_verified_can_publish")
        self.assertFalse(self.shared.exists())
        stale = copy.deepcopy(self.entry)
        stale["status"] = "stale"
        result2 = publish_to_shared(stale, self.shared, memory_roots=self.roots,
                                    user_confirmed=True)
        self.assertFalse(result2["ok"])
        self.assertFalse(self.shared.exists())

    def test_export_import_roundtrip_does_not_trust_verified_by_default(self):
        out = self.tmp / "exported"
        exp = export_memory_package("fixture.publish", out, memory_roots=self.roots)
        self.assertTrue(exp["ok"], exp)
        manifest = json.loads((out / "manifest.json").read_text(encoding="utf-8"))
        self.assertEqual(manifest["kind"], "screenshot-memory-export")
        for item in manifest["files"]:
            self.assertEqual(_sha(out / item["path"]), item["sha256"])
        self.assertFalse((out / "adapters/fixture_publish/adapter.py").read_text(
            encoding="utf-8").find("C:\\Users") >= 0)
        imported_root = self.tmp / "imported"
        imp = import_memory_package(out, memory_roots=[("local", imported_root)])
        self.assertTrue(imp["ok"], imp)
        self.assertEqual(imp["imported"][0]["status"], "candidate")
        self.assertEqual(imp["imported"][0]["original_status"], "verified")
        entry = find_adapter("fixture.publish", roots=[("local", imported_root)])
        self.assertEqual(entry["status"], "candidate")
        self.assertTrue(entry["provenance"]["imported_verified_requires_confirmation"])
        self.assertTrue((imported_root / entry["adapter_dir"] / entry["entry"]).is_file())
        self.assertTrue((imported_root / entry["reference_samples"][0]).is_file())
        # Explicit trust preserves a verified entry only when verification metadata exists.
        trusted_root = self.tmp / "trusted"
        imp2 = import_memory_package(out, memory_roots=[("local", trusted_root)],
                                     accept_verified=True)
        self.assertTrue(imp2["ok"], imp2)
        self.assertEqual(imp2["imported"][0]["status"], "verified")
        self.assertEqual(find_adapter("fixture.publish",
                                      roots=[("local", trusted_root)])["status"],
                         "verified")

    def test_export_import_tamper_and_duplicate_are_rejected(self):
        out = self.tmp / "exported"
        export_memory_package("fixture.publish", out, memory_roots=self.roots)
        target = out / "adapters/fixture_publish/adapter.py"
        target.write_bytes(target.read_bytes() + b"\n# tampered\n")
        with self.assertRaises(ValueError):
            import_memory_package(out, memory_roots=[("local", self.tmp / "bad")])
        # Restore a valid export, then import twice: second import reports duplicate.
        out2 = self.tmp / "exported2"
        export_memory_package("fixture.publish", out2, memory_roots=self.roots)
        imported_root = self.tmp / "imported_dup"
        first = import_memory_package(out2, memory_roots=[("local", imported_root)])
        self.assertTrue(first["ok"])
        second = import_memory_package(out2, memory_roots=[("local", imported_root)])
        self.assertFalse(second["ok"])
        self.assertTrue(second["errors"])

    def test_shared_and_local_conflict_does_not_overwrite_local_binding(self):
        publish_to_shared("fixture.publish", self.shared, memory_roots=self.roots,
                          user_confirmed=True)
        # Add a newer local version and verify both remain separately selectable.
        newer = copy.deepcopy(self.entry)
        newer["version"] = "2.0.0"
        newer["status"] = "verified"
        self._write_index([self.entry, newer])
        matches = match_memory("fixture_ide", "fixture_calc_overlap",
                               roots=[("shared", self.shared), ("local", self.local)])
        self.assertEqual(len(matches), 3)
        ids_versions = {(m["source"], m["version"]) for m in matches}
        self.assertIn(("shared", "1.0.0"), ids_versions)
        self.assertIn(("local", "1.0.0"), ids_versions)
        self.assertIn(("local", "2.0.0"), ids_versions)
        local_pinned = find_adapter("fixture.publish", version="1.0.0",
                                    roots=[("local", self.local)])
        self.assertEqual(local_pinned["version"], "1.0.0")


if __name__ == "__main__":
    unittest.main()
