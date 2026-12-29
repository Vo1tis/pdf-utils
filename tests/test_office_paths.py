from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

import shutil

import pikepdf

from office_conversion import convert_office


class OfficePaths(TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.parent = self.root / ("nested" * 13)
        self.parent.mkdir()
        self.source = self.parent / "Report with spaces.docx"
        self.source.write_bytes(b"original")

    def convert(self, export):
        with patch("office_conversion.run_tool", side_effect=export):
            result = convert_office([self.source], self.parent, Path("soffice"), lambda _: None)
        self.assertEqual(self.source.read_bytes(), b"original")
        return result

    def export(self, tool, args, work):
        self.assertNotIn(self.parent.resolve(), work.parents)
        self.assertEqual(args[0], "-env:UserInstallation=" + (work / "profile").as_uri())
        self.assertEqual(Path(args[-2]), work)
        self.assertEqual(Path(args[-1]).read_bytes(), b"original")
        self.work = work
        with pikepdf.new() as pdf:
            pdf.add_blank_page()
            pdf.save(Path(args[-1]).with_suffix(".pdf"))

    def test_private_export_and_original_name(self):
        result = self.convert(self.export)
        self.assertFalse(result.errors)
        self.assertFalse(self.work.exists())
        self.assertEqual([p.name for p in result.folder.iterdir()], ["01 - Report with spaces.pdf"])

    def test_incomplete_copy_is_removed(self):
        copy = shutil.copyfile

        def partial_copy(source, target):
            if source == self.source:
                return copy(source, target)
            Path(target).write_bytes(b"partial")
            raise OSError("disk full")

        with patch("office_conversion.shutil.copyfile", side_effect=partial_copy):
            result = self.convert(self.export)
        self.assertIn("writable output folder", result.errors[0])
        self.assertFalse(self.work.exists())
        self.assertFalse(list(result.folder.iterdir()))

    def test_missing_export(self):
        result = self.convert(lambda *_: None)
        self.assertIn("no PDF", result.errors[0])
        self.assertFalse(list(result.folder.iterdir()))
