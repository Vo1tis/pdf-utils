"""Review local PDF copies using optional per-file or combined size targets."""

import io
import shutil
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
from pathlib import Path
from queue import Queue
from tempfile import TemporaryDirectory
from threading import Event

import pikepdf
from PIL import Image

from conversions import CancelBatch, ConversionResult, new_output_folder


def target_bytes(text: str) -> int | None:
    if not text.strip():
        return None
    try:
        mb = Decimal(text.strip().replace(",", "."))
        if mb.is_finite() and Decimal("0.001") <= mb <= 1_000_000:
            return int(mb * 1_000_000)
    except InvalidOperation:
        pass
    raise ValueError("Enter a target from 0.001 to 1000000 MB, for example 15 or 2.5.")


def size_label(size):
    # Round up so an over-budget result never looks like an exact fit.
    return f"{(size + 999) // 1000 / 1000:,.3f} MB"


@dataclass(frozen=True)
class Copy:
    path: Path
    size: int
    method: str


@dataclass
class Proposal:
    sources: list[Copy]
    target: int | None
    balanced: list[Copy]
    smaller: list[Copy] | None = None
    per_file: bool = False
    reply: Queue = field(default_factory=Queue, repr=False)

    def within_limit(self, items):
        if self.target is None:
            return False
        if self.per_file:
            return all(item.size <= self.target for item in items)
        return total(items) <= self.target

    def can_batch(self):
        return (self.target is not None and not self.per_file and total(self.balanced) > self.target
                and all(item.size <= self.target for item in self.balanced))


def total(items):
    return sum(item.size for item in items)


def batches(items, limit):
    """Best-fit decreasing, keeping the input order within each suggested group."""
    groups = []
    remaining = []
    for index in sorted(range(len(items)), key=lambda i: -items[i].size):
        size = items[index].size
        fits = [i for i, space in enumerate(remaining) if space >= size]
        if fits:
            group = min(fits, key=remaining.__getitem__)
            groups[group].append(index)
            remaining[group] -= size
        else:
            groups.append([index])
            remaining.append(limit - size)
    return [sorted(group) for group in groups]


def _check_cancel(stop):
    if stop.is_set():
        raise CancelBatch()


def _recode(image, quality, factor):
    # Skip masks, alternate colour spaces, indexed graphics and unusual filter chains.
    if image.get("/ColorSpace") not in ("/DeviceRGB", "/DeviceGray") or image.get("/BitsPerComponent") != 8:
        return
    if any(key in image for key in ("/Mask", "/SMask", "/Decode", "/ImageMask", "/DecodeParms", "/Alternates")):
        return
    width, height = int(image.Width), int(image.Height)
    if not 120_000 <= width * height <= 32_000_000 or min(width, height) < 64:
        return
    if image.get("/Filter") not in ("/DCTDecode", "/FlateDecode", None):
        return
    mode = "RGB" if image.ColorSpace == "/DeviceRGB" else "L"
    if image.get("/Filter") == "/DCTDecode":
        with Image.open(io.BytesIO(image.read_raw_bytes())) as jpeg:
            if jpeg.mode != mode or jpeg.size != (width, height):
                return
            pixels = jpeg.copy()
    else:
        pixels = Image.frombytes(mode, (width, height), image.read_bytes())
    with pixels, io.BytesIO() as data:
        if pixels.getcolors(64) is not None:
            return
        if factor < 1 and max(width, height) > 1200:
            pixels.thumbnail((round(width * factor), round(height * factor)), Image.Resampling.LANCZOS)
        pixels.save(data, format="JPEG", quality=quality, optimize=True, subsampling=0 if quality >= 85 else 2)
        if data.tell() < image.Length:
            image.write(data.getvalue(), filter=pikepdf.Name.DCTDecode)
            image.Width, image.Height = pixels.size
            return True


def _candidate(source, path, method, stop, quality=None, factor=1):
    # Always encode from the original to avoid accumulating JPEG artifacts.
    with pikepdf.open(source.path) as pdf:
        if pdf.is_encrypted:
            raise ValueError("Protected PDF. Use an unprotected copy for compression.")
        if "/Perms" in pdf.Root or any(
            isinstance(obj, pikepdf.Dictionary) and "/ByteRange" in obj for obj in pdf.objects
        ):
            raise ValueError("Signed PDF. Rewriting it would invalidate its signature.")
        if quality:
            changed = False
            for obj in pdf.objects:
                _check_cancel(stop)
                if isinstance(obj, pikepdf.Stream) and obj.get("/Subtype") == "/Image":
                    try:
                        if _recode(obj, quality, factor):
                            changed = True
                    except (OSError, ValueError, pikepdf.PdfError):
                        continue
            if not changed:
                return None
        pdf.save(path, object_stream_mode=pikepdf.ObjectStreamMode.generate, recompress_flate=True)
    return Copy(path, path.stat().st_size, method)


def analyze(files, temp, limit, compare, progress, stop, *, per_file=False):
    sources = [Copy(path, path.stat().st_size, "Original") for path in files]
    plan = Proposal(sources, limit, sources.copy(), per_file=per_file)
    if plan.within_limit(sources):
        return plan

    def attempt(index, label, quality=None, factor=1):
        _check_cancel(stop)
        source = sources[index]
        progress(f"{label} · {index + 1}/{len(files)} · {source.path.name}")
        try:
            return _candidate(source, temp / f"{index}-{label}.pdf", label, stop, quality, factor)
        except pikepdf.PasswordError as error:
            raise ValueError(f"{source.path.name}: Choose an unprotected copy for compression.") from error
        except (ValueError, OSError, pikepdf.PdfError) as error:
            raise ValueError(f"{source.path.name}: {error}") from error

    eligible = []
    for index, source in enumerate(sources):
        if per_file and limit is not None and source.size <= limit:
            continue
        eligible.append(index)
        item = attempt(index, "Lossless")
        if item.size < source.size:
            plan.balanced[index] = item
        else:
            item.path.unlink()

    # No extra image passes for drawings or PDFs with unsupported images.
    for label, quality, factor in (("Balanced", 88, 1), ("Stronger", 72, 1), ("Reduced resolution", 62, 0.60)):
        if plan.within_limit(plan.balanced) or (label != "Balanced" and (not compare or limit is None)):
            break
        if label != "Balanced" and plan.smaller is None:
            plan.smaller = plan.balanced.copy()
        current = plan.smaller if plan.smaller is not None else plan.balanced
        size = total(current)
        for index in sorted(eligible, key=lambda i: -current[i].size):
            previous = current[index]
            if limit is not None:
                if per_file and previous.size <= limit:
                    continue
                if not per_file and size <= limit:
                    break
            item = attempt(index, label, quality, factor)
            if item is None:
                eligible.remove(index)
                continue
            if item.size >= previous.size:
                item.path.unlink()
                continue
            # When a coarse step overshoots, try one midpoint from the original.
            # Only spend this extra pass on the file that would meet the budget.
            budget = None if limit is None else (limit if per_file else limit - (size - previous.size))
            if quality < 88 and budget and item.size < budget * 0.90:
                finer_quality = 80 if factor == 1 else 68
                finer_factor = 1 if factor == 1 else 0.80
                finer = attempt(index, label + " fine", finer_quality, finer_factor)
                if finer:
                    if item.size < finer.size <= budget:
                        item.path.unlink()
                        item = Copy(finer.path, finer.size, label)
                    else:
                        finer.path.unlink()
            keep_for_review = current is not plan.balanced and previous == plan.balanced[index]
            if previous != sources[index] and not keep_for_review:
                previous.path.unlink()
            size -= previous.size - item.size
            current[index] = item
    if plan.smaller == plan.balanced:
        plan.smaller = None
    return plan


def compress_pdfs(files, parent, limit, compare, stop: Event, progress, *, per_file=False):
    with TemporaryDirectory(dir=parent, prefix=".pdf-utils-") as directory:
        temp = Path(directory)
        try:
            plan = analyze(files, temp, limit, compare, progress, stop, per_file=per_file)
            _check_cancel(stop)
            progress(plan)
            choice = plan.reply.get()
            if not choice:
                raise CancelBatch()
        except CancelBatch:
            return ConversionResult(parent, 0, [], cancelled=True)
        if choice not in ("balanced", "smaller", "batches") or (choice == "smaller" and not plan.smaller):
            raise ValueError("Choose one of the reviewed results.")
        items = plan.smaller if choice == "smaller" else plan.balanced
        if choice == "batches" and not plan.can_batch():
            raise ValueError("This selection cannot be grouped under the combined limit.")
        groups = batches(items, limit) if choice == "batches" else [list(range(len(items)))]
        progress("Saving copies…")
        stage = temp / "output"
        stage.mkdir()
        used = set()
        for number, group in enumerate(groups, 1):
            folder = stage / f"Batch {number:02d}" if len(groups) > 1 else stage
            folder.mkdir(exist_ok=True)
            for i in group:
                original = plan.sources[i].path
                name = original.name
                suffix = 2
                while name.casefold() in used:
                    name = f"{original.stem} ({suffix}).pdf"
                    suffix += 1
                used.add(name.casefold())
                target = folder / name
                if items[i] == plan.sources[i]:
                    shutil.copyfile(original, target)
                else:
                    items[i].path.rename(target)
                if target.stat().st_size != items[i].size:
                    raise ValueError(f"{original.name} changed size. Analyze again.")
        # The staging area is on the destination volume. Publish the entire set in one rename.
        dest = new_output_folder(parent)
        dest.rmdir()
        stage.rename(dest)
        return ConversionResult(dest, len(items), [])
