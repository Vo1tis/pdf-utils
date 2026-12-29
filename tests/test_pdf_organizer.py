import os
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

import pikepdf

from conversions import CancelBatch, render_pdfs
from pdf_organizer import Page, PagePlan, organize_pdfs, parse_pages


class OrganizeTests(unittest.TestCase):
    def setUp(self):
        self.home = Path(self.enterContext(TemporaryDirectory()))
        self.a = self.home / "housing plan.pdf"
        self.b = self.home / "second.pdf"
        self.make(self.a, [110, 120, 130, 140, 150])
        self.make(self.b, [210, 220])
        self.original = self.a.read_bytes()

    def make(self, path, widths, password=None):
        with pikepdf.new() as pdf:
            for width in widths:
                page = pdf.add_blank_page(page_size=(width, 210))
                page.Contents = pdf.make_stream(b"0 0 1 rg 20 24 30 88 re f")
                if width == 130:
                    page.rotate(90, relative=False)
            security = pikepdf.Encryption(owner=password, user=password, R=6) if password else False
            pdf.save(path, encryption=security)

    def convert(self, files, plans=None, *, merge=True, **kwargs):
        return organize_pdfs(files, self.home, plans or {}, lambda _: None, merge=merge, **kwargs)

    def inspect(self, output):
        with pikepdf.open(output) as pdf:
            self.assertFalse(pdf.is_encrypted)
            self.assertTrue(all(b" re f" in page.Contents.read_bytes() for page in pdf.pages))
            return [(int(page.MediaBox[2]), int(page.get("/Rotate", 0)) % 360) for page in pdf.pages]

    def test_merge_respects_file_order_and_edits_without_changing_originals(self):
        plan = PagePlan(5, (Page(3, 90), Page(1, 270), Page(5)))
        result = self.convert([self.b, self.a], {self.a: plan})
        self.assertEqual(result.errors, [])
        self.assertEqual(result.files_written, 1)
        self.assertEqual(self.inspect(result.folder / "Merged.pdf"),
                         [(210, 0), (220, 0), (130, 180), (110, 270), (150, 0)])
        self.assertEqual(self.a.read_bytes(), self.original)

    def test_split_after_edits_keeps_tail_and_starts_fresh_for_each_input(self):
        plan = PagePlan(5, (Page(5), Page(1, 90), Page(3)))
        result = self.convert([self.a, self.b], {self.a: plan}, merge=False, split_every=2)
        self.assertEqual(result.files_written, 3, result.errors)
        self.assertEqual([self.inspect(path) for path in sorted(result.folder.glob("*.pdf"))],
                         [[(150, 0), (110, 90)], [(130, 90)], [(210, 0), (220, 0)]])
        self.assertEqual(self.convert([self.a], merge=False, split_every=1).files_written, 5)
        self.assertEqual(self.a.read_bytes(), self.original)

    def test_separate_preserves_same_named_files_and_handles_a_bad_file(self):
        nested = self.home / "nested"
        nested.mkdir()
        other = nested / self.a.name
        other.write_bytes(self.b.read_bytes())
        broken = self.home / "bad.pdf"
        broken.write_bytes(b"corrupt")
        result = self.convert([self.a, broken, other], merge=False)
        self.assertEqual((result.files_written, len(result.errors)), (2, 1))
        self.assertEqual([len(self.inspect(p)) for p in sorted(result.folder.glob("*.pdf"))], [5, 2])

    def test_no_incomplete_merge_on_error_or_cancel(self):
        changed = PagePlan(6, (Page(1),))
        result = self.convert([self.b, self.a], {self.a: changed})
        self.assertEqual(len(result.errors), 1)
        self.assertEqual(list(result.folder.iterdir()), [])
        self.make(self.b, [110], "locked")

        def cancel(*args):
            raise CancelBatch

        result = self.convert([self.a, self.b], prompt=cancel)
        self.assertTrue(result.cancelled)
        self.assertEqual(list(result.folder.iterdir()), [])

    def test_password_retry_and_explicit_skip(self):
        self.make(self.b, [210], "books")
        replies = iter(["wrong", "books"])
        result = self.convert([self.a, self.b], prompt=lambda *args: next(replies))
        self.assertEqual(len(self.inspect(result.folder / "Merged.pdf")), 6)
        result = self.convert([self.a, self.b], prompt=lambda *args: None)
        self.assertEqual(result.skipped, 1)
        self.assertEqual(len(self.inspect(result.folder / "Merged.pdf")), 5)

    def test_interrupted_save_does_not_leave_an_incomplete_pdf(self):
        from unittest.mock import patch

        def fail(_pdf, destination):
            destination.write_bytes(b"unfinished")
            raise OSError("Out of space")

        with patch.object(pikepdf.Pdf, "save", fail):
            output = self.convert([self.a], merge=False)
        self.assertEqual(len(output.errors), 1)
        self.assertEqual(list(output.folder.iterdir()), [])
        self.assertEqual(self.a.read_bytes(), self.original)

    def test_image_selection_keeps_source_numbers_and_checks_each_file(self):
        result = render_pdfs([self.b, self.a], self.home, 72, "PNG", 85, lambda _: None,
                             page_range="4, 1-2")
        self.assertEqual(result.files_written, 3)
        self.assertEqual(len(result.errors), 1)
        self.assertIn(self.b.name, result.errors[0])
        self.assertEqual(sorted(f.name for f in result.folder.rglob("*.png")),
                         ["page_001.png", "page_002.png", "page_004.png"])

    def test_footer_follows_visible_bottom_and_preserves_input(self):
        from contextlib import closing
        import pypdfium2 as pdfium

        source = self.home / "Σχέδιο (test).pdf"
        with pikepdf.new() as pdf:
            for angle in range(0, 360, 90):
                page = pdf.add_blank_page(page_size=(360, 460))
                page.obj.CropBox = [20, 14, 310, 400]
                page.obj.Rotate = angle
            pdf.save(source)
        before = source.read_bytes()
        plan = PagePlan(4, tuple(Page(number, 90) for number in range(1, 5)))
        for enabled in (False, True):
            with self.subTest(enabled=enabled):
                result = organize_pdfs([source], self.home, {source: plan}, lambda _: None,
                                       merge=True, filename_footer=enabled)
                self.assertEqual(result.errors, [])
                with closing(pdfium.PdfDocument(next(result.folder.glob("*.pdf")))) as pages:
                    for number in range(4):
                        with closing(pages[number]) as page, closing(page.render()) as bitmap:
                            with bitmap.to_pil() as image:
                                box = image.convert("L").point(lambda x: 255 - x).getbbox()
                                if enabled:
                                    self.assertIsNotNone(box)
                                    self.assertGreater(box[1], image.height * .89)
                                    self.assertLessEqual(box[2], image.width)
                                else:
                                    self.assertIsNone(box)
        self.assertEqual(source.read_bytes(), before)

    def test_counts_are_quiet_for_locked_and_broken_files(self):
        from pdf_organizer import count_pages
        locked = self.home / "locked.pdf"
        self.make(locked, [150], password="test")
        broken = self.home / "broken.pdf"
        broken.write_bytes(b"not a PDF")
        self.assertEqual([count_pages(path) for path in (self.a, self.b, locked, broken)],
                         [5, 2, "Locked", "Unreadable"])

    def test_ranges(self):
        self.assertEqual(parse_pages("4, 1-3, 7-5", 7), [4, 1, 2, 3, 7, 6, 5])
        for bad in ("", "0", "1-9", "2,2", "1-2,2-3", "4-", "3,,4", "x", "999999999-1"):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                parse_pages(bad, 5)

    @unittest.skipUnless(sys.platform == "win32" or os.environ.get("DISPLAY"), "needs a display")
    def test_page_editor_and_tab_job(self):
        from tkinter import ttk
        from pdf_image_converter import create_window, ORGANIZE_PDF, SPLIT_PDFS
        from page_editor import PageEditor

        app = create_window(self.home)
        try:
            tabs = next(w for w in app.winfo_children()[0].winfo_children() if isinstance(w, ttk.Notebook))
            tab = next(app.nametowidget(t) for t in tabs.tabs() if tabs.tab(t, "text") == ORGANIZE_PDF)
            tabs.select(tab)
            tab._add_paths([self.a, self.b])
            key = str(self.a.resolve())
            from time import monotonic, sleep
            until = monotonic() + 3
            while tab.counting and monotonic() < until:
                app.update()
                sleep(.01)
            self.assertEqual(tab.page_summary.get(), "7 pages")
            self.assertEqual(str(tab.file_list.set(key, "pages")), "5")
            self.assertFalse(tab.filename_footer.get())
            tab.more.invoke()
            tab.stamp.invoke()
            tab.more.invoke()
            self.assertIn("Footer on", tab.more.cget("text"))
            self.assertTrue(tab._conversion_job([self.a], self.home).keywords["filename_footer"])
            tab.pdf_output.set(SPLIT_PDFS)
            tab._refresh_controls()
            self.assertFalse(tab.more.winfo_manager())
            self.assertFalse(tab._conversion_job([self.a], self.home).keywords["filename_footer"])
            tab.filename_footer.set(False)
            tab.pdf_output.set(tab.pdf_output_box.cget("values")[0])
            tab._refresh_controls()
            self.assertEqual(tab.file_list.focus(), key)
            self.assertEqual(tab.file_list.selection(), (key,))
            app.update()
            checks = []

            def edit():
                dialog = next(w for w in app.winfo_children() if isinstance(w, PageEditor))
                try:
                    checks.append(hasattr(dialog, "photo") and dialog.table.focus() == "1")
                    dialog.ranges.insert(0, "4,1-3")
                    dialog._apply_range()
                    buttons = {w.cget("text"): w for w in dialog.table.master.master.winfo_children()
                               for w in w.winfo_children() if isinstance(w, ttk.Button)}
                    buttons["Odd pages"].invoke()
                    self.assertEqual(dialog.table.selection(), ("4", "2"))
                    buttons["Even pages"].invoke()
                    self.assertEqual(dialog.table.selection(), ("1", "3"))
                    buttons["Select all"].invoke()
                    self.assertEqual(dialog.table.selection(), ("4", "1", "2", "3"))
                    dialog.table.selection_set("1", "4")
                    dialog._rotate(90)
                    dialog._keep()
                    self.assertEqual([(page.number, page.rotation) for page in dialog.pages], [(4, 90), (1, 90)])
                    dialog._reset()
                    dialog.ranges.insert(0, "4,1-3")
                    dialog._apply_range()
                    dialog.table.selection_set("1", "2")
                    dialog._move(-1)
                    dialog._rotate(-90)
                    dialog.table.selection_set("4")
                    dialog._remove()
                    buttons["Even pages"].invoke()
                    self.assertEqual(dialog.table.selection(), ("2",))
                    dialog.ok()
                finally:
                    if dialog.winfo_exists():
                        dialog.cancel()

            app.after(300, edit)
            tab.edit_pages.invoke()
            self.assertEqual(checks, [True])
            self.assertEqual(tab.page_plans[self.a].pages, (Page(1, 270), Page(2, 270), Page(3)))
            tab.pdf_output.set(SPLIT_PDFS)
            tab.split_count.set("2")
            job = tab._conversion_job([self.a], self.home)
            output = job(lambda _: None)
            self.assertEqual(output.files_written, 2, output.errors)
            self.assertEqual(self.inspect(sorted(output.folder.glob("*.pdf"))[0]), [(110, 270), (120, 270)])
            tab._remove_selected()
            self.assertNotIn(self.a, tab.page_plans)
        finally:
            app.destroy()
