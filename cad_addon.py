"""Install only the missing CAD components, with no machine-wide setup."""

import hashlib
import json
import os
import shutil
import sys
import tarfile
import zipfile
from contextlib import closing
from dataclasses import dataclass
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
from urllib.request import urlopen
from external_tools import Cancelled

from cad_conversion import cad_available, cad_helper, find_dwg2dxf, find_librecad, tool_folders, _run_tool


@dataclass(frozen=True)
class Package:
    title: str
    url: str
    sha256: str
    size: int

    @property
    def filename(self):
        return self.url.rsplit("/", 1)[-1]


def missing_packages() -> list[Package]:
    data = Path(__file__).parent
    sources = json.loads((data / "cad-packages.json").read_text(encoding="utf-8"))
    packages = []
    windows = sys.platform == "win32"
    if not cad_available():
        manifest = json.loads((data / "cad-package.json").read_text(encoding="utf-8"))
        packages.append(Package("CAD export", **manifest))
    if not find_librecad():
        if windows:
            packages.extend([Package("7-Zip bootstrap", **sources["bootstrap"]),
                             Package("7-Zip", **sources["seven"])])
        packages.append(Package("LibreCAD", **sources["win_plot" if windows else "linux_plot"]))
    if not find_dwg2dxf():
        packages.append(Package("LibreDWG", **sources["win_dwg" if windows else "linux_dwg"]))
    return packages


def windows_download(url: str):
    """Use the Windows HTTPS client, which works in the portable one-file build."""
    import ctypes as c
    from ctypes.wintypes import BOOL, DWORD, LPCWSTR, LPVOID, HANDLE

    api = c.WinDLL("wininet", use_last_error=True)
    api.InternetOpenW.argtypes = [LPCWSTR, DWORD, LPCWSTR, LPCWSTR, DWORD]
    api.InternetOpenW.restype = HANDLE
    api.InternetOpenUrlW.argtypes = [HANDLE, LPCWSTR, LPCWSTR, DWORD, DWORD, c.c_size_t]
    api.InternetOpenUrlW.restype = HANDLE
    api.InternetReadFile.argtypes = [HANDLE, LPVOID, DWORD, c.POINTER(DWORD)]
    api.InternetReadFile.restype = BOOL
    api.InternetCloseHandle.argtypes = [HANDLE]
    api.HttpQueryInfoW.argtypes = [HANDLE, DWORD, LPVOID, c.POINTER(DWORD), LPVOID]
    api.HttpQueryInfoW.restype = BOOL

    session = api.InternetOpenW("PDF Utils CAD setup", 0, None, None, 0)
    if not session:
        raise c.WinError(c.get_last_error())
    try:
        # Reload, no cache writes, no cookies and no authentication dialogs.
        flags = 0x80000000 | 0x04000000 | 0x00080000 | 0x00000200
        response = api.InternetOpenUrlW(session, url, None, 0, flags, 0)
        if not response:
            raise c.WinError(c.get_last_error())
        try:
            status = DWORD()
            size = DWORD(c.sizeof(status))
            if not api.HttpQueryInfoW(response, 19 | 0x20000000, c.byref(status), c.byref(size), None):
                raise c.WinError(c.get_last_error())
            if status.value != 200:
                raise ValueError(f"GitHub returned HTTP {status.value}. Check that the release is available.")
            buffer = c.create_string_buffer(256 * 1024)
            count = DWORD()
            while True:
                if not api.InternetReadFile(response, buffer, len(buffer), c.byref(count)):
                    raise c.WinError(c.get_last_error())
                if not count.value:
                    return
                yield buffer[:count.value]
        finally:
            api.InternetCloseHandle(response)
    finally:
        api.InternetCloseHandle(session)


def chunks(local: Path | None, url: str):
    if local is None:
        if not url.startswith("https://"):
            raise ValueError("Downloads require HTTPS.")
        if sys.platform == "win32":
            yield from windows_download(url)
            return
    # This is a socket-operation timeout, not a deadline for the whole download.
    with (local.open("rb") if local else urlopen(url, timeout=30)) as source:
        if not local and not source.geturl().startswith("https://"):
            raise ValueError("Downloads require HTTPS.")
        while chunk := source.read(256 * 1024):
            yield chunk


def fetch(package: Package, staging: Path, progress, cancel: Event, *, offset=0, total=None) -> Path:
    local = Path(sys.executable).parent / package.filename
    target = staging / package.filename
    digest = hashlib.sha256()
    received = 0
    offline = local.is_file()
    progress(f"Checking {package.title}…" if offline else f"Downloading {package.title}…")
    if cancel.is_set():
        raise Cancelled
    with closing(chunks(local if offline else None, package.url)) as stream, target.open("xb") as output:
        for chunk in stream:
            if cancel.is_set():
                raise Cancelled
            received += len(chunk)
            if received > package.size:
                raise ValueError(f"The {package.title} download is larger than expected.")
            digest.update(chunk)
            output.write(chunk)
            phase = "Checking" if offline else "Downloading"
            if total:
                fraction = (offset + received) / total
                progress(f"{fraction:.0%}  {phase} {package.title}", fraction)
            else:
                progress(f"{phase} {package.title}   {received / 1e6:.1f} / {package.size / 1e6:.1f} MB")
    if received != package.size or digest.hexdigest() != package.sha256:
        raise ValueError(f"Couldn’t verify {package.filename}. Check the file beside PDF Utils or retry the download.")
    return target


def fetch_all(packages, staging: Path, progress, cancel: Event):
    """Finish transfer and verification before starting any installation timer."""
    assets = []
    total = sum(package.size for package in packages) if getattr(progress, "show_bytes", False) else None
    received = 0

    for package in packages:
        path = fetch(package, staging, progress, cancel, offset=received, total=total)
        received += package.size
        if cancel.is_set():
            raise Cancelled
        assets.append((package, path))
    return assets


def copy_member(archive, name: str, target: Path):
    target.parent.mkdir(parents=True, exist_ok=True)
    stream = archive.open(name) if isinstance(archive, zipfile.ZipFile) else archive.extractfile(name)
    with stream, target.open("xb") as output:
        shutil.copyfileobj(stream, output)


def unpack(package: Package, file: Path, staging: Path, stop=None) -> Path | None:
    windows = sys.platform == "win32"
    if package.title == "CAD export":
        helper = staging / cad_helper().name
        with (zipfile.ZipFile(file) if windows else tarfile.open(file)) as archive:
            copy_member(archive, "cad-tools/" + helper.name, helper)
        helper.chmod(0o755)
        return helper
    if package.title == "7-Zip bootstrap":
        return None
    if package.title == "7-Zip":
        _run_tool(staging / "7zr.exe", ["x", "-y", "-oextractor", file.name, "7z.exe", "7z.dll"], staging, stop=stop)
        return None
    if package.title == "LibreCAD":
        destination = staging / "librecad"
        if windows:
            _run_tool(staging / "extractor" / "7z.exe",
                      ["x", "-y", "-bb0", "-bso0", "-bsp0", "-xr!$*", "-x!Uninstall.exe",
                       "-olibrecad", file.name], staging, stop=stop)
            executable = destination / "LibreCAD.exe"
        else:
            file.chmod(0o755)
            _run_tool(file, ["--appimage-extract"], staging, stop=stop)
            (staging / "squashfs-root").rename(destination)
            executable = destination / "AppRun"
        if not executable.is_file():
            raise ValueError("LibreCAD could not be extracted.")
        _run_tool(executable, ["dxf2pdf", "--help"], staging, stop=stop)
        return destination

    destination = staging / "libredwg"
    if windows:
        with zipfile.ZipFile(file) as archive:
            for name in ("dwg2dxf.exe", "libredwg-0.dll", "libiconv-2.dll", "README.txt"):
                copy_member(archive, name, destination / name)
    else:
        with tarfile.open(file) as archive:
            for name in ("bin/dwg2dxf", "lib/libredwg.so.0.0.13", "share/licenses/LibreDWG/COPYING"):
                copy_member(archive, name, destination / name)
            (destination / "lib/libredwg.so.0.0.13").rename(destination / "lib/libredwg.so.0")
            (destination / "bin/dwg2dxf").chmod(0o755)
    converter = destination / ("dwg2dxf.exe" if windows else "bin/dwg2dxf")
    _run_tool(converter, ["--version"], staging, stop=stop)
    return destination


def _ownership(item: Path, *, base=None, cancel=None) -> bytes:
    """Only newly staged files can become cleanup candidates. Never scan an existing installation."""
    paths = sorted(item.rglob("*")) if item.is_dir() else [item]
    records = []
    for path in paths:
        if cancel and cancel.is_set():
            raise Cancelled
        if path.is_file() and not path.is_symlink():
            with path.open("rb") as stream:
                digest = hashlib.file_digest(stream, "sha256").hexdigest()
            records.append(f"{digest}|{path.relative_to(base or item.parent)}\r\n")
    return "".join(records).encode("utf-8")


def install(packages: list[Package], progress, cancel: Event):
    folders = tool_folders()
    for folder in folders:
        try:
            folder.mkdir(parents=True, exist_ok=True)
            temporary = TemporaryDirectory(dir=folder, prefix=".setup-")
            break
        except PermissionError:
            if folder == folders[-1]:
                raise

    with temporary as directory:
        staging = Path(directory)
        ready = []
        for package, file in fetch_all(packages, staging, progress, cancel):
            if cancel.is_set():
                raise Cancelled
            progress(f"Installing {package.title}…")
            item = unpack(package, file, staging, cancel)
            if item:
                ready.append(item)
            if package.title != "7-Zip bootstrap":
                file.unlink()
        if cancel.is_set():
            raise Cancelled

        # Publish the helper last so an interrupted download cannot activate a new tab.
        for item in reversed(ready):
            target = folder / item.name
            if target.exists():
                raise FileExistsError(f"An incomplete CAD component already exists at {target}. Move it aside and retry.")
            if sys.platform == "win32":
                receipt = _ownership(item, cancel=cancel)
            item.rename(target)
            if sys.platform == "win32":
                try:
                    with (folder / ".pdf-utils-cad-files").open("ab") as log:
                        log.write(receipt)
                except OSError:
                    # Do not publish an untracked component after a failed write.
                    target.rename(item)
                    raise
