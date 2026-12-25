# -*- coding: utf-8 -*-
import json
import shutil
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from core.content_audit import audit_content  # noqa: E402
from core.contract_tools import extract_prompt_aspects, make_parts  # noqa: E402

SUMMARY_ASPECTS = ["收获", "心得体会", "注意事项", "存在问题及解决办法", "建议"]


class ContentAuditTests(unittest.TestCase):
    def setUp(self):
        self.tmp = ROOT / "tests" / "_audit_tmp"
        shutil.rmtree(self.tmp, ignore_errors=True)
        self.tmp.mkdir(parents=True)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_extract_prompt_aspects_and_make_parts(self):
        text = "六、实验小结（包括收获、心得体会、注意事项、存在问题及解决办法、建议等）"
        self.assertEqual(extract_prompt_aspects(text), SUMMARY_ASPECTS)
        contract = {"regions": [{"id": "r1", "text": text,
                                 "locator": {"kind": "body_paragraph", "paragraph_index": 0}}]}
        part = make_parts(contract, ["r1"])[0]
        self.assertEqual(part["prompt_aspects"], SUMMARY_ASPECTS)
        self.assertEqual(extract_prompt_aspects("正文（宋体、行距20磅）"), [])

    def test_good_open_summary_has_no_missing_aspect_warnings(self):
        part = {"id": "p1", "prompt_aspects": SUMMARY_ASPECTS}
        content = {"p1": "本实验掌握了顺序表的基本操作，并对边界检查有了进一步体会。需要注意下标与容量的合法性。现有实现存在容量固定的问题，可通过动态扩容解决。建议后续补充边界测试。"}
        report = audit_content(content, [part])
        self.assertEqual([w for w in report["warnings"] if w.get("type") == "missing_aspect"], [])
        self.assertTrue(report["ok"])

    def test_short_summary_warns_missing_aspects(self):
        part = {"id": "p1", "prompt_aspects": SUMMARY_ASPECTS}
        report = audit_content({"p1": "完成了实验。"}, [part])
        missing = {w["aspect"] for w in report["warnings"] if w.get("type") == "missing_aspect"}
        self.assertEqual(missing, set(SUMMARY_ASPECTS))

    def test_placeholder_colloquial_and_duplicate_sentence(self):
        text = "我觉得顺序表的这个操作挺简单。我觉得顺序表的这个操作挺简单。{{待补充}}"
        report = audit_content({"p1": text}, [{"id": "p1"}])
        self.assertFalse(report["ok"])
        types = {x["type"] for x in report["errors"]}
        self.assertIn("placeholder", types)
        wtypes = {x["type"] for x in report["warnings"]}
        self.assertIn("colloquial", wtypes)
        self.assertIn("duplicate_sentence", wtypes)

    def test_cli_audit_content(self):
        content = {"p1": "完成了实验。"}
        contract = {"parts": [{"id": "p1", "prompt_aspects": ["建议"]}]}
        cp, ct = self.tmp / "content.json", self.tmp / "contract.json"
        cp.write_text(json.dumps(content, ensure_ascii=False), encoding="utf-8")
        ct.write_text(json.dumps(contract, ensure_ascii=False), encoding="utf-8")
        r = subprocess.run([sys.executable, str(ROOT / "core" / "cli.py"), "audit-content",
                            str(cp), str(ct)],
                           capture_output=True, text=True, encoding="utf-8", errors="replace")
        self.assertEqual(r.returncode, 0, r.stderr)
        report = json.loads(r.stdout)
        self.assertTrue(any(w.get("type") == "missing_aspect" for w in report["warnings"]))


if __name__ == "__main__":
    unittest.main()
