"""Plot 2D DWG and DXF drawings with LibreCAD."""

import ctypes
import json
import os
import shutil
import subprocess
import sys
from collections.abc import Sequence
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory

import pypdfium2 as pdfium

from conversions import ConversionResult, Progress, new_output_folder, save_pdf_page_image


# Older LibreCAD CLI builds require whole millimeters. Qt maps 216×279 to Letter.
PAPER_SIZES_MM = {"A4": (210, 297), "A3": (297, 420), "A2": (420, 594), "Letter": (216, 279)}
CAD_EXTENSIONS = {".dwg", ".dxf"}
CAD_OUTPUT_SUFFIXES = {"PDF": ".pdf", "PNG": ".png", "JPEG": ".jpg"}
DEFAULT_PLOT_LINEWEIGHT = 18  # DXF stores lineweight in hundredths of a millimeter.


def find_librecad() -> Path | None:
    executable = "LibreCAD.exe" if sys.platform == "win32" else "librecad"
    if sys.platform == "win32" and getattr(sys, "frozen", False):
        setup_path = Path(sys.executable).parent / "cad-tools" / "librecad-path.txt"
        try:
            configured = Path(setup_path.read_text(encoding="utf-8-sig").strip())
            if configured.is_absolute() and configured.name.lower() == executable.lower() and configured.is_file():
                return configured
        except (OSError, ValueError):
            pass

    on_path = shutil.which(executable)
    if on_path:
        return Path(on_path).resolve()
    if sys.platform == "win32":
        for variable in ("ProgramW6432", "ProgramFiles", "ProgramFiles(x86)"):
            directory = os.environ.get(variable)
            if directory:
                candidate = Path(directory) / "LibreCAD" / executable
                if candidate.is_file():
                    return candidate
    return None


def find_dwg2dxf() -> Path | None:
    if sys.platform == "win32" and getattr(sys, "frozen", False):
        bundled = Path(sys._MEIPASS) / "dwg2dxf.exe"
        if bundled.is_file():
            return bundled
        base = Path(sys.executable).parent
        for directory in (base / "cad-tools" / "libredwg", base / "libredwg"):
            installed = directory / "dwg2dxf.exe"
            if installed.is_file():
                return installed
    on_path = shutil.which("dwg2dxf")
    return Path(on_path).resolve() if on_path else None


def _run_tool(tool: Path, args: list[str], workdir: Path) -> None:
    env = os.environ.copy()
    options = {}
    frozen = getattr(sys, "frozen", False)
    if sys.platform == "win32":
        options["creationflags"] = subprocess.CREATE_NO_WINDOW
        startup = subprocess.STARTUPINFO()
        startup.dwFlags |= subprocess.STARTF_USESHOWWINDOW
        startup.wShowWindow = subprocess.SW_HIDE
        options["startupinfo"] = startup
    elif sys.platform.startswith("linux"):
        if frozen:
            original = env.get("LD_LIBRARY_PATH_ORIG")
            if original is None:
                env.pop("LD_LIBRARY_PATH", None)
            else:
                env["LD_LIBRARY_PATH"] = original
        if not (env.get("DISPLAY") or env.get("WAYLAND_DISPLAY")):
            env.setdefault("QT_QPA_PLATFORM", "offscreen")

    # Give child processes their usual DLL search path when launched by PyInstaller.
    set_dll_directory = ctypes.windll.kernel32.SetDllDirectoryW if frozen and sys.platform == "win32" else None
    if set_dll_directory:
        set_dll_directory(None)
    try:
        process = subprocess.Popen(
            [str(tool), *args], cwd=workdir, env=env, stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, **options,
        )
    finally:
        if set_dll_directory:
            set_dll_directory(str(sys._MEIPASS))

    with process:
        try:
            stdout, stderr = process.communicate(timeout=180)
        except subprocess.TimeoutExpired as error:
            process.kill()
            process.communicate()
            raise ValueError(f"{tool.stem} did not finish within three minutes.") from error
        if process.returncode:
            diagnostic = (stderr + b"\n" + stdout).decode("utf-8", errors="replace")
            lines = [line.strip() for line in diagnostic.splitlines() if line.strip()]
            details = "\n".join(lines[:8])
            raise ValueError(f"{tool.stem} exited with code {process.returncode}.\n{details}")


def load_dxf_library():
    if sys.platform == "win32" and getattr(sys, "frozen", False):
        bundle = Path(sys._MEIPASS)
        manifest = bundle / "windows-runtime-aliases.json"
        if manifest.is_file():
            # Windows NumPy wheels can import the VC runtime under a wheel-specific DLL name.
            system_path = ctypes.create_unicode_buffer(32768)
            if not ctypes.windll.kernel32.GetSystemDirectoryW(system_path, len(system_path)):
                raise ctypes.WinError()
            for name, runtime in json.loads(manifest.read_text(encoding="utf-8")).items():
                destination = bundle / name
                if not destination.is_file():
                    destination.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copyfile(Path(system_path.value) / runtime, destination)
    import ezdxf

    return ezdxf


def _prepare_plot_dxf(path: Path) -> None:
    ezdxf = load_dxf_library()
    from ezdxf.lldxf.const import LINEWEIGHT_BYBLOCK, LINEWEIGHT_BYLAYER, LINEWEIGHT_DEFAULT

    try:
        drawing = ezdxf.readfile(path)
    except ezdxf.DXFStructureError:
        from ezdxf import recover

        drawing, _ = recover.readfile(path)

    if drawing.dxfversion == ezdxf.DXF12:
        drawing.dxfversion = ezdxf.DXF2000

    default_weights = (LINEWEIGHT_DEFAULT, 0)
    for layer in drawing.layers:
        if layer.dxf.lineweight in default_weights:
            layer.dxf.lineweight = DEFAULT_PLOT_LINEWEIGHT

    for block in drawing.blocks:
        for dimension in block.query("DIMENSION"):
            if not dimension.get_geometry_block():
                continue
            layer = dimension.dxf.layer
            lineweight = dimension.dxf.get("lineweight", LINEWEIGHT_BYLAYER)
            linetype = dimension.dxf.get("linetype", "BYLAYER")
            # Plot the saved dimension primitives so LibreCAD need not rebuild their annotations.
            for primitive in dimension.explode(target_layout=block):
                if primitive.dxftype() == "POINT" and primitive.dxf.layer.casefold() == "defpoints":
                    block.delete_entity(primitive)
                    continue
                if primitive.dxf.layer == "0":
                    primitive.dxf.layer = layer
                if primitive.dxf.get("lineweight", LINEWEIGHT_BYLAYER) == LINEWEIGHT_BYBLOCK:
                    primitive.dxf.lineweight = lineweight
                if primitive.dxf.get("linetype", "BYLAYER").upper() == "BYBLOCK":
                    primitive.dxf.linetype = linetype

        for entity in block:
            if entity.dxf.is_supported("lineweight") and entity.dxf.get("lineweight", LINEWEIGHT_BYLAYER) in default_weights:
                entity.dxf.lineweight = DEFAULT_PLOT_LINEWEIGHT

    # LibreCAD 2.2.1 interprets its paper dimensions in drawing units. Fit-to-page
    # only needs the relative geometry, so give the scratch plot millimeter units.
    drawing.units = ezdxf.units.MM
    drawing.saveas(path)


def convert_drawings(
    files: Sequence[Path],
    output_parent: Path,
    paper: str,
    orientation: str,
    librecad: Path,
    dwg2dxf: Path | None,
    progress: Progress,
    *,
    output_format: str = "PDF",
    dpi: int = 100,
    quality: int = 85,
) -> ConversionResult:
    width, height = PAPER_SIZES_MM[paper]
    if orientation == "Landscape":
        width, height = height, width
    extension = CAD_OUTPUT_SUFFIXES[output_format]
    result = ConversionResult(new_output_folder(output_parent), 0, [])

    for index, source in enumerate(files, start=1):
        progress(f"Drawing {index}/{len(files)} · {source.name}")
        try:
            with TemporaryDirectory(dir=result.folder) as temp:
                workdir = Path(temp)
                dxf = workdir / "drawing.dxf"
                input_format = source.suffix.lower()
                if input_format == ".dxf":
                    shutil.copyfile(source, dxf)
                elif input_format == ".dwg":
                    if dwg2dxf is None:
                        raise ValueError("DWG input requires LibreDWG’s dwg2dxf tool.")
                    # Relative, ASCII names also work with Windows builds of the DWG reader.
                    shutil.copyfile(source, workdir / "drawing.dwg")
                    _run_tool(dwg2dxf, ["-o", "drawing.dxf", "drawing.dwg"], workdir)
                    if not dxf.is_file():
                        raise ValueError("LibreDWG did not produce an intermediate drawing.")
                else:
                    raise ValueError("Choose a DWG or DXF drawing.")
                _prepare_plot_dxf(dxf)

                _run_tool(librecad, [
                    "dxf2pdf", "-a", "-m", "-p", f"{width}x{height}",
                    "-f", "10,10,10,10", "-z", "1x1", "-o", "drawing.pdf", "drawing.dxf",
                ], workdir)
                pdf = workdir / "drawing.pdf"
                if not pdf.is_file():
                    raise ValueError("LibreCAD did not produce a PDF.")
                output = workdir / f"drawing{extension}"
                with closing(pdfium.PdfDocument(pdf)) as document:
                    if len(document) != 1:
                        raise ValueError("LibreCAD did not produce a one-page PDF.")
                    with closing(document[0]) as page:
                        actual_width, actual_height = page.get_size()
                        if abs(actual_width - width * 72 / 25.4) > 3 or abs(actual_height - height * 72 / 25.4) > 3:
                            raise ValueError(f"LibreCAD did not use the requested {paper} paper size.")
                        if next(page.get_objects(), None) is None:
                            raise ValueError("LibreCAD found no printable 2D geometry.")
                        if output_format != "PDF":
                            save_pdf_page_image(page, output, dpi, output_format, quality, page_number=1)

                name = source.stem[:160].rstrip(" .") or "drawing"
                target = result.folder / f"{name}{extension}"
                suffix = 2
                while target.exists():
                    target = result.folder / f"{name} ({suffix}){extension}"
                    suffix += 1
                output.rename(target)
                result.files_written += 1
        except Exception as error:
            result.errors.append(f"{source}\n{error}")

    return result
