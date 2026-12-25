"""Conversion operations shared by the desktop UI and packaging checks."""

import io
import re
from collections.abc import Callable, Sequence
from contextlib import closing
from dataclasses import dataclass
from datetime import datetime
from math import ceil, isclose, nextafter
from pathlib import Path
from tempfile import TemporaryDirectory, mkdtemp

import pypdfium2 as pdfium
from PIL import Image, ImageOps


PDF_EXTENSIONS = {".pdf"}
IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".png"}
MIN_DPI = 36
MAX_DPI = 1200
MAX_RENDER_PIXELS = 100_000_000
Progress = Callable[[str], None]


@dataclass
class ConversionResult:
    folder: Path
    files_written: int
    errors: list[str]


def natural_order(path: Path) -> tuple:
    name = path.name.casefold()
    parts = re.split(r"([0-9]+)", name)
    return tuple(int(part) if index % 2 else part for index, part in enumerate(parts)), name, str(path)


def new_output_folder(parent: Path) -> Path:
    timestamp = datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
    return Path(mkdtemp(prefix=f"Conversion_{timestamp}_", dir=parent))


def save_pdf_page_image(page, target: Path, dpi: int, image_format: str, quality: int, *, page_number: int) -> None:
    scale = dpi / 72
    width, height = page.get_size()
    # PDFium supplies single-precision point sizes and rounds rendered pixels up.
    # A tiny overshoot on an integral edge would otherwise add a whole pixel.
    for points in (width, height):
        pixels = points * scale
        nearest = round(pixels)
        if 0 < nearest < pixels and isclose(pixels, nearest, rel_tol=1e-7):
            scale = nextafter(nearest / points, 0.0)
    if ceil(width * scale) * ceil(height * scale) > MAX_RENDER_PIXELS:
        raise ValueError(f"Page {page_number} is too large at {dpi} DPI. Try a lower DPI.")

    save_options = {"dpi": (dpi, dpi)}
    if image_format == "JPEG":
        save_options.update(quality=quality, optimize=True)
    with closing(page.render(scale=scale, draw_annots=True, rev_byteorder=True)) as bitmap:
        with bitmap.to_pil() as image:
            image.save(target, format=image_format, **save_options)


def render_pdfs(
    files: Sequence[Path],
    output_parent: Path,
    dpi: int,
    image_format: str,
    quality: int,
    progress: Progress,
) -> ConversionResult:
    result = ConversionResult(new_output_folder(output_parent), 0, [])
    suffix = ".jpg" if image_format == "JPEG" else ".png"

    for index, source in enumerate(files, start=1):
        progress(f"Opening PDF {index}/{len(files)} · {source.name}")
        try:
            with closing(pdfium.PdfDocument(source)) as document:
                document.init_forms()
                page_count = len(document)
                if not page_count:
                    raise ValueError("The PDF has no pages.")

                # Publish a PDF's folder only after all of its pages have rendered.
                with TemporaryDirectory(dir=result.folder) as temp:
                    pages = Path(temp) / "pages"
                    pages.mkdir()
                    name = f"{index:02d} - {source.stem[:100].rstrip(' .')}"
                    digits = max(3, len(str(page_count)))
                    for number in range(1, page_count + 1):
                        progress(f"PDF {index}/{len(files)} · {source.name} · page {number}/{page_count}")
                        with closing(document[number - 1]) as page:
                            target = pages / f"page_{number:0{digits}d}{suffix}"
                            save_pdf_page_image(page, target, dpi, image_format, quality, page_number=number)
                    pages.rename(result.folder / name)
                result.files_written += page_count
        except Exception as error:
            result.errors.append(f"{source}\n{error}")

    return result


def _write_image_pdf(source, target, dpi, quality):
    with Image.open(source) as original, ImageOps.exif_transpose(original) as oriented:
        if oriented.has_transparency_data:
            with oriented.convert("RGBA") as rgba, rgba.getchannel("A") as alpha:
                rgb = Image.new("RGB", rgba.size, "white")
                rgb.paste(rgba, mask=alpha)
        else:
            rgb = oriented.convert("RGB")
        with rgb:
            rgb.save(target, format="PDF", dpi=(dpi, dpi), quality=quality, optimize=True)


def separate_image_pdfs(
    files: Sequence[Path], output_parent: Path, dpi: int, quality: int, progress: Progress
) -> ConversionResult:
    result = ConversionResult(new_output_folder(output_parent), 0, [])
    used_names = set()
    with TemporaryDirectory(dir=result.folder) as temp:
        staging = Path(temp) / "image.pdf"
        for number, source in enumerate(files, start=1):
            progress(f"Image {number}/{len(files)} · {source.name}")
            stem = source.stem[:100].rstrip(" .") or "image"
            name = f"{stem}.pdf"
            index = 2
            while name.casefold() in used_names:
                name = f"{stem} ({index}).pdf"
                index += 1
            try:
                _write_image_pdf(source, staging, dpi, quality)
                staging.rename(result.folder / name)
                used_names.add(name.casefold())
                result.files_written += 1
            except Exception as error:
                result.errors.append(f"{source}\n{error}")
    return result


def merge_images(
    files: Sequence[Path], output_parent: Path, dpi: int, quality: int, progress: Progress
) -> ConversionResult:
    result = ConversionResult(new_output_folder(output_parent), 0, [])
    with closing(pdfium.PdfDocument.new()) as document:
        for number, source in enumerate(files, start=1):
            progress(f"Image {number}/{len(files)} · {source.name}")
            try:
                # Encode one image at a time so the decoded batch never sits in memory.
                with io.BytesIO() as encoded:
                    _write_image_pdf(source, encoded, dpi, quality)
                    encoded.seek(0)
                    with closing(pdfium.PdfDocument(encoded)) as page_document:
                        document.import_pages(page_document)
            except Exception as error:
                result.errors.append(f"{source}\n{error}")
                return result

        try:
            with TemporaryDirectory(dir=result.folder) as temp:
                target = Path(temp) / "merged_images.pdf"
                document.save(target)
                target.rename(result.folder / target.name)
            result.files_written = 1
        except Exception as error:
            result.errors.append(f"{result.folder}\n{error}")
    return result
