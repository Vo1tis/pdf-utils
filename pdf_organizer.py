"""Assemble original PDF pages in the requested order without rasterizing them."""

from contextlib import nullcontext
from dataclasses import dataclass
from pathlib import Path

import pikepdf
from PIL import Image, ImageDraw, ImageFont

from conversions import CancelBatch, ConversionResult, SkipFile, _open_pdf, new_output_folder, parse_pages


@dataclass(frozen=True)
class Page:
    number: int  # Original one-based page number
    rotation: int = 0  # Clockwise adjustment, relative to the original


@dataclass(frozen=True)
class PagePlan:
    count: int
    pages: tuple[Page, ...]


def count_pages(path):
    """Read metadata without invoking the UI or sharing PDFium's rendering state."""
    try:
        with pikepdf.open(path, suppress_warnings=True) as pdf:
            return len(pdf.pages) or "Empty"
    except pikepdf.PasswordError:
        return "Locked"
    except (OSError, pikepdf.PdfError, ValueError, RuntimeError):
        return "Unreadable"


def _filename_stamp(pdf, name):
    # Reuse a single monochrome label per file, preserving original vector content.
    for face in ("segoeui.ttf", "DejaVuSans.ttf", "Arial.ttf"):
        try:
            font = ImageFont.truetype(face, 36)
            break
        except OSError:
            continue
    else:
        font = ImageFont.load_default(size=36)
    x, y, right, bottom = font.getbbox(name)
    image = Image.new("1", (right - x + 36, bottom - y + 20), 1)
    ImageDraw.Draw(image).text((18 - x, 10 - y), name, font=font, fill=0)
    stamp = pdf.make_stream(image.tobytes())
    stamp.update(pikepdf.Dictionary(Type=pikepdf.Name.XObject, Subtype=pikepdf.Name.Image,
                                    Width=image.width, Height=image.height,
                                    ColorSpace=pikepdf.Name.DeviceGray, BitsPerComponent=1))
    return stamp


def _footer(page, stamp):
    # Work in the visible crop box. Map the bottom edge back into page coordinates.
    x, y, right, top = map(float, page.cropbox)
    angle = int(page.obj.get("/Rotate", 0)) % 360
    w, h = right - x, top - y
    if angle in (90, 270):
        w, h = h, w
    scale = min(0.25 / float(page.obj.get("/UserUnit", 1)), w * .94 / stamp.Width, h * .08 / stamp.Height)
    width, height = stamp.Width * scale, stamp.Height * scale
    left, margin = (w - width) / 2, min(h * .02, 6 * scale * 4)
    matrix = {
        0: (width, 0, 0, height, x + left, y + margin),
        90: (0, width, -height, 0, right - margin, y + left),
        180: (-width, 0, 0, -height, right - left, top - margin),
        270: (0, -width, height, 0, x + margin, top - left),
    }[angle]
    # Avoid changing shared resource dictionaries on other pages.
    page.Resources = pikepdf.Dictionary(page.resources)
    page.Resources.XObject = pikepdf.Dictionary(page.Resources.get("/XObject", {}))
    key = page.add_resource(stamp, pikepdf.Name.XObject, prefix="Footer")
    page.contents_add(b"q\n", prepend=True)
    transform = " ".join(f"{n:.6f}" for n in matrix)
    page.contents_add(f"\nQ q {transform} cm {key} Do Q\n".encode("ascii"))


def _append(target, document, pages, stamp=None):
    for item in pages:
        target.pages.append(document.pages[item.number - 1])
        if item.rotation:
            target.pages[-1].rotate(item.rotation, relative=True)
        if stamp is not None:
            _footer(target.pages[-1], stamp)


def _save_copy(document, target: Path):
    # Publish only a complete PDF, including when a drive fills up during a split.
    partial = target.with_suffix(".tmp")
    try:
        document.save(partial)
        partial.rename(target)
    finally:
        partial.unlink(missing_ok=True)


def organize_pdfs(files, parent: Path, plans: dict[Path, PagePlan], progress, *, merge: bool,
                  split_every: int | None = None, prompt=None, filename_footer=False) -> ConversionResult:
    if not files or (split_every is not None and (merge or split_every < 1)):
        raise ValueError("Choose PDFs and a valid output mode.")
    result = ConversionResult(new_output_folder(parent), 0, [])
    with (pikepdf.new() if merge else nullcontext()) as merged:
        for index, source in enumerate(files, 1):
            progress(f"Opening PDF {index}/{len(files)} · {source.name}")
            try:
                with _open_pdf(source, index, len(files), prompt, pikepdf.open) as pdf:
                    count = len(pdf.pages)
                    if not count:
                        raise ValueError("This PDF has no pages.")
                    plan = plans.get(source)
                    if plan and plan.count != count:
                        raise ValueError("The page count changed. Open Edit pages again to review the new file.")
                    pages = plan.pages if plan else tuple(Page(i) for i in range(1, count + 1))
                    if not pages or any(not 1 <= page.number <= count or page.rotation % 90 for page in pages):
                        raise ValueError("Check the page selection and rotations.")
                    if merge:
                        stamp = _filename_stamp(merged, source.name) if filename_footer else None
                        _append(merged, pdf, pages, stamp)
                        continue

                    group = split_every or len(pages)
                    for start in range(0, len(pages), group):
                        part = start // group + 1
                        suffix = f" - part {part:03}" if split_every else ""
                        name = f"{index:02} - {source.stem[:100].rstrip(' .')}{suffix}.pdf"
                        progress(f"Saving {name}")
                        with pikepdf.new() as out:
                            _append(out, pdf, pages[start:start + group])
                            _save_copy(out, result.folder / name)
                        result.files_written += 1
            except CancelBatch:
                result.cancelled = True
                break
            except SkipFile:
                result.skipped += 1
            except Exception as error:
                result.errors.append(f"{source}\n{error}")
                if merge:
                    break
        # A failed or cancelled merge must never look like a complete document.
        if merge and not result.errors and not result.cancelled and len(merged.pages):
            progress("Saving merged PDF…")
            _save_copy(merged, result.folder / "Merged.pdf")
            result.files_written = 1
    return result
