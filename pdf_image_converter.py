"""Desktop interface for converting PDFs and images."""

import io
import os
import queue
import subprocess
import sys
import threading
import tkinter as tk
from functools import partial
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

from PIL import Image
from tkinterdnd2 import COPY, DND_FILES, REFUSE_DROP, TkinterDnD

from appearance import set_window_icon, theme_switch
from cad_conversion import (
    CAD_EXTENSIONS,
    CAD_OUTPUT_SUFFIXES,
    PAPER_SIZES_MM,
    convert_drawings,
    find_dwg2dxf,
    find_librecad,
    load_dxf_library,
)
from converter_settings import ImageSettings, load_settings, save_settings, settings_directory
from conversions import (
    IMAGE_EXTENSIONS,
    MAX_DPI,
    MIN_DPI,
    PDF_EXTENSIONS,
    ConversionResult,
    merge_images,
    natural_order,
    render_pdfs,
    separate_image_pdfs,
)


PDF_TO_IMAGES = "PDF to images"
IMAGES_TO_PDF = "Images to PDF"
CAD_EXPORT = "CAD export"
SINGLE_PDF = "Single PDF"
SEPARATE_PDFS = "One PDF per image"
SETTINGS_FILES = {
    PDF_TO_IMAGES: "pdf-to-images.json",
    IMAGES_TO_PDF: "images-to-pdf.json",
    CAD_EXPORT: "cad-export.json",
}


class ConverterTab(ttk.Frame):
    def __init__(self, parent, mode, set_busy, config_dir):
        super().__init__(parent, padding=(12, 10, 12, 6))
        self.mode = mode
        self.set_busy = set_busy
        self.settings_path = config_dir / SETTINGS_FILES[mode]
        self.formats = tuple(CAD_OUTPUT_SUFFIXES) if mode == CAD_EXPORT else ("PNG", "JPEG")
        self.extensions = {PDF_TO_IMAGES: PDF_EXTENSIONS, IMAGES_TO_PDF: IMAGE_EXTENSIONS, CAD_EXPORT: CAD_EXTENSIONS}[mode]
        self.files = {}
        self.output_parent = None
        self.output_label = tk.StringVar(value="Same folder as first input")
        self.status = tk.StringVar()
        self.footer = None
        self.result = None
        self.running = False
        self.events = queue.Queue()

        self.rowconfigure(1, weight=1)
        self.columnconfigure(0, weight=1)
        self._build_file_list()
        self._build_options()
        self._refresh_controls()

    def _build_file_list(self):
        toolbar = ttk.Frame(self)
        toolbar.grid(row=0, column=0, sticky="ew", pady=(0, 8))
        self.add_files = ttk.Button(toolbar, text="Add files…", command=self._choose_files)
        self.add_folder = ttk.Button(toolbar, text="Add folder…", command=self._choose_folder)
        self.remove_files = ttk.Button(toolbar, text="Remove", command=self._remove_selected)
        self.input_controls = [self.add_files, self.add_folder, self.remove_files]
        if self.mode == IMAGES_TO_PDF:
            self.move_up = ttk.Button(toolbar, text="Move up", command=lambda: self._move_selected(-1))
            self.move_down = ttk.Button(toolbar, text="Move down", command=lambda: self._move_selected(1))
            self.input_controls.extend((self.move_up, self.move_down))
        for button in self.input_controls:
            button.pack(side="left", padx=(0, 6))
        ttk.Label(toolbar, textvariable=self.status, width=1, anchor="e").pack(
            side="right", fill="x", expand=True, padx=(6, 0)
        )

        table = ttk.Frame(self)
        table.grid(row=1, column=0, sticky="nsew")
        self.file_list = ttk.Treeview(table, columns=("name", "folder"), show="headings")
        self.file_list.heading("name", text="File", anchor="w")
        self.file_list.heading("folder", text="Folder", anchor="w")
        self.file_list.column("name", width=220, minwidth=130)
        self.file_list.column("folder", width=440, minwidth=160)
        self.file_list.bind("<<TreeviewSelect>>", lambda _event: self._refresh_controls())
        self.file_list.bind("<Delete>", lambda _event: self._remove_selected())
        self.file_list.drop_target_register(DND_FILES)
        self.file_list.dnd_bind("<<DropEnter>>", lambda _event: REFUSE_DROP if self.running else COPY)
        self.file_list.dnd_bind("<<Drop>>", self._drop_files)
        scrollbar = ttk.Scrollbar(table, orient="vertical", command=self.file_list.yview)
        self.file_list.configure(yscrollcommand=scrollbar.set)
        scrollbar.pack(side="right", fill="y")
        self.file_list.pack(side="left", fill="both", expand=True)

    def _build_options(self):
        self.settings = ttk.LabelFrame(self, text="Conversion settings", padding=(10, 6))
        self.settings.grid(row=2, column=0, sticky="nsew", pady=(8, 4))
        self.settings_controls = []
        self.settings.columnconfigure(1, weight=1)
        self.image_options = ttk.Frame(self.settings)
        self.image_options.grid(row=0, column=0, columnspan=3, sticky="w")
        self._build_image_options(self.image_options)
        if self.mode == CAD_EXPORT:
            self._build_drawing_options(self.settings)

    def _build_image_options(self, settings):
        saved = load_settings(self.settings_path, formats=self.formats)
        self.image_format = tk.StringVar(value=saved.image_format)
        self.dpi = tk.StringVar(value=str(saved.dpi))
        self.quality = tk.StringVar(value=str(saved.quality))

        column = 0
        if self.mode != IMAGES_TO_PDF:
            ttk.Label(settings, text="Format").grid(row=0, column=column, sticky="w", padx=(0, 5))
            self.format_box = ttk.Combobox(settings, textvariable=self.image_format, values=self.formats, width=7)
            self.format_box.grid(row=0, column=column + 1, sticky="ew", padx=(0, 16))
            self.format_box.bind("<<ComboboxSelected>>", lambda _event: self._refresh_controls())
        else:
            self.image_output = tk.StringVar(value=SINGLE_PDF)
            ttk.Label(settings, text="Output").grid(row=0, column=column, sticky="w", padx=(0, 5))
            self.output_box = ttk.Combobox(
                settings, textvariable=self.image_output, values=(SINGLE_PDF, SEPARATE_PDFS), width=18
            )
            self.output_box.grid(row=0, column=column + 1, sticky="ew", padx=(0, 16))
            self.output_box.bind("<<ComboboxSelected>>", lambda _event: self._refresh_controls())
        column += 2

        dpi_label = "Page DPI" if self.mode == IMAGES_TO_PDF else "Render DPI"
        ttk.Label(settings, text=dpi_label).grid(row=0, column=column, sticky="w", padx=(0, 5))
        self.dpi_box = ttk.Spinbox(settings, from_=MIN_DPI, to=MAX_DPI, textvariable=self.dpi, width=6)
        self.dpi_box.grid(row=0, column=column + 1, padx=(0, 18))
        ttk.Label(settings, text="JPEG quality").grid(row=0, column=column + 2, padx=(0, 5))
        self.quality_box = ttk.Spinbox(settings, from_=1, to=100, textvariable=self.quality, width=6)
        self.quality_box.grid(row=0, column=column + 3)

        if self.mode != CAD_EXPORT:
            self.settings_hint = tk.StringVar()
            ttk.Label(settings, textvariable=self.settings_hint).grid(
                row=1, column=0, columnspan=column + 4, sticky="w", pady=(6, 0)
            )

    def _build_drawing_options(self, settings):
        self.paper = tk.StringVar(value="A4")
        self.orientation = tk.StringVar(value="Landscape")
        self.librecad = find_librecad()
        self.librecad_label = tk.StringVar(value=str(self.librecad) if self.librecad else "LibreCAD not found")

        paper_options = ttk.Frame(settings)
        paper_options.grid(row=1, column=0, columnspan=3, sticky="w", pady=(6, 0))
        ttk.Label(paper_options, text="Paper").pack(side="left", padx=(0, 6))
        paper = ttk.Combobox(paper_options, textvariable=self.paper, values=list(PAPER_SIZES_MM), state="readonly", width=8)
        paper.pack(side="left", padx=(0, 16))
        ttk.Label(paper_options, text="Orientation").pack(side="left", padx=(0, 6))
        orientation = ttk.Combobox(
            paper_options, textvariable=self.orientation, values=("Landscape", "Portrait"), state="readonly", width=12
        )
        orientation.pack(side="left")
        ttk.Label(paper_options, text="Fit to page · 10 mm margins").pack(side="left", padx=(12, 0))

        ttk.Label(settings, text="LibreCAD").grid(row=2, column=0, sticky="w", padx=(0, 8), pady=(6, 0))
        ttk.Entry(settings, textvariable=self.librecad_label, state="readonly").grid(row=2, column=1, sticky="ew", pady=(6, 0))
        browse = ttk.Button(settings, text="Browse…", command=self._choose_librecad)
        browse.grid(row=2, column=2, padx=(8, 0), pady=(6, 0))
        self.settings_controls.extend((paper, orientation, browse))

    def _refresh_controls(self):
        selected = self.file_list.selection()
        for control in self.input_controls + self.settings_controls:
            control.state(["disabled" if self.running else "!disabled"])
        self.remove_files.state(["!disabled" if selected and not self.running else "disabled"])
        if self.mode == IMAGES_TO_PDF:
            can_reorder = self.image_output.get() == SINGLE_PDF and not self.running
            index = self.file_list.index(selected[0]) if can_reorder and len(selected) == 1 else -1
            self.move_up.state(["!disabled" if index > 0 else "disabled"])
            self.move_down.state(["!disabled" if 0 <= index < len(self.files) - 1 else "disabled"])

        image_format = self.image_format.get()
        uses_jpeg = self.mode == IMAGES_TO_PDF or image_format == "JPEG"
        self.dpi_box.state(["!disabled" if image_format != "PDF" and not self.running else "disabled"])
        self.quality_box.state(["!disabled" if uses_jpeg and not self.running else "disabled"])
        if self.mode == IMAGES_TO_PDF:
            self.output_box.configure(state="disabled" if self.running else "readonly")
            self.settings_hint.set("Page DPI sets the printed page size. JPEG quality controls file size.")
        else:
            self.format_box.configure(state="disabled" if self.running else "readonly")

        if self.mode == PDF_TO_IMAGES:
            self.settings_hint.set(
                "Higher quality makes larger JPEG files." if uses_jpeg else "PNG uses lossless compression."
            )

        if self.footer is not None and self.footer.panel is self:
            self.footer.refresh()
        if not self.running and self.result is None:
            count = len(self.files)
            self.status.set(f"{count} {'file' if count == 1 else 'files'} queued" if count else "")

    def _choose_files(self):
        filetypes = {
            PDF_TO_IMAGES: ("PDF files", "*.pdf"),
            IMAGES_TO_PDF: ("Images", ("*.jpg", "*.jpeg", "*.png")),
            CAD_EXPORT: ("CAD drawings", ("*.dwg", "*.dxf")),
        }
        names = filedialog.askopenfilenames(parent=self, title="Add files", filetypes=[filetypes[self.mode], ("All files", "*")])
        if names:
            self._add_paths(map(Path, names))

    def _choose_folder(self):
        name = filedialog.askdirectory(parent=self, title="Add files from a folder", mustexist=True)
        if name:
            try:
                self._add_paths(Path(name).iterdir())
            except OSError as error:
                messagebox.showerror("Could not read the folder", str(error), parent=self)

    def _add_paths(self, paths):
        matches = sorted((p for p in paths if p.suffix.lower() in self.extensions and p.is_file()), key=natural_order)
        if not matches:
            messagebox.showinfo("No matching files", "The selection contains no supported files.", parent=self)
            return False
        for path in matches:
            key = str(path.resolve())
            if key not in self.files:
                self.files[key] = path
                self.file_list.insert("", "end", iid=key, values=(path.name, str(path.parent)))
        self._refresh_controls()
        return True

    def _drop_files(self, event):
        if self.running:
            return REFUSE_DROP
        try:
            candidates = []
            for name in self.tk.splitlist(event.data):
                path = Path(name)
                candidates.extend(path.iterdir() if path.is_dir() else (path,))
            return COPY if self._add_paths(candidates) else REFUSE_DROP
        except (OSError, tk.TclError) as error:
            messagebox.showerror("Could not add dropped files", str(error), parent=self)
            return REFUSE_DROP

    def _remove_selected(self):
        if self.running:
            return
        for key in self.file_list.selection():
            del self.files[key]
            self.file_list.delete(key)
        self._refresh_controls()

    def _move_selected(self, direction):
        (key,) = self.file_list.selection()
        self.file_list.move(key, "", self.file_list.index(key) + direction)
        self.file_list.see(key)
        self._refresh_controls()

    def _choose_output(self):
        folder = filedialog.askdirectory(parent=self, title="Choose where to save conversion folders", mustexist=True)
        if folder:
            self.output_parent = Path(folder)
            self.output_label.set(folder)
            self._refresh_controls()

    def _choose_librecad(self):
        filetypes = [("Programs", "*.exe"), ("All files", "*")] if sys.platform == "win32" else [("All files", "*")]
        options = {"initialdir": str(self.librecad.parent)} if self.librecad else {}
        path = filedialog.askopenfilename(parent=self, title="Select LibreCAD executable", filetypes=filetypes, **options)
        if path:
            self.librecad = Path(path).resolve()
            self.librecad_label.set(str(self.librecad))

    def _reset_output(self):
        self.output_parent = None
        self.output_label.set("Same folder as first input")
        self._refresh_controls()

    def _start(self):
        files = [self.files[key] for key in self.file_list.get_children()]
        parent = self.output_parent or files[0].parent
        try:
            job = self._conversion_job(files, parent)
        except ValueError as error:
            messagebox.showerror("Cannot start conversion", str(error), parent=self)
            return
        self.running = True
        self.result = None
        self.set_busy(self, True)
        self._refresh_controls()
        self.status.set("Starting conversion…")
        self.footer.progress.configure(mode="indeterminate")
        self.footer.progress.start(12)
        threading.Thread(target=self._convert, args=(job,)).start()
        self.after(80, self._poll)

    def _conversion_job(self, files, parent):
        image_format = self.image_format.get()
        saved = load_settings(self.settings_path, formats=self.formats)
        dpi, quality = saved.dpi, saved.quality
        if image_format != "PDF":
            try:
                dpi = int(self.dpi.get())
                if not MIN_DPI <= dpi <= MAX_DPI:
                    raise ValueError
            except ValueError:
                raise ValueError(f"DPI must be a whole number from {MIN_DPI} to {MAX_DPI}.") from None

        if self.mode == IMAGES_TO_PDF or image_format == "JPEG":
            try:
                quality = int(self.quality.get())
                if not 1 <= quality <= 100:
                    raise ValueError
            except ValueError:
                raise ValueError("JPEG quality must be a whole number from 1 to 100.") from None

        settings = ImageSettings(dpi, quality, image_format)
        if self.mode == CAD_EXPORT:
            job = self._drawing_job(files, parent, settings)
        elif self.mode == PDF_TO_IMAGES:
            job = partial(render_pdfs, files, parent, dpi, image_format, quality)
        else:
            convert_images = merge_images if self.image_output.get() == SINGLE_PDF else separate_image_pdfs
            job = partial(convert_images, files, parent, dpi, quality)

        try:
            save_settings(self.settings_path, settings)
        except OSError as error:
            messagebox.showwarning("Settings could not be saved", str(error), parent=self)
        return job

    def _drawing_job(self, files, parent, settings):
        if not self.librecad or not self.librecad.is_file():
            raise ValueError("Select the installed LibreCAD executable using Browse.")
        dwg2dxf = None
        if any(source.suffix.lower() == ".dwg" for source in files):
            dwg2dxf = find_dwg2dxf()
            if dwg2dxf is None:
                instructions = "Add LibreDWG’s dwg2dxf program to PATH."
                if sys.platform == "win32" and getattr(sys, "frozen", False):
                    instructions += " You can also extract the LibreDWG Windows tools into a libredwg folder beside the app."
                raise ValueError(instructions)
        return partial(
            convert_drawings, files, parent, self.paper.get(), self.orientation.get(), self.librecad, dwg2dxf,
            output_format=settings.image_format, dpi=settings.dpi, quality=settings.quality,
        )

    def _convert(self, job):
        try:
            self.events.put(job(self.events.put))
        except Exception as error:
            self.events.put(error)

    def _poll(self):
        try:
            while True:
                event = self.events.get_nowait()
                if isinstance(event, str):
                    self.status.set(event)
                else:
                    self._finish(event)
                    return
        except queue.Empty:
            self.after(80, self._poll)

    def _finish(self, event):
        self.running = False
        self.set_busy(self, False)
        self.footer.progress.stop()
        self.footer.progress.configure(mode="determinate", value=0)
        if isinstance(event, ConversionResult):
            self.result = event
            written = event.files_written
            if written:
                self.footer.progress.configure(value=100)
            outputs_images = self.mode != IMAGES_TO_PDF and self.image_format.get() != "PDF"
            singular = "image" if outputs_images else "PDF"
            label = singular if written == 1 else f"{singular}s"
            status = f"Created {written} {label}." if written else "No output files were created."
            if event.errors:
                failures = len(event.errors)
                status += f" {failures} {'error' if failures == 1 else 'errors'}."
            self.status.set(status)
            self._refresh_controls()
        else:
            self._refresh_controls()
            self.status.set("Conversion failed.")
            messagebox.showerror("Conversion failed", str(event), parent=self)

    def _open_output(self):
        try:
            folder = str(self.result.folder)
            if sys.platform == "win32":
                os.startfile(folder)
            else:
                subprocess.Popen(["open" if sys.platform == "darwin" else "xdg-open", folder])
        except OSError as error:
            messagebox.showerror("Could not open the folder", f"{folder}\n\n{error}", parent=self)

    def _show_errors(self):
        dialog = tk.Toplevel(self)
        dialog.title("Conversion errors")
        dialog.transient(self.winfo_toplevel())
        dialog.geometry("650x300")
        body = ttk.Frame(dialog, padding=12)
        body.pack(fill="both", expand=True)
        ttk.Button(body, text="Close", command=dialog.destroy).pack(side="bottom", anchor="e", pady=(8, 0))
        scrollbar = ttk.Scrollbar(body, orient="vertical")
        details = tk.Text(body, wrap="word", yscrollcommand=scrollbar.set, padx=8, pady=8)
        scrollbar.configure(command=details.yview)
        scrollbar.pack(side="right", fill="y")
        details.pack(fill="both", expand=True)
        details.insert("1.0", "\n\n".join(self.result.errors))
        details.configure(state="disabled")


class ConversionFooter(ttk.Frame):
    """Keep the destination and actions mapped while the notebook changes pages."""

    def __init__(self, parent, close_window):
        super().__init__(parent, padding=(18, 10, 18, 0))
        self.panel = None
        self.columnconfigure(1, weight=1)
        ttk.Label(self, text="Save under").grid(row=0, column=0, padx=(0, 8))
        self.destination = ttk.Entry(self, state="readonly")
        self.destination.grid(row=0, column=1, sticky="ew")
        self.browse = ttk.Button(self, text="Browse…", command=lambda: self.panel._choose_output())
        self.browse.grid(row=0, column=2, padx=(8, 0))
        self.reset_output = ttk.Button(self, text="Use input folder", command=lambda: self.panel._reset_output())
        self.reset_output.grid(row=0, column=3, padx=(6, 0))

        actions = ttk.Frame(self)
        actions.grid(row=1, column=0, columnspan=4, sticky="ew", pady=(8, 0))
        actions.columnconfigure(0, weight=1)
        self.progress = ttk.Progressbar(actions)
        self.progress.grid(row=0, column=0, sticky="ew", padx=(0, 10))
        self.show_errors = ttk.Button(actions, text="View errors", command=lambda: self.panel._show_errors())
        self.open_output = ttk.Button(actions, text="Open output folder", command=lambda: self.panel._open_output())
        self.convert = ttk.Button(actions, text="Convert", command=lambda: self.panel._start())
        self.close = ttk.Button(actions, text="Close", command=close_window)
        for column, button in enumerate((self.show_errors, self.open_output, self.convert, self.close), start=1):
            button.grid(row=0, column=column, padx=(0 if column == 1 else 6, 0))

    def show(self, panel):
        if self.panel is panel:
            return
        self.panel = panel
        self.destination.configure(textvariable=panel.output_label)
        self.progress.configure(value=100 if panel.result and panel.result.files_written else 0)
        self.refresh()

    def refresh(self):
        panel = self.panel
        self.browse.state(["disabled" if panel.running else "!disabled"])
        self.reset_output.state(["!disabled" if panel.output_parent and not panel.running else "disabled"])
        self.convert.state(["!disabled" if panel.files and not panel.running else "disabled"])
        self.open_output.state(["!disabled" if panel.result else "disabled"])
        self.show_errors.state(["!disabled" if panel.result and panel.result.errors else "disabled"])


def create_window(config_dir=None):
    root = TkinterDnD.Tk()
    config_dir = settings_directory() if config_dir is None else config_dir
    root.title("PDF Utils")
    root.geometry("800x540")
    root.minsize(680, 460)
    content = ttk.Frame(root, padding=16)
    content.pack(fill="both", expand=True)
    header = ttk.Frame(content)
    header.pack(fill="x", pady=(0, 10))
    ttk.Label(header, text="PDF Utils", font=("TkDefaultFont", 18, "bold")).pack(side="left")
    mascot_path = Path(__file__).with_name("assets") / "studious-capybara.png"
    with Image.open(mascot_path) as source, io.BytesIO() as thumbnail:
        mascot = source.convert("RGBA")
        if source.mode == "RGB":
            # Voo's original artwork uses black as the background color.
            mask = source.convert("L").point(lambda value: min(255, value * 7))
            mascot.putalpha(mask)
        mascot.thumbnail((64, 64), Image.Resampling.LANCZOS)
        mascot.save(thumbnail, format="PNG")
        root.mascot = tk.PhotoImage(data=thumbnail.getvalue(), master=root)
    ttk.Label(header, image=root.mascot).pack(side="right")
    set_window_icon(root)
    root.theme_switch = theme_switch(header, config_dir / "theme.json")
    root.theme_switch.pack(side="right", padx=(0, 12))
    tabs = ttk.Notebook(content)
    tabs.pack(fill="both", expand=True)

    def set_busy(active, busy):
        for tab in tabs.tabs():
            if tab != str(active):
                tabs.tab(tab, state="disabled" if busy else "normal")

    def close_window():
        if any(panel.running for panel in panels):
            messagebox.showinfo("Conversion in progress", "Let the current conversion finish before closing.", parent=root)
        else:
            root.destroy()

    footer = ConversionFooter(content, close_window)
    footer.pack(side="bottom", fill="x", before=tabs)
    panels = [
        ConverterTab(tabs, mode, set_busy, config_dir)
        for mode in (PDF_TO_IMAGES, IMAGES_TO_PDF, CAD_EXPORT)
    ]
    for panel in panels:
        panel.footer = footer
        tabs.add(panel, text=panel.mode, padding=4)
    footer.show(panels[0])
    tabs.bind("<<NotebookTabChanged>>", lambda event: footer.show(tabs.nametowidget(tabs.select())))
    root.update_idletasks()
    settings_height = max(panel.settings.winfo_reqheight() for panel in panels)
    # Match the first two label/field pairs using the current font and display scale.
    widths = [max(panel.image_options.grid_bbox(col, 0)[2] for panel in panels) for col in range(3)]
    for panel in panels:
        panel.rowconfigure(2, minsize=settings_height + 12)
        for col, width in enumerate(widths):
            panel.image_options.columnconfigure(col, minsize=width)

    root.protocol("WM_DELETE_WINDOW", close_window)
    return root


if __name__ == "__main__":
    app = create_window()
    if sys.argv[1:] == ["--check-startup"]:
        app.withdraw()
        load_dxf_library()
        app.update_idletasks()
        app.destroy()
    else:
        app.mainloop()
