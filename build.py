"""Build the native executable and assemble the public release archive locally."""

import argparse
import hashlib
import json
import os
import platform
import re
import shutil
import subprocess
import sys
from importlib.metadata import distribution
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4


PROJECT = Path(__file__).resolve().parent
APP = "PDF-Utils"
RUNTIME_PACKAGES = (
    "Pillow", "pypdfium2", "ezdxf", "numpy", "fonttools", "pyparsing", "typing_extensions", "packaging",
    "tkinterdnd2", "pikepdf", "lxml",
)
LIBREDWG_FILES = ("dwg2dxf.exe", "libredwg-0.dll", "libiconv-2.dll", "README.txt")


def copy_notices(destination: Path) -> None:
    shutil.copytree(PROJECT / "licenses" / "runtime", destination / "native")
    for name in RUNTIME_PACKAGES:
        package = distribution(name)
        copied = False
        for file in package.files or ():
            if not file.parts[0].endswith(".dist-info"):
                continue
            if "licenses" not in file.parts and not file.name.upper().startswith(("LICENSE", "COPYING", "NOTICE", "COPYRIGHT")):
                continue
            source = package.locate_file(file)
            if source.is_file():
                target = destination / name / Path(*file.parts[1:])
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(source, target)
                copied = True
        if not copied:
            raise RuntimeError(f"Could not locate license files for {name} {package.version}.")

    base = Path(sys.base_prefix)
    candidates = (
        base / "LICENSE.txt",
        base / "LICENSE",
        Path(f"/usr/share/doc/python{sys.version_info.major}.{sys.version_info.minor}/copyright"),
    )
    for candidate in candidates:
        if candidate.is_file():
            shutil.copyfile(candidate, destination / "CPython.txt")
            break
    else:
        raise RuntimeError(f"Could not locate the license for Python at {base}.")

    versions = [f"Python {platform.python_version()}"]
    versions.extend(f"{name} {distribution(name).version}" for name in RUNTIME_PACKAGES)
    (destination / "versions.txt").write_text("\n".join(versions) + "\n", encoding="utf-8")


def package_release(executable: Path, windows: bool, *, cad: bool = False) -> Path:
    platform_name = "windows" if windows else "linux"
    machine = platform.machine().lower()
    architecture = "x64" if machine in ("amd64", "x86_64") else machine
    release_dir = PROJECT / "release"
    release_dir.mkdir(exist_ok=True)
    prefix = "Addon-CAD" if cad else APP
    archive_name = f"{prefix}-{platform_name}-{architecture}"
    suffix = ".zip" if windows else ".tar.gz"

    with TemporaryDirectory(dir=PROJECT / ".build") as temporary:
        folder = "cad-tools" if cad else APP
        bundle = Path(temporary) / folder
        bundle.mkdir()
        shutil.copy2(executable, bundle / executable.name)
        for name in ("README.md", "LICENSE", "THIRD_PARTY_NOTICES.md"):
            shutil.copyfile(PROJECT / name, bundle / name)
        if not cad:
            for manifest in ("cad-packages.json", "office-packages.json", "ocr-packages.json"):
                shutil.copyfile(PROJECT / manifest, bundle / manifest)
            (bundle / "docs").mkdir()
            shutil.copyfile(PROJECT / "docs" / "voo.png", bundle / "docs" / "voo.png")
            (bundle / "assets").mkdir()
            for asset in (PROJECT / "assets").glob("*.png"):
                shutil.copyfile(asset, bundle / "assets" / asset.name)
        copy_notices(bundle / "licenses")
        staging_base = release_dir / f".{archive_name}-{uuid4().hex}"
        archive = staging_base.with_name(staging_base.name + suffix)
        try:
            shutil.make_archive(str(staging_base), "zip" if windows else "gztar", root_dir=temporary, base_dir=folder)
            return archive.replace(release_dir / (archive_name + suffix))
        finally:
            archive.unlink(missing_ok=True)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--local-libredwg", type=Path, help="Build a personal Windows executable with LibreDWG embedded.")
    args = parser.parse_args()

    windows = sys.platform == "win32"
    if not windows and not sys.platform.startswith("linux"):
        parser.error("The build supports Windows and Linux.")

    env = os.environ.copy()
    env.pop("PDF_CONVERTER_LIBREDWG_DIR", None)
    if args.local_libredwg:
        if not windows:
            parser.error("--local-libredwg is for Windows builds.")
        native = args.local_libredwg.resolve()
        missing = [name for name in LIBREDWG_FILES if not (native / name).is_file()]
        if missing:
            parser.error(f"Missing from {native}: {', '.join(missing)}")
        env["PDF_CONVERTER_LIBREDWG_DIR"] = str(native)

    target = PROJECT / "dist" if args.local_libredwg else PROJECT / "dist" / "public"
    work = PROJECT / ".build" / ("local" if args.local_libredwg else "public")

    def freeze(component: str) -> None:
        env["PDF_UTILS_BUILD_CAD"] = "1" if component == "cad" else "0"
        subprocess.run(
            [sys.executable, "-m", "PyInstaller", "--noconfirm", "--workpath", str(work / component),
             "--distpath", str(target), str(PROJECT / f"{APP}.spec")],
            cwd=PROJECT, env=env, check=True,
        )

    # Pin this build's exact helper archive before freezing the download dialog.
    freeze("cad")
    helper = target / ("PDF-Utils-CAD-v1.exe" if windows else "PDF-Utils-CAD-v1")
    addon = package_release(helper, windows, cad=True)
    installer = (PROJECT / "installer" / "PDF-Utils.iss").read_text(encoding="utf-8")
    version = re.search(r'^#define AppVersion "([^"]+)"', installer, re.MULTILINE).group(1)
    url = re.search(r"AddonURL = '([^']+)'", installer).group(1).replace("{#AppVersion}", version)
    with addon.open("rb") as stream:
        digest = hashlib.file_digest(stream, "sha256").hexdigest()
    manifest = work / "cad-package.json"
    manifest.write_text(json.dumps({"url": url + addon.name, "sha256": digest, "size": addon.stat().st_size}),
                        encoding="utf-8")
    env["PDF_UTILS_CAD_MANIFEST"] = str(manifest.resolve())
    freeze("core")
    executable = target / (f"{APP}.exe" if windows else APP)
    with TemporaryDirectory(dir=work) as temporary:
        app = Path(temporary) / executable.name
        shutil.copy2(executable, app)
        subprocess.run([app, "--check-startup"], check=True, timeout=60)
        tools = app.parent / "cad-tools"
        tools.mkdir()
        shutil.copy2(helper, tools / helper.name)
        subprocess.run([app, "--check-cad"], check=True, timeout=90)
        if args.local_libredwg:
            (target / "cad-tools").mkdir(exist_ok=True)
            shutil.copy2(helper, target / "cad-tools" / helper.name)
            print(executable)
        else:
            print(package_release(executable, windows))
            print(addon)


if __name__ == "__main__":
    main()
