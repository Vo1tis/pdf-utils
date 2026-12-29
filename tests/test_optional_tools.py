"""Add-on setup must be predictable on a machine without the extra software."""
from pathlib import Path
from unittest import TestCase
from unittest.mock import patch
from threading import Event
from tempfile import TemporaryDirectory
import hashlib
import json

import office_addon
import ocr_addon
from cad_addon import _ownership


class OptionalTools(TestCase):
    def setUp(self):
        self.home = Path(self.enterContext(TemporaryDirectory()))
        self.enterContext(patch("ocr_addon.settings_directory", return_value=self.home))
        self.enterContext(patch("office_addon.settings_directory", return_value=self.home))

    def test_setup_receipt_contains_only_bytes_from_staging(self):
        stage = self.home / "stage"
        item = stage / "runtime" / "program" / "soffice.com"
        item.parent.mkdir(parents=True)
        item.write_bytes(b"private")
        (self.home / "notes.pdf").write_bytes(b"unrelated")
        digest = hashlib.sha256(b"private").hexdigest()
        self.assertEqual(_ownership(stage / "runtime").decode().splitlines(), [f"{digest}|{item.relative_to(stage)}"])

    def test_private_office_is_detected_before_downloading_again(self):
        with patch("office_addon.sys.platform", "win32"), patch("office_addon.platform.machine", return_value="AMD64"):
            extractor, suite = office_addon.office_packages()
            self.assertTrue(extractor.filename.endswith(".zip"))
            self.assertTrue(suite.filename.endswith(".msi"))
            target = self.home / "office-tools" / "runtime" / "LibreOffice" / "program" / "soffice.com"
            target.parent.mkdir(parents=True)
            target.touch()
            self.assertEqual(office_addon.private_office(), target)
            with patch("office_addon.fetch_all") as download, self.assertRaises(FileExistsError):
                office_addon.install_office([extractor, suite], lambda _: None, Event())
            download.assert_not_called()

    def test_linux_explains_missing_libraries_before_download(self):
        with patch("office_addon.missing_libraries", return_value=["libxinerama1"]), \
                patch("office_addon.fetch_all") as download, self.assertRaisesRegex(ValueError, "libxinerama1"):
            office_addon.install_office([], print, Event())
        download.assert_not_called()

    def test_ocr_offers_only_missing_models(self):
        tool = self.home / "tesseract"
        tool.touch()
        data = self.home / "tessdata"
        data.mkdir()
        (data / "pdf.ttf").touch()
        (data / "eng.traineddata").touch()
        with patch("ocr_addon.find_engine", return_value=tool):
            self.assertEqual(ocr_addon.requested_packages(["eng"]), [])
            self.assertEqual([item.filename for item in ocr_addon.requested_packages(["eng", "ell", "osd"])],
                             ["ell.traineddata", "osd.traineddata"])
            with self.assertRaises(ValueError):
                ocr_addon.requested_packages(["osd"])

    def test_ocr_batch_reports_a_review_page_without_changing_originals(self):
        from ocr_engine import Cancelled
        source = self.home / "scan.pdf"
        source.write_bytes(b"original")
        stop = Event()

        def engine(path, target, languages, **kwargs):
            if target.name.startswith("02"):
                raise Cancelled
            target.write_bytes(b"first copy")
            return [{"page": 2, "review": ["check orientation"]}]

        with patch("ocr_addon.find_engine", return_value=source), patch("ocr_addon.language_folder", return_value=self.home), \
                patch("ocr_engine.recognize", engine):
            result = ocr_addon.searchable_copies([source, source], self.home, ("eng",), False, False, stop, lambda _: None)
        self.assertTrue(result.cancelled)
        self.assertEqual(result.files_written, 1)
        self.assertFalse(result.errors)
        self.assertIn("Page 2", result.warnings[0])
        self.assertEqual(source.read_bytes(), b"original")

    def test_setup_definitions_have_pins_and_are_packaged(self):
        project = Path(__file__).resolve().parents[1]
        spec = next(project.glob("*.spec")).read_text(encoding="utf-8")
        for tool in ("office", "ocr", "cad"):
            filename = tool + "-packages.json"
            self.assertIn(filename, spec)
            for record in json.loads((project / filename).read_text(encoding="utf-8")).values():
                self.assertTrue(record["url"].startswith("https://"))
                self.assertRegex(record["sha256"], r"^[0-9a-f]{64}$")
                self.assertGreater(record["size"], 0)
