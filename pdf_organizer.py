"""Assemble original PDF pages in the requested order without rasterizing them."""

import re
from contextlib import nullcontext
from dataclasses import dataclass
from pathlib import Path

import pikepdf

from conversions import CancelBatch, ConversionResult, SkipFile, _open_pdf, new_output_folder


@dataclass(frozen=True)
class Page:
    number: int  # Original one-based page number
    rotation: int = 0  # Clockwise adjustment, relative to the original


@dataclass(frozen=True)
class PagePlan:
    count: int
    pages: tuple[Page, ...]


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


def _append(target, document, pages):
    for item in pages:
        target.pages.append(document.pages[item.number - 1])
        if item.rotation:
            target.pages[-1].rotate(item.rotation, relative=True)


def _save_copy(document, target: Path):
    # Publish only a complete PDF, including when a drive fills up during a split.
    partial = target.with_suffix(".tmp")
    try:
        document.save(partial)
        partial.rename(target)
    finally:
        partial.unlink(missing_ok=True)


def organize_pdfs(files, parent: Path, plans: dict[Path, PagePlan], progress, *, merge: bool,
                  split_every: int | None = None, prompt=None) -> ConversionResult:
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
                        _append(merged, pdf, pages)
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
