import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from converter_settings import ImageSettings, load_settings, save_settings


class ImageSettingsTest(unittest.TestCase):
    def setUp(self):
        self.directory = self.enterContext(TemporaryDirectory())
        self.pdf_settings = Path(self.directory) / "pdf-to-images.json"
        self.image_settings = Path(self.directory) / "images-to-pdf.json"

    def test_preferences_are_independent(self):
        pdf = ImageSettings(dpi=240, quality=91, image_format="JPEG")
        images = ImageSettings(dpi=120, quality=74)
        save_settings(self.pdf_settings, pdf)
        save_settings(self.image_settings, images)
        self.assertEqual(load_settings(self.pdf_settings), pdf)
        self.assertEqual(load_settings(self.image_settings), images)

    def test_invalid_values_fall_back_independently(self):
        self.pdf_settings.write_text(json.dumps({"dpi": 0, "quality": 95, "image_format": "BMP"}), encoding="utf-8")
        self.assertEqual(load_settings(self.pdf_settings), ImageSettings(quality=95))

    def test_cad_defaults_to_pdf_and_keeps_its_image_preferences(self):
        cad_settings = Path(self.directory) / "cad-export.json"
        cad_formats = ("PDF", "PNG", "JPEG")
        self.assertEqual(load_settings(cad_settings, formats=cad_formats), ImageSettings(image_format="PDF"))
        values = ImageSettings(dpi=245, quality=91, image_format="PDF")
        save_settings(cad_settings, values)
        self.assertEqual(load_settings(cad_settings, formats=cad_formats), values)
        self.assertEqual(load_settings(cad_settings).image_format, "PNG")

    def test_missing_and_corrupt_file_use_defaults(self):
        self.assertEqual(load_settings(self.pdf_settings), ImageSettings())
        self.pdf_settings.write_text("{", encoding="utf-8")
        self.assertEqual(load_settings(self.pdf_settings), ImageSettings())

    def test_failed_replace_preserves_previous_preferences(self):
        previous = ImageSettings(dpi=200, quality=78)
        save_settings(self.pdf_settings, previous)
        with patch.object(Path, "replace", side_effect=OSError("file is locked")):
            with self.assertRaises(OSError):
                save_settings(self.pdf_settings, ImageSettings(dpi=240))
        self.assertEqual(load_settings(self.pdf_settings), previous)
        self.assertEqual(list(Path(self.directory).iterdir()), [self.pdf_settings])
