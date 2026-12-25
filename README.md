# PDF Utils

Want to turn a PDF into images, or make one image or a dozen into a PDF? PDF Utils does both. It can also export DWG and DXF drawings to PDF, PNG or JPEG.

<img src="docs/voo.png" width="64" alt="Voo">

## Quick start

Get PDF Utils from [Releases](https://github.com/Vo1tis/pdf-utils/releases). On Windows, run **PDF Utils Setup** and tick **Install CAD support** if you work with DWG or DXF files. On Linux, extract the download and run `./PDF-Utils`. Python is already included.

1. Pick a tab and drop in your files or a folder. You can also use **Add files**.
2. Pick the output format. For **Images to PDF**, you can combine the list into one PDF or make a separate PDF for each image. Use **Move up** and **Move down** to set the page order when combining.
3. Click **Convert**, then **Open output folder**. Each run gets a fresh folder under **Save under**.

Use the sun and crescent moon beside Voo to switch between light and dark mode. PDF Utils remembers your choice. On Windows, tick **Create shortcut** on the last page of Setup if you want a desktop shortcut.

For image exports, use DPI to change the resolution. JPEG has a quality setting too. The app remembers your last DPI and JPEG quality for each tab.

## Setup

- **Portable Windows ZIP:** Extract it and open `PDF-Utils.exe`. If Windows asks for a runtime, install the [Visual C++ x64 Redistributable](https://learn.microsoft.com/en-us/cpp/windows/latest-supported-vc-redist/). The installer takes care of this for you.
- **Ubuntu 24.04:** If the app is missing system libraries, run `sudo apt install libtcl8.6 libtk8.6 libstdc++6 libxcursor1`.

<details>
<summary>Set up CAD by hand</summary>

1. Get [LibreCAD 2.2.1.6](https://github.com/LibreCAD/LibreCAD/releases/tag/v2.2.1.6). If the app can't find it, select it with **CAD export → Browse**. On Linux, make the AppImage executable first. If it won't mount, start PDF Utils with `APPIMAGE_EXTRACT_AND_RUN=1 ./PDF-Utils`.
2. For DWG files, also get [LibreDWG](https://github.com/LibreDWG/libredwg/releases/tag/0.15). On Windows, put `dwg2dxf.exe` and its DLLs in a `libredwg` folder next to PDF Utils. On Linux, put `dwg2dxf` on your `PATH`.

</details>

<details>
<summary>Build from source</summary>

Use Python 3.12 with Tk and run the commands from the project folder.

**Windows**

```powershell
py -3.12 -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements-build.txt
.venv\Scripts\python.exe build.py
```

To make the Windows installer, install [Inno Setup 6.7.4 or newer](https://jrsoftware.org/inno-setup/downloads) and run `python build_installer.py`. It uses the Windows ZIP in `release/`, so you can also run it with an existing portable build.

**Ubuntu 24.04**

Install the libraries listed under Setup, then run:

```sh
sudo apt install python3-tk python3-venv libpython3.12
python3.12 -m venv .venv
.venv/bin/python -m pip install -r requirements-build.txt
.venv/bin/python build.py
```

The build goes into `release/`.

</details>

[MIT license](LICENSE) · [Third-party notices](THIRD_PARTY_NOTICES.md)
