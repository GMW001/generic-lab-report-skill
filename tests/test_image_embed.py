# -*- coding: utf-8 -*-
import base64
import shutil
import sys
import unittest
from pathlib import Path
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from core.contract_tools import make_parts  # noqa: E402
from core.image_embed import embed_pngs, png_size  # noqa: E402
from core.template_parser import inspect_template  # noqa: E402
from core.validators import verify_render  # noqa: E402

GENERIC = ROOT / "tests" / "fixtures" / "generic_chemistry_template.docx"
ONE_PX_PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII="
)


class ImageEmbedTests(unittest.TestCase):
    def setUp(self):
        self.tmp = ROOT / "tests" / "_image_embed_tmp"
        shutil.rmtree(self.tmp, ignore_errors=True)
        self.tmp.mkdir(parents=True)
        self.image = self.tmp / "shot.png"
        self.image.write_bytes(ONE_PX_PNG)
        self.contract = inspect_template(GENERIC)
        cells = [r for r in self.contract["regions"] if r["type"] == "table_cell"]
        self.parts = make_parts(self.contract, [r["id"] for r in cells])
        self.contract["parts"] = self.parts

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_embed_png_into_table_cell(self):
        out = self.tmp / "with_image.docx"
        before = GENERIC.read_bytes()
        result = embed_pngs(GENERIC, self.contract, self.parts[2]["id"],
                            [self.image], out_path=out, width_pt=200)
        self.assertEqual(result["count"], 1)
        self.assertEqual(result["media"], ["image1.png"])
        self.assertTrue(out.is_file())
        self.assertEqual(GENERIC.read_bytes(), before)
        with ZipFile(out) as zf:
            names = set(zf.namelist())
            self.assertIn("word/media/image1.png", names)
            self.assertEqual(zf.read("word/media/image1.png"), ONE_PX_PNG)
            doc = zf.read("word/document.xml")
            self.assertIn(b"<w:drawing>", doc)
            self.assertIn(b"wordprocessingDrawing", doc)
            self.assertIn(b"graphicData", doc)
            rels = zf.read("word/_rels/document.xml.rels").decode("utf-8")
            self.assertIn("media/image1.png", rels)
            self.assertIn("relationships/image", rels)
            ct = zf.read("[Content_Types].xml").decode("utf-8")
            self.assertIn('Extension="png"', ct)
        inspect_template(out)  # still parses, text regions intact

    def test_multiple_images_get_distinct_media_names(self):
        img2 = self.tmp / "shot2.png"
        img2.write_bytes(ONE_PX_PNG)
        out = self.tmp / "two_images.docx"
        result = embed_pngs(GENERIC, self.contract, self.parts[2]["id"],
                            [self.image, img2], out_path=out)
        self.assertEqual(result["media"], ["image1.png", "image2.png"])
        with ZipFile(out) as zf:
            self.assertIn("word/media/image2.png", zf.namelist())
            self.assertGreaterEqual(zf.read("word/document.xml").count(b"<w:drawing>"), 2)

    def test_body_paragraph_gets_inline_image_and_caption(self):
        body = next(r for r in self.contract["regions"] if r["type"] == "body_paragraph")
        parts = make_parts(self.contract, [body["id"]])
        contract = dict(self.contract, parts=parts)
        out = self.tmp / "body_image.docx"
        result = embed_pngs(GENERIC, contract, parts[0]["id"], [self.image],
                            out_path=out, caption="反应装置", caption_number=3)
        self.assertTrue(out.is_file())
        self.assertEqual(result["captions"], ["图 3  反应装置"])
        with ZipFile(out) as zf:
            doc = zf.read("word/document.xml").decode("utf-8")
            self.assertIn("<w:drawing>", doc)
            self.assertIn("图 3", doc)
        after = inspect_template(out)
        target = next(r for r in after["regions"] if r["locator"] == body["locator"])
        self.assertIn("图 3", target["text"])
        before_count = sum(1 for r in self.contract["regions"]
                           if r["type"] == "body_paragraph")
        after_count = sum(1 for r in after["regions"] if r["type"] == "body_paragraph")
        self.assertEqual(before_count, after_count)
        report = verify_render(GENERIC, out, contract, selected_ids=[parts[0]["id"]])
        self.assertTrue(report["ok"], report["errors"])

    def test_invalid_png_rejected(self):
        bad = self.tmp / "bad.png"
        bad.write_bytes(b"not a png")
        with self.assertRaises(ValueError):
            png_size(bad)


if __name__ == "__main__":
    unittest.main()
