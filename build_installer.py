"""Build the Windows setup EXE from the portable release ZIP."""

import argparse
import hashlib
import os
import platform
import shutil
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile


PROJECT = Path(__file__).resolve().parent
RELEASE = PROJECT / "release"
INNO_SCRIPT = PROJECT / "installer" / "PDF-Utils.iss"


def find_compiler() -> Path | None:
    on_path = shutil.which("ISCC.exe")
    if on_path:
        return Path(on_path)

    for variable in ("ProgramFiles(x86)", "ProgramFiles", "LOCALAPPDATA"):
        root = os.environ.get(variable)
        if not root:
            continue
        directory = Path(root) / "Programs" if variable == "LOCALAPPDATA" else Path(root)
        for name in ("Inno Setup 6", "Inno Setup 7"):
            candidate = directory / name / "ISCC.exe"
            if candidate.is_file():
                return candidate
    return None


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--compiler", type=Path, help="Path to ISCC.exe if Inno Setup is installed somewhere else.")
    args = parser.parse_args()
    if sys.platform != "win32" or platform.machine().lower() not in ("amd64", "x86_64", "arm64"):
        parser.error("Build this installer on 64-bit Windows.")
    compiler = args.compiler or find_compiler()
    if compiler is None or not compiler.is_file():
        parser.error("Install Inno Setup 6.7.4 or newer, or pass --compiler PATH_TO_ISCC.")

    archive = RELEASE / "PDF-Utils-windows-x64.zip"
    if not archive.is_file():
        parser.error(f"{archive.name} is missing. Run python build.py on Windows x64 first.")

    addon = RELEASE / "Addon-CAD-windows-x64.zip"
    if not addon.is_file():
        parser.error(f"{addon.name} is missing. Run python build.py first.")
    with addon.open("rb") as stream:
        digest = hashlib.file_digest(stream, "sha256").hexdigest()
    work = PROJECT / ".build"
    work.mkdir(exist_ok=True)
    with TemporaryDirectory(dir=work, prefix="installer-") as directory:
        stage = Path(directory)
        with ZipFile(archive) as source:
            source.extractall(stage)
        payload = stage / "PDF-Utils"
        for name in ("PDF-Utils.exe", "LICENSE", "THIRD_PARTY_NOTICES.md"):
            if not (payload / name).is_file():
                parser.error(f"{archive.name} is missing PDF-Utils/{name}.")
        subprocess.run(
            [str(compiler.resolve()), "/Qp", f"/DPayloadDir={payload}", f"/DCADHash={digest}", f"/O{RELEASE}", str(INNO_SCRIPT)],
            cwd=PROJECT,
            check=True,
        )
    print(RELEASE / "PDF-Utils-windows-x64-setup.exe")


if __name__ == "__main__":
    main()
