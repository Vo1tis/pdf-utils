"""Optional local Office export using LibreOffice."""

import os
import shutil
import sys
from pathlib import Path
from tempfile import NamedTemporaryFile, TemporaryDirectory

import pikepdf

from conversions import ConversionResult, new_output_folder
from external_tools import run_tool


OFFICE_TYPES = {".doc", ".docx", ".odt", ".xls", ".xlsx", ".ods", ".ppt", ".pptx", ".odp"}


def find_office() -> Path | None:
    if sys.platform == "win32":
        for key in ("ProgramW6432", "ProgramFiles", "ProgramFiles(x86)"):
            root = os.environ.get(key)
            if root:
                tool = Path(root) / "LibreOffice" / "program" / "soffice.com"
                if tool.is_file():
                    return tool
        commands = ("soffice.com",)
    else:
        commands = ("libreoffice", "soffice")
    for command in commands:
        found = shutil.which(command)
        if found:
            return Path(found)
    if sys.platform.startswith("linux"):
        for path in sorted(Path("/opt").glob("libreoffice*/program/soffice"), reverse=True):
            if path.is_file() and os.access(path, os.X_OK):
                return path
    from office_addon import private_office
    return private_office()


def is_office_document(path: Path) -> bool:
    return path.suffix.lower() in OFFICE_TYPES and not path.name.startswith(("~$", ".~lock."))


def _publish_pdf(output: Path, destination: Path) -> None:
    # The system temp folder and the destination can be on different volumes.
    # Expose the final name only once the entire copy is on the target volume.
    with NamedTemporaryFile(dir=destination.parent, delete=False) as staged:
        pending = Path(staged.name)
    try:
        shutil.copyfile(output, pending)
        pending.replace(destination)
    finally:
        pending.unlink(missing_ok=True)


def convert_office(files, parent, tool, progress):
    try:
        result = ConversionResult(new_output_folder(parent), 0, [])
    except OSError as error:
        raise ValueError(f"Cannot create an output folder under {parent}. Choose a shorter, writable location with free space.") from error
    for index, source in enumerate(files, 1):
        progress(f"Converting {index}/{len(files)} · {source.name}")
        try:
            if not is_office_document(source):
                raise ValueError("Choose a supported Office document.")
            # LibreOffice can exit successfully without exporting when its profile
            # is nested inside a long destination path. Keep all tool paths short.
            with TemporaryDirectory() as temp:
                work = Path(temp).resolve()
                # Use a private profile so an open LibreOffice session never receives the job.
                local = work / ("input" + source.suffix)
                shutil.copyfile(source, local)
                run_tool(tool, [
                    "-env:UserInstallation=" + (work / "profile").as_uri(),
                    "--headless", "--norestore", "--convert-to", "pdf", "--outdir", str(work), str(local),
                ], work)
                output = local.with_suffix(".pdf")
                if not output.is_file() or not output.stat().st_size:
                    raise ValueError("LibreOffice produced no PDF. Check that the document opens without a password and that your temporary folder is writable and has space.")
                with pikepdf.open(output) as pdf:
                    if not len(pdf.pages):
                        raise ValueError("LibreOffice produced an empty PDF.")
                destination = result.folder / f"{index:02d} - {source.stem[:100].rstrip(' .')}.pdf"
                try:
                    _publish_pdf(output, destination)
                except OSError as error:
                    raise ValueError(f"Cannot save {destination}. Choose a shorter, writable output folder with free space.") from error
                result.files_written += 1
        except Exception as error:
            result.errors.append(f"{source}\n{error}")
    return result
