"""Optional, local-only Tesseract support. Only explicit setup can download packages."""

import json
import os
import shutil
import sys
import tempfile
from pathlib import Path

from cad_addon import Package, Cancelled, fetch_all, unpack, _ownership
from cad_conversion import _run_tool
from converter_settings import settings_directory
from conversions import ConversionResult, new_output_folder

OCR_LABEL = "Searchable PDF (Experimental)"
NAMES = {"eng": "English", "ell": "Modern Greek", "osd": "Page orientation"}
LANGUAGE_OPTIONS = {"English": ("eng",), "Modern Greek": ("ell",), "English + Greek": ("eng", "ell")}


def private():
    return settings_directory() / "ocr-tools"


def find_engine():
    if sys.platform == "win32":
        for candidate in (private() / "runtime" / "tesseract.exe",
                          Path(os.getenv("ProgramFiles", "C:/Program Files")) / "Tesseract-OCR" / "tesseract.exe"):
            if candidate.is_file():
                return candidate
    located = shutil.which("tesseract")
    return Path(located).resolve() if located and Path(located).is_absolute() else None


def engine_data(tool):
    if tool:
        yield tool.parent / "tessdata"
    if sys.platform.startswith("linux"):
        yield Path("/usr/share/tesseract-ocr/5/tessdata")
        yield Path("/usr/share/tessdata")
        yield Path("/usr/local/share/tessdata")


def language_folder():
    # Keep the engine's own data read-only. Add language files only to the per-user copy.
    places = [private() / "data", *engine_data(find_engine())]
    return next((d for d in places if (d / "pdf.ttf").is_file() and any(
        (d / (lang + ".traineddata")).is_file() for lang in ("eng", "ell"))), None)


def available_models():
    data = language_folder()
    if not data or not find_engine():
        return set()
    return {code for code in NAMES if (data / (code + ".traineddata")).is_file()}


def requested_packages(selected):
    if not set(selected).issubset(NAMES) or not {"eng", "ell"}.intersection(selected):
        raise ValueError("Select English, Greek or both.")
    packages = []
    folder = Path(__file__).parent
    records = json.loads((folder / "ocr-packages.json").read_text(encoding="utf-8"))
    if not find_engine():
        if sys.platform != "win32":
            raise ValueError("Install Tesseract 5 from your distribution, then check again.")
        sources = json.loads((folder / "cad-packages.json").read_text(encoding="utf-8"))
        packages.extend([Package("7-Zip bootstrap", **sources["bootstrap"]), Package("7-Zip", **sources["seven"]),
                         Package("Tesseract", **records["engine"])])
    existing = available_models()
    for lang in NAMES:
        if lang in selected and lang not in existing:
            packages.append(Package(NAMES[lang], **records[lang]))
    return packages


def setup(packages, progress, stop):
    """Stage verified dependencies locally. Never launch a downloaded system installer."""
    folder = private()
    folder.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=folder, prefix=".setup-") as directory:
        stage = Path(directory)
        local = stage / "runtime"
        data = stage / "data"
        data.mkdir()
        tool = find_engine()
        for package, asset in fetch_all(packages, stage, progress, stop):
            if stop.is_set():
                raise Cancelled
            progress(f"Installing {package.title}…")
            if package.title in ("7-Zip bootstrap", "7-Zip"):
                unpack(package, asset, stage, stop)
            elif package.title == "Tesseract":
                _run_tool(stage / "extractor" / "7z.exe",
                          ["x", "-y", "-bb0", "-bso0", "-bsp0", "-oruntime", asset.name,
                           "tesseract.exe", "*.dll", "tessdata/pdf.ttf", "LICENSE*"], stage, stop=stop)
                tool = local / "tesseract.exe"
            else:
                asset.replace(data / package.filename)
        if not tool or not tool.is_file():
            raise ValueError("Tesseract is missing. Check the installation and retry.")
        existing = available_models()
        required = existing | {lang for lang in NAMES if (data / (lang + ".traineddata")).exists()}
        for name in ["pdf.ttf", *(lang + ".traineddata" for lang in existing)]:
            if not (data / name).exists():
                source = next((base / name for base in [folder / "data", *engine_data(tool)]
                               if (base / name).is_file()), None)
                if not source:
                    raise ValueError(f"Tesseract needs {name}. Install its PDF support and retry.")
                shutil.copyfile(source, data / name)
        if stop.is_set():
            raise Cancelled
        _run_tool(tool, ["--version"], stage, stop=stop)
        # Catch partial engines or models before enabling the tab.
        from ocr_engine import engine
        for code in sorted(required - {"osd"}):
            engine(tool, ["--tessdata-dir", str(data), "-l", code, "--print-parameters"], stage, stop)
        # Never overwrite an unrelated file. A retry can reuse a previously completed component.
        (folder / "data").mkdir(exist_ok=True)
        for part in [*([local] if local.is_dir() else []), *sorted(data.iterdir())]:
            if stop.is_set():
                raise Cancelled
            target = folder / part.relative_to(stage)
            if target.exists():
                if part.is_file() and part.read_bytes() == target.read_bytes():
                    continue
                raise FileExistsError(f"Existing OCR files at {target} need review before setup.")
            if sys.platform == "win32":
                receipt = _ownership(part, base=stage, cancel=stop)
            part.rename(target)
            if sys.platform == "win32":
                try:
                    with (folder / ".pdf-utils-ocr-files").open("ab") as log:
                        log.write(receipt)
                except OSError:
                    target.rename(part)
                    raise
        if not required.issubset(available_models()):
            raise ValueError("Some language packs are missing. Check the selected files and retry.")


def searchable_copies(files, parent, languages, upright, mixed, stop, progress):
    from ocr_engine import Cancelled as StopRecognition, recognize
    binary, data = find_engine(), language_folder()
    if not binary or not data:
        raise ValueError("Check Searchable PDF under Add-ons before converting.")
    result = ConversionResult(new_output_folder(parent), 0, [])
    for index, source in enumerate(files, 1):
        if stop.is_set():
            result.cancelled = True
            break
        target = result.folder / f"{index:02} - {source.stem[:100].rstrip(' .')} - searchable.pdf"

        def report(message):
            progress(f"File {index}/{len(files)} · {source.name} · {message}")

        try:
            rows = recognize(source, target, languages, auto=upright, upright=upright,
                             mixed=mixed, progress=report, stop=stop, review=True, data=data, tool=binary)
        except StopRecognition:
            result.cancelled = True
            break
        except Exception as error:
            result.errors.append(f"{source}\n{error}")
            continue
        result.files_written += 1
        for row in rows:
            issues = row.get("review", [])
            if issues:
                result.warnings.append(f"{source.name} · Page {row['page']} · {', '.join(issues)}")
    return result


