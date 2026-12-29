import hashlib
import io
import os
import sys
import tkinter as tk
import unittest
import zipfile
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
from tkinter import ttk
from unittest.mock import patch

import cad_addon
from cad_addon import Cancelled, Package, install


class AddonTests(unittest.TestCase):
    def setUp(self):
        self.home = Path(self.enterContext(TemporaryDirectory()))
        self.tools = self.home / "cad-tools"
        self.enterContext(patch.object(sys, "executable", str(self.home / "PDF-Utils")))
        self.enterContext(patch("cad_addon.tool_folders", return_value=(self.tools,)))
        self.enterContext(patch("cad_conversion.tool_folders", return_value=(self.tools,)))
        self.download = self.enterContext(patch("cad_addon.urlopen", side_effect=AssertionError("unexpected network")))

    def test_existing_components_are_reused(self):
        with patch("cad_addon.cad_available", return_value=True), \
                patch("cad_addon.find_librecad", return_value=True), \
                patch("cad_addon.find_dwg2dxf", return_value=True):
            self.assertEqual(cad_addon.missing_packages(), [])
        self.download.assert_not_called()

    def test_matching_local_zip_is_installed_without_a_connection(self):
        self.enterContext(patch("cad_addon.sys.platform", "win32"))
        archive = self.home / "helper.zip"
        with zipfile.ZipFile(archive, "w") as stream:
            stream.writestr("cad-tools/" + cad_addon.cad_helper().name, b"example")
            stream.writestr("../../other", b"ignored")
        package = Package("CAD export", "https://example.org/helper.zip",
                          hashlib.sha256(archive.read_bytes()).hexdigest(), archive.stat().st_size)
        install([package], lambda _: None, Event())
        self.assertEqual(cad_addon.cad_helper().read_bytes(), b"example")
        self.assertFalse((self.home / "other").exists())
        receipt = (self.tools / ".pdf-utils-cad-files").read_text(encoding="utf-8").splitlines()
        self.assertEqual(receipt, [hashlib.sha256(b"example").hexdigest() + "|" + cad_addon.cad_helper().name])
        self.assertTrue(archive.exists())
        self.download.assert_not_called()

    def test_existing_drawing_tools_need_only_the_addon_archive(self):
        manifest = self.home / "cad-package.json"
        manifest.write_text('{"url":"https://example.org/cad.zip","sha256":"abc","size":12}', encoding="utf-8")
        (self.home / "cad-packages.json").write_text("{}", encoding="utf-8")
        with patch("cad_addon.__file__", str(self.home / "cad_addon.py")), \
                patch("cad_addon.cad_available", return_value=False), \
                patch("cad_addon.find_librecad", return_value=True), \
                patch("cad_addon.find_dwg2dxf", return_value=True):
            self.assertEqual([item.filename for item in cad_addon.missing_packages()], ["cad.zip"])
        self.download.assert_not_called()

    def test_slow_download_finishes_before_installation(self):
        packages = [Package(name, f"https://example.org/{name}", hashlib.sha256(b"ok").hexdigest(), 2)
                    for name in ("first", "second")]
        events = []
        def slow_stream(local, url):
            events.append("start")
            yield b"o"
            events.append("finish")
            yield b"k"

        with patch("cad_addon.chunks", slow_stream), patch("cad_addon.unpack", return_value=None):
            install(packages, lambda msg: events.append("install") if msg.startswith("Installing") else None, Event())
        self.assertEqual(events, ["start", "finish", "start", "finish", "install", "install"])

    def test_bad_second_file_prevents_even_the_first_extraction(self):
        helper = Package("Extractor", "https://example.org/helper", hashlib.sha256(b"good").hexdigest(), 4)
        archive = Package("CAD", "https://example.org/suite", "0" * 64, 4)
        (self.home / "helper").write_bytes(b"good")
        (self.home / "suite").write_bytes(b"test")
        with patch("cad_addon.unpack") as unpack, self.assertRaises(ValueError):
            install([helper, archive], lambda _: None, Event())
        unpack.assert_not_called()
        self.assertEqual(list(self.tools.iterdir()), [])

    def test_wrong_digest_prevents_extraction(self):
        package = Package("LibreCAD", "https://example.org/plot", "0" * 64, 4)
        (self.home / "plot").write_bytes(b"test")
        with patch("cad_addon.unpack") as unpack, self.assertRaises(ValueError):
            install([package], lambda _: None, Event())
        unpack.assert_not_called()
        self.assertEqual(list(self.tools.iterdir()), [])

    def test_cancel_during_download_leaves_no_files(self):
        cancel = Event()
        self.enterContext(patch("cad_addon.sys.platform", "linux"))
        response = io.BytesIO(b"x" * 500000)
        response.geturl = lambda: "https://example.org/plot"
        self.download.side_effect = None
        self.download.return_value = response
        package = Package("LibreCAD", response.geturl(), "0" * 64, 500000)
        with self.assertRaises(Cancelled):
            install([package], lambda text: cancel.set() if "MB" in text else None, cancel)
        self.assertEqual(list(self.tools.iterdir()), [])

    @unittest.skipUnless(sys.platform == "win32" or os.environ.get("DISPLAY"), "needs a display")
    def test_disable_keeps_files_and_reenables_without_install(self):
        from tkinter import ttk
        from converter_settings import cad_enabled
        from pdf_image_converter import create_window, CAD_EXPORT

        with patch("pdf_image_converter.office_enabled", return_value=False), \
                patch("pdf_image_converter.cad_available", return_value=True), \
                patch("addon_dialog.missing_packages", return_value=[]), \
                patch("addon_dialog.find_office", return_value=None), \
                patch("addon_dialog.office_enabled", return_value=False), \
                patch("addon_dialog.install") as setup:
            app = create_window(self.home)
            try:
                def widgets(parent):
                    for child in parent.winfo_children():
                        yield child
                        yield from widgets(child)

                def click(text):
                    next(w for w in widgets(app) if isinstance(w, ttk.Button)
                         and w.winfo_ismapped() and w.cget("text") == text).invoke()
                    app.update()

                app.update()
                click("Add-ons")
                click("Disable")
                self.assertFalse(cad_enabled(self.home))
                self.assertEqual(len(app.tabs.tabs()), 5)
                click("Add-ons")
                click("Enable")
                self.assertTrue(cad_enabled(self.home))
                self.assertEqual(app.tabs.tab(app.tabs.select(), "text"), CAD_EXPORT)
                click("Add-ons")
                click("Set up…")
                click("Check again")
                click("Back")
                click("Close")
                setup.assert_not_called()
            finally:
                app.update_idletasks()
                app.destroy()

    @unittest.skipUnless(sys.platform == "win32" or os.environ.get("DISPLAY"), "needs a display")
    def test_consent_before_install_and_new_tab_without_restart(self):
        from pdf_image_converter import create_window, CAD_EXPORT

        sample = Package("LibreCAD", "https://example.org/cad", "0" * 64, 1000000)
        with patch("pdf_image_converter.office_enabled", return_value=False), patch("pdf_image_converter.cad_available", return_value=False), \
                patch("addon_dialog.missing_packages", return_value=[sample]), \
                patch("addon_dialog.install") as setup:
            app = create_window(self.home)
            try:
                def widgets(parent):
                    for child in parent.winfo_children():
                        yield child
                        yield from widgets(child)

                def button(label):
                    return next(w for w in widgets(app) if isinstance(w, ttk.Button) and w.cget("text") == label)

                tabs = next(w for w in widgets(app) if isinstance(w, ttk.Notebook))
                button("Add-ons").invoke()
                app.update()
                setup.assert_not_called()
                button("Set up...").invoke()
                setup.assert_not_called()
                button("Back").invoke()
                button("Close").invoke()
                self.assertEqual(len(tabs.tabs()), 5)
                button("Add-ons").invoke()
                button("Set up...").invoke()
                button("Download and install").invoke()
                for _ in range(20):
                    app.update()
                    if len(tabs.tabs()) == 6:
                        break
                    app.after(25)
                setup.assert_called_once()
                self.assertEqual(tabs.index("current"), 0)  # Background setup keeps the current tool.
                self.assertEqual(len(tabs.tabs()), 6)
            finally:
                app.update_idletasks()
                app.update_idletasks()
                app.destroy()

    @unittest.skipUnless(sys.platform == "win32" or os.environ.get("DISPLAY"), "needs a display")
    def test_background_pair_cancel_one_while_switching_tools(self):
        from pdf_image_converter import create_window

        app = create_window(self.home)
        self.addCleanup(app.destroy)
        self.addCleanup(lambda: [stop.set() for stop in app.install_jobs.active.values()])
        app.update()
        jobs = app.install_jobs
        finish = Event()
        self.addCleanup(finish.set)
        activated = []

        def hold(packages, report, stop):
            report("Downloading", 0.4)
            while not finish.wait(0.01):
                if stop.is_set():
                    raise Cancelled

        def wait_until(condition):
            for _ in range(60):
                app.update()
                if condition():
                    return
                app.after(15)
            self.fail("Background job did not reach expected state")

        for title in ("Office to PDF", "CAD export"):
            self.assertTrue(jobs.start(title, [], hold, lambda t=title: activated.append(t)))
        self.assertFalse(jobs.start("CAD export", [], hold, None))
        self.assertFalse(jobs.start("Third", [], hold, None))
        app.tabs.select(1)
        app.update()
        self.assertEqual(app.tabs.index("current"), 1)
        self.assertIsNone(app.grab_current())
        cards = [c for c in jobs.header.winfo_children() if isinstance(c, ttk.Frame)
                 and any(isinstance(w, ttk.Progressbar) for w in c.winfo_children())]
        self.assertEqual(len(cards), 2)
        for card in cards:
            bar = next(w for w in card.winfo_children() if isinstance(w, ttk.Progressbar))
            self.assertTrue(bar.winfo_ismapped())
            self.assertEqual(float(bar["value"]), 40)
        next(w for w in cards[0].winfo_children() if isinstance(w, ttk.Button)).invoke()
        wait_until(lambda: len(jobs.active) == 1)
        self.assertIn("CAD export", jobs.active)
        finish.set()
        wait_until(lambda: not jobs.active)
        self.assertEqual(activated, ["CAD export"])
        self.assertTrue(jobs.title_label.winfo_ismapped())

    def test_progress_counts_bytes_across_local_packages(self):
        packages = []
        values = []
        for name, blob in (("small", b"A"), ("large", b"BCD")):
            (self.home / name).write_bytes(blob)
            packages.append(Package(name, "https://example.org/" + name,
                                    hashlib.sha256(blob).hexdigest(), len(blob)))

        def report(message, fraction=None):
            if fraction is not None:
                values.append(fraction)

        report.show_bytes = True
        self.tools.mkdir()
        cad_addon.fetch_all(packages, self.tools, report, Event())
        self.assertEqual(values, [0.25, 1.0])
