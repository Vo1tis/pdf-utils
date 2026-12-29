# PDF Utils third-party notices

The MIT license in this repository applies to the PDF Utils project code. The release archive includes license texts and a version list under `licenses/` for the separately licensed components it distributes.

| Component | Use and license |
| --- | --- |
| pikepdf and qpdf | PDF password operations. The pikepdf distribution includes its license and third-party notices for qpdf and bundled libraries. [pikepdf source](https://github.com/pikepdf/pikepdf) · [qpdf source](https://github.com/qpdf/qpdf) |
| lxml | XML handling for pikepdf. The distribution includes its license and notices for the bundled XML libraries. [lxml licenses](https://lxml.de/copyright.html) |
| CPython and Tk | The Python runtime uses the PSF license and other notices in the Python distribution. Tcl and Tk use their own permissive terms. [Python notices](https://docs.python.org/3.12/license.html) · [Tcl license](https://github.com/tcltk/tcl/blob/core-8-6-16/license.terms) · [Tk license](https://github.com/tcltk/tk/blob/core-8-6-16/license.terms) |
| Pillow | Image decoding and encoding. The wheel includes its license and notices for bundled codecs and other libraries. [Pillow license](https://github.com/python-pillow/Pillow/blob/main/LICENSE) |
| pypdfium2 and PDFium | PDF processing. The bindings are available under Apache-2.0 or BSD-3-Clause. PDFium uses BSD-style terms and includes additional third-party notices shipped with its wheel. [pypdfium2 licensing](https://pypdfium2.readthedocs.io/en/stable/readme.html#licensing) |
| ezdxf | DXF processing in the optional CAD add-on, under MIT. Its dependencies include NumPy, fontTools, pyparsing, and typing-extensions. Their individual notices and bundled-library notices are in the release archive. [ezdxf license](https://github.com/mozman/ezdxf/blob/master/LICENSE) · [NumPy license](https://github.com/numpy/numpy/blob/main/LICENSE.txt) |
| Packaging | Version parsing, under Apache-2.0 or BSD-2-Clause. [Packaging license](https://github.com/pypa/packaging/blob/main/LICENSE) |
| TkinterDnD2 and TkDND | Native file dropping. The Python wrapper uses MIT, and its bundled TkDND extension uses the TkDND license terms. [TkinterDnD2](https://pypi.org/project/tkinterdnd2/0.6.2/) · [TkDND terms](https://github.com/petasis/tkdnd/blob/tkdnd-release-test-v2.9.5/license.terms) |
| PyInstaller | Build tool with a bootloader exception that permits distribution of the generated app under its own license, subject to the dependencies’ licenses. [PyInstaller license](https://pyinstaller.org/en/stable/license.html) |

The native notices in `licenses/runtime/` cover Tcl/Tk and native libraries used by CPython packaging, including OpenSSL, libffi, Expat, zlib, and XZ.

## Separately installed programs

- **LibreCAD** is GPL-2.0 software. The app calls an installed executable to plot DWG and DXF inputs. [LibreCAD license](https://docs.librecad.org/en/latest/appx/licenses.html)
- **GNU LibreDWG** is GPL-3.0-or-later software. The app calls the standalone `dwg2dxf` program. Public release archives leave LibreDWG and its DLLs to the upstream distributor. [GNU LibreDWG](https://www.gnu.org/software/libredwg/) · [Upstream source and releases](https://github.com/LibreDWG/libredwg/releases/tag/0.15)
- **Microsoft Visual C++ runtime** is supplied separately by Windows or Microsoft's official redistributable. [Microsoft runtime downloads and terms](https://learn.microsoft.com/en-us/cpp/windows/latest-supported-vc-redist/)

## Windows Setup

The Windows installer is built with Inno Setup. Its optional CAD setup downloads the tested LibreCAD and GNU LibreDWG releases directly from their publishers. When it needs to unpack LibreCAD, Setup uses the official 7-Zip command-line files in its temporary directory. [Inno Setup license](https://github.com/jrsoftware/issrc/blob/is-6_7_4/license.txt) · [7-Zip license and source](https://www.7-zip.org/)

A personal build made with `--local-libredwg` embeds LibreDWG and its bundled native dependencies. Its public redistribution would require its own review of the applicable notices and corresponding-source obligations. Use the `release/` archives for this project’s GitHub releases. [GPLv3 distribution terms](https://www.gnu.org/licenses/gpl-3.0.html#section6)


## CAD downloads in PDF Utils

CAD setup checks the size and SHA-256 digest of each tool before using it. The drawing tools run as separate programs. Windows uses [7-Zip and 7zr](https://github.com/ip7z/7zip/releases/tag/26.06) temporarily to extract LibreCAD. Linux uses the [LibreCAD AppImage](https://github.com/LibreCAD/LibreCAD/releases/tag/v2.2.1.6) and [LibreDWG binaries built by Julia BinaryWrappers](https://github.com/JuliaBinaryWrappers/LibreDWG_jll.jl/releases/tag/LibreDWG-v0.13.4%2B0). The complete package list is in [cad-packages.json](cad-packages.json).

## Optional Office and OCR tools

The main archive includes setup code and pinned download metadata. The engines and language files are obtained separately with user consent. Existing installations are reused.

* [LibreOffice](https://www.libreoffice.org/about-us/licenses/) — Office to PDF. Upstream Windows and Linux packages are listed in [office-packages.json](office-packages.json). The Windows helper [lessmsi](https://github.com/activescott/lessmsi) extracts the MSI without registering a system installation.
* [Tesseract](https://github.com/tesseract-ocr/tesseract) — offline text recognition. The Windows package uses the same temporary 7-Zip tools as CAD. See [ocr-packages.json](ocr-packages.json) for the engine and selected [fast language and orientation models](https://github.com/tesseract-ocr/tessdata_fast). Linux uses the distribution's Tesseract command.
* The original archives and installed system packages include their own third-party components. Keep the upstream notices with any copy you distribute.
