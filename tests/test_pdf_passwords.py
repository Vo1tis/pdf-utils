import os
import sys
import time
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import pikepdf

from conversions import CancelBatch, change_pdf_passwords, render_pdfs


class PasswordTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.plain = self.root / "plain.pdf"
        self.create_pdf(self.plain)

    def create_pdf(self, path, password=None):
        path.parent.mkdir(exist_ok=True)
        with pikepdf.new() as pdf:
            page = pdf.add_blank_page(page_size=(120, 180))
            page.Contents = pdf.make_stream(b"12 20 50 80 re f")
            pdf.docinfo["/Title"] = "Example"
            protection = pikepdf.Encryption(owner="test-owner", user=password) if password is not None else False
            pdf.save(path, encryption=protection)

    def change(self, sources, password=None, prompt=None):
        return change_pdf_passwords(sources, self.root, lambda msg: None, new_password=password,
                                    prompt=prompt or self.fail)

    def test_round_trip_preserves_content_and_sources(self):
        original = self.plain.read_bytes()
        locked = self.change([self.plain], "Δοκιμή 42")
        self.assertFalse(locked.errors)
        protected, = locked.folder.glob("*.pdf")
        encrypted = protected.read_bytes()
        with self.assertRaises(pikepdf.PasswordError):
            pikepdf.open(protected)
        with pikepdf.open(protected, password="Δοκιμή 42") as doc:
            self.assertEqual(doc.encryption.bits, 256)
            self.assertEqual(doc.encryption.R, 6)
        attempts = iter(["wrong", "Δοκιμή 42"])
        calls = []

        def unlock(*args):
            calls.append(args)
            return next(attempts)

        unlocked = self.change([protected], prompt=unlock)
        self.assertEqual(calls, [(protected, 1, 1, False), (protected, 1, 1, True)])
        self.assertFalse(unlocked.errors)
        with pikepdf.open(next(unlocked.folder.glob("*.pdf"))) as doc:
            self.assertFalse(doc.is_encrypted)
            self.assertEqual(doc.docinfo["/Title"], "Example")
            self.assertEqual(doc.pages[0].Contents.read_bytes(), b"12 20 50 80 re f")
        self.assertEqual(protected.read_bytes(), encrypted)
        self.assertEqual(self.plain.read_bytes(), original)

    def test_individual_passwords_and_duplicate_names(self):
        first = self.root / "one" / "drawing.pdf"
        second = self.root / "two" / "drawing.pdf"
        self.create_pdf(first, "one")
        self.create_pdf(second, "two")
        calls = []

        def prompt(path, index, total, retry):
            calls.append((path, index, total, retry))
            return path.parent.name

        result = self.change([first, second], prompt=prompt)
        self.assertEqual(result.files_written, 2)
        self.assertEqual(len(list(result.folder.glob("*.pdf"))), 2)
        self.assertEqual(calls, [(first, 1, 2, False), (second, 2, 2, False)])

    def test_render_prompts_only_on_password_failure_and_keeps_going(self):
        protected = self.root / "locked.pdf"
        self.create_pdf(protected, "correct")
        corrupt = self.root / "broken.pdf"
        corrupt.write_bytes(b"invalid")
        calls = []
        answers = iter(["bad", "correct", None])

        def prompt(*args):
            calls.append(args)
            return next(answers)

        files = [corrupt, protected, protected, self.plain]
        result = render_pdfs(files, self.root, 72, "PNG", 85, lambda text: None, prompt=prompt)
        self.assertEqual(calls, [(protected, 2, 4, False), (protected, 2, 4, True), (protected, 3, 4, False)])
        self.assertEqual((result.files_written, result.skipped, len(result.errors)), (2, 1, 1))
        self.assertIn(str(corrupt), result.errors[0])
        self.assertEqual(len(list(result.folder.rglob("*.png"))), 2)

    def test_cancel_keeps_completed_outputs(self):
        protected = self.root / "locked.pdf"
        self.create_pdf(protected, "correct")

        def cancel(*args):
            raise CancelBatch()

        result = render_pdfs([self.plain, protected, self.plain], self.root, 72, "JPEG", 80,
                             lambda text: None, prompt=cancel)
        self.assertTrue(result.cancelled)
        self.assertEqual(result.files_written, 1)
        self.assertEqual(len(list(result.folder.rglob("*.jpg"))), 1)
        self.assertFalse(result.errors)

    def test_permissions_only_and_unprotected_pdfs(self):
        restricted = self.root / "restricted.pdf"
        self.create_pdf(restricted, "")
        result = self.change([self.plain, restricted], prompt=lambda *args: None)
        self.assertEqual((result.files_written, result.skipped, len(result.errors)), (0, 1, 0))
        self.assertEqual(result.unchanged, 1)
        self.assertFalse(list(result.folder.iterdir()))
        result = self.change([restricted], prompt=lambda *args: "test-owner")
        self.assertEqual(result.files_written, 1)
        self.assertFalse(result.errors)

    def test_failed_save_discards_partial_file_and_continues(self):
        real_save = pikepdf.Pdf.save

        def interrupted(document, target, **kwargs):
            if not getattr(interrupted, "failed", False):
                interrupted.failed = True
                target.write_bytes(b"incomplete")
                raise OSError("Write interrupted")
            real_save(document, target, **kwargs)

        with patch.object(pikepdf.Pdf, "save", interrupted):
            result = self.change([self.plain, self.plain], "password")
        self.assertEqual((len(result.errors), result.files_written), (1, 1))
        self.assertEqual(len(list(result.folder.iterdir())), 1)

    def test_invalid_new_password_and_already_protected(self):
        for invalid in ("", "a\x00b", "é" * 64):
            with self.assertRaises(ValueError):
                self.change([self.plain], invalid)
        protected = self.root / "protected.pdf"
        self.create_pdf(protected, "existing")
        result = self.change([protected, self.plain], "replacement")
        self.assertEqual(result.files_written, 1)
        self.assertEqual(len(result.errors), 1)
        self.assertNotIn("replacement", str(result.errors))

    @unittest.skipUnless(sys.platform == "win32" or os.environ.get("DISPLAY"), "needs a desktop or Xvfb")
    def test_window_handles_real_dialogs_on_the_gui_thread(self):
        from tkinter import ttk

        from password_dialog import PasswordDialog
        from pdf_image_converter import create_window, REMOVE_PASSWORD

        app = create_window(self.root)
        try:
            app.update()
            tabs = next(w for w in app.winfo_children()[0].winfo_children() if isinstance(w, ttk.Notebook))
            passwords = next(app.nametowidget(tab) for tab in tabs.tabs() if tabs.tab(tab, "text") == "PDF passwords")
            tabs.select(passwords)
            app.update()
            footer = passwords.footer
            answers = iter([("wrong", "different"), ("test-secret", "test-secret"),
                            ("incorrect",), ("test-secret",), "skip", "cancel"])
            prompts = []

            def answer():
                dialog = next((w for w in app.winfo_children() if isinstance(w, PasswordDialog)), None)
                if dialog is None:
                    app.after(25, answer)
                    return
                prompts.append(dialog.request)
                values = next(answers, None)
                if values is None:
                    dialog.cancel()
                    return
                if values == "skip":
                    app.after(30, answer)
                    dialog.skip()
                    return
                if values == "cancel":
                    dialog.cancel()
                    return
                for entry, value in zip(dialog.fields, values):
                    entry.delete(0, "end")
                    entry.insert(0, value)
                app.after(30, answer)
                dialog.ok()

            def convert(panel, paths, expected=1):
                panel._add_paths(paths)
                footer.convert.invoke()
                deadline = time.monotonic() + 15
                while panel.running and time.monotonic() < deadline:
                    app.update()
                    time.sleep(.01)
                self.assertFalse(panel.running)
                self.assertFalse(panel.result.errors)
                self.assertEqual(panel.result.files_written, expected)

            app.after(40, answer)
            convert(passwords, [self.plain])
            protected, = passwords.result.folder.glob("*.pdf")
            passwords.file_list.selection_set(passwords.file_list.get_children())
            passwords._remove_selected()
            passwords.password_action.set(REMOVE_PASSWORD)
            passwords._refresh_controls()
            convert(passwords, [protected])
            self.assertEqual([q.retry for q in prompts if q], [False, True])
            self.assertTrue(all(q.source == protected for q in prompts if q))
            render = app.nametowidget(tabs.tabs()[0])
            tabs.select(render)
            app.update()
            convert(render, [protected, self.plain])
            self.assertEqual(render.result.skipped, 1)
            self.assertEqual((prompts[-1].source, prompts[-1].index, prompts[-1].total), (protected, 1, 2))
            tabs.select(passwords)
            app.update()
            convert(passwords, [protected], expected=0)
            self.assertTrue(passwords.result.cancelled)
            self.assertFalse(footer.convert.instate(["disabled"]))
            self.assertNotIn("test-secret", passwords.status.get())
            for file in self.root.glob("*.json"):
                self.assertNotIn("test-secret", file.read_text())
        finally:
            app.destroy()
