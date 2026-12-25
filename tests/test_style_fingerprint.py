# -*- coding: utf-8 -*-
import shutil
import sys
import unittest
from pathlib import Path
from zipfile import ZipFile, ZIP_DEFLATED

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from core.profile_store import ProfileStore  # noqa: E402
from core.template_parser import inspect_template  # noqa: E402
from core.usage import resolve_usage  # noqa: E402

SAMPLE = ROOT / "domains" / "pdsu-data-structures" / "assets" / "report_base.docx"


class StyleFingerprintTests(unittest.TestCase):
    def setUp(self):
        self.tmp = ROOT / "tests" / "_style_tmp"
        shutil.rmtree(self.tmp, ignore_errors=True)
        self.tmp.mkdir(parents=True)
        self.changed = self.tmp / "style_changed.docx"
        with ZipFile(SAMPLE) as zin, ZipFile(self.changed, "w", ZIP_DEFLATED) as zout:
            for info in zin.infolist():
                data = zin.read(info.filename)
                if info.filename == "word/document.xml":
                    text = data.decode("utf-8")
                    text = text.replace('<w:sz w:val="24" />', '<w:sz w:val="25" />')
                    data = text.encode("utf-8")
                zout.writestr(info, data)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_font_size_only_change_gets_new_style_fingerprint(self):
        before = inspect_template(SAMPLE)
        after = inspect_template(self.changed)
        self.assertNotEqual(before["style_fingerprint"], after["style_fingerprint"])
        self.assertEqual(before["structure_fingerprint"], after["structure_fingerprint"])

    def test_usage_reports_style_changed(self):
        before = inspect_template(SAMPLE)
        root = self.tmp / "profiles"
        store = ProfileStore(root)
        store.save_profile("u/" + before["structure_fingerprint"], {
            "course": "数据结构", "report_type": "实验报告",
            "structure_fingerprint": before["structure_fingerprint"],
            "style_fingerprint": before["style_fingerprint"],
            "template_name": "report_base",
        }, {})
        used = resolve_usage(self.changed, root, "数据结构", "实验报告")
        self.assertEqual(used["status"], "style_changed")
        self.assertEqual(used["stored_style_fingerprint"], before["style_fingerprint"])
        self.assertEqual(used["current_style_fingerprint"],
                         inspect_template(self.changed)["style_fingerprint"])
        self.assertIn("样式有变化", used["message"])


if __name__ == "__main__":
    unittest.main()
