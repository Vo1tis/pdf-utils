"""Optional local Office export using an existing LibreOffice installation."""

import os
import shutil
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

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
    return None


def is_office_document(path: Path) -> bool:
    return path.suffix.lower() in OFFICE_TYPES and not path.name.startswith(("~$", ".~lock."))


def convert_office(files, parent, tool, progress):
    result = ConversionResult(new_output_folder(parent), 0, [])
    for index, source in enumerate(files, 1):
        progress(f"Converting {index}/{len(files)} · {source.name}")
        try:
            if not is_office_document(source):
                raise ValueError("Choose a supported Office document.")
            with TemporaryDirectory(dir=result.folder) as temp:
                work = Path(temp).resolve()
                # Use a private profile so an open LibreOffice session never receives the job.
                local = work / source.name
                shutil.copyfile(source, local)
                run_tool(tool, [
                    "-env:UserInstallation=" + (work / "profile").as_uri(),
                    "--headless", "--norestore", "--convert-to", "pdf", "--outdir", str(work), str(local),
                ], work)
                output = local.with_suffix(".pdf")
                if not output.is_file():
                    raise ValueError("LibreOffice produced no PDF. Check whether the file opens or needs a password.")
                with pikepdf.open(output) as pdf:
                    if not len(pdf.pages):
                        raise ValueError("LibreOffice produced an empty PDF.")
                output.rename(result.folder / f"{index:02d} - {source.stem[:100].rstrip(' .')}.pdf")
                result.files_written += 1
        except Exception as error:
            result.errors.append(f"{source}\n{error}")
    return result
