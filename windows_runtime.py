"""PyInstaller hook: prepare Windows DLL aliases before the first PDF or CAD import."""

import ctypes
import json
import shutil
import sys
from pathlib import Path


def prepare_runtime_aliases():
    if sys.platform == "win32" and getattr(sys, "frozen", False):
        bundle = Path(sys._MEIPASS)
        manifest = bundle / "windows-runtime-aliases.json"
        if manifest.is_file():
            # Windows pikepdf and NumPy wheels can import the VC runtime under a wheel-specific DLL name.
            system_path = ctypes.create_unicode_buffer(32768)
            if not ctypes.windll.kernel32.GetSystemDirectoryW(system_path, len(system_path)):
                raise ctypes.WinError()
            for name, runtime in json.loads(manifest.read_text(encoding="utf-8")).items():
                destination = bundle / name
                if not destination.is_file():
                    destination.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copyfile(Path(system_path.value) / runtime, destination)


prepare_runtime_aliases()
