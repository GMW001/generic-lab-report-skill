# -*- coding: utf-8 -*-
import json
import shutil
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from core.deai import clean_content, clean_text  # noqa: E402


class DeaiTests(unittest.TestCase):
    def setUp(self):
        self.tmp = ROOT / "tests" / "_deai_tmp"
        shutil.rmtree(self.tmp, ignore_errors=True)
        self.tmp.mkdir(parents=True)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_basic_symbols_and_markdown_cleanup(self):
        r = clean_text("## 小节标题\n**重点**：✨ 完成\u200b检查\u00a0。\n- 条目")
        text = r["text"]
        for bad in ("## ", "**", "✨", "\u200b", "\u00a0", "\n- "):
            self.assertNotIn(bad, text)
        self.assertIn("小节标题", text)
        self.assertIn("重点", text)
        self.assertEqual(r["hits"].get("emoji"), 1)
        self.assertEqual(r["hits"].get("markdown_bold"), 1)
        self.assertEqual(r["hits"].get("zero_width"), 1)

    def test_middle_dot_is_context_aware(self):
        self.assertEqual(clean_text("创建·输出·转置")["text"], "创建、输出、转置")
        self.assertEqual(clean_text("迈克尔·乔丹")["text"], "迈克尔·乔丹")
        self.assertEqual(clean_text("CuSO₄·5H₂O")["text"], "CuSO₄·5H₂O")
        self.assertEqual(clean_text("CuSO₄·5H₂O")["warnings"], [])

    def test_clean_content_skips_code_parts(self):
        parts = [
            {"id": "p1", "label": "实验设计方案"},
            {"id": "p2", "label": "附录"},
        ]
        content = {
            "p1": "**重点**✨",
            "p2": "```\nint main() { cout << \"✨\"; }\n```",
        }
        r = clean_content(content, parts)
        self.assertEqual(r["content"]["p1"], "重点")
        self.assertEqual(r["content"]["p2"], content["p2"])
        self.assertEqual(r["skipped_code_part_ids"], ["p2"])
        self.assertIn("p1", r["changed_part_ids"])
        self.assertNotIn("p2", r["changed_part_ids"])

    def test_ai_phrase_is_warned_not_removed(self):
        r = clean_text("综上所述，实验完成了预期目标。")
        self.assertIn("综上所述", r["text"])
        self.assertTrue(any(w.get("type") == "ai_phrase" and w.get("phrase") == "综上所述"
                            for w in r["warnings"]))

    def test_cli_deai_content(self):
        content = {"p1": "**重点**✨", "p2": "int x = 1; // 代码"}
        contract = {"parts": [{"id": "p1", "label": "实验小结"},
                              {"id": "p2", "label": "源代码"}]}
        cp, ct, out = self.tmp / "content.json", self.tmp / "contract.json", self.tmp / "clean.json"
        cp.write_text(json.dumps(content, ensure_ascii=False), encoding="utf-8")
        ct.write_text(json.dumps(contract, ensure_ascii=False), encoding="utf-8")
        r = subprocess.run([sys.executable, str(ROOT / "core" / "cli.py"), "deai-content",
                            str(cp), str(ct), "--out", str(out)],
                           capture_output=True, text=True, encoding="utf-8", errors="replace")
        self.assertEqual(r.returncode, 0, r.stderr)
        cleaned = json.loads(out.read_text(encoding="utf-8"))
        self.assertEqual(cleaned["p1"], "重点")
        self.assertEqual(cleaned["p2"], content["p2"])
        report = json.loads(r.stdout)
        self.assertEqual(report["skipped_code_part_ids"], ["p2"])


if __name__ == "__main__":
    unittest.main()
