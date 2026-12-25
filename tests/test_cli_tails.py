# -*- coding: utf-8 -*-
import json
import os
import shutil
import subprocess
import sys
import unittest
from pathlib import Path
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from core.contract_tools import make_parts  # noqa: E402
from core.onboarding import (  # noqa: E402
    accept_draft,
    accept_typography_recommendation,
    approve_sample,
    create_draft,
    finalize_draft,
    load_draft,
    reopen_profile,
    set_setting,
    submit_sample,
)
from core.profile_store import ProfileStore  # noqa: E402
from core.template_parser import inspect_template  # noqa: E402

SAMPLE = ROOT / "domains" / "pdsu-data-structures" / "assets" / "report_base.docx"
GENERIC = ROOT / "tests" / "fixtures" / "generic_chemistry_template.docx"
SPEC = {
    "nodes": [
        {"id": "start", "text": "开始", "shape": "terminal"},
        {"id": "end", "text": "结束", "shape": "terminal"},
    ],
    "edges": [{"from": "start", "to": "end"}],
}


class CliTailRegressionTests(unittest.TestCase):
    def setUp(self):
        self.tmp = ROOT / "tests" / "_cli_tails_tmp"
        shutil.rmtree(self.tmp, ignore_errors=True)
        self.tmp.mkdir(parents=True)
        self.root = self.tmp / "profiles"
        c = inspect_template(SAMPLE)
        region = next(r for r in c["regions"]
                      if r["type"] == "table_cell" and "实验设计方案" in r["text"])
        draft = create_draft(SAMPLE, "数据结构", "实验报告", user="u",
                             region_ids=[region["id"]])
        accept_typography_recommendation(draft)
        submit_sample(draft, {"sample": "示例"})
        approve_sample(draft)
        self.saved = finalize_draft(accept_draft(draft), self.root)
        self.profile_id = self.saved["profile_id"]
        self.assertEqual(self.saved["manifest"]["profile_version"], 1)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _run(self, *args):
        env = dict(os.environ, PYTHONIOENCODING="utf-8")
        r = subprocess.run(
            [sys.executable, str(ROOT / "core" / "cli.py"), *[str(a) for a in args]],
            capture_output=True, text=True, encoding="utf-8", errors="replace", env=env)
        self.assertNotIn("AttributeError", r.stderr)
        return r

    def test_profile_list_and_delete_do_not_fall_through_to_args_out(self):
        r = self._run("profile-list", "--profiles-root", self.root)
        self.assertEqual(r.returncode, 0, r.stderr)
        rows = json.loads(r.stdout)
        self.assertEqual(rows[0]["id"], self.profile_id)
        r = self._run("profile-delete", self.profile_id, "--profiles-root", self.root)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(json.loads(r.stdout)["id"], self.profile_id)
        self.assertEqual(ProfileStore(self.root).load_index(), [])

    def test_profile_edit_prints_result_without_overwriting_draft(self):
        out = self.tmp / "edited.json"
        r = self._run("profile-edit", self.profile_id, "--profiles-root", self.root,
                      "--out", out)
        self.assertEqual(r.returncode, 0, r.stderr)
        result = json.loads(r.stdout)
        self.assertEqual(result["profile_version"], 2)
        draft = load_draft(out)
        self.assertEqual(draft["status"], "draft")
        self.assertEqual(draft["profile_version"], 2)
        self.assertIn("contract", draft)

    def test_profile_history_and_rollback_return_json(self):
        draft = reopen_profile(self.profile_id, self.root)
        set_setting(draft, "screenshot", "auto")
        submit_sample(draft, {"sample": "新版样品"})
        approve_sample(draft)
        v2 = finalize_draft(accept_draft(draft), self.root)
        self.assertEqual(v2["manifest"]["profile_version"], 2)
        r = self._run("profile-history", self.profile_id, "--profiles-root", self.root)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(json.loads(r.stdout)["versions"], [1])
        r = self._run("profile-rollback", self.profile_id, "--profiles-root", self.root,
                      "--to-version", "1")
        self.assertEqual(r.returncode, 0, r.stderr)
        manifest = json.loads(r.stdout)
        self.assertEqual(manifest["profile_version"], 1)
        stored = ProfileStore(self.root).load_profile(self.profile_id)
        self.assertEqual(stored["assets_options"]["screenshot"]["value"], "off")

    def test_flowchart_render_cli_returns_clean_json(self):
        spec = self.tmp / "flow.json"
        spec.write_text(json.dumps(SPEC, ensure_ascii=False), encoding="utf-8")
        svg, png = self.tmp / "flow.svg", self.tmp / "flow.png"
        r = self._run("flowchart-render", spec, "--svg", svg, "--png", png)
        self.assertEqual(r.returncode, 0, r.stderr)
        result = json.loads(r.stdout)
        self.assertEqual(result["png"], str(png))
        self.assertTrue(svg.is_file() and png.is_file())
        self.assertTrue(png.read_bytes().startswith(b"\x89PNG"))

    def test_flowchart_embed_cli_prints_json_and_keeps_docx_valid(self):
        c = inspect_template(GENERIC)
        region = next(r for r in c["regions"]
                      if r["type"] == "table_cell" and "实验原理" in r["text"])
        parts = make_parts(c, [region["id"]])
        c["parts"] = parts
        contract = self.tmp / "contract.json"
        contract.write_text(json.dumps(c, ensure_ascii=False), encoding="utf-8")
        spec = self.tmp / "flow.json"
        spec.write_text(json.dumps(SPEC, ensure_ascii=False), encoding="utf-8")
        out = self.tmp / "with_chart.docx"
        r = self._run("flowchart-embed", spec, "--docx", GENERIC, "--contract", contract,
                      "--part", parts[0]["id"], "--out", out)
        self.assertEqual(r.returncode, 0, r.stderr)
        result = json.loads(r.stdout)
        self.assertEqual(result["docx"], str(out))
        with ZipFile(out) as zf:
            self.assertIsNone(zf.testzip())
            self.assertIn("word/document.xml", zf.namelist())
            self.assertIn("开始", zf.read("word/document.xml").decode("utf-8"))


if __name__ == "__main__":
    unittest.main()
