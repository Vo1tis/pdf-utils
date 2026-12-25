import os
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from PIL import Image

from converter_settings import dark_mode_enabled, save_theme


class AppearanceTests(unittest.TestCase):
    def setUp(self):
        self.directory = Path(self.enterContext(TemporaryDirectory()))
        self.path = self.directory / "theme.json"

    def test_theme_survives_restart_and_invalid_preferences_fall_back_to_light(self):
        self.assertFalse(dark_mode_enabled(self.path))
        save_theme(self.path, True)
        self.assertTrue(dark_mode_enabled(self.path))
        save_theme(self.path, False)
        self.assertFalse(dark_mode_enabled(self.path))
        for invalid in ("{", "true", '"sepia"', '{}'):
            self.path.write_text(invalid, encoding="utf-8")
            self.assertFalse(dark_mode_enabled(self.path))

    def test_interrupted_write_leaves_previous_theme_intact(self):
        save_theme(self.path, True)
        with patch.object(Path, "replace", side_effect=OSError("locked")):
            with self.assertRaises(OSError):
                save_theme(self.path, False)
        self.assertTrue(dark_mode_enabled(self.path))
        self.assertEqual(list(self.directory.iterdir()), [self.path])

    def test_pdf_badge_appears_only_at_48_pixels_and_above(self):
        with Image.open(Path(__file__).resolve().parents[1] / "assets" / "PDF-Utils.ico") as icon:
            self.assertTrue({(16, 16), (32, 32), (48, 48), (256, 256)} <= icon.ico.sizes())
            for size in icon.ico.sizes():
                with self.subTest(size=size):
                    frame = icon.ico.getimage(size).convert("RGBA")
                    red, green, blue, alpha = frame.split()
                    has_red = any(r > 180 and g < 60 and b < 60 and a > 200
                                  for r, g, b, a in zip(red.tobytes(), green.tobytes(),
                                                        blue.tobytes(), alpha.tobytes()))
                    self.assertEqual(has_red, size[0] >= 48)

    @unittest.skipUnless(sys.platform == "win32" or os.environ.get("DISPLAY"), "needs a desktop or Xvfb")
    def test_switch_updates_all_tabs_and_persists_without_resetting_inputs(self):
        from tkinter import ttk

        from pdf_image_converter import create_window

        app = create_window(self.directory)
        try:
            app.update()
            tabs = next(widget for widget in app.winfo_children()[0].winfo_children() if isinstance(widget, ttk.Notebook))
            panels = [app.nametowidget(item) for item in tabs.tabs()]
            self.assertEqual(len(panels), 3)
            self.assertFalse(app.theme_switch.instate(["selected"]))
            panels[0].dpi.set("177")
            style = ttk.Style(app)
            light = style.lookup("Treeview", "fieldbackground")
            app.theme_switch.invoke()
            app.update()
            self.assertNotEqual(style.lookup("Treeview", "fieldbackground"), light)
            self.assertTrue(dark_mode_enabled(self.path))
            for panel in panels:
                tabs.select(panel)
                app.update()
                self.assertTrue(panel.footer.close.winfo_ismapped())
                self.assertLess(panel.footer.convert.winfo_rootx(), panel.footer.close.winfo_rootx())
            self.assertEqual(panels[0].dpi.get(), "177")
        finally:
            app.destroy()

        app = create_window(self.directory)
        try:
            app.update()
            self.assertTrue(app.theme_switch.instate(["selected"]))
            app.theme_switch.invoke()
            self.assertEqual(ttk.Style(app).lookup("Treeview", "fieldbackground"), light)
            self.assertFalse(dark_mode_enabled(self.path))
        finally:
            app.destroy()

    @unittest.skipUnless(sys.platform == "win32" or os.environ.get("DISPLAY"), "needs a desktop or Xvfb")
    def test_tab_geometry_and_separate_destinations(self):
        from tkinter import ttk

        from pdf_image_converter import create_window

        app = create_window(self.directory)
        try:
            app.update()
            tabs = next(w for w in app.winfo_children()[0].winfo_children() if isinstance(w, ttk.Notebook))
            panels = [app.nametowidget(item) for item in tabs.tabs()]
            footer = panels[0].footer
            unmapped = []
            footer.bind("<Unmap>", lambda event: unmapped.append(event))
            self.assertEqual(panels[0].status.get(), "")
            panels[0].output_parent = self.directory
            panels[0].output_label.set(str(self.directory))
            panels[0]._refresh_controls()
            for geometry in ("800x540", "680x460"):
                app.geometry(geometry)
                positions = set()
                for panel in panels + [panels[0]]:
                    tabs.select(panel)
                    app.update()
                    self.assertIs(footer.panel, panel)
                    self.assertEqual(footer.destination.get(), panel.output_label.get())
                    self.assertEqual(footer.reset_output.instate(["disabled"]), panel is not panels[0])
                    controls = (panel.file_list, panel.settings, panel.dpi_box, panel.quality_box,
                                footer.destination, footer.progress, footer.convert)
                    positions.add(tuple((w.winfo_rootx(), w.winfo_rooty(), w.winfo_width(), w.winfo_height())
                                        for w in controls))
                    self.assertLessEqual(abs(2 * (footer.progress.winfo_rooty() - footer.convert.winfo_rooty())
                                             + footer.progress.winfo_height() - footer.convert.winfo_height()), 1)
                self.assertEqual(len(positions), 1)
            self.assertFalse(unmapped)
        finally:
            app.destroy()
