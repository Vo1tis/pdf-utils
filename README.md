# PDF Utils

Want to turn a PDF into images, combine a dozen photos into a PDF, or just get rid of that one blank page? PDF Utils can do all three. You can also add CAD export for DWG and DXF drawings.

<img src="docs/voo.png" width="64" alt="Voo">

## Quick start

Get PDF Utils from [Releases](https://github.com/Vo1tis/pdf-utils/releases). On Windows, run **PDF Utils Setup** and tick **Install CAD support** if you work with DWG or DXF files. On Linux, extract the download and run `./PDF-Utils`. Python is already included.

1. Pick a tab and drop in your files or a folder. You can also use **Add files**.
2. Pick the output format. For **Images to PDF**, you can combine the list into one PDF or make a separate PDF for each image. Use **Move up** and **Move down** to set the page order when combining.
3. Click **Convert**, then **Open output folder**. Each run gets a fresh folder under **Save under**.

Use the sun and crescent moon beside Voo to switch between light and dark mode. PDF Utils remembers your choice. On Windows, tick **Create shortcut** on the last page of Setup if you want a desktop shortcut.

For image exports, use DPI to change the resolution. JPEG has a quality setting too. The app remembers your last DPI and JPEG quality for each tab.

## Organize PDF

Use **Move up** and **Move down** to set the file order. Select a PDF and click **Edit pages** to preview, move, rotate or remove pages. For a shortcut, type `4, 1-3` in **Keep in order**, click **Apply**, then **Done**.

- **Merge into one PDF** combines the edited files in list order.
- **One PDF per file** saves your edits separately.
- **Split each PDF** starts a new file every N pages. Choose 1 to get a PDF per page.

Click **Save PDFs**. Your originals stay intact. The new files are unprotected, so use **PDF passwords** if you want to lock them. Opening a protected PDF for editing and exporting it can each ask for its password.

## PDF passwords

Drop PDFs into **PDF passwords**. Choose **Add password** and click **Protect** to set one password for the batch. Choose **Remove password** and click **Unlock** to enter each file’s current password. Both options save copies. Keep your originals, especially if a PDF is signed.

**PDF to images** asks for a password only when it needs one. Check the filename and folder in the prompt. You can try again, skip a file or cancel the rest of the batch. Completed files stay in the output folder. PDF Utils doesn’t save passwords in its settings. Exported images and unlocked copies can be opened without a password.

## Setup

- **Portable Windows ZIP:** Extract it and open `PDF-Utils.exe`. If Windows asks for a runtime, install the [Visual C++ x64 Redistributable](https://learn.microsoft.com/en-us/cpp/windows/latest-supported-vc-redist/). The installer takes care of this for you.
- **Ubuntu 24.04:** If the app is missing system libraries, run `sudo apt install libtcl8.6 libtk8.6 libstdc++6 libxcursor1`.

## Optional CAD export

**Portable Windows and Linux:** Open **Add-ons**, find **CAD export** and click **Set up...**. PDF Utils lists the missing tools and the download size. Click **Download and install** to allow the download. The CAD tab opens when setup finishes.

PDF Utils uses LibreCAD to plot drawings and LibreDWG to read DWG files. It looks for them first and keeps any new copies in `cad-tools` beside the app, or in your user settings folder if the app folder is read-only. You can convert offline afterwards.

**Windows Setup:** You can also tick **Install CAD support** during installation.

<details>
<summary>Already downloaded the CAD add-on?</summary>

Put the matching CAD ZIP (Windows) or CAD tar.gz (Linux) beside the PDF Utils executable. Keep it compressed. Open **Add-ons** and choose **Set up...**. PDF Utils checks the archive and downloads only missing tools. If you already extracted the add-on, the same button can finish setup.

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

To make the Windows installer, install [Inno Setup 6.7.4 or newer](https://jrsoftware.org/inno-setup/downloads) and run `python build_installer.py`. It uses both Windows ZIPs in `release/`.

**Ubuntu 24.04**

Install the libraries listed under Setup, then run:

```sh
sudo apt install python3-tk python3-venv libpython3.12
python3.12 -m venv .venv
.venv/bin/python -m pip install -r requirements-build.txt
.venv/bin/python build.py
```

The app and the CAD add-on go into `release/` as separate archives. Keep both Windows ZIPs together when building Setup.

</details>

[MIT license](LICENSE) · [Third-party notices](THIRD_PARTY_NOTICES.md)
