"""Per-user settings for the PDF and image converters."""

import json
import os
import sys
from dataclasses import asdict, dataclass
from pathlib import Path
from tempfile import NamedTemporaryFile

from conversions import MAX_DPI, MIN_DPI


@dataclass(frozen=True)
class ImageSettings:
    dpi: int = 100
    quality: int = 85
    image_format: str = "PNG"


def settings_directory() -> Path:
    # Keep the existing per-user directories so an upgrade restores earlier settings.
    if sys.platform == "win32":
        appdata = os.environ.get("APPDATA")
        base = Path(appdata) if appdata else Path.home() / "AppData" / "Roaming"
        return base / "PDF Image Converter"

    config = Path(os.environ.get("XDG_CONFIG_HOME", ""))
    if not config.is_absolute():
        config = Path.home() / ".config"
    return config / "pdf-image-converter"


def load_settings(path: Path, *, formats: tuple[str, ...] = ("PNG", "JPEG")) -> ImageSettings:
    defaults = ImageSettings(image_format=formats[0])
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return defaults
    if not isinstance(data, dict):
        return defaults

    dpi = data.get("dpi")
    quality = data.get("quality")
    image_format = data.get("image_format")
    return ImageSettings(
        dpi=dpi if type(dpi) is int and MIN_DPI <= dpi <= MAX_DPI else defaults.dpi,
        quality=quality if type(quality) is int and 1 <= quality <= 100 else defaults.quality,
        image_format=image_format if image_format in formats else defaults.image_format,
    )


def dark_mode_enabled(path: Path) -> bool:
    try:
        return json.loads(path.read_text(encoding="utf-8")) == "dark"
    except (OSError, ValueError):
        return False


def cad_enabled(directory: Path) -> bool:
    # Preserve the visible tab for existing installations.
    try:
        return json.loads((directory / "cad.json").read_text(encoding="utf-8")) != "disabled"
    except (OSError, ValueError):
        return True


def set_cad_enabled(directory: Path, enabled: bool) -> None:
    _write_json(directory / "cad.json", "enabled" if enabled else "disabled")


def ocr_enabled(folder: Path) -> bool:
    try:
        return json.loads((folder / "ocr.json").read_text(encoding="utf-8")) == "enabled"
    except (OSError, ValueError):
        return False


def set_ocr_enabled(folder: Path, enabled: bool) -> None:
    _write_json(folder / "ocr.json", "enabled" if enabled else "disabled")


def office_enabled(directory: Path | None = None) -> bool:
    try:
        return json.loads(((directory or settings_directory()) / "office.json").read_text(encoding="utf-8")) == "enabled"
    except (OSError, ValueError):
        return False


def set_office_enabled(enabled: bool, directory: Path | None = None) -> None:
    _write_json((directory or settings_directory()) / "office.json", "enabled" if enabled else "disabled")


def preferred_librecad() -> Path | None:
    try:
        value = json.loads((settings_directory() / "librecad.json").read_text(encoding="utf-8"))
        if isinstance(value, str):
            path = Path(value)
            if path.is_absolute() and path.is_file() and os.access(path, os.X_OK):
                return path
    except (OSError, ValueError):
        pass
    return None


def save_librecad(path: Path) -> None:
    _write_json(settings_directory() / "librecad.json", str(path))


def save_theme(path: Path, dark: bool) -> None:
    _write_json(path, "dark" if dark else "light")


def save_settings(path: Path, values: ImageSettings) -> None:
    _write_json(path, asdict(values))


def _write_json(path: Path, data: dict | str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = None
    try:
        with NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as staged:
            temporary = Path(staged.name)
            json.dump(data, staged, indent=2)
            staged.write("\n")
        temporary.replace(path)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)
