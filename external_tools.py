"""Launch a system program outside the frozen app's library environment."""

import ctypes
import os
import subprocess
import sys
import time
from pathlib import Path
from threading import Event, Lock


_launch_lock = Lock()


class Cancelled(Exception):
    """The user cancelled an add-on operation."""


def _communicate(process, timeout, stop):
    if stop is None:
        return process.communicate(timeout=timeout)

    deadline = time.monotonic() + timeout
    while not stop.is_set():
        remaining = deadline - time.monotonic()
        try:
            return process.communicate(timeout=min(1, remaining))
        except subprocess.TimeoutExpired:
            if remaining <= 1:
                raise
    raise Cancelled


def run_tool(tool: Path, args: list[str], workdir: Path, *, timeout: int = 180, stop: Event | None = None) -> None:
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
    # SetDllDirectory affects every thread. Serialize only the short launch step.
    with _launch_lock:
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
            stdout, stderr = _communicate(process, timeout, stop)
        except (subprocess.TimeoutExpired, Cancelled) as error:
            process.kill()
            process.communicate()
            if isinstance(error, Cancelled):
                raise
            limit = f"{timeout // 60} minutes" if timeout % 60 == 0 else f"{timeout} seconds"
            raise ValueError(f"{tool.stem} did not finish within {limit}.") from error
        if process.returncode:
            diagnostic = (stderr + b"\n" + stdout).decode("utf-8", errors="replace")
            lines = [line.strip() for line in diagnostic.splitlines() if line.strip()]
            details = "\n".join(lines[:8])
            raise ValueError(f"{tool.stem} exited with code {process.returncode}.\n{details}")
