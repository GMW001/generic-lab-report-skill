# -*- coding: utf-8 -*-
import json
import shutil
import sys
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from core.contract_tools import make_parts  # noqa: E402
from core.numbering import analyze_lines, normalize_mode, prepare_numbering  # noqa: E402
from core.onboarding import (  # noqa: E402
    create_draft,
    render_sample_preview,
    set_setting,
    submit_sample,
)
from core.cli import _numbering_arg  # noqa: E402
from core.ooxml import W  # noqa: E402
from core.pipeline import generate_report  # noqa: E402
from core.renderer import render_document  # noqa: E402
from core.template_parser import inspect_template  # noqa: E402
from core.validators import verify_render  # noqa: E402

GENERIC = ROOT / "tests" / "fixtures" / "generic_chemistry_template.docx"
SAMPLE = ROOT / "domains" / "pdsu-data-structures" / "assets" / "report_base.docx"
REL_NS = "http://schemas.openxmlformats.org/package/2006/relationships"
CT_NS = "http://schemas.openxmlformats.org/package/2006/content-types"


def _copy_without_numbering(src, dst):
    with ZipFile(src) as zin, ZipFile(dst, "w", ZIP_DEFLATED) as zout:
        for info in zin.infolist():
            if info.filename == "word/numbering.xml":
                continue
            data = zin.read(info.filename)
            if info.filename == "word/_rels/document.xml.rels":
                root = ET.fromstring(data)
                for rel in list(root):
                    if (rel.get("Type") or "").endswith("/numbering"):
                        root.remove(rel)
                ET.register_namespace("", REL_NS)
                data = ET.tostring(root, encoding="utf-8", xml_declaration=True)
            elif info.filename == "[Content_Types].xml":
                root = ET.fromstring(data)
                for node in list(root):
                    if node.get("PartName") == "/word/numbering.xml":
                        root.remove(node)
                ET.register_namespace("", CT_NS)
                data = ET.tostring(root, encoding="utf-8", xml_declaration=True)
            zout.writestr(info, data)


class NumberingTests(unittest.TestCase):
    def setUp(self):
        self.tmp = ROOT / "tests" / "_numbering_tmp"
        shutil.rmtree(self.tmp, ignore_errors=True)
        self.tmp.mkdir(parents=True)
        self.contract = inspect_template(GENERIC)
        self.region = next(r for r in self.contract["regions"]
                           if r["type"] == "table_cell" and "实验原理" in r["text"])
        self.parts = make_parts(self.contract, [self.region["id"]])
        self.parts[0]["write_mode"] = "replace"
        self.contract["parts"] = self.parts
        self.content = {self.parts[0]["id"]: [
            "1. 准备仪器", "2. 称量样品", "一、记录现象", "（二）补充说明",
            "普通段落不编号", "1.5 mg 不应识别"]}

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _numpr_count(self, path):
        with ZipFile(path) as zf:
            root = ET.fromstring(zf.read("word/document.xml"))
        return sum(1 for _ in root.iter(W + "numPr"))

    def test_analyze_lines_strips_only_explicit_markers(self):
        lines, styles = analyze_lines(["1. 甲", "2、乙", "一、丙", "（二）丁",
                                       "普通段落", "1.5 mg 保留", "3.14 数据"])
        self.assertEqual(lines, ["甲", "乙", "丙", "丁", "普通段落", "1.5 mg 保留", "3.14 数据"])
        self.assertEqual(styles, ["arabic", "arabic", "chinese", "chinese", None, None, None])
        self.assertEqual(normalize_mode("自动编号"), "word_auto")
        self.assertEqual(normalize_mode("沿用模板"), "template_order")
        with self.assertRaises(ValueError):
            normalize_mode("something-else")

    def test_word_auto_numbering_creates_word_numbering_parts(self):
        out = self.tmp / "numbered.docx"
        before = self._numpr_count(GENERIC)
        stats = render_document(GENERIC, out, self.contract, self.parts,
                                self.content, numbering="word_auto")
        self.assertEqual(stats["numbering"]["converted_lines"], 4)
        self.assertEqual(stats["numbering"]["nums"], 2)
        self.assertEqual(self._numpr_count(out), before + 4)
        with ZipFile(GENERIC) as zf:
            base_num = ET.fromstring(zf.read("word/numbering.xml"))
        base_abstract = sum(1 for _ in base_num.iter(W + "abstractNum"))
        base_nums = sum(1 for e in base_num if e.tag == W + "num")
        with ZipFile(out) as zf:
            names = set(zf.namelist())
            self.assertIn("word/numbering.xml", names)
            num = ET.fromstring(zf.read("word/numbering.xml"))
            self.assertEqual(len(list(num.iter(W + "abstractNum"))), base_abstract + 2)
            nums = [e for e in num if e.tag == W + "num"]
            self.assertEqual(len(nums), base_nums + 2)
            rels = zf.read("word/_rels/document.xml.rels").decode("utf-8")
            self.assertIn("relationships/numbering", rels)
            ct = zf.read("[Content_Types].xml").decode("utf-8")
            self.assertIn("/word/numbering.xml", ct)
            doc = ET.fromstring(zf.read("word/document.xml"))
            self.assertTrue(any(True for _ in doc.iter(W + "numPr")))
        after = inspect_template(out)
        key = next(r for r in after["regions"] if r["locator"] == self.region["locator"])
        self.assertEqual(key["text"],
                         "准备仪器\n称量样品\n记录现象\n补充说明\n普通段落不编号\n1.5 mg 不应识别")
        report = verify_render(GENERIC, out, self.contract,
                               selected_ids=[self.parts[0]["id"]])
        self.assertTrue(report["ok"], report["errors"])

    def test_template_order_leaves_markers_and_package_untouched(self):
        out = self.tmp / "text_numbered.docx"
        render_document(GENERIC, out, self.contract, self.parts, self.content,
                        numbering="template_order")
        with ZipFile(GENERIC) as za, ZipFile(out) as zb:
            self.assertEqual(za.namelist(), zb.namelist())
            self.assertEqual(za.read("word/numbering.xml"), zb.read("word/numbering.xml"))
        after = inspect_template(out)
        key = next(r for r in after["regions"] if r["locator"] == self.region["locator"])
        self.assertIn("1. 准备仪器", key["text"])
        self.assertEqual(self._numpr_count(out), self._numpr_count(GENERIC))

    def test_prepare_numbering_reuses_existing_numbering_part(self):
        alloc, changes, info = prepare_numbering(SAMPLE, [("p1", "arabic")])
        self.assertTrue(info["existing_numbering_part"])
        self.assertEqual(len(alloc), 1)
        self.assertEqual(changes["new_parts"], {})
        self.assertIn("word/numbering.xml", changes["replacements"])
        root = ET.fromstring(changes["replacements"]["word/numbering.xml"])
        self.assertTrue(any(e.get(W + "numId") == str(alloc[("p1", "arabic")])
                            for e in root if e.tag == W + "num"))

    def test_creates_numbering_part_when_template_has_none(self):
        stripped = self.tmp / "no_numbering.docx"
        _copy_without_numbering(GENERIC, stripped)
        contract = inspect_template(stripped)
        parts = make_parts(contract, [self.region["id"]])
        parts[0]["write_mode"] = "replace"
        contract["parts"] = parts
        out = self.tmp / "created_numbering.docx"
        render_document(stripped, out, contract, parts, self.content,
                        numbering="word_auto")
        with ZipFile(out) as zf:
            self.assertIn("word/numbering.xml", zf.namelist())
            num = ET.fromstring(zf.read("word/numbering.xml"))
            self.assertEqual(sum(1 for _ in num.iter(W + "abstractNum")), 2)
            self.assertEqual(len(num.findall(W + "num")), 2)
            rels = zf.read("word/_rels/document.xml.rels").decode("utf-8")
            self.assertIn("relationships/numbering", rels)
            ct = zf.read("[Content_Types].xml").decode("utf-8")
            self.assertIn("/word/numbering.xml", ct)
        report = verify_render(stripped, out, contract, selected_ids=[parts[0]["id"]])
        self.assertTrue(report["ok"], report["errors"])

    def test_numbering_setting_accepts_aliases(self):
        ids = [self.region["id"]]
        draft = create_draft(GENERIC, "化学", "实验报告", user="u", region_ids=ids)
        set_setting(draft, "numbering", "自动编号", note="用户选择 Word 自动编号")
        self.assertEqual(draft["settings"]["numbering"]["value"], "word_auto")
        self.assertIn("Word 自动编号", draft["settings"]["numbering"]["display"])
        self.assertIn("Word 自动编号", "\n".join(draft["summary_lines"]))
        set_setting(draft, "numbering", "沿用模板")
        self.assertEqual(draft["settings"]["numbering"]["value"], "template_order")

    def test_sample_preview_applies_draft_numbering_setting(self):
        draft = create_draft(GENERIC, "化学", "实验报告", user="u",
                             region_ids=[self.region["id"]])
        pid = draft["contract"]["parts"][0]["id"]
        set_setting(draft, "numbering", "word_auto")
        submit_sample(draft, {pid: ["1. 样品第一项", "2. 样品第二项"]})
        out = self.tmp / "sample_numbering.docx"
        render_sample_preview(draft, out)
        with ZipFile(out) as zf:
            doc = ET.fromstring(zf.read("word/document.xml"))
            self.assertEqual(sum(1 for _ in doc.iter(W + "numPr")), 2)
            self.assertIn("word/numbering.xml", zf.namelist())

    def test_generate_pipeline_and_settings_path_apply_numbering(self):
        out = self.tmp / "generated_numbering.docx"
        report = generate_report(GENERIC, self.contract, self.content, out,
                                 selected_ids=[self.parts[0]["id"]],
                                 numbering="word_auto")
        self.assertTrue(report["ok"], report.get("verify", {}).get("errors"))
        self.assertEqual(report["render"]["numbering"]["converted_lines"], 4)
        with ZipFile(out) as zf:
            doc = ET.fromstring(zf.read("word/document.xml"))
            self.assertEqual(sum(1 for _ in doc.iter(W + "numPr")), 4)
        settings_path = self.tmp / "settings.json"
        settings_path.write_text(json.dumps({"numbering": {"value": "word_auto"}},
                                            ensure_ascii=False), encoding="utf-8")
        self.assertEqual(_numbering_arg(str(settings_path)), "word_auto")


if __name__ == "__main__":
    unittest.main()
