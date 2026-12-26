# -*- coding: utf-8 -*-
"""Figure-slot policy + evidence gate regression tests (v0.35.0)."""
import hashlib
import json
import copy
import shutil
import struct
import subprocess
import sys
import unittest
import zlib
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from core.content_audit import audit_content  # noqa: E402
from core.contract_tools import make_parts  # noqa: E402
from core.image_embed import embed_figures  # noqa: E402
from core.onboarding import (create_draft, load_draft, save_draft, set_part,  # noqa: E402
                             submit_sample)
from core.pipeline import generate_report  # noqa: E402
from core.renderer import render_document  # noqa: E402
from core.template_parser import inspect_template  # noqa: E402
from core.validators import verify_render  # noqa: E402


def _write_png(path, rgb, width=640, height=360):
    def chunk(tag, data):
        return (struct.pack(">I", len(data)) + tag + data +
                struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF))
    r, g, b = rgb
    row = b"\x00" + bytes([r, g, b]) * width
    raw = row * height
    png = (b"\x89PNG\r\n\x1a\n" +
           chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)) +
           chunk(b"IDAT", zlib.compress(raw, 6)) + chunk(b"IEND", b""))
    Path(path).write_bytes(png)
    return path


def _sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def _build_template(path):
    from docx import Document
    doc = Document()
    doc.add_paragraph("通用实验报告")
    table = doc.add_table(rows=2, cols=1)
    c = table.cell(0, 0)
    c.paragraphs[0].text = "五、实验结果（包括设计效果、测试数据、运行结果等）"
    c.add_paragraph("")
    c.add_paragraph("")
    c = table.cell(1, 0)
    c.paragraphs[0].text = "七、附录（包括作品、流程图、源程序及命令清单等）"
    c.add_paragraph("")
    doc.save(str(path))


class FigureEvidenceTests(unittest.TestCase):
    def setUp(self):
        self.tmp = ROOT / "tests" / "_figure_evidence_tmp"
        shutil.rmtree(self.tmp, ignore_errors=True)
        self.tmp.mkdir(parents=True)
        self.template = self.tmp / "template.docx"
        _build_template(self.template)
        self.contract = inspect_template(self.template)
        cells = [r for r in self.contract["regions"] if r["type"] == "table_cell"]
        self.parts = make_parts(self.contract, [r["id"] for r in cells])
        for p in self.parts:
            p["write_mode"] = "after_first"
        self.results, self.appendix = self.parts
        self.source = self.tmp / "demo_source.py"
        self.source.write_text(
            "def main():\n    print('hello figure evidence')\n"
            "    return 0\n", encoding="utf-8")
        self.policy = {
            "kind": "screenshots", "required": True, "allow_prose": False,
            "layout": "ide_plus_gui",
            "items": [{"slot": "1.", "caption": "Canvas 图形"},
                      {"slot": "2.", "caption": "Turtle 五角星"}],
            "reference": {"source": "实验1 PDF 第2-3页",
                          "note": "题号+PyCharm同窗截图，无描述文字"},
            "source_part_ids": [self.appendix["id"]],
        }
        self.results["figure_policy"] = self.policy
        self.results["content_kind"] = "figure_slots"
        self.contract["parts"] = self.parts
        self.settings = {"screenshot": {"value": "auto"},
                         "screenshot_mode": {"value": "ide_plus_gui"},
                         "flowchart": {"value": "off"}}
        self.content = {
            self.results["id"]: ["1.", "2."],
            self.appendix["id"]: self.source.read_text(encoding="utf-8").splitlines(),
        }
        self.evidence = self.tmp / "evidence"
        self.evidence.mkdir()
        self.fig_paths = []
        self.evidence_data = self._make_evidence()

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _make_evidence(self):
        sources = []
        for i, color in enumerate([(200, 40, 40), (40, 160, 80)], 1):
            fig = _write_png(self.evidence / ("fig%d.png" % i), color)
            ide = _write_png(self.evidence / ("raw_ide_%d.png" % i),
                             (30, 40, 90 + i * 20), 800, 500)
            app = _write_png(self.evidence / ("raw_app_%d.png" % i),
                             (220, 180, 40 + i * 20), 640, 360)
            self.fig_paths.append(fig)
            sources.append({
                "slot": "%d." % i, "layout": "ide_plus_gui",
                "run_id": "run-1",
                "composite": {"path": fig.name, "sha256": _sha(fig)},
                "single_frame": True,
                "overlap_confirmed": True,
                "overlap": {
                    "ok": True, "auto_verified": True,
                    "app_above_ide": True, "obstructions": [],
                    "overlap_ratio": 1.0, "min_ratio": 0.5,
                },
                "raw_ide": {"path": ide.name, "sha256": _sha(ide)},
                "raw_app": {"path": app.name, "sha256": _sha(app)},
                "exit_code": 0, "exit_code_observed": True,
                "interactions": [
                    {"step": "Tab+Space 操作", "expected": "状态变化",
                     "actual": "截图显示变化", "pass": True,
                     "evidence": app.name},
                ],
                "visual_review": {"reviewed": True, "code_visible": True,
                                  "gui_visible": True,
                                  "overlap_confirmed": True},
            })
        data = {
            "schema_version": 1, "kind": "gui", "run_id": "run-1",
            "source_files": [{"path": str(self.source), "sha256": _sha(self.source)}],
            "figures": sources,
            "cleanup": {"temp_files_removed": True, "user_files_restored": True},
        }
        path = self.evidence / "index.json"
        path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        return path

    def _render_labels(self, out):
        render_document(self.template, out, self.contract, self.parts,
                        self.content, selected_ids=[p["id"] for p in self.parts])

    def test_figure_policy_disallows_prose_and_prompt_aspects_no_longer_required(self):
        bad = {
            self.results["id"]: [
                "1. 公里转海里：程序运行后输入公里数，正确输出对应海里数，输入非数字时提示输入错误，界面友好。",
                "2. 名片输出：程序按固定格式打印名片，姓名、公司、职位、电话、邮箱、地址各字段对齐显示，输出整洁。",
            ],
            self.appendix["id"]: self.content[self.appendix["id"]],
        }
        audit = audit_content(bad, self.parts)
        self.assertFalse(audit["ok"])
        self.assertTrue(any(e["type"] == "figure_policy" for e in audit["errors"]))
        good = audit_content(self.content, self.parts)
        self.assertTrue(good["ok"], good["errors"])
        # The result title's parenthetical aspects must not force prose warnings.
        self.assertFalse(any(w.get("type") == "missing_aspect"
                             and w.get("part_id") == self.results["id"]
                             for w in good["warnings"]))

    def test_sample_submit_rejects_prose_figure_content_and_accepts_slots(self):
        draft = create_draft(self.template, "测试", "实验报告", user="t",
                             region_ids=[p["source_region_id"] for p in self.parts])
        set_part(draft, self.results["id"], figure_policy=self.policy)
        with self.assertRaises(ValueError):
            submit_sample(draft, {
                self.results["id"]: [
                    "1. 大段效果描述：程序运行后输入公里数并换算成海里，输入非法字符时给出错误提示。",
                    "2. 又一段程序功能说明：名片打印机按固定格式输出姓名、公司、职位和邮箱等信息。",
                ],
                self.appendix["id"]: ["源码"],
            })
        submit_sample(draft, {self.results["id"]: ["1.", "2."],
                              self.appendix["id"]: ["源码"]})
        self.assertEqual(draft["sample"]["status"], "pending")

    def test_cli_part_set_figure_policy_flags(self):
        draft = create_draft(self.template, "测试", "实验报告", user="t",
                             region_ids=[p["source_region_id"] for p in self.parts])
        path = self.tmp / "draft.json"
        save_draft(draft, path)
        r = subprocess.run(
            [sys.executable, str(ROOT / "core" / "cli.py"), "part-set", str(path),
             "--id", self.results["id"], "--figure-labels", "1.,2.",
             "--figure-layout", "ide_plus_gui",
             "--reference-note", "实验1 PDF 题号+截图",
             "--source-part-ids", self.appendix["id"]],
            capture_output=True, text=True, encoding="utf-8", errors="replace")
        self.assertEqual(r.returncode, 0, r.stderr)
        updated = load_draft(path)
        part = next(p for p in updated["contract"]["parts"]
                    if p["id"] == self.results["id"])
        self.assertEqual(part["content_kind"], "figure_slots")
        self.assertEqual([x["slot"] for x in part["figure_policy"]["items"]],
                         ["1.", "2."])
        self.assertEqual(part["figure_policy"]["layout"], "ide_plus_gui")
        self.assertEqual(part["figure_policy"]["source_part_ids"],
                         [self.appendix["id"]])

    def test_evidence_gate_requires_correct_mode_raw_app_and_media_sha(self):
        out = self.tmp / "labels.docx"
        self._render_labels(out)
        # Labels alone: evidence says images exist, DOCX has none -> fail.
        no_media = verify_render(
            self.template, out, self.contract,
            selected_ids=[p["id"] for p in self.parts], content=self.content,
            settings=self.settings, evidence=self.evidence_data)
        self.assertFalse(no_media["ok"])
        self.assertFalse(no_media["checks"]["figure_media_matches"])

        # Embed images after their slots, then the same evidence passes.
        out2 = self.tmp / "with_figs.docx"
        embed_figures(
            out, self.contract, self.results["id"],
            [{"slot": "1.", "image": self.fig_paths[0]},
             {"slot": "2.", "image": self.fig_paths[1]}], out_path=out2)
        good = verify_render(
            self.template, out2, self.contract,
            selected_ids=[p["id"] for p in self.parts], content=self.content,
            settings=self.settings, evidence=self.evidence_data)
        self.assertTrue(good["ok"], good["errors"])
        self.assertTrue(good["checks"]["figure_evidence_valid"])
        self.assertTrue(good["checks"]["figure_media_matches"])
        self.assertTrue(good["checks"]["overlap_single_frame_confirmed"])
        # Legacy side-by-side / missing overlap MUST fail even with valid media.
        bad_overlap = json.loads(self.evidence_data.read_text(encoding="utf-8"))
        bad_overlap["figures"][0]["single_frame"] = False
        bad_overlap["figures"][0]["overlap_confirmed"] = False
        bad_overlap["figures"][0]["overlap"] = {}
        bad_overlap["figures"][0]["visual_review"].pop("overlap_confirmed", None)
        rep = verify_render(
            self.template, out2, self.contract,
            selected_ids=[p["id"] for p in self.parts], content=self.content,
            settings=self.settings, evidence=bad_overlap)
        self.assertFalse(rep["ok"])
        self.assertTrue(any("单帧重叠" in e for e in rep["errors"]), rep["errors"])
        region = next(r for r in inspect_template(out2)["regions"]
                      if r["locator"] == self.results["locator"])
        self.assertEqual(len(region["media_refs"]), 2)

        # Wrong mode must fail even when evidence is perfect.
        wrong_mode = dict(self.settings, screenshot_mode={"value": "single_window"})
        bad_mode = verify_render(
            self.template, out2, self.contract,
            selected_ids=[p["id"] for p in self.parts], content=self.content,
            settings=wrong_mode, evidence=self.evidence_data)
        self.assertFalse(bad_mode["ok"])
        self.assertTrue(any("ide_plus_gui" in e for e in bad_mode["errors"]))

        # Different images than evidence composites -> media SHA mismatch.
        other = self.tmp / "other_fig.png"
        _write_png(other, (10, 10, 200))
        out3 = self.tmp / "wrong_fig.docx"
        embed_figures(
            out, self.contract, self.results["id"],
            [{"slot": "1.", "image": self.fig_paths[0]},
             {"slot": "2.", "image": other}], out_path=out3)
        bad_media = verify_render(
            self.template, out3, self.contract,
            selected_ids=[p["id"] for p in self.parts], content=self.content,
            settings=self.settings, evidence=self.evidence_data)
        self.assertFalse(bad_media["ok"])
        self.assertFalse(bad_media["checks"]["figure_media_matches"])

    def test_evidence_gate_rejects_missing_raw_evidence_tiny_image_and_source_mismatch(self):
        out = self.tmp / "labels.docx"
        self._render_labels(out)
        out2 = self.tmp / "with_figs.docx"
        embed_figures(out, self.contract, self.results["id"],
                      [{"slot": "1.", "image": self.fig_paths[0]},
                       {"slot": "2.", "image": self.fig_paths[1]}], out_path=out2)
        data = json.loads(self.evidence_data.read_text(encoding="utf-8"))
        data["figures"][0].pop("raw_app")
        bad = dict(data)
        bad_path = self.evidence / "bad_evidence.json"
        bad_path.write_text(json.dumps(bad, ensure_ascii=False), encoding="utf-8")
        r1 = verify_render(self.template, out2, self.contract,
                           selected_ids=[p["id"] for p in self.parts],
                           content=self.content, settings=self.settings,
                           evidence=bad_path)
        self.assertFalse(r1["ok"])
        self.assertTrue(any("raw_app" in e for e in r1["errors"]))

        tiny = self.evidence / "tiny.png"
        _write_png(tiny, (1, 2, 3), 1, 1)
        data2 = json.loads(self.evidence_data.read_text(encoding="utf-8"))
        data2["figures"][0]["composite"] = {"path": tiny.name, "sha256": _sha(tiny)}
        p2 = self.evidence / "tiny_evidence.json"
        p2.write_text(json.dumps(data2, ensure_ascii=False), encoding="utf-8")
        r2 = verify_render(self.template, out2, self.contract,
                           selected_ids=[p["id"] for p in self.parts],
                           content=self.content, settings=self.settings,
                           evidence=p2)
        self.assertFalse(r2["ok"])
        self.assertTrue(any("尺寸过小" in e for e in r2["errors"]))

        # Appendix source differs from the actual run source in evidence.
        other_src = self.tmp / "other_source.py"
        other_src.write_text("print('different implementation')\n", encoding="utf-8")
        content = dict(self.content)
        content[self.appendix["id"]] = other_src.read_text(encoding="utf-8").splitlines()
        out_alt = self.tmp / "alt_source.docx"
        render_document(self.template, out_alt, self.contract, self.parts,
                        content, selected_ids=[p["id"] for p in self.parts])
        out_alt2 = self.tmp / "alt_source_figs.docx"
        embed_figures(out_alt, self.contract, self.results["id"],
                      [{"slot": "1.", "image": self.fig_paths[0]},
                       {"slot": "2.", "image": self.fig_paths[1]}], out_path=out_alt2)
        r3 = verify_render(self.template, out_alt2, self.contract,
                           selected_ids=[p["id"] for p in self.parts],
                           content=content, settings=self.settings,
                           evidence=self.evidence_data)
        self.assertFalse(r3["ok"])
        self.assertTrue(any("附录源码" in e and "不一致" in e for e in r3["errors"]))

    def test_generate_returns_needs_assets_until_evidence_pass(self):
        out = self.tmp / "pending.docx"
        report = generate_report(self.template, self.contract, self.content, out,
                                 audit=True)
        self.assertEqual(report["status"], "needs_assets")
        self.assertFalse(report["ok"])
        self.assertFalse(report["complete"])
        self.assertEqual(report["pending_assets"][0]["part_id"], self.results["id"])
        self.assertIn("1.", report["pending_assets"][0]["slots"])

    def test_cli_completion_check_consumes_evidence_and_requires_it(self):
        labels = self.tmp / "cli_labels.docx"
        self._render_labels(labels)
        final = self.tmp / "cli_final.docx"
        embed_figures(
            labels, self.contract, self.results["id"],
            [{"slot": "1.", "image": self.fig_paths[0]},
             {"slot": "2.", "image": self.fig_paths[1]}], out_path=final)
        contract_path = self.tmp / "contract.json"
        content_path = self.tmp / "content.json"
        settings_path = self.tmp / "settings.json"
        contract_path.write_text(json.dumps(self.contract, ensure_ascii=False),
                                 encoding="utf-8")
        content_path.write_text(json.dumps(self.content, ensure_ascii=False),
                                encoding="utf-8")
        settings_path.write_text(json.dumps(self.settings, ensure_ascii=False),
                                 encoding="utf-8")
        ids = ",".join(p["id"] for p in self.parts)
        base = [sys.executable, str(ROOT / "core" / "cli.py"), "completion-check",
                str(self.template), str(final), str(contract_path),
                "--content", str(content_path), "--settings", str(settings_path),
                "--only", ids]
        good = subprocess.run(base + ["--evidence", str(self.evidence_data)],
                              capture_output=True, text=True, encoding="utf-8",
                              errors="replace")
        self.assertEqual(good.returncode, 0, good.stderr)
        self.assertTrue(json.loads(good.stdout)["ok"])
        bad = subprocess.run(base, capture_output=True, text=True, encoding="utf-8",
                             errors="replace")
        self.assertEqual(bad.returncode, 2)
        self.assertIn("evidence", bad.stdout)


if __name__ == "__main__":
    unittest.main()
