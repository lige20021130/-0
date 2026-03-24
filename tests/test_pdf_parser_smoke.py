import tempfile
import unittest
from pathlib import Path

import fitz
from PIL import Image

from src.parsers import parse_pdf


class PdfParserSmokeTest(unittest.TestCase):
    def test_pymupdf_parser_extracts_basic_document_structure(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            pdf_path = Path(tmpdir) / "sample.pdf"
            doc = fitz.open()
            page = doc.new_page()
            page.insert_text((72, 72), "Abstract")
            page.insert_text(
                (72, 108),
                "Nanozyme activity was evaluated with a simple parser smoke test.",
            )
            doc.save(pdf_path)
            doc.close()

            parsed = parse_pdf(str(pdf_path), preferred="pymupdf")

        self.assertEqual(parsed.parser_used, "pymupdf")
        self.assertEqual(parsed.total_pages, 1)
        self.assertGreaterEqual(parsed.total_blocks, 1)
        self.assertIn("abstract", parsed.sections)
        joined_text = "\n".join(block.content for block in parsed.blocks)
        self.assertIn("Nanozyme activity", joined_text)

    def test_pymupdf_parser_extracts_figure_images_and_captions(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            tmpdir_path = Path(tmpdir)
            image_path = tmpdir_path / "figure.png"
            pdf_path = tmpdir_path / "figure_sample.pdf"

            image = Image.new("RGB", (64, 64), color="white")
            for x in range(16, 48):
                for y in range(16, 48):
                    image.putpixel((x, y), (220, 30, 30))
            image.save(image_path)

            doc = fitz.open()
            page = doc.new_page()
            page.insert_text((72, 72), "Figure 1. TEM image of nanozyme particles.")
            page.insert_image(fitz.Rect(72, 96, 172, 196), filename=str(image_path))
            doc.save(pdf_path)
            doc.close()

            parsed = parse_pdf(str(pdf_path), preferred="pymupdf")

            self.assertEqual(parsed.parser_used, "pymupdf")
            self.assertEqual(parsed.total_figures, 1)
            self.assertEqual(len(parsed.figures), 1)
            self.assertTrue(Path(parsed.figures[0].image_path).exists())
            self.assertIn("Figure 1", parsed.figures[0].caption)
            self.assertTrue(
                any(block.block_type == "figure_caption" and "Figure 1" in block.content for block in parsed.blocks)
            )


if __name__ == "__main__":
    unittest.main()
