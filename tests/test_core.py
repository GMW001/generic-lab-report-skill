# -*- coding: utf-8 -*-
import json
import shutil
import subprocess
import sys
import unittest
from pathlib import Path
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from core.template_parser import inspect_template
from core.settings_resolver import resolve_defaults
from core.fill_planner import resolve_fill_request
from core.profile_store import ProfileStore
from core.contract_tools import make_parts
from core.renderer import render_document

SAMPLE = ROOT / "domains" / "pdsu-data-structures" / "assets" / "report_base.docx"


class TemplateCoreTests(unittest.TestCase):
    def test_inspect_template_structure(self):
        c = inspect_template(SAMPLE)
        self.assertEqual(len(c["structure_fingerprint"]), 16)
        self.assertEqual(c["summary"]["tables"], 3)
        texts = "\n".join(r["text"] for r in c["regions"])
        self.assertIn("实验设计方案", texts)
        ids = [r["id"] for r in c["regions"]]
        self.assertEqual(len(ids), len(set(ids)))
        json.dumps(c, ensure_ascii=False)

    def test_fingerprint_is_stable(self):
        a = inspect_template(SAMPLE)["structure_fingerprint"]
        b = inspect_template(SAMPLE)["structure_fingerprint"]
        self.assertEqual(a, b)

    def test_defaults_are_available(self):
        c = inspect_template(SAMPLE)
        d = resolve_defaults(c)
        self.assertEqual(d["settings"]["fill_scope"]["value"], "all")
        self.assertEqual(d["settings"]["writing_style"]["value"], "academic")
        self.assertIn("summary_lines", d)
        self.assertIsInstance(d["needs_confirmation"], list)

    def test_fill_planner_uses_confirmed_display_numbers(self):
        parts = [
            {"id": "a", "display_no": 1, "label": "目的", "aliases": [], "fillable": True},
            {"id": "b", "display_no": 2, "label": "方案", "aliases": [], "fillable": True},
            {"id": "c", "display_no": 3, "label": "小结", "aliases": ["总结"], "fillable": True},
        ]
        self.assertEqual(resolve_fill_request("只填第1、3部分", parts), ["a", "c"])
        self.assertEqual(resolve_fill_request("只填小结", parts), ["c"])
        self.assertEqual(resolve_fill_request("全部", parts), ["a", "b", "c"])
        with self.assertRaises(ValueError):
            resolve_fill_request("只填第9部分", parts)

    def test_profile_store(self):
        tmp = ROOT / "tests" / "_profile_tmp"
        shutil.rmtree(tmp, ignore_errors=True)
        tmp.mkdir(parents=True)
        try:
            store = ProfileStore(Path(tmp) / "profiles")
            store.save_profile("u/db", {
                "course": "数据库", "report_type": "课程设计",
                "structure_fingerprint": "abc123"
            }, {"template_contract": {"x": 1}})
            self.assertEqual(store.find(fingerprint="abc123")[0]["course"], "数据库")
            self.assertTrue((Path(tmp) / "profiles" / "u" / "db" / "template_contract.json").exists())
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_renderer_replaces_only_selected_cell(self):
        c = inspect_template(SAMPLE)
        region = next(r for r in c["regions"] if r["type"] == "table_cell"
                      and "实验设计方案" in r["text"])
        parts = make_parts(c, [region["id"]])
        tmp = ROOT / "tests" / "_render_tmp"
        shutil.rmtree(tmp, ignore_errors=True)
        tmp.mkdir(parents=True)
        try:
            out = tmp / "out.docx"
            content = {parts[0]["id"]: "新标题\n新正文"}
            stats = render_document(SAMPLE, out, c, parts, content)
            self.assertEqual(stats["written_part_ids"], [parts[0]["id"]])
            self.assertTrue(out.is_file())
            c2 = inspect_template(out)
            target = next(r for r in c2["regions"] if r["locator"] == region["locator"])
            self.assertEqual(target["text"], "新标题\n新正文")
            # An unrelated region must not change.
            other = next(r for r in c["regions"] if r["locator"] != region["locator"]
                         and r.get("text", ""))
            other2 = next(r for r in c2["regions"] if r["locator"] == other["locator"])
            self.assertEqual(other2["text"], other["text"])
            # Only word/document.xml may differ inside the OOXML package.
            with ZipFile(SAMPLE) as za, ZipFile(out) as zb:
                names = sorted(set(za.namelist()) & set(zb.namelist()))
                for name in names:
                    if name != "word/document.xml":
                        self.assertEqual(za.read(name), zb.read(name), name)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_renderer_after_first_keeps_heading(self):
        c = inspect_template(SAMPLE)
        region = next(r for r in c["regions"] if r["type"] == "table_cell"
                      and "实验设计方案" in r["text"])
        parts = make_parts(c, [region["id"]], write_modes={region["id"]: "after_first"})
        tmp = ROOT / "tests" / "_render_tmp2"
        shutil.rmtree(tmp, ignore_errors=True)
        tmp.mkdir(parents=True)
        try:
            out = tmp / "out.docx"
            render_document(SAMPLE, out, c, parts, {parts[0]["id"]: "替换后的正文"})
            after = next(r for r in inspect_template(out)["regions"]
                         if r["locator"] == region["locator"])
            first = region["text"].splitlines()[0]
            self.assertTrue(after["text"].startswith(first + "\n"))
            self.assertTrue(after["text"].endswith("替换后的正文"))
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_cli_render_out_is_a_docx(self):
        c = inspect_template(SAMPLE)
        region = next(r for r in c["regions"] if r["type"] == "table_cell"
                      and "实验设计方案" in r["text"])
        c["parts"] = make_parts(c, [region["id"]])
        tmp = ROOT / "tests" / "_cli_tmp"
        shutil.rmtree(tmp, ignore_errors=True)
        tmp.mkdir(parents=True)
        try:
            cp, ct, out = tmp / "c.json", tmp / "content.json", tmp / "out.docx"
            # Deliberately write BOM-bearing JSON, as PowerShell/Notepad often do.
            cp.write_text(json.dumps(c, ensure_ascii=False), encoding="utf-8-sig")
            ct.write_text(json.dumps({c["parts"][0]["id"]: ["测试内容"]}, ensure_ascii=False),
                          encoding="utf-8-sig")
            r = subprocess.run([sys.executable, str(ROOT / "core" / "cli.py"), "render",
                                str(SAMPLE), str(cp), str(ct), "--out", str(out)],
                               capture_output=True, text=True, encoding="utf-8",
                               errors="replace")
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertTrue(out.read_bytes().startswith(b"PK"))
            c2 = inspect_template(out)
            target = next(x for x in c2["regions"] if x["locator"] == region["locator"])
            self.assertEqual(target["text"], "测试内容")
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
