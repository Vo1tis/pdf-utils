"""Desktop interface for converting PDFs and images."""

import io
from contextlib import closing
import pypdfium2 as pdfium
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

from page_editor import PageEditor
from pdf_compression import Proposal, compress_pdfs, size_label, target_bytes
from compression_review import CompressionReview
from pdf_organizer import organize_pdfs
from addon_dialog import show_addons
from office_conversion import OFFICE_TYPES, convert_office, find_office, is_office_document
from converter_settings import office_enabled
from appearance import set_window_icon, theme_switch
from cad_conversion import (
    CAD_EXTENSIONS,
    CAD_OUTPUT_SUFFIXES,
    PAPER_SIZES_MM,
    convert_drawings,
    find_dwg2dxf,
    find_librecad,
    cad_available,
)
from converter_settings import ImageSettings, load_settings, save_librecad, save_settings, settings_directory
from password_dialog import PasswordDialog, PasswordRequest, answer_request
from conversions import (
    IMAGE_EXTENSIONS,
    SHEET_SIZES,
    _open_pdf,
    SkipFile,
    MAX_DPI,
    MIN_DPI,
    PDF_EXTENSIONS,
    ConversionResult,
    CancelBatch,
    change_pdf_passwords,
    merge_images,
    natural_order,
    render_pdfs,
    separate_image_pdfs,
)


PDF_TO_IMAGES = "PDF to images"
IMAGES_TO_PDF = "Images to PDF"
CAD_EXPORT = "CAD export"
OFFICE = "Office to PDF"
ORGANIZE_PDF = "Organize PDF"
COMPRESS = "Compress PDF"
MERGE_PDFS = "Merge into one PDF"
EDIT_COPIES = "One PDF per file"
SPLIT_PDFS = "Split each PDF"
PDF_PASSWORDS = "PDF passwords"
ADD_PASSWORD = "Add password"
REMOVE_PASSWORD = "Remove password"
SINGLE_PDF = "Single PDF"
SIZE_FROM_DPI = "From DPI"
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
        self.settings_path = config_dir / SETTINGS_FILES[mode] if mode in SETTINGS_FILES else None
        self.formats = tuple(CAD_OUTPUT_SUFFIXES) if mode == CAD_EXPORT else ("PNG", "JPEG")
        self.extensions = {PDF_TO_IMAGES: PDF_EXTENSIONS, IMAGES_TO_PDF: IMAGE_EXTENSIONS,
                           OFFICE: OFFICE_TYPES, CAD_EXPORT: CAD_EXTENSIONS, PDF_PASSWORDS: PDF_EXTENSIONS, ORGANIZE_PDF: PDF_EXTENSIONS,
                           COMPRESS: PDF_EXTENSIONS}[mode]
        self.files = {}
        self.page_plans = {}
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
        if self.mode in (IMAGES_TO_PDF, ORGANIZE_PDF):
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
        if self.mode == ORGANIZE_PDF:
            self.file_list.configure(columns=("name", "pages", "folder"))
        self.file_list.heading("name", text="File", anchor="w")
        self.file_list.heading("folder", text="Folder", anchor="w")
        self.file_list.column("name", width=220, minwidth=130)
        self.file_list.column("folder", width=440, minwidth=160)
        if self.mode == ORGANIZE_PDF:
            self.file_list.heading("pages", text="Pages", anchor="w")
            self.file_list.column("name", width=190)
            self.file_list.column("pages", width=168, minwidth=115)
            self.file_list.column("folder", width=330)
            self.file_list.bind("<Double-1>", lambda event: self._edit_pages() if self.file_list.identify_row(event.y) else None)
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
        if self.mode == ORGANIZE_PDF:
            self._build_organizer(self.image_options)
            return
        if self.mode == PDF_PASSWORDS:
            self._build_password_options(self.image_options)
            return
        if self.mode == COMPRESS:
            self.settings.configure(text="Compression")
            self.target_mb = tk.StringVar()
            self.scope = tk.StringVar(value="Each PDF")
            self.try_stronger = tk.BooleanVar(value=True)
            self.stop_analysis = threading.Event()
            row = self.image_options
            ttk.Label(row, text="Target (optional)").grid(row=0, column=0, sticky="w")
            target = ttk.Entry(row, textvariable=self.target_mb, width=8)
            target.grid(row=0, column=1, padx=(8, 4))
            ttk.Label(row, text="MB").grid(row=0, column=2)
            self.scope_box = ttk.Combobox(row, textvariable=self.scope, width=17, state="readonly",
                                          values=("Each PDF", "All PDFs together"))
            self.scope_box.grid(row=0, column=3, padx=(8, 14))
            self.stronger_box = ttk.Checkbutton(row, text="Compare stronger if needed", variable=self.try_stronger)
            self.stronger_box.grid(row=0, column=4)
            self.settings_controls.extend((target, self.stronger_box))
            self.budget_hint = tk.StringVar()
            ttk.Label(row, textvariable=self.budget_hint).grid(row=1, column=0, columnspan=5, sticky="w", pady=(6, 0))
            self.target_mb.trace_add("write", self._compression_hint)
            self.scope.trace_add("write", self._compression_hint)
            return
        if self.mode == OFFICE:
            self.settings.configure(text="Office to PDF")
            ttk.Label(self.image_options, text="Save one PDF per Word, Excel, PowerPoint or OpenDocument file.").grid(sticky="w")
            ttk.Label(self.image_options, text="For Excel, set the print area first. Check page breaks before sharing.").grid(
                sticky="w", pady=(6, 0))
            return
        self._build_image_options(self.image_options)
        if self.mode == CAD_EXPORT:
            self._build_drawing_options(self.settings)

    def _build_organizer(self, options):
        self.settings.configure(text="Organize PDF")
        self.pdf_output = tk.StringVar(value=MERGE_PDFS)
        self.split_count = tk.StringVar(value="1")
        ttk.Label(options, text="Output").grid(row=0, column=0, padx=(0, 6))
        self.pdf_output_box = ttk.Combobox(options, textvariable=self.pdf_output, width=20, state="readonly",
                                           values=(MERGE_PDFS, EDIT_COPIES, SPLIT_PDFS))
        self.pdf_output_box.grid(row=0, column=1, padx=(0, 16))
        self.pdf_output_box.bind("<<ComboboxSelected>>", lambda _: self._refresh_controls())
        self.split_options = ttk.Frame(options)
        self.split_options.grid(row=0, column=2, sticky="w")
        ttk.Label(self.split_options, text="Every").pack(side="left")
        self.split_box = ttk.Spinbox(self.split_options, width=5, from_=1, to=99999, textvariable=self.split_count)
        self.split_box.pack(side="left", padx=5)
        ttk.Label(self.split_options, text="pages").pack(side="left")
        self.edit_pages = ttk.Button(options, text="Edit pages…", command=self._edit_pages)
        self.edit_pages.grid(row=0, column=3, padx=(12, 0))
        self.settings_controls.extend((self.pdf_output_box, self.split_box, self.edit_pages))
        self.settings_hint = tk.StringVar()
        ttk.Label(options, textvariable=self.settings_hint).grid(row=1, column=0, columnspan=4, sticky="w", pady=(8, 0))
        ttk.Label(options, text="Exports new copies without passwords. Your original files stay intact.").grid(
            row=2, column=0, columnspan=4, sticky="w", pady=(5, 0))

    def _edit_pages(self):
        selected = self.file_list.selection()
        if self.running or len(selected) != 1:
            return
        key = selected[0]
        source = self.files[key]

        def prompt(path, index, total, retry):
            request = PasswordRequest(path, index, total, retry)
            answer_request(self, request)
            response = request.reply.get()
            if isinstance(response, CancelBatch):
                raise response
            return response

        try:
            index = self.file_list.index(key) + 1
            with closing(_open_pdf(source, index, len(self.files), prompt, pdfium.PdfDocument)) as document:
                document.init_forms()
                plan = PageEditor(self, source, document, self.page_plans.get(source)).result
        except (SkipFile, CancelBatch):
            return
        except Exception as error:
            messagebox.showerror("Could not edit pages", f"{source}\n{error}", parent=self)
            return
        if plan:
            self.page_plans[source] = plan
            summary = f"{len(plan.pages)} of {plan.count}"
            if any(item.rotation for item in plan.pages):
                summary += " · rotated"
            if any(p.number > q.number for p, q in zip(plan.pages, plan.pages[1:])):
                summary += " · reordered"
            self.file_list.set(key, "pages", summary)
            self.result = None
            self._refresh_controls()

    def _build_password_options(self, settings):
        self.settings.configure(text="PDF passwords")
        self.password_action = tk.StringVar(value=ADD_PASSWORD)
        for column, action in enumerate((ADD_PASSWORD, REMOVE_PASSWORD)):
            button = ttk.Radiobutton(settings, text=action, variable=self.password_action, value=action,
                                     command=self._refresh_controls)
            button.grid(row=0, column=column, padx=(0, 18), sticky="w")
            self.settings_controls.append(button)
        self.settings_hint = tk.StringVar()
        ttk.Label(settings, textvariable=self.settings_hint).grid(row=1, column=0, columnspan=2, sticky="w", pady=(8, 0))
        ttk.Label(settings, text="Saves new copies and leaves your originals intact.").grid(
            row=2, column=0, columnspan=2, sticky="w", pady=(5, 0))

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

        if self.mode == PDF_TO_IMAGES:
            pages = ttk.Frame(settings)
            pages.grid(row=1, column=0, columnspan=6, sticky="w", pady=(6, 0))
            self.page_mode = tk.StringVar(value="All pages")
            self.page_range = tk.StringVar()
            for label in ("All pages", "Pages"):
                radio = ttk.Radiobutton(pages, text=label, variable=self.page_mode, value=label,
                                        command=self._refresh_controls)
                radio.pack(side="left", padx=(0, 6))
                self.settings_controls.append(radio)
            self.range_entry = ttk.Entry(pages, textvariable=self.page_range, width=19)
            self.range_entry.pack(side="left")
            ttk.Label(pages, text="e.g. 1-3, 7   (applies to each PDF)").pack(side="left", padx=(8, 0))
        elif self.mode == IMAGES_TO_PDF:
            layout = ttk.Frame(settings)
            layout.grid(row=1, column=0, columnspan=6, sticky="w", pady=(6, 0))
            ttk.Label(layout, text="Page size").pack(side="left", padx=(0, 5))
            self.page_size = tk.StringVar(value=SIZE_FROM_DPI)
            self.size_box = ttk.Combobox(layout, textvariable=self.page_size, width=11, state="readonly",
                                         values=(SIZE_FROM_DPI, *SHEET_SIZES))
            self.size_box.pack(side="left", padx=(0, 12))
            self.size_box.bind("<<ComboboxSelected>>", lambda _event: self._refresh_controls())
            self.settings_hint = tk.StringVar()
            ttk.Label(layout, textvariable=self.settings_hint).pack(side="left")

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
        if self.mode in (IMAGES_TO_PDF, ORGANIZE_PDF):
            can_reorder = not self.running and (self.mode == ORGANIZE_PDF or self.image_output.get() == SINGLE_PDF)
            index = self.file_list.index(selected[0]) if can_reorder and len(selected) == 1 else -1
            self.move_up.state(["!disabled" if index > 0 else "disabled"])
            self.move_down.state(["!disabled" if 0 <= index < len(self.files) - 1 else "disabled"])

        if self.mode == ORGANIZE_PDF:
            self.edit_pages.state(["!disabled" if len(selected) == 1 and not self.running else "disabled"])
            self.pdf_output_box.configure(state="disabled" if self.running else "readonly")
            if self.pdf_output.get() == SPLIT_PDFS:
                self.split_options.grid()
                self.settings_hint.set("Each file is split after editing. Set Every to 1 for one PDF per page.")
            else:
                self.split_options.grid_remove()
                self.settings_hint.set("Select a file to edit its pages. Use Move up and Move down to change file order.")
        elif self.mode == PDF_PASSWORDS:
            if self.password_action.get() == ADD_PASSWORD:
                self.settings_hint.set("Choose one new password for the selected PDFs when you start.")
            else:
                self.settings_hint.set("Enter each PDF’s current password when prompted.")
        elif self.mode == COMPRESS:
            self.scope_box.configure(state="disabled" if self.running else "readonly")
            self._compression_hint()
        elif self.mode != OFFICE:
            self._refresh_image_controls()

        if self.footer is not None and self.footer.panel is self:
            self.footer.refresh()
        if not self.running and self.result is None:
            count = len(self.files)
            self.status.set(f"{count} {'file' if count == 1 else 'files'} queued" if count else "")

    def _compression_hint(self, *_):
        target = self.target_mb.get().strip()
        self.stronger_box.state(["!disabled" if target and not self.running else "disabled"])
        if not target:
            hint = "No target. Try balanced compression on each PDF separately."
        elif self.scope.get() == "Each PDF":
            hint = f"Up to {target[:12]} MB per PDF. Files already within the limit stay unchanged."
        else:
            hint = f"Up to {target[:12]} MB for all files combined. Review batches if they don’t fit."
        self.budget_hint.set(hint)

    def _refresh_image_controls(self):
        image_format = self.image_format.get()
        uses_jpeg = self.mode == IMAGES_TO_PDF or image_format == "JPEG"
        fixed_size = self.mode == IMAGES_TO_PDF and self.page_size.get() != SIZE_FROM_DPI
        use_dpi = image_format != "PDF" and not fixed_size and not self.running
        self.dpi_box.state(["!disabled" if use_dpi else "disabled"])
        self.quality_box.state(["!disabled" if uses_jpeg and not self.running else "disabled"])
        if self.mode == IMAGES_TO_PDF:
            self.output_box.configure(state="disabled" if self.running else "readonly")
            self.size_box.configure(state="disabled" if self.running else "readonly")
            self.settings_hint.set("Fit without cropping. Keep all pixels." if fixed_size
                                   else "Page DPI sets the printed size of each image.")
        else:
            self.format_box.configure(state="disabled" if self.running else "readonly")

        if self.mode == PDF_TO_IMAGES:
            enabled = self.page_mode.get() == "Pages" and not self.running
            self.range_entry.state(["!disabled" if enabled else "disabled"])

    def _choose_files(self):
        filetypes = {
            PDF_TO_IMAGES: ("PDF files", "*.pdf"),
            PDF_PASSWORDS: ("PDF files", "*.pdf"),
            ORGANIZE_PDF: ("PDF files", "*.pdf"),
            COMPRESS: ("PDF files", "*.pdf"),
            IMAGES_TO_PDF: ("Images", ("*.jpg", "*.jpeg", "*.png")),
            OFFICE: ("Office documents", tuple("*" + ext for ext in sorted(OFFICE_TYPES))),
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
        supported = (p for p in paths if p.suffix.lower() in self.extensions and p.is_file())
        if self.mode == OFFICE:
            supported = filter(is_office_document, supported)
        matches = sorted(supported, key=natural_order)
        if not matches:
            messagebox.showinfo("No matching files", "The selection contains no supported files.", parent=self)
            return False
        for path in matches:
            key = str(path.resolve())
            if key not in self.files:
                self.files[key] = path
                values = (path.name, "All", str(path.parent)) if self.mode == ORGANIZE_PDF else (path.name, str(path.parent))
                self.file_list.insert("", "end", iid=key, values=values)
                if self.mode == ORGANIZE_PDF and not self.file_list.focus():
                    self.file_list.focus(key)
                    self.file_list.selection_set(key)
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
            self.page_plans.pop(self.files.pop(key), None)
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
            if not os.access(path, os.X_OK):
                messagebox.showerror("Cannot run LibreCAD", "Choose an executable file.", parent=self)
                return
            self.librecad = Path(path).absolute()
            self.librecad_label.set(str(self.librecad))
            try:
                save_librecad(self.librecad)
            except OSError as error:
                messagebox.showwarning("LibreCAD path could not be saved", str(error), parent=self)

    def _reset_output(self):
        self.output_parent = None
        self.output_label.set("Same folder as first input")
        self._refresh_controls()

    def _start(self):
        if self.running:
            if self.mode == COMPRESS:
                self.stop_analysis.set()
                self.status.set("Stopping analysis…")
            return
        files = [self.files[key] for key in self.file_list.get_children()]
        parent = self.output_parent or files[0].parent
        try:
            job = self._conversion_job(files, parent)
            if job is None:
                return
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
        if self.mode == COMPRESS:
            self.stop_analysis.clear()
            return partial(compress_pdfs, files, parent, target_bytes(self.target_mb.get()),
                           self.try_stronger.get(), self.stop_analysis, per_file=self.scope.get() == "Each PDF")
        if self.mode == OFFICE:
            tool = find_office()
            if not tool:
                raise ValueError("LibreOffice could not be found. Check your installation.")
            return partial(convert_office, files, parent, tool)
        if self.mode == ORGANIZE_PDF:
            split_every = None
            if self.pdf_output.get() == SPLIT_PDFS:
                try:
                    split_every = int(self.split_count.get())
                    if not 1 <= split_every <= 99999:
                        raise ValueError
                except ValueError:
                    raise ValueError("Choose a whole number from 1 to 99999 for pages per PDF.") from None
            return partial(organize_pdfs, files, parent, self.page_plans.copy(), merge=self.pdf_output.get() == MERGE_PDFS,
                           split_every=split_every, prompt=self._request_password)
        if self.mode == PDF_PASSWORDS:
            password = None
            if self.password_action.get() == ADD_PASSWORD:
                password = PasswordDialog(self, count=len(files)).result
                if password is None:
                    return None
            return partial(change_pdf_passwords, files, parent, new_password=password, prompt=self._request_password)

        image_format = self.image_format.get()
        saved = load_settings(self.settings_path, formats=self.formats)
        dpi, quality = saved.dpi, saved.quality
        paper = self.page_size.get() if self.mode == IMAGES_TO_PDF else None
        if paper == SIZE_FROM_DPI:
            paper = None
        if image_format != "PDF" and paper is None:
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
            pages = self.page_range.get().strip() if self.page_mode.get() == "Pages" else None
            if pages == "":
                raise ValueError("Enter pages or ranges, for example 1-3, 7.")
            job = partial(render_pdfs, files, parent, dpi, image_format, quality,
                          prompt=self._request_password, page_range=pages)
        else:
            convert_images = merge_images if self.image_output.get() == SINGLE_PDF else separate_image_pdfs
            job = partial(convert_images, files, parent, dpi, quality, paper=paper)

        try:
            save_settings(self.settings_path, settings)
        except OSError as error:
            messagebox.showwarning("Settings could not be saved", str(error), parent=self)
        return job

    def _drawing_job(self, files, parent, settings):
        if not self.librecad or not self.librecad.is_file():
            raise ValueError("Open Add-ons to get LibreCAD, or choose it with Browse.")
        dwg2dxf = None
        if any(source.suffix.lower() == ".dwg" for source in files):
            dwg2dxf = find_dwg2dxf()
            if dwg2dxf is None:
                raise ValueError("Open Add-ons to install LibreDWG for DWG files.")
        return partial(
            convert_drawings, files, parent, self.paper.get(), self.orientation.get(), self.librecad, dwg2dxf,
            output_format=settings.image_format, dpi=settings.dpi, quality=settings.quality,
        )

    def _request_password(self, source, index, total, retry):
        request = PasswordRequest(source, index, total, retry)
        self.events.put(request)
        reply = request.reply.get()
        if isinstance(reply, CancelBatch):
            raise reply
        return reply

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
                elif isinstance(event, Proposal):
                    self.footer.progress.stop()
                    choice = None
                    try:
                        if not self.stop_analysis.is_set():
                            choice = CompressionReview(self, event).result
                    except Exception as error:
                        messagebox.showerror("Could not display results", str(error), parent=self)
                    finally:
                        event.reply.put(choice)
                    self.footer.convert.state(["disabled"])
                    self.footer.progress.start(12)
                elif isinstance(event, PasswordRequest):
                    answer_request(self, event)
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
            self.result = None if event.cancelled and self.mode == COMPRESS else event
            written = event.files_written
            if written:
                self.footer.progress.configure(value=100)
            outputs_images = self.mode == PDF_TO_IMAGES or (self.mode == CAD_EXPORT and self.image_format.get() != "PDF")
            singular = "image" if outputs_images else "PDF"
            label = singular if written == 1 else f"{singular}s"
            status = f"Created {written} {label}." if written else "No output files were created."
            if event.cancelled:
                status = "Cancelled. " + status
                self.footer.progress.configure(value=0)
            if event.unchanged:
                status += f" Already unlocked: {event.unchanged}."
            if event.skipped:
                status += f" Skipped {event.skipped}."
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
        self.progress.configure(value=100 if panel.result and panel.result.files_written and not panel.result.cancelled else 0)
        self.refresh()

    def refresh(self):
        panel = self.panel
        action = "Save PDFs" if panel.mode == ORGANIZE_PDF else "Convert"
        if panel.mode == PDF_PASSWORDS:
            action = "Protect" if panel.password_action.get() == ADD_PASSWORD else "Unlock"
        if panel.mode == COMPRESS:
            action = "Cancel" if panel.running else "Analyze"
        self.convert.configure(text=action)
        self.browse.state(["disabled" if panel.running else "!disabled"])
        self.reset_output.state(["!disabled" if panel.output_parent and not panel.running else "disabled"])
        self.convert.state(["!disabled" if panel.files and (not panel.running or panel.mode == COMPRESS) else "disabled"])
        self.open_output.state(["!disabled" if panel.result else "disabled"])
        self.show_errors.state(["!disabled" if panel.result and panel.result.errors else "disabled"])


def create_window(config_dir=None):
    root = TkinterDnD.Tk()
    config_dir = settings_directory() if config_dir is None else config_dir
    root.title("PDF Utils")
    root.geometry("800x540")
    # Keep several selectable rows visible above the shared options and footer.
    root.minsize(680, 510)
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
    addons = ttk.Button(header, text="Add-ons", command=lambda: show_addons(root, lambda: activate_tab(CAD_EXPORT), toggle_office))
    addons.pack(side="right", padx=(0, 14))
    tabs = ttk.Notebook(content)
    tabs.pack(fill="both", expand=True)

    def set_busy(active, busy):
        addons.state(["disabled" if busy else "!disabled"])
        for tab in tabs.tabs():
            if tab != str(active):
                tabs.tab(tab, state="disabled" if busy else "normal")

    def activate_tab(mode):
        panel = next((item for item in panels if item.mode == mode), None)
        if panel is None:
            panel = ConverterTab(tabs, mode, set_busy, config_dir)
            panel.footer = footer
            panels.append(panel)
            tabs.add(panel, text=mode, padding=4)
            align_settings()
        elif mode == CAD_EXPORT and (not panel.librecad or not panel.librecad.is_file()):
            panel.librecad = find_librecad()
            if panel.librecad:
                panel.librecad_label.set(str(panel.librecad))
        tabs.select(panel)

    def toggle_office(enabled):
        if enabled:
            activate_tab(OFFICE)
            return
        for panel in panels:
            if panel.mode == OFFICE:
                tabs.forget(panel)
                panels.remove(panel)
                panel.destroy()
                align_settings()
                break

    def close_window():
        if root.grab_current() is not None:
            root.grab_current().bell()
            return
        if any(panel.running for panel in panels):
            messagebox.showinfo("Conversion in progress", "Let the current conversion finish before closing.", parent=root)
        else:
            root.destroy()

    footer = ConversionFooter(content, close_window)
    footer.pack(side="bottom", fill="x", before=tabs)
    modes = [PDF_TO_IMAGES, IMAGES_TO_PDF, PDF_PASSWORDS, ORGANIZE_PDF, COMPRESS]
    if office_enabled() and find_office():
        modes.append(OFFICE)
    if cad_available():
        modes.append(CAD_EXPORT)
    panels = [
        ConverterTab(tabs, mode, set_busy, config_dir)
        for mode in modes
    ]
    for panel in panels:
        panel.footer = footer
        tabs.add(panel, text=panel.mode, padding=4)
    footer.show(panels[0])
    tabs.bind("<<NotebookTabChanged>>", lambda event: footer.show(tabs.nametowidget(tabs.select())))

    def align_settings():
        root.update_idletasks()
        settings_height = max(panel.settings.winfo_reqheight() for panel in panels)
        # Match the first two label/field pairs using the current font and display scale.
        image_panels = [panel for panel in panels if panel.mode in (PDF_TO_IMAGES, IMAGES_TO_PDF, CAD_EXPORT)]
        widths = [max(panel.image_options.grid_bbox(col, 0)[2] for panel in image_panels) for col in range(3)]
        for panel in panels:
            panel.rowconfigure(2, minsize=settings_height + 12)
            if panel not in image_panels:
                continue
            for col, width in enumerate(widths):
                panel.image_options.columnconfigure(col, minsize=width)

    align_settings()
    root.protocol("WM_DELETE_WINDOW", close_window)
    return root


if __name__ == "__main__":
    app = create_window()
    if sys.argv[1:] in (["--check-startup"], ["--check-cad"]):
        app.withdraw()
        if sys.argv[1] == "--check-cad":
            if not cad_available():
                raise RuntimeError("Missing CAD add-on.")
            from cad_conversion import _prepare_plot_dxf
            from tempfile import TemporaryDirectory

            with TemporaryDirectory() as folder:
                drawing = Path(folder) / "sample.dxf"
                drawing.write_text("0\nSECTION\n2\nENTITIES\n0\nENDSEC\n0\nEOF\n", encoding="ascii")
                _prepare_plot_dxf(drawing)
                if b"$INSUNITS" not in drawing.read_bytes():
                    raise RuntimeError("CAD preparation failed.")
        # Exercise the native PDF backend inside the packaged executable.
        import pikepdf

        with io.BytesIO() as data, pikepdf.new() as sample:
            sample.add_blank_page()
            sample.save(data, encryption=pikepdf.Encryption(owner="startup", user="startup", R=6))
            data.seek(0)
            with pikepdf.open(data, password="startup") as check:
                if not check.is_encrypted or len(check.pages) != 1:
                    raise RuntimeError("The PDF password startup check failed.")
        # Exercise page import, reordering and relative rotation inside each frozen build.
        from tempfile import TemporaryDirectory
        from pdf_organizer import Page, PagePlan

        with TemporaryDirectory() as folder, pikepdf.new() as sample:
            original = Path(folder) / "original.pdf"
            sample.add_blank_page(page_size=(120, 200))
            sample.add_blank_page(page_size=(180, 240))
            sample.add_blank_page(page_size=(300, 450))
            sample.save(original)
            data = original.read_bytes()
            plan = PagePlan(3, (Page(3, 90), Page(1)))
            for merge, size in ((True, None), (False, 1)):
                output = organize_pdfs([original], Path(folder), {original: plan}, lambda _: None,
                                       merge=merge, split_every=size)
                pages = []
                for item in sorted(output.folder.glob("*.pdf")):
                    with pikepdf.open(item) as check:
                        pages.extend((int(p.MediaBox[2]), int(p.get("/Rotate", 0))) for p in check.pages)
                if (output.errors or output.files_written != (1 if merge else 2)
                        or pages != [(300, 90), (120, 0)] or data != original.read_bytes()):
                    raise RuntimeError("The PDF organizer startup check failed.")
        app.update_idletasks()
        app.destroy()
    else:
        app.mainloop()
