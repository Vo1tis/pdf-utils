import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import ezdxf
from PIL import Image, ImageDraw

from cad_conversion import convert_drawings, find_dwg2dxf, find_librecad


class CadConversionTest(unittest.TestCase):
    def test_saved_choice_and_missing_executable(self):
        from converter_settings import save_librecad

        root = Path(self.enterContext(TemporaryDirectory()))
        chosen = root / "custom LibreCAD.exe"
        chosen.touch(mode=0o755)
        fallback = root / "other.exe"
        with patch("converter_settings.settings_directory", return_value=root), patch(
            "cad_conversion.shutil.which", return_value=str(fallback)
        ):
            save_librecad(chosen)
            self.assertEqual(find_librecad(), chosen)
            chosen.unlink()
            self.assertEqual(find_librecad(), fallback)

    def test_windows_install_uses_configured_cad_tools_before_path(self):
        root = Path(self.enterContext(TemporaryDirectory()))
        tools = root / "cad-tools"
        dwg_dir = tools / "libredwg"
        dwg_dir.mkdir(parents=True)
        helper = dwg_dir / "dwg2dxf.exe"
        helper.touch()
        librecad = root / "custom directory" / "LibreCAD.exe"
        librecad.parent.mkdir()
        librecad.touch()
        (tools / "librecad-path.txt").write_text(str(librecad), encoding="utf-8")

        with (
            patch("cad_conversion.preferred_librecad", return_value=None),
            patch("cad_conversion.sys.platform", "win32"),
            patch("cad_conversion.sys.executable", str(root / "PDF-Utils.exe")),
            patch("cad_conversion.sys.frozen", True, create=True),
            patch("cad_conversion.sys._MEIPASS", str(root / "bundle"), create=True),
            patch("cad_conversion.shutil.which", return_value="earlier-path-tool.exe"),
        ):
            self.assertEqual(find_librecad(), librecad)
            self.assertEqual(find_dwg2dxf(), helper)

    def test_dxf_exports_without_dwgtodxf_and_preserves_input(self):
        root = Path(self.enterContext(TemporaryDirectory()))
        dxf = root / "floor plan.DXF"
        drawing = ezdxf.new("R2000", units=ezdxf.units.IN)
        drawing.modelspace().add_line((0, 0), (100, 50))
        drawing.saveas(dxf)
        original = dxf.read_bytes()
        dwg = root / "floor plan.dwg"
        dwg.touch()
        librecad = root / "librecad"

        def make_plot(tool, args, workdir):
            self.assertEqual(tool, librecad)
            self.assertEqual(args[0], "dxf2pdf")
            self.assertEqual(ezdxf.readfile(workdir / "drawing.dxf").units, ezdxf.units.MM)
            with Image.new("RGB", (842, 595), "white") as plot:
                ImageDraw.Draw(plot).line((300, 240, 542, 355), fill="black", width=3)
                plot.save(workdir / "drawing.pdf", dpi=(72, 72))

        with patch("cad_conversion._run_tool", side_effect=make_plot) as plot:
            result = convert_drawings(
                [dwg, dxf], root, "A4", "Landscape", librecad, None, lambda _: None,
                output_format="PNG", dpi=144,
            )

        plot.assert_called_once()
        self.assertEqual(result.files_written, 1)
        self.assertEqual(len(result.errors), 1)
        self.assertIn("requires LibreDWG", result.errors[0])
        self.assertEqual(dxf.read_bytes(), original)
        image_path = result.folder / "floor plan.png"
        self.assertEqual(list(result.folder.iterdir()), [image_path])
        with Image.open(image_path) as image:
            self.assertEqual(image.size, (1684, 1190))
            self.assertAlmostEqual(image.info["dpi"][0], 144, delta=0.02)
