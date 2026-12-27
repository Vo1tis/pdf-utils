"""Launch a system program outside the frozen app's library environment."""

import ctypes
import os
import subprocess
import sys
from pathlib import Path


def run_tool(tool: Path, args: list[str], workdir: Path) -> None:
    env = os.environ.copy()
    env["PYINSTALLER_RESET_ENVIRONMENT"] = "1"
    options = {}
    frozen = getattr(sys, "frozen", False)
    if sys.platform == "win32":
        options["creationflags"] = subprocess.CREATE_NO_WINDOW
        startup = subprocess.STARTUPINFO()
        startup.dwFlags |= subprocess.STARTF_USESHOWWINDOW
        startup.wShowWindow = subprocess.SW_HIDE
        options["startupinfo"] = startup
    elif sys.platform.startswith("linux"):
        if frozen:
            original = env.get("LD_LIBRARY_PATH_ORIG")
            if original is None:
                env.pop("LD_LIBRARY_PATH", None)
            else:
                env["LD_LIBRARY_PATH"] = original
        if not (env.get("DISPLAY") or env.get("WAYLAND_DISPLAY")):
            env.setdefault("QT_QPA_PLATFORM", "offscreen")

    # Give child processes their usual DLL search path when launched by PyInstaller.
    set_dll_directory = ctypes.windll.kernel32.SetDllDirectoryW if frozen and sys.platform == "win32" else None
    if set_dll_directory:
        set_dll_directory(None)
    try:
        process = subprocess.Popen(
            [str(tool), *args], cwd=workdir, env=env, stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, **options,
        )
    finally:
        if set_dll_directory:
            set_dll_directory(str(sys._MEIPASS))

    with process:
        try:
            stdout, stderr = process.communicate(timeout=180)
        except subprocess.TimeoutExpired as error:
            process.kill()
            process.communicate()
            raise ValueError(f"{tool.stem} did not finish within three minutes.") from error
        if process.returncode:
            diagnostic = (stderr + b"\n" + stdout).decode("utf-8", errors="replace")
            lines = [line.strip() for line in diagnostic.splitlines() if line.strip()]
            details = "\n".join(lines[:8])
            raise ValueError(f"{tool.stem} exited with code {process.returncode}.\n{details}")
