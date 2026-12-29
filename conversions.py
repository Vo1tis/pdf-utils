"""Conversion operations shared by the desktop UI and packaging checks."""

import io
import re
from collections.abc import Callable, Sequence
from contextlib import closing
from dataclasses import dataclass, field
from datetime import datetime
from math import ceil, isclose, nextafter
from pathlib import Path
from tempfile import TemporaryDirectory, mkdtemp

import pypdfium2 as pdfium
import pikepdf
from PIL import Image, ImageOps


PDF_EXTENSIONS = {".pdf"}
IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".png"}
MIN_DPI = 36
MAX_DPI = 1200
MAX_RENDER_PIXELS = 100_000_000
Progress = Callable[[str], None]
PasswordPrompt = Callable[[Path, int, int, bool], str | None]


class CancelBatch(Exception):
    """The user cancelled at a password prompt."""


class AlreadyPlain(Exception):
    """A plain PDF needs no unlocked copy."""


class SkipFile(Exception):
    """Leave a file out of the results without treating it as a conversion error."""


@dataclass
class ConversionResult:
    folder: Path
    files_written: int
    errors: list[str]
    skipped: int = 0
    cancelled: bool = False
    unchanged: int = 0
    warnings: list[str] = field(default_factory=list)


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


def _open_pdf(source: Path, index: int, total: int, prompt: PasswordPrompt | None, opener):
    """Retry only password failures. All other errors belong to the current file."""
    password = ""
    while True:
        try:
            return opener(source, password=password)
        except pdfium.PdfiumError as error:
            if error.err_code != pdfium.raw.FPDF_ERR_PASSWORD:
                raise
        except pikepdf.PasswordError:
            pass
        if prompt is None:
            raise ValueError("This PDF requires a password.")
        password = prompt(source, index, total, bool(password))
        if password is None:
            raise SkipFile
        if not password or "\x00" in password:
            raise ValueError("Enter a nonempty PDF password.")


def _open_for_removal(source: Path, *, password: str):
    document = pikepdf.open(source, password=password)
    if not document.is_encrypted:
        document.close()
        raise AlreadyPlain
    if not password:
        # A permissions-only PDF can open with a blank user password. Require
        # an explicit password before writing an unrestricted copy.
        document.close()
        raise pikepdf.PasswordError("Enter the owner password.")
    return document


def validate_new_password(password: str) -> None:
    if not password or "\x00" in password:
        raise ValueError("Enter a nonempty password without null characters.")
    if len(password.encode("utf-8")) > 127:
        raise ValueError("The password is too long. Use at most 127 UTF-8 bytes.")


def change_pdf_passwords(
    files: Sequence[Path],
    output_parent: Path,
    progress: Progress,
    *,
    new_password: str | None,
    prompt: PasswordPrompt,
) -> ConversionResult:
    """Write protected or unlocked copies. None means remove the password."""
    adding = new_password is not None
    if adding:
        validate_new_password(new_password)
    result = ConversionResult(new_output_folder(output_parent), 0, [])
    for index, source in enumerate(files, start=1):
        progress(f"PDF {index}/{len(files)} · {source.name}")
        try:
            if adding:
                try:
                    document = pikepdf.open(source)
                except pikepdf.PasswordError:
                    raise ValueError("Already protected. Remove the current password first.") from None
            else:
                document = _open_pdf(source, index, len(files), prompt, _open_for_removal)

            with document:
                if adding and document.is_encrypted:
                    raise ValueError("Already protected. Remove the current password first.")
                protection = pikepdf.Encryption(owner=new_password, user=new_password, R=6) if adding else False
                suffix = "protected" if adding else "unlocked"
                target = result.folder / f"{index:02d} - {source.stem[:100].rstrip(' .')} - {suffix}.pdf"
                with TemporaryDirectory(dir=result.folder) as temp:
                    staged = Path(temp) / "copy.pdf"
                    document.save(staged, encryption=protection)
                    staged.rename(target)
                result.files_written += 1
        except AlreadyPlain:
            result.unchanged += 1
        except SkipFile:
            result.skipped += 1
        except CancelBatch:
            result.cancelled = True
            break
        except pikepdf.PdfError:
            result.errors.append(f"{source}\nCould not read or save this PDF.")
        except Exception as error:
            result.errors.append(f"{source}\n{error}")
    return result


def parse_pages(text: str, count: int) -> list[int]:
    """Accept individual numbers and ascending/descending inclusive ranges."""
    result = []
    used = set()
    for part in text.split(","):
        match = re.fullmatch(r"\s*([0-9]+)(?:\s*[-–]\s*([0-9]+))?\s*", part)
        if not match:
            raise ValueError("Enter pages or ranges, for example 3, 1-2, 6-4.")
        first = int(match[1])
        last = int(match[2] or first)
        if not (1 <= first <= count and 1 <= last <= count):
            raise ValueError(f"Page numbers must be between 1 and {count}.")
        step = 1 if first <= last else -1
        for number in range(first, last + step, step):
            if number in used:
                raise ValueError(f"Page {number} appears more than once.")
            used.add(number)
            result.append(number)
    return result


def render_pdfs(
    files: Sequence[Path],
    output_parent: Path,
    dpi: int,
    image_format: str,
    quality: int,
    progress: Progress,
    *,
    prompt: PasswordPrompt | None = None,
    page_range: str | None = None,
) -> ConversionResult:
    result = ConversionResult(new_output_folder(output_parent), 0, [])
    suffix = ".jpg" if image_format == "JPEG" else ".png"

    for index, source in enumerate(files, start=1):
        progress(f"Opening PDF {index}/{len(files)} · {source.name}")
        try:
            with closing(_open_pdf(source, index, len(files), prompt, pdfium.PdfDocument)) as document:
                document.init_forms()
                page_count = len(document)
                if not page_count:
                    raise ValueError("The PDF has no pages.")

                selected = range(1, page_count + 1) if page_range is None else parse_pages(page_range, page_count)

                # Publish a PDF's folder only after all of its pages have rendered.
                with TemporaryDirectory(dir=result.folder) as temp:
                    pages = Path(temp) / "pages"
                    pages.mkdir()
                    name = f"{index:02d} - {source.stem[:100].rstrip(' .')}"
                    digits = max(3, len(str(page_count)))
                    for number in selected:
                        progress(f"PDF {index}/{len(files)} · {source.name} · page {number}/{page_count}")
                        with closing(document[number - 1]) as page:
                            target = pages / f"page_{number:0{digits}d}{suffix}"
                            save_pdf_page_image(page, target, dpi, image_format, quality, page_number=number)
                    pages.rename(result.folder / name)
                result.files_written += len(selected)
        except SkipFile:
            result.skipped += 1
        except CancelBatch:
            result.cancelled = True
            break
        except Exception as error:
            result.errors.append(f"{source}\n{error}")

    return result


# PDF dimensions are in points (72 per inch). Keep the image at its native pixel count.
SHEET_SIZES = {"A4": (210 * 72 / 25.4, 297 * 72 / 25.4), "Letter": (612, 792)}


def _fit_image(rgb, target, paper, quality):
    width, height = SHEET_SIZES[paper]
    if rgb.width > rgb.height:
        width, height = height, width
    scale = min(width / rgb.width, height / rgb.height)
    w, h = rgb.width * scale, rgb.height * scale
    x, y = (width - w) / 2, (height - h) / 2

    with pikepdf.new() as pdf, io.BytesIO() as data:
        rgb.save(data, format="JPEG", quality=quality, optimize=True)
        page = pdf.add_blank_page(page_size=(width, height))
        image = pdf.make_stream(data.getvalue())
        image.update(pikepdf.Dictionary(
            Type=pikepdf.Name.XObject, Subtype=pikepdf.Name.Image, Width=rgb.width, Height=rgb.height,
            ColorSpace=pikepdf.Name.DeviceRGB, BitsPerComponent=8, Filter=pikepdf.Name.DCTDecode,
        ))
        page.Resources = pikepdf.Dictionary(XObject=pikepdf.Dictionary(Photo=image))
        placement = f"q {w:.8f} 0 0 {h:.8f} {x:.8f} {y:.8f} cm /Photo Do Q"
        page.Contents = pdf.make_stream(placement.encode("ascii"))
        pdf.save(target)


def _write_image_pdf(source, target, dpi, quality, paper):
    with Image.open(source) as original, ImageOps.exif_transpose(original) as oriented:
        if oriented.has_transparency_data:
            with oriented.convert("RGBA") as rgba, rgba.getchannel("A") as alpha:
                rgb = Image.new("RGB", rgba.size, "white")
                rgb.paste(rgba, mask=alpha)
        else:
            rgb = oriented.convert("RGB")
        with rgb:
            if paper is None:
                rgb.save(target, format="PDF", dpi=(dpi, dpi), quality=quality, optimize=True)
            else:
                _fit_image(rgb, target, paper, quality)


def separate_image_pdfs(
    files: Sequence[Path], output_parent: Path, dpi: int, quality: int, progress: Progress,
    *, paper: str | None = None,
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
                _write_image_pdf(source, staging, dpi, quality, paper)
                staging.rename(result.folder / name)
                used_names.add(name.casefold())
                result.files_written += 1
            except Exception as error:
                result.errors.append(f"{source}\n{error}")
    return result


def merge_images(
    files: Sequence[Path], output_parent: Path, dpi: int, quality: int, progress: Progress,
    *, paper: str | None = None,
) -> ConversionResult:
    result = ConversionResult(new_output_folder(output_parent), 0, [])
    with closing(pdfium.PdfDocument.new()) as document:
        for number, source in enumerate(files, start=1):
            progress(f"Image {number}/{len(files)} · {source.name}")
            try:
                # Encode one image at a time so the decoded batch never sits in memory.
                with io.BytesIO() as encoded:
                    _write_image_pdf(source, encoded, dpi, quality, paper)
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
