# -*- coding: utf-8 -*-
"""Regression tests for generic report-structure/completion gates.

These tests intentionally use a synthetic template with numbered subheadings,
blank placeholder rows, a results section and an appendix.  They must not rely
on the data-structures template or any hard-coded chapter names.
"""
import base64
import json
import shutil
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from core.content_audit import audit_content  # noqa: E402
from core.assets import embed_flowchart  # noqa: E402
from core.contract_tools import make_parts  # noqa: E402
from core.image_embed import embed_pngs  # noqa: E402
from core.renderer import render_document  # noqa: E402
from core.template_parser import inspect_template  # noqa: E402
from core.validators import verify_render  # noqa: E402

ONE_PX_PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII="
)


def _build_sectioned_template(path):
    from docx import Document
    doc = Document()
    doc.add_paragraph("通用实验报告")
    table = doc.add_table(rows=4, cols=1)
    c = table.cell(0, 0)
    c.paragraphs[0].text = "一、实验目的及要求"
    c.add_paragraph("1. 能够理解示例系统的基本原理。")
    c.add_paragraph("2. 能够完成示例程序的运行与验证。")
    c = table.cell(1, 0)
    c.paragraphs[0].text = "四、实验设计方案（包括实验步骤、设计思想、算法描述、开发流程等）"
    c.add_paragraph("1. 使用工具创建项目的一般过程为：")
    c.add_paragraph("")
    c.add_paragraph("")
    c.add_paragraph("2. 设计思想")
    c.add_paragraph("")
    c.add_paragraph("")
    c.add_paragraph("3. 核心算法")
    c.add_paragraph("")
    c.add_paragraph("")
    c = table.cell(2, 0)
    c.paragraphs[0].text = "五、实验结果（包括设计效果、测试数据、运行结果等）"
    c.add_paragraph("")
    c = table.cell(3, 0)
    c.paragraphs[0].text = "七、附录（包括作品、流程图、源程序及命令清单等）"
    c.add_paragraph("")
    doc.save(str(path))


class GeneralGuardTests(unittest.TestCase):
    def setUp(self):
        self.tmp = ROOT / "tests" / "_general_guard_tmp"
        shutil.rmtree(self.tmp, ignore_errors=True)
        self.tmp.mkdir(parents=True)
        self.template = self.tmp / "sectioned_template.docx"
        _build_sectioned_template(self.template)
        self.contract = inspect_template(self.template)
        self.cells = [r for r in self.contract["regions"] if r["type"] == "table_cell"]
        self.parts = make_parts(self.contract, [r["id"] for r in self.cells])
        self.contract["parts"] = self.parts
        self.design_region = next(r for r in self.cells
                                  if "实验设计方案" in r["text"])
        self.design = next(p for p in self.parts
                           if p["source_region_id"] == self.design_region["id"])
        self.anchors = self.design["structure_hints"]["subheadings"]
        self.section_value = {
            self.anchors[0]: ["1 打开软件，创建项目。", "2 保存项目。"],
            self.anchors[1]: ["(1) 用窗口组织界面，事件回调统一处理。"],
            self.anchors[2]: ["1) 按索引访问数组并累加。"],
        }
        self.settings = {
            "screenshot": {"value": "auto"},
            "screenshot_mode": {"value": "single_window"},
            "flowchart": {"value": "auto"},
        }

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _contract_with(self, part):
        parts = [dict(p) for p in self.parts]
        idx = next(i for i, p in enumerate(parts) if p["id"] == part["id"])
        parts[idx] = part
        return dict(self.contract, parts=parts), parts

    # ------------------------------------------------------------------ hints
    def test_structure_hints_detect_sections_and_template_supplied(self):
        hints = self.design["structure_hints"]
        self.assertEqual(hints["suggested_write_mode"], "sections")
        self.assertEqual(hints["subheading_count"], 3)
        self.assertEqual(hints["blank_paragraphs"], 6)
        self.assertGreaterEqual(hints["max_blank_run"], 2)
        self.assertFalse(hints["template_supplied_candidate"])
        # First cell has no blanks and already-complete numbered prose.
        first_hints = self.parts[0]["structure_hints"]
        self.assertTrue(first_hints["template_supplied_candidate"])
        self.assertIsNone(first_hints["suggested_write_mode"])

    def test_make_parts_auto_uses_sections_but_explicit_mode_wins(self):
        self.assertEqual(self.design["write_mode"], "sections")
        self.assertEqual(self.parts[2]["write_mode"], "replace")
        overridden = make_parts(self.contract, [self.design_region["id"]],
                                write_modes={self.design_region["id"]: "after_first"})
        self.assertEqual(overridden[0]["write_mode"], "after_first")

    # ---------------------------------------------------------------- sections
    def test_sections_render_under_anchors_clears_blank_placeholders(self):
        out = self.tmp / "sections.docx"
        content = {self.design["id"]: self.section_value}
        stats = render_document(self.template, out, self.contract, self.parts,
                                content, selected_ids=[self.design["id"]])
        self.assertEqual(stats["write_modes"], {self.design["id"]: "sections"})
        region = next(r for r in inspect_template(out)["regions"]
                      if r["locator"] == self.design_region["locator"])
        expected = [self.design_region["text"].splitlines()[0],
                    self.anchors[0], *self.section_value[self.anchors[0]],
                    self.anchors[1], *self.section_value[self.anchors[1]],
                    self.anchors[2], *self.section_value[self.anchors[2]]]
        self.assertEqual(region["paragraphs"], expected)
        self.assertEqual(region["structure_hints"]["blank_paragraphs"], 0)
        result = verify_render(self.template, out, self.contract,
                               selected_ids=[self.design["id"]], content=content)
        self.assertTrue(result["ok"], result["errors"])
        self.assertTrue(result["checks"]["no_blank_paragraph_runs"])
        self.assertTrue(result["checks"]["sections_layout_valid"])
        self.assertEqual(result["structure_checks"]["section_layout_issues"], [])

    def test_sections_missing_anchor_is_rejected_before_writing(self):
        out = self.tmp / "missing_anchor.docx"
        bad = {self.anchors[0]: ["x"], "不存在的标题": ["y"]}
        with self.assertRaises(ValueError) as ctx:
            render_document(self.template, out, self.contract, self.parts,
                            {self.design["id"]: bad},
                            selected_ids=[self.design["id"]])
        self.assertIn("锚点未找到", str(ctx.exception))
        self.assertFalse(out.exists())

    def test_sections_audit_and_layout_mismatch_are_detected(self):
        good = audit_content({self.design["id"]: self.section_value}, self.parts)
        self.assertTrue(good["ok"], good["errors"])
        bad = audit_content({self.design["id"]: {"不存在的标题": ["x"]}}, self.parts)
        self.assertFalse(bad["ok"])
        self.assertIn("unknown_section_anchor",
                      {e["type"] for e in bad["errors"]})
        wrong_shape = audit_content({self.design["id"]: ["1. 普通行"]}, self.parts)
        self.assertIn("sections_requires_mapping",
                      {e["type"] for e in wrong_shape["errors"]})
        out = self.tmp / "layout_bad.docx"
        # Deliberately render a valid mapping but verify against a different
        # content mapping -> layout must fail instead of trusting auto flags.
        render_document(self.template, out, self.contract, self.parts,
                        {self.design["id"]: self.section_value},
                        selected_ids=[self.design["id"]])
        other = {self.design["id"]: {self.anchors[0]: ["不同的内容。"]}}
        result = verify_render(self.template, out, self.contract,
                               selected_ids=[self.design["id"]], content=other)
        self.assertFalse(result["ok"])
        self.assertFalse(result["checks"]["sections_layout_valid"])
        self.assertTrue(result["structure_checks"]["section_layout_issues"])

    def test_sections_support_word_auto_numbering(self):
        results = self.parts[2]
        out = self.tmp / "sections_auto_num.docx"
        content = {self.design["id"]: {
            self.anchors[0]: ["1. 打开软件，创建项目。", "2. 保存项目。"],
            self.anchors[1]: ["(1) 用窗口组织界面，事件回调统一处理。"],
            self.anchors[2]: ["1) 按索引访问数组并累加。"],
        }}
        stats = render_document(self.template, out, self.contract, self.parts,
                                content, selected_ids=[self.design["id"]],
                                numbering="word_auto")
        self.assertEqual(stats["numbering"]["mode"], "word_auto")
        self.assertGreaterEqual(stats["numbering"]["converted_lines"], 4)
        result = verify_render(self.template, out, self.contract,
                               selected_ids=[self.design["id"]], content=content)
        self.assertTrue(result["ok"], result["errors"])

    # ------------------------------------------------------------- placeholders
    def test_placeholder_phrases_and_missing_content_fail_audit(self):
        results = self.parts[2]
        phrase = "运行效果截图待实际运行程序后插入。"
        audit = audit_content({results["id"]: phrase}, self.parts)
        self.assertFalse(audit["ok"])
        self.assertIn("placeholder", {e["type"] for e in audit["errors"]})
        self.assertTrue(any("截图" in x for e in audit["errors"]
                            if e["type"] == "placeholder"
                            for x in e.get("phrases", [])))
        missing = audit_content({}, self.parts, required_ids=[results["id"]])
        self.assertFalse(missing["ok"])
        self.assertIn("missing_content", {e["type"] for e in missing["errors"]})
        ok_text = "运行结果正常：3 + 5 = 8。"
        self.assertTrue(audit_content({results["id"]: ok_text}, self.parts)["ok"])

    def test_placeholder_phrase_fails_rendered_verify(self):
        results = self.parts[2]
        out = self.tmp / "placeholder.docx"
        content = {results["id"]: "运行效果截图待实际运行程序后插入。"}
        render_document(self.template, out, self.contract, self.parts,
                        content, selected_ids=[results["id"]])
        result = verify_render(self.template, out, self.contract,
                               selected_ids=[results["id"]], content=content)
        self.assertFalse(result["ok"])
        self.assertFalse(result["checks"]["no_placeholder_in_selected"])
        self.assertTrue(any("占位" in e for e in result["errors"]))

    # ------------------------------------------------------- append/read-only
    def test_append_and_readonly_are_blocked_unless_explicitly_allowed(self):
        results = dict(self.parts[2], write_mode="append")
        contract, parts = self._contract_with(results)
        out = self.tmp / "append.docx"
        content = {results["id"]: "运行结果一。"}
        with self.assertRaises(ValueError) as ctx:
            render_document(self.template, out, contract, parts, content,
                            selected_ids=[results["id"]])
        self.assertIn("append", str(ctx.exception))
        render_document(self.template, out, contract, parts, content,
                        selected_ids=[results["id"]], allow_append=True)
        blocked = verify_render(self.template, out, contract,
                                selected_ids=[results["id"]], content=content)
        self.assertFalse(blocked["ok"])
        self.assertFalse(blocked["checks"]["append_mode_allowed"])
        allowed = verify_render(self.template, out, contract,
                                selected_ids=[results["id"]], content=content,
                                allow_append=True)
        self.assertTrue(allowed["ok"], allowed["errors"])
        self.assertTrue(any(w.get("type") == "append_mode_used"
                            for w in allowed["warnings"]))

        readonly = dict(self.parts[0], fillable=False)
        contract2, parts2 = self._contract_with(readonly)
        out2 = self.tmp / "readonly.docx"
        content2 = {readonly["id"]: "填写了只读内容。"}
        with self.assertRaises(ValueError) as ctx2:
            render_document(self.template, out2, contract2, parts2, content2,
                            selected_ids=[readonly["id"]])
        self.assertIn("只读", str(ctx2.exception))
        render_document(self.template, out2, contract2, parts2, content2,
                        selected_ids=[readonly["id"]], allow_readonly=True)
        blocked2 = verify_render(self.template, out2, contract2,
                                 selected_ids=[readonly["id"]], content=content2)
        self.assertFalse(blocked2["ok"])
        self.assertFalse(blocked2["checks"]["readonly_selection_allowed"])
        allowed2 = verify_render(self.template, out2, contract2,
                                 selected_ids=[readonly["id"]], content=content2,
                                 allow_readonly=True)
        self.assertTrue(allowed2["ok"], allowed2["errors"])

    # ----------------------------------------------------- blank/overfill gates
    def test_consecutive_blank_paragraphs_fail_completion(self):
        results = self.parts[2]
        out = self.tmp / "blank_run.docx"
        content = {results["id"]: ["第一段。", "", "", "第二段。"]}
        render_document(self.template, out, self.contract, self.parts,
                        content, selected_ids=[results["id"]])
        result = verify_render(self.template, out, self.contract,
                               selected_ids=[results["id"]], content=content)
        self.assertFalse(result["ok"])
        self.assertFalse(result["checks"]["no_blank_paragraph_runs"])
        self.assertTrue(any("连续空白占位段" in e for e in result["errors"]))

    def test_template_supplied_part_is_warned_and_strict_gate_fails(self):
        first = self.parts[0]
        out = self.tmp / "overfill_warn.docx"
        content = {first["id"]: "通过本次实验，能够理解示例系统的基本原理。"}
        render_document(self.template, out, self.contract, self.parts,
                        content, selected_ids=[first["id"]])
        normal = verify_render(self.template, out, self.contract,
                               selected_ids=[first["id"]], content=content)
        self.assertTrue(normal["ok"], normal["errors"])
        self.assertTrue(any(w.get("type") == "template_supplied_part_filled"
                            for w in normal["warnings"]))
        strict = verify_render(self.template, out, self.contract,
                               selected_ids=[first["id"]], content=content,
                               strict=True)
        self.assertFalse(strict["ok"])
        self.assertTrue(strict.get("strict_warning_failure"))

    # ------------------------------------------------------------- asset gates
    def test_auto_assets_must_be_really_embedded_before_gate_passes(self):
        selected = [self.design["id"], self.parts[2]["id"], self.parts[3]["id"]]
        content = {
            self.design["id"]: self.section_value,
            self.parts[2]["id"]: ["实际运行结果见截图。"],
            self.parts[3]["id"]: ["源码与流程图如下。"],
        }
        out = self.tmp / "no_assets.docx"
        render_document(self.template, out, self.contract, self.parts, content,
                        selected_ids=selected)
        bad = verify_render(self.template, out, self.contract,
                            selected_ids=selected, content=content,
                            settings=self.settings)
        self.assertFalse(bad["ok"])
        self.assertFalse(bad["checks"]["screenshot_assets_present"])
        self.assertFalse(bad["checks"]["flowchart_assets_present"])
        self.assertTrue(any("auto 是计划" in e for e in bad["errors"]))

        png = self.tmp / "shot.png"
        png.write_bytes(ONE_PX_PNG)
        out2 = self.tmp / "with_assets.docx"
        embed_pngs(out, self.contract, self.parts[2]["id"], [png], out_path=out2)
        embed_pngs(out2, self.contract, self.parts[3]["id"], [png], out_path=out2)
        good = verify_render(self.template, out2, self.contract,
                             selected_ids=selected, content=content,
                             settings=self.settings, strict=False)
        self.assertTrue(good["ok"], good["errors"])
        self.assertTrue(any(w.get("type") == "figure_policy_missing"
                            for w in good["warnings"]))
        self.assertTrue(good["checks"]["screenshot_assets_present"])
        self.assertTrue(good["checks"]["flowchart_assets_present"])
        self.assertTrue(good["asset_checks"]["screenshot"]["targets"][0]["ok"])

    def test_screenshot_auto_without_mode_fails_even_with_other_settings(self):
        out = self.tmp / "no_mode.docx"
        content = {self.parts[2]["id"]: "结果见截图。"}
        render_document(self.template, out, self.contract, self.parts, content,
                        selected_ids=[self.parts[2]["id"]])
        result = verify_render(self.template, out, self.contract,
                               selected_ids=[self.parts[2]["id"]], content=content,
                               settings={"screenshot": {"value": "auto"},
                                         "flowchart": {"value": "off"}})
        self.assertFalse(result["ok"])
        self.assertTrue(any("screenshot_mode" in e for e in result["errors"]))

    def test_embedded_vml_flowchart_counts_as_real_flowchart_asset(self):
        spec = self.tmp / "flow.json"
        spec.write_text(json.dumps({
            "nodes": [
                {"id": "start", "text": "开始", "shape": "terminal"},
                {"id": "work", "text": "处理", "shape": "process"},
                {"id": "end", "text": "结束", "shape": "terminal"},
            ],
            "edges": [
                {"from": "start", "to": "work"},
                {"from": "work", "to": "end"},
            ],
        }, ensure_ascii=False), encoding="utf-8")
        selected = [self.design["id"], self.parts[3]["id"]]
        content = {self.design["id"]: self.section_value,
                   self.parts[3]["id"]: ["源码如下。"]}
        out = self.tmp / "base_for_flow.docx"
        render_document(self.template, out, self.contract, self.parts, content,
                        selected_ids=selected)
        out2 = self.tmp / "with_vml_flow.docx"
        embed_flowchart(out, self.contract, self.parts[3]["id"], spec, out2)
        before = next(r for r in inspect_template(out)["regions"]
                      if r["locator"] == self.parts[3]["locator"])
        after = next(r for r in inspect_template(out2)["regions"]
                     if r["locator"] == self.parts[3]["locator"])
        self.assertGreater(after["visual_count"], before["visual_count"])
        result = verify_render(
            self.template, out2, self.contract, selected_ids=selected,
            content=content,
            settings={"screenshot": {"value": "off"},
                      "flowchart": {"value": "auto"}})
        self.assertTrue(result["ok"], result["errors"])
        self.assertTrue(result["checks"]["flowchart_assets_present"])

    # --------------------------------------------------------------- CLI gates
    def test_cli_completion_check_reports_asset_gap(self):
        selected = [self.parts[2]["id"]]
        content = {self.parts[2]["id"]: ["实际运行结果见截图。"]}
        out = self.tmp / "cli_no_assets.docx"
        render_document(self.template, out, self.contract, self.parts, content,
                        selected_ids=selected)
        cp = self.tmp / "content.json"
        sp = self.tmp / "settings.json"
        kp = self.tmp / "contract.json"
        cp.write_text(json.dumps(content, ensure_ascii=False), encoding="utf-8")
        sp.write_text(json.dumps(self.settings, ensure_ascii=False), encoding="utf-8")
        kp.write_text(json.dumps(self.contract, ensure_ascii=False), encoding="utf-8")
        r = subprocess.run(
            [sys.executable, str(ROOT / "core" / "cli.py"), "completion-check",
             str(self.template), str(out), str(kp),
             "--content", str(cp), "--settings", str(sp),
             "--only", self.parts[2]["id"]],
            capture_output=True, text=True, encoding="utf-8", errors="replace")
        self.assertEqual(r.returncode, 2, r.stderr)
        report = json.loads(r.stdout)
        self.assertFalse(report["ok"])
        self.assertTrue(any("auto 是计划" in e for e in report["errors"]))


if __name__ == "__main__":
    unittest.main()
