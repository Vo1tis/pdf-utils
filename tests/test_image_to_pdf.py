import io
import unittest
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory

import pikepdf
import pypdfium2 as pdfium
from PIL import Image

from conversions import merge_images, render_pdfs, separate_image_pdfs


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

    def test_fit_a4_keeps_encoded_pixels_and_auto_orients(self):
        drawing = self.root / "plan.png"
        with Image.new("RGB", (2480, 3508), "blue") as image:
            image.save(drawing)
        originals = [drawing, self.second]
        fitted = merge_images(originals, self.root, 72, 85, lambda _: None, paper="A4")
        default = merge_images(originals, self.root, 300, 85, lambda _: None)
        self.assertFalse(fitted.errors or default.errors, fitted.errors + default.errors)
        with pikepdf.open(fitted.folder / "merged_images.pdf") as pdf, pikepdf.open(
            default.folder / "merged_images.pdf"
        ) as reference:
            for index, expected in enumerate(((595.276, 841.89), (841.89, 595.276))):
                page = pdf.pages[index]
                for actual, points in zip(page.MediaBox[2:], expected):
                    self.assertAlmostEqual(float(actual), points, places=2)
                image = next(iter(page.get_images().values()))
                normal = next(iter(reference.pages[index].get_images().values()))
                # JFIF printing metadata differs. Compare the decoded RGB pixels.
                with Image.open(io.BytesIO(image.read_raw_bytes())) as fitted_image, Image.open(
                    io.BytesIO(normal.read_raw_bytes())
                ) as default_image:
                    self.assertTrue(fitted_image.tobytes() == default_image.tobytes())
                with Image.open(originals[index]) as source:
                    self.assertEqual((image.Width, image.Height), source.size)

    def test_letter_centers_without_stretching(self):
        result = separate_image_pdfs([self.second], self.root, 100, 85, lambda _: None, paper="Letter")
        self.assertFalse(result.errors, result.errors)
        with closing(pdfium.PdfDocument(result.folder / "PAGE.pdf")) as doc, closing(doc[0]) as page:
            self.assertEqual(page.get_size(), (792, 612))
            with closing(page.render(scale=1)) as bitmap, bitmap.to_pil() as image:
                self.assertEqual(image.getpixel((396, 3))[:3], (255, 255, 255))
                self.assertGreater(image.getpixel((396, 10))[0], 240)
                self.assertLess(image.getpixel((396, 10))[1], 20)
                self.assertEqual(image.getpixel((396, 608))[:3], (255, 255, 255))

    def test_merge_uses_queue_order_and_requested_dpi(self):
        result = merge_images([self.second, self.first], self.root, 100, 85, lambda _: None)
        self.assertEqual((result.files_written, result.errors), (1, []))
        with closing(pdfium.PdfDocument(result.folder / "merged_images.pdf")) as document:
            self.assertEqual(len(document), 2)
            with closing(document[0]) as first, closing(document[1]) as second:
                self.assertAlmostEqual(first.get_width(), 144)
                self.assertAlmostEqual(second.get_width(), 72)

    def test_round_trip_at_double_dpi_has_exact_pixel_dimensions(self):
        source = self.root / "sample.png"
        with Image.new("RGB", (240, 160), "red") as image:
            image.save(source)
        merged = merge_images([source], self.root, 110, 85, lambda _: None)
        self.assertFalse(merged.errors)
        path, = merged.folder.glob("*.pdf")
        rendered = render_pdfs([path], self.root, 220, "PNG", 85, lambda _: None)
        self.assertFalse(rendered.errors)
        output, = rendered.folder.rglob("*.png")
        with Image.open(output) as image:
            self.assertEqual(image.size, (480, 320))

    def test_render_preserves_real_fractional_edges(self):
        path = self.root / "fractional.pdf"
        with closing(pdfium.PdfDocument.new()) as document:
            with closing(document.new_page(100.01, 50.1)):
                document.save(path)
        result = render_pdfs([path], self.root, 72, "PNG", 85, lambda _: None)
        self.assertFalse(result.errors)
        output, = result.folder.rglob("*.png")
        with Image.open(output) as image:
            self.assertEqual(image.size, (101, 51))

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
