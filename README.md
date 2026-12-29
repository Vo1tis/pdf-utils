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

## Images to PDF

**From DPI** keeps the original sizing rule. Pick **A4** or **Letter** to fit each image to a sheet without cropping or stretching. Wide images get landscape pages. PDF Utils keeps the full pixel dimensions and centers the image, leaving white space if needed. JPEG quality still controls compression.

## PDF to images

Leave **All pages** selected to export everything, or choose **Pages** and enter a list like `1-3, 7`. The selection applies to every PDF. Page 7 keeps its original number in the filename. If a file is too short, the app lists it under **View errors** and continues with the rest.

## Compress PDF

Leave **Target** blank for balanced compression. For an upload limit of 5 MB per file, enter `5` and keep **Each PDF** selected. A 4 MB PDF stays unchanged even if the whole list adds up to 30 MB. Choose **All PDFs together** only when the entire list shares one limit.

Click **Analyze** to review sizes and zoom in on the previews. If the combined target is too small, **Keep more detail** can group whole files into numbered folders. **Send together** appears when stronger compression gets everything under the limit in one folder. Stronger compression may reduce image resolution. You can turn off the extra comparison to save time.

PDF Utils saves separate copies. Targets count PDF bytes (1 MB = 1,000,000 bytes), before email encoding. Check any files marked over target.

## Office to PDF

Open **Add-ons → Office to PDF**. Click **Enable** if you already have LibreOffice. Otherwise, click **Set up…**. PDF Utils shows the download size and asks before getting a private copy. Microsoft Office alone can’t run the converter.

Windows x64 and Linux x64 can download LibreOffice directly. Allow about 2.5 GB of free space. On a minimal Linux system, Setup lists any missing desktop libraries first. You can also install [LibreOffice](https://www.libreoffice.org/download/download-libreoffice/) normally, then click **Check again**.

Add files or a folder and click **Convert**. Each document gets its own PDF. You can mix Word (.doc, .docx), Excel (.xls, .xlsx), PowerPoint (.ppt, .pptx) and OpenDocument (.odt, .ods, .odp) files in the same list.

For spreadsheets, set the print areas and page breaks in the workbook first. Check the exported pages before sharing, especially if you use custom fonts. Fonts and layouts can differ between Microsoft Office and LibreOffice.

## Organize PDF

The Pages column counts your PDFs while you work. Locked files are listed separately in the total. Use **Move up** and **Move down** to set file order. Double-click a PDF to edit it. Ctrl-click or Shift-click rows, then **Keep selected** to keep just those pages in their current order. You can also enter original page numbers like `4, 1-3`, click **Apply range**, then **Done**.

- **Merge into one PDF** combines the edited files in list order. Under **More options**, you can add the source filename to each page. Check the bottom margin first, since the footer can cover existing content.
- **One PDF per file** saves your edits separately.
- **Split each PDF** starts a new file every N pages. Choose 1 to get a PDF per page.

Click **Save PDFs**. Your originals stay intact. The new files are unprotected, so use **PDF passwords** if you want to lock them. Opening a protected PDF for editing and exporting it can each ask for its password.

## PDF passwords

Drop PDFs into **PDF passwords**. Choose **Add password** and click **Protect** to set one password for the batch. Choose **Remove password** and click **Unlock** to enter each file’s current password. Both options save copies. Keep your originals, especially if a PDF is signed.

**PDF to images** asks for a password only when it needs one. Check the filename and folder in the prompt. You can try again, skip a file or cancel the rest of the batch. Completed files stay in the output folder. PDF Utils doesn’t save passwords in its settings. Exported images and unlocked copies can be opened without a password.

## Setup

- **Portable Windows ZIP:** Extract it and open `PDF-Utils.exe`. If Windows asks for a runtime, install the [Visual C++ x64 Redistributable](https://learn.microsoft.com/en-us/cpp/windows/latest-supported-vc-redist/). The installer takes care of this for you.
- **Ubuntu 24.04:** If the app is missing system libraries, run `sudo apt install libtcl8.6 libtk8.6 libstdc++6 libxcursor1`.

## Add-ons

**Enable** shows a tool and **Disable** hides it while keeping its dependencies available. **Set up…** lists what you need first. The downloads starting with `Addon-CAD-` are for automatic setup. Download the Windows installer, Windows portable ZIP or Linux archive to run PDF Utils.

You can set up two add-ons at once and keep working on your PDFs. Each one has its own progress bar and Cancel button at the top of the window. Open Add-ons again to start the second one.

Windows Setup has separate, unchecked boxes for CAD, Office and OCR. Office and OCR finish setup in the app on first launch. Portable and Linux users can open **Add-ons** at any time.

When removing the Windows app, you can separately choose whether to remove its recorded private tools. Tools you already had, files you changed and shared system runtimes stay in place. Earlier versions didn’t record every download, so their untracked files can remain.

## Searchable PDF (Experimental)

OCR can misread faint or small print. Check names and numbers against the original scan.

Open **Add-ons → Searchable PDF (Experimental) → Set up…**. Select English, modern Greek or both. Add orientation data if you want to turn scans upright. On Linux, PDF Utils looks for Tesseract 5 and guides you to your distribution’s package manager if it’s missing. On Windows x64, it can unpack a private engine. Once set up, recognition runs locally and offline.

Add your scanned PDFs and choose **Make searchable**. Each input gets a new searchable copy. Pages with existing text are skipped unless you choose the short header/footer option. Use **Review pages** to check uncertain results. Proofread small or faint text, especially names and numbers. Use plain scans without forms, signatures or password protection. Cancel keeps completed copies and removes the unfinished one.

## Optional CAD export

**Portable Windows and Linux:** Open **Add-ons**, find **CAD export** and click **Set up...**. PDF Utils lists the missing tools and the download size. Click **Download and install** to allow the download. The CAD tab appears when setup finishes.

PDF Utils uses LibreCAD to plot drawings and LibreDWG to read DWG files. It looks for them first and keeps any new copies in `cad-tools` beside the app, or in your user settings folder if the app folder is read-only. You can convert offline afterwards. If you choose LibreCAD with **Browse**, PDF Utils remembers the location and looks for another copy if the file disappears.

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
