import unittest
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory

import pypdfium2 as pdfium
from PIL import Image

from conversions import merge_images, separate_image_pdfs


class ImageToPdfTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.first = self.root / "page.png"
        self.second = self.root / "PAGE.jpg"
        with Image.new("RGBA", (100, 120), (0, 0, 0, 0)) as image:
            image.save(self.first)
        with Image.new("RGB", (200, 150), "red") as image:
            image.save(self.second)
        self.existing = self.root / "page.pdf"
        self.existing.write_bytes(b"existing file")

    def test_merge_uses_queue_order_and_requested_dpi(self):
        result = merge_images([self.second, self.first], self.root, 100, 85, lambda _: None)
        self.assertEqual((result.files_written, result.errors), (1, []))
        with closing(pdfium.PdfDocument(result.folder / "merged_images.pdf")) as document:
            self.assertEqual(len(document), 2)
            with closing(document[0]) as first, closing(document[1]) as second:
                self.assertAlmostEqual(first.get_width(), 144)
                self.assertAlmostEqual(second.get_width(), 72)

    def test_separate_preserves_names_existing_files_and_other_inputs_after_error(self):
        broken = self.root / "broken.png"
        broken.write_bytes(b"broken image")
        result = separate_image_pdfs([self.first, broken, self.second], self.root, 100, 85, lambda _: None)
        self.assertEqual(result.files_written, 2)
        self.assertEqual(len(result.errors), 1)
        self.assertIn(broken.name, result.errors[0])
        self.assertEqual({path.name for path in result.folder.iterdir()}, {"page.pdf", "PAGE (2).pdf"})
        self.assertEqual(self.existing.read_bytes(), b"existing file")
        for path in result.folder.iterdir():
            with closing(pdfium.PdfDocument(path)) as document:
                self.assertEqual(len(document), 1)
