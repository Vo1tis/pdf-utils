"""Offline searchable PDF add-on. Requires Pillow, pypdfium2, pikepdf and the Tesseract 5 CLI."""

import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path
from contextlib import closing

from PIL import ImageDraw
import pikepdf as pk
import pypdfium2 as pdfium


ROOT = Path(__file__).resolve().parent
LANGUAGES = {"eng": "English", "ell": "Modern Greek"}


class Cancelled(Exception):
    pass


def check(stop):
    if stop.is_set():
        raise Cancelled("Cancelled. No output published.")


def executable():
    from ocr_addon import find_engine
    tool = find_engine()
    if not tool:
        raise RuntimeError("Open Add-ons and set up Searchable PDF first.")
    return tool


def engine(tool, args, folder, stop, timeout=100, started=None):
    check(stop)
    env = dict(os.environ, OMP_THREAD_LIMIT="1", PYINSTALLER_RESET_ENVIRONMENT="1")
    if os.name == "posix" and getattr(sys, "frozen", False):
        # The host Tesseract needs its own native libraries outside PyInstaller.
        if "LD_LIBRARY_PATH_ORIG" in env:
            env["LD_LIBRARY_PATH"] = env["LD_LIBRARY_PATH_ORIG"]
        else:
            env.pop("LD_LIBRARY_PATH", None)
    opts = {"creationflags": subprocess.CREATE_NO_WINDOW} if os.name == "nt" else {}
    with subprocess.Popen(
        [str(tool), *args],
        cwd=folder,
        env=env,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        **opts,
    ) as process:
        try:
            if started:
                started(process)
            until = time.monotonic() + timeout
            while True:
                check(stop)
                try:
                    output, err = process.communicate(timeout=0.075)
                    break
                except subprocess.TimeoutExpired:
                    if time.monotonic() > until:
                        raise TimeoutError("OCR exceeded the per-page time limit.")
        finally:
            if process.poll() is None:
                process.kill()
                process.communicate()
        if process.returncode:
            raise RuntimeError(
                err.decode("utf-8", "replace")[-450:] or "Tesseract could not read this page."
            )
        return output.decode("utf-8", "replace")


def _rotation(tool, picture, data, stop, started):
    try:
        msg = engine(
            tool,
            [str(picture), "stdout", "--tessdata-dir", str(data), "-l", "osd", "--psm", "0"],
            picture.parent,
            stop,
            started=started,
        )
    except RuntimeError as err:
        if "Too few characters" in str(err):
            return 0, "not enough text"
        raise
    angle = re.search(r"Rotate: (\d+)", msg)
    conf = re.search(r"Orientation confidence: ([0-9.]+)", msg)
    if not angle or not conf or float(conf[1]) < 4:
        return 0, "uncertain orientation"
    return int(angle[1]) % 360, "orientation confidence " + conf[1]


def correct_greek(word):
    # Tesseract sometimes uses U+00B5 in place of Greek small mu U+03BC.
    # Only repair the lookalike inside Greek words. Preserve measurements like 5 µm.
    return re.sub(r"(?<=[Α-ωάέήίόύώϊϋ])µ|µ(?=[Α-ωάέήίόύώϊϋ])", "μ", word)


def repair_text(layer):
    # Tesseract's glyphless horizontal font uses UTF-16BE CIDs.
    content = pk.parse_content_stream(layer)
    changed = False
    for cmd in content:
        if str(cmd.operator) != "TJ":
            continue
        chunks = cmd.operands[0]
        for j, item in enumerate(chunks):
            if isinstance(item, pk.String):
                word = bytes(item).decode("utf-16be", "surrogatepass")
                fixed = correct_greek(word)
                if fixed != word:
                    chunks[j] = pk.String(fixed.encode("utf-16be", "surrogatepass"))
                    changed = True
    if changed:
        layer.Contents.write(pk.unparse_content_stream(content))


def margin_text_boxes(display, txt, live):
    """Allow just a short digital header/footer on an otherwise scanned page."""
    if len(live) > 48 or txt.count_chars() > 75 or display.get_rotation():
        return []
    boxes = []
    left, bottom, right, top = display.get_bbox()
    if top <= bottom or right <= left:
        return []

    def full_scan(obj):
        if obj.type != pdfium.raw.FPDF_PAGEOBJ_IMAGE:
            return False
        x, y, X, Y = obj.get_bounds()
        return (min(X, right) - max(x, left)) >= 0.75 * (right - left) and (
            min(Y, top) - max(y, bottom)
        ) >= 0.75 * (top - bottom)

    if not any(full_scan(obj) for obj in display.get_objects()):
        return []
    for i in range(txt.count_chars()):
        box = txt.get_charbox(i)
        if box[2] <= box[0] or box[3] <= box[1]:
            continue
        y = ((box[1] + box[3]) / 2 - bottom) / (top - bottom)
        if 0.075 < y < 0.925:
            return []
        boxes.append(box)
    return boxes


def add_layer(document, page, layer, correction):
    """Place an invisible layer in displayed coordinates, undoing the analysis-only turn."""
    old_rotation = int(page.obj.get("/Rotate", 0))
    has_rotation = "/Rotate" in page.obj
    try:
        page.obj.Rotate = (old_rotation + correction) % 360
        page.add_overlay(layer, pk.Rectangle(page.cropbox))
    finally:
        if has_rotation:
            page.obj.Rotate = old_rotation
        else:
            del page.obj.Rotate


def recognition_flags(tsv, diagnostic):
    """Short, uncertain or low-scoring pages need a human check, even if they have text."""
    scores = []
    with tsv.open(encoding="utf-8", errors="replace") as records:
        for record in records:
            fields = record.rstrip("\n").split("\t", 11)
            if len(fields) == 12 and fields[0] == "5" and fields[11].strip():
                scores.append(float(fields[10]))
    flags = []
    if not scores:
        flags.append("no words detected")
    elif len(scores) < 5:
        flags.append("very little text")
    if scores and (sum(scores) / len(scores) < 82 or sum(s < 65 for s in scores) * 10 >= len(scores)):
        flags.append("low word confidence")
    if diagnostic in ("uncertain orientation", "not enough text"):
        flags.append("check orientation")
    return flags


def recognize(
    source,
    destination,
    languages,
    *,
    data=None,
    auto=False,
    upright=False,
    mixed=False,
    dpi=250,
    progress=print,
    stop=None,
    tool=None,
    started=None,
    layout=3,
    alternate=None,
    review=False,
):
    source, destination = Path(source).resolve(), Path(destination).resolve()
    data = Path(data or ROOT / "data").resolve()
    tool = tool or executable()
    stop = stop if stop is not None else threading.Event()
    check(stop)
    if not languages or any(lang not in LANGUAGES for lang in languages):
        raise ValueError("Choose English, Greek, or both.")
    if source == destination or destination.exists():
        raise FileExistsError("Choose a new output file. Existing PDFs stay untouched.")
    if source.suffix.lower() != ".pdf" or destination.suffix.lower() != ".pdf":
        raise ValueError("Choose a PDF input and a new PDF output.")
    for lang in list(languages) + (["osd"] if auto else []):
        if not (data / (lang + ".traineddata")).is_file():
            raise ValueError("Missing language or orientation data: " + lang)
    if not (data / "pdf.ttf").is_file():
        raise ValueError("The PDF text font is missing. Run setup first.")
    if not 120 <= dpi <= 400:
        raise ValueError("Choose 120 to 400 DPI.")
    if upright and not auto:
        raise ValueError("Enable orientation detection before correcting visible rotation.")
    stats = []
    with tempfile.TemporaryDirectory(dir=destination.parent, prefix=".ocr-") as stage:
        temp = Path(stage)
        png = temp / "page.png"
        with pk.open(source) as pdf, closing(pdfium.PdfDocument(source)) as view:
            if (
                pdf.is_encrypted
                or "/Perms" in pdf.Root
                or "/AcroForm" in pdf.Root
                or any(
                    isinstance(obj, pk.Dictionary) and "/ByteRange" in obj for obj in pdf.objects
                )
            ):
                raise ValueError(
                    "Use a plain PDF without forms, signatures or passwords."
                )
            if any(
                annot.get("/Subtype") == "/Redact"
                for page in pdf.pages
                for annot in page.obj.get("/Annots", [])
            ):
                raise ValueError(
                    "This copy has pending redactions. Apply them first and check the result."
                )
            if len(view) != len(pdf.pages) or not len(view):
                raise ValueError("Invalid page count.")
            for i, page in enumerate(pdf.pages):
                check(stop)
                then = time.perf_counter()
                progress(f"Page {i + 1} of {len(view)}")
                info = {"page": i + 1, "turn": 0}
                with closing(view[i]) as display:
                    with closing(display.get_textpage()) as txt:
                        live = txt.get_text_range().strip()
                        boxes = margin_text_boxes(display, txt, live) if live and mixed else []
                    if live and not boxes:
                        info.update(status="existing text", seconds=time.perf_counter() - then)
                        stats.append(info)
                        continue
                    w, h = display.get_size()
                    if min(w, h) <= 0:
                        raise ValueError(f"Unsupported page dimensions on page {i + 1}")
                    scale = min(dpi / 72, (15_000_000 / (w * h)) ** 0.5)
                    if max(w, h) * scale > 16000:
                        raise ValueError(f"Page {i + 1} is too wide to process safely")
                    with closing(
                        display.render(scale=scale, grayscale=True, draw_annots=False)
                    ) as bitmap:
                        pixels = bitmap.to_pil().copy()
                        if boxes:
                            conv = bitmap.get_posconv(display)
                            pen = ImageDraw.Draw(pixels)
                            for box in boxes:
                                x, y = conv.to_bitmap(*box[:2])
                                X, Y = conv.to_bitmap(*box[2:])
                                pen.rectangle(
                                    (min(x, X) - 3, min(y, Y) - 3, max(x, X) + 3, max(y, Y) + 3),
                                    fill=255,
                                )
                            info["live_margin"] = True
                with pixels:
                    if pixels.getextrema()[0] >= 248:
                        stats.append(dict(info, status="blank", seconds=time.perf_counter() - then))
                        continue
                    actual = max(70, round(scale * 72))
                    if auto:
                        with pixels.copy() as small:
                            small.thumbnail((1500, 1500))
                            small.save(png, dpi=(150, 150))
                        turn, diagnostic = _rotation(tool, png, data, stop, started)
                        info.update(turn=turn, orientation=diagnostic)
                    with pixels.rotate(-info["turn"], expand=True) as ready:
                        ready.save(png, dpi=(actual, actual))
                        args = [
                            str(png),
                            str(temp / "layer"),
                            "--tessdata-dir",
                            str(data),
                            "-l",
                            "+".join(languages),
                            "--dpi",
                            str(actual),
                            "--psm",
                            str(layout),
                        ]
                        if alternate:
                            args += ["-c", "tessedit_create_tsv=1"]
                        else:
                            args += ["-c", "textonly_pdf=1", "-c", "tessedit_create_pdf=1"]
                        if review and not alternate:
                            args += ["-c", "tessedit_create_tsv=1"]
                        engine(tool, args, temp, stop, started=started)
                        if review:
                            info["review"] = recognition_flags(temp / "layer.tsv", info.get("orientation"))
                        if alternate:
                            alternate(
                                temp / "layer.tsv", temp / "layer.pdf", ready.size, actual, data
                            )
                    check(stop)
                    with closing(pdfium.PdfDocument(temp / "layer.pdf")) as searchable:
                        if len(searchable) != 1:
                            raise ValueError(f"OCR produced no usable page for page {i + 1}")
                        with (
                            closing(searchable[0]) as recognized,
                            closing(recognized.get_textpage()) as read,
                        ):
                            found = bool(read.get_text_range().strip())
                    with pk.open(temp / "layer.pdf") as layer:
                        if len(layer.pages) != 1 or len(layer.pages[0].images):
                            raise RuntimeError("Expected a text-only layer.")
                        if "ell" in languages and not alternate:
                            repair_text(layer.pages[0])
                        if found:
                            add_layer(pdf, page, layer.pages[0], info["turn"])
                        if found and info["turn"] and upright:
                            page.obj.Rotate = (int(page.obj.get("/Rotate", 0)) + info["turn"]) % 360
                            info["upright"] = True
                    (temp / "layer.pdf").unlink()
                    if alternate or review:
                        (temp / "layer.tsv").unlink()
                    png.unlink()
                info.update(
                    status="processed" if found else "no words", seconds=time.perf_counter() - then
                )
                if review and not found and not info.get("review"):
                    info["review"] = ["no searchable text detected"]
                stats.append(info)
            check(stop)
            output = temp / "result.pdf"
            if any(row["status"] == "processed" for row in stats):
                pdf.save(output)
            else:
                shutil.copyfile(source, output)
        check(stop)
        # Exclusive creation also handles two jobs choosing the same output concurrently.
        with destination.open("xb") as finished:
            try:
                with output.open("rb") as staged:
                    while block := staged.read(1 << 20):
                        check(stop)
                        finished.write(block)
                finished.flush()
                check(stop)
            except BaseException:
                finished.close()
                destination.unlink(missing_ok=True)
                raise
    return stats
