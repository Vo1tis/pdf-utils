"""Set up a private LibreOffice copy from a pinned, verified upstream archive."""
import json
import platform
import zipfile
import shutil
import sys
import tarfile
import tempfile
from pathlib import Path

from cad_addon import Package, Cancelled, fetch_all, _ownership
from converter_settings import settings_directory
from external_tools import run_tool


def private_office(folder=None):
    base = folder or settings_directory() / "office-tools" / "runtime"
    name = "soffice.com" if sys.platform == "win32" else "soffice"
    for prefix in ("", "LibreOffice", "LibreOffice 26.8", "opt/libreoffice26.8"):
        candidate = base / prefix / "program" / name
        if candidate.is_file():
            return candidate
    return None


def missing_libraries():
    """Probe the desktop runtime before offering a large private Office download."""
    if not sys.platform.startswith("linux") or platform.machine().lower() not in ("amd64", "x86_64"):
        return []
    # The app only needs to know which shared libraries exist, without loading them from PATH.
    directories = [Path(base) for base in ("/usr/lib/x86_64-linux-gnu", "/lib/x86_64-linux-gnu",
                                          "/usr/lib64", "/usr/lib", "/usr/local/lib", "/lib64")]
    required = {"libxinerama1": "libXinerama.so.1", "libcairo2": "libcairo.so.2",
                "libnss3": "libnss3.so", "libnspr4": "libnspr4.so"}
    return [package for package, filename in required.items()
            if not any((location / filename).is_file() for location in directories)]


def office_packages():
    if platform.machine().lower() not in ("amd64", "x86_64") or sys.platform not in ("win32", "linux"):
        return []
    with Path(__file__).with_name("office-packages.json").open(encoding="utf-8") as stream:
        manifest = json.load(stream)
    if sys.platform == "win32":
        return [Package("lessmsi extractor", **manifest["extractor"]), Package("LibreOffice 26.8.4", **manifest["win"])]
    return [Package("LibreOffice 26.8.4", **manifest["linux"])]


def _linux_suite(source, stage, stop):
    # Read only data.tar from LibreOffice's DEBs. Do not execute package scripts or touch dpkg.
    with tarfile.open(source, "r|gz") as outer:
        for member in outer:
            if stop.is_set():
                raise Cancelled
            if not member.isfile() or not member.name.endswith("_amd64.deb"):
                continue
            with outer.extractfile(member) as deb:
                if deb.read(8) != b"!<arch>\n":
                    raise ValueError("Invalid LibreOffice package.")
                while header := deb.read(60):
                    if len(header) != 60 or header[-2:] != b"`\n":
                        raise ValueError("Invalid LibreOffice package member.")
                    length = int(header[48:58].strip())
                    if header.startswith(b"data.tar"):
                        with tarfile.open(fileobj=deb, mode="r|*") as archive:
                            for entry in archive:
                                if stop.is_set():
                                    raise Cancelled
                                if entry.name.removeprefix("./").startswith("opt/libreoffice26.8/"):
                                    archive.extract(entry, path=stage, filter="data")
                        break
                    # Streaming outer archive: ExFileObject.seek() requires a seekable parent.
                    remaining = length + length % 2
                    while remaining:
                        if stop.is_set():
                            raise Cancelled
                        piece = deb.read(min(remaining, 65536))
                        if not piece:
                            raise ValueError("Truncated LibreOffice package.")
                        remaining -= len(piece)


def install_office(packages, progress, stop):
    missing = missing_libraries()
    if missing:
        raise ValueError("Linux needs these shared libraries first: " + ", ".join(missing))
    home = settings_directory() / "office-tools"
    home.mkdir(parents=True, exist_ok=True)
    target = home / "runtime"
    if target.exists():
        raise FileExistsError(f"An Office folder already exists at {target}. Check it before retrying.")
    with tempfile.TemporaryDirectory(dir=home, prefix=".setup-") as directory:
        work = Path(directory).resolve()
        assets = fetch_all(packages, work, progress, stop)
        _, source = assets[-1]
        if shutil.disk_usage(home).free < 2100 * 1024**2:
            raise OSError("Allow at least 2.1 GB of free space to unpack LibreOffice.")
        stage = work / "runtime"
        stage.mkdir()
        progress("Preparing LibreOffice in PDF Utils…")
        if sys.platform == "win32":
            # Extract the vendor MSI like a portable archive. Never run its installation actions.
            _, extractor = assets[0]
            with zipfile.ZipFile(extractor) as bundle:
                bundle.extractall(work / "extractor", members=[name for name in bundle.namelist()
                                   if name.endswith((".dll", ".config")) or name == "lessmsi.exe"])
            unpacked = work / "unpacked"
            progress("Extracting LibreOffice…")
            # Unpacking the entire suite can take much longer than exporting a document.
            run_tool(work / "extractor" / "lessmsi.exe",
                     ["x", str(source), str(unpacked) + "\\"], work, timeout=60 * 60, stop=stop)
            if stop.is_set():
                raise Cancelled
            (unpacked / "SourceDir" / "LibreOffice").rename(stage / "LibreOffice")
        else:
            _linux_suite(source, stage, stop)
        if stop.is_set():
            raise Cancelled
        tool = private_office(stage)
        if not tool:
            raise ValueError("Could not locate the LibreOffice program in the extracted files.")
        run_tool(tool, ["-env:UserInstallation=" + (work / "profile").as_uri(), "--headless", "--version"], work, stop=stop)
        if sys.platform == "win32":
            progress("Recording files for optional cleanup…")
            receipt = _ownership(stage, cancel=stop)
        if stop.is_set():
            raise Cancelled
        stage.rename(target)
        if sys.platform == "win32":
            try:
                (home / ".pdf-utils-office-files").write_bytes(receipt)
            except OSError:
                target.rename(stage)
                raise
