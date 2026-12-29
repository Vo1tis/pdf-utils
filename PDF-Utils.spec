import json
import os
import sys
from pathlib import Path

from PyInstaller.utils.hooks import collect_data_files


root = Path(SPECPATH)
native_tools = os.environ.get("PDF_CONVERTER_LIBREDWG_DIR")
binaries = []
cad = os.environ.get("PDF_UTILS_BUILD_CAD") == "1"
datas = collect_data_files("ezdxf") if cad else []
app_icon = str(root / "assets" / "PDF-Utils.ico")
if not cad:
    datas.append((str(root / "cad-packages.json"), "."))
    datas.append((str(root / "ocr-packages.json"), "."))
    datas.append((str(root / "office-packages.json"), "."))
    datas.append((os.environ["PDF_UTILS_CAD_MANIFEST"], "."))
    datas.append((app_icon, "assets"))
    datas.append((str(root / "assets" / "studious-capybara.png"), "assets"))
if native_tools:
    tool_dir = Path(native_tools)
    for name in ("dwg2dxf.exe", "libredwg-0.dll", "libiconv-2.dll"):
        binaries.append((str(tool_dir / name), "."))
    datas.append((str(tool_dir / "README.txt"), "libredwg"))

hooks = [str(root / "windows_runtime.py")] if sys.platform == "win32" and not native_tools else []
entry = "cad_preprocessor.py" if cad else "pdf_image_converter.py"
analysis = Analysis(
    [str(root / entry)], binaries=binaries, datas=datas, runtime_hooks=hooks,
    excludes=["tkinter", "PIL"] if cad else ["cad_preprocessor", "ezdxf", "numpy", "fontTools", "pyparsing"],
)
if sys.platform.startswith("linux"):
    analysis.exclude_system_libraries(list_of_exceptions=["libpython*"])
elif sys.platform == "win32" and not native_tools:
    vc_runtime = ("vcruntime140", "msvcp140", "concrt140", "vcomp140")
    aliases = {}
    external = []
    for entry in analysis.binaries:
        destination = Path(entry[0])
        name = destination.name.lower()
        if name.startswith(vc_runtime):
            if "-" in name:
                aliases[destination.as_posix()] = name.split("-", 1)[0] + ".dll"
            external.append(entry)
        elif name == "ucrtbase.dll" or name.startswith("api-ms-win-"):
            external.append(entry)
    analysis.binaries = [entry for entry in analysis.binaries if entry not in external]
    if aliases:
        manifest = Path(workpath) / "windows-runtime-aliases.json"
        manifest.write_text(json.dumps(aliases), encoding="utf-8")
        analysis.datas.append((manifest.name, str(manifest), "DATA"))

pyz = PYZ(analysis.pure)
exe = EXE(
    pyz,
    analysis.scripts,
    analysis.binaries,
    analysis.datas,
    name="PDF-Utils-CAD-v1" if cad else "PDF-Utils",
    icon=app_icon if sys.platform == "win32" else None,
    console=cad,
    upx=False,
)
