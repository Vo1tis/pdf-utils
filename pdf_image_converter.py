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
from tkinter import filedialog, font as tkfont, messagebox, ttk

from PIL import Image
from tkinterdnd2 import COPY, DND_FILES, REFUSE_DROP, TkinterDnD

from tab_icons import tool_icons
from page_editor import PageEditor
from pdf_compression import Proposal, compress_pdfs, size_label, target_bytes
from compression_review import CompressionReview
from pdf_organizer import count_pages, organize_pdfs
from addon_dialog import InstallJobs, show_addons
from office_conversion import OFFICE_TYPES, convert_office, find_office, is_office_document
from converter_settings import office_enabled, cad_enabled, ocr_enabled, set_office_enabled
from ocr_addon import OCR_LABEL, LANGUAGE_OPTIONS, available_models, searchable_copies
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
OCR = "Searchable PDF"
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
        super().__init__(parent)
        # Keep the heavy controls outside the notebook's unmap/map cycle.
        self.surface = ttk.Frame(parent.deck, padding=(12, 8, 12, 4))
        self.surface.grid(row=0, column=0, sticky="nsew")
        self.mode = mode
        self.set_busy = set_busy
        self.settings_path = config_dir / SETTINGS_FILES[mode] if mode in SETTINGS_FILES else None
        self.formats = tuple(CAD_OUTPUT_SUFFIXES) if mode == CAD_EXPORT else ("PNG", "JPEG")
        self.extensions = {PDF_TO_IMAGES: PDF_EXTENSIONS, IMAGES_TO_PDF: IMAGE_EXTENSIONS,
                           OFFICE: OFFICE_TYPES, CAD_EXPORT: CAD_EXTENSIONS, PDF_PASSWORDS: PDF_EXTENSIONS, ORGANIZE_PDF: PDF_EXTENSIONS,
                           COMPRESS: PDF_EXTENSIONS, OCR: PDF_EXTENSIONS}[mode]
        self.files = {}
        self.page_plans = {}
        self.counts = {}
        self.count_results = queue.SimpleQueue()
        self.count_jobs = []
        self.counting = False
        self.count_stop = threading.Event()
        self.count_timer = None
        self.bind("<Destroy>", self._stop_counts)
        self.output_parent = None
        self.output_label = tk.StringVar(value="Same folder as first input")
        self.status = tk.StringVar()
        self.footer = None
        self.result = None
        self.running = False
        self.events = queue.Queue()

        self.surface.rowconfigure(1, weight=1)
        self.surface.columnconfigure(0, weight=1)
        self._build_file_list()
        self._build_options()
        self._refresh_controls()

    def _build_file_list(self):
        toolbar = ttk.Frame(self.surface)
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

        table = ttk.Frame(self.surface)
        table.grid(row=1, column=0, sticky="nsew")
        self.file_list = ttk.Treeview(table, columns=("name", "folder"), show="headings")
        if self.mode in (ORGANIZE_PDF, PDF_TO_IMAGES, OCR):
            self.file_list.configure(columns=("name", "pages", "folder"))
        self.file_list.heading("name", text="File", anchor="w")
        self.file_list.heading("folder", text="Folder", anchor="w")
        self.file_list.column("name", width=220, minwidth=130)
        self.file_list.column("folder", width=440, minwidth=160)
        if self.mode in (ORGANIZE_PDF, PDF_TO_IMAGES, OCR):
            self.file_list.heading("pages", text="Pages", anchor="w")
            self.file_list.column("name", width=190)
            self.file_list.column("pages", width=142, minwidth=80, stretch=False)
            self.file_list.column("folder", width=330)
            self.page_summary = tk.StringVar()
        if self.mode == ORGANIZE_PDF:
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
        self.settings = ttk.LabelFrame(self.surface, text=self.mode, padding=(12, 8))
        self.settings.grid(row=2, column=0, sticky="nsew", pady=(10, 4))
        self.settings_controls = []
        self.settings.columnconfigure(1, weight=1)
        self.image_options = ttk.Frame(self.settings)
        self.image_options.grid(row=0, column=0, columnspan=3, sticky="w")
        if self.mode == OCR:
            self.settings.configure(text=f"{OCR_LABEL} · offline")
            self.stop_analysis = threading.Event()
            models = available_models()
            supported = [display for display, codes in LANGUAGE_OPTIONS.items() if models.issuperset(codes)]
            if not supported:
                supported = list(LANGUAGE_OPTIONS)
            self.language = tk.StringVar(value=supported[0])
            self.auto_turn = tk.BooleanVar(value="osd" in models or self.winfo_toplevel().lab_mode)
            self.margins = tk.BooleanVar()
            row = self.image_options
            ttk.Label(row, text="Language").grid(row=0, column=0, sticky="w")
            self.language_box = ttk.Combobox(row, textvariable=self.language, width=20, state="readonly",
                                             values=supported)
            self.language_box.grid(row=0, column=1, padx=(8, 14))
            auto = ttk.Checkbutton(row, text="Turn scans upright", variable=self.auto_turn)
            auto.grid(row=0, column=2, sticky="w")
            self.turn_box = auto
            self.turn_hint = ttk.Label(row, text="Add rotation in Add-ons → Languages…")
            margins = ttk.Checkbutton(row, text="Include scans with a short digital header or footer", variable=self.margins)
            margins.grid(row=1, column=0, columnspan=3, sticky="w", pady=(6, 0))
            ttk.Label(row, text="Existing text pages are skipped. Check names and numbers in the searchable copies.").grid(
                row=2, column=0, columnspan=3, sticky="w", pady=(4, 0))
            self.settings_controls.append(margins)
            if "osd" in models or self.winfo_toplevel().lab_mode:
                self.settings_controls.append(auto)
            else:
                auto.grid_remove()
                self.turn_hint.grid(row=0, column=2, sticky="w")
            return
        if self.mode == ORGANIZE_PDF:
            self._build_organizer(self.image_options)
            return
        if self.mode == PDF_PASSWORDS:
            self._build_password_options(self.image_options)
            return
        if self.mode == COMPRESS:
            self.settings.configure(text="Compress PDF")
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
        self.filename_footer = tk.BooleanVar(value=False)
        self.expanded = False
        self.more = ttk.Button(options, command=self._toggle_more)
        self.more.grid(row=0, column=4, padx=(12, 0))
        self.stamp = ttk.Checkbutton(options, text="Add the source filename to the bottom of each page",
                                     variable=self.filename_footer, command=self._merge_options)
        self.stamp.grid(row=1, column=0, columnspan=5, sticky="w", pady=(4, 0))
        self.settings_controls.extend((self.more, self.stamp))
        self.settings_controls.extend((self.pdf_output_box, self.split_box, self.edit_pages))
        self.settings_hint = tk.StringVar()
        self.organizer_hint = ttk.Label(options, textvariable=self.settings_hint)
        self.organizer_hint.grid(row=1, column=0, columnspan=5, sticky="w", pady=(6, 0))
        self.safety = ttk.Label(options)
        self.safety.grid(row=2, column=0, columnspan=5, sticky="w", pady=(4, 0))
        self._merge_options()

    def _toggle_more(self):
        self.expanded = not self.expanded
        self._merge_options()

    def _merge_options(self):
        merge = self.pdf_output.get() == MERGE_PDFS
        show = merge and self.expanded
        if merge:
            self.more.grid()
        else:
            self.more.grid_remove()
        self.more.configure(text=("▾ More options" if show else "▸ More options") +
                            (" · Footer on" if self.filename_footer.get() and not show else ""))
        if show:
            self.stamp.grid()
            self.organizer_hint.grid_remove()
        else:
            self.stamp.grid_remove()
            self.organizer_hint.grid()
        self.safety.configure(text="The footer can cover content at the bottom of the page."
                              if merge and self.filename_footer.get()
                              else "Saves new copies without passwords. Originals stay intact.")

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
            self.counts[key] = (None, plan.count)
            self._update_total()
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
            self._merge_options()
            self.edit_pages.state(["!disabled" if len(selected) == 1 and not self.running else "disabled"])
            self.pdf_output_box.configure(state="disabled" if self.running else "readonly")
            if self.pdf_output.get() == SPLIT_PDFS:
                self.split_options.grid()
                self.settings_hint.set("Each file is split after editing. Set Every to 1 for one PDF per page.")
            else:
                self.split_options.grid_remove()
                self.settings_hint.set("Double-click a PDF to edit pages. Move up and Move down change the merge order.")
        elif self.mode == PDF_PASSWORDS:
            if self.password_action.get() == ADD_PASSWORD:
                self.settings_hint.set("Choose one new password for the selected PDFs when you start.")
            else:
                self.settings_hint.set("Enter each PDF’s current password when prompted.")
        elif self.mode == COMPRESS:
            self.scope_box.configure(state="disabled" if self.running else "readonly")
            self._compression_hint()
        elif self.mode == OCR:
            self.language_box.configure(state="disabled" if self.running else "readonly")
        elif self.mode != OFFICE:
            self._refresh_image_controls()

        if self.footer is not None and self.footer.panel is self:
            self.footer.refresh()
        if not self.running and self.result is None:
            self._queue_status()

    def _queue_status(self):
        count = len(self.files)
        label = f"{count} {'file' if count == 1 else 'files'}" if count else ""
        if count and hasattr(self, "page_summary"):
            label += "  ·  " + self.page_summary.get()
        if label != self.status.get():
            self.status.set(label)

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
            OCR: ("PDF files", "*.pdf"),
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
        pending = []
        for path in matches:
            key = str(path.resolve())
            if key not in self.files:
                self.files[key] = path
                values = (path.name, str(path.parent))
                if hasattr(self, "page_summary"):
                    values = (path.name, "…", str(path.parent))
                    token = object()
                    self.counts[key] = (token, None)
                    pending.append((key, path, token))
                self.file_list.insert("", "end", iid=key, values=values)
                if self.mode == ORGANIZE_PDF and not self.file_list.focus():
                    self.file_list.focus(key)
                    self.file_list.selection_set(key)
        if pending:
            self._count_files(pending)
        self._refresh_controls()
        return True

    def _stop_counts(self, event):
        self.count_stop.set()
        if self.count_timer:
            self.after_cancel(self.count_timer)

    def _count_files(self, pending):
        # Only the Tk thread mutates the table. Tokens discard removed/re-added rows.
        self.count_jobs.extend(pending)
        if not self.counting:
            self._next_counts()
        self._update_total()

    def _next_counts(self):
        # A finite batch exits even if the user closes the window during a folder scan.
        self.counting = True
        batch, self.count_jobs = self.count_jobs, []
        stop, results = self.count_stop, self.count_results

        def worker():
            for key, path, token in batch:
                if stop.is_set():
                    return
                results.put((key, token, count_pages(path)))
            results.put(None)

        threading.Thread(target=worker, daemon=True).start()
        self.count_timer = self.after(60, self._read_counts)

    def _read_counts(self):
        self.count_timer = None
        for _ in range(80):
            try:
                result = self.count_results.get_nowait()
            except queue.Empty:
                break
            if result is None:
                self.counting = False
                if self.count_jobs:
                    self._next_counts()
                break
            key, token, count = result
            if self.counts.get(key) != (token, None):
                continue
            self.counts[key] = (token, count)
            self.file_list.set(key, "pages", count)
        self._update_total()
        if self.counting and not self.count_timer:
            self.count_timer = self.after(65, self._read_counts)

    def _update_total(self):
        values = [value for _, value in self.counts.values()]
        total = sum(v for v in values if isinstance(v, int))
        kept = total - sum(plan.count - len(plan.pages) for plan in self.page_plans.values())
        label = f"{kept} page" + ("" if kept == 1 else "s")
        if kept != total:
            label += f" selected out of {total}"
        for state, description in ((None, "counting"), ("Locked", "locked"), ("Unreadable", "unreadable"), ("Empty", "empty")):
            amount = values.count(state)
            if amount:
                label += f"  +  {amount} {description}"
        self.page_summary.set(label if values else "")
        if not self.running and self.result is None:
            self._queue_status()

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
            self.counts.pop(key, None)
            self.page_plans.pop(self.files.pop(key), None)
            self.file_list.delete(key)
        if hasattr(self, "page_summary"):
            self._update_total()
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
            if self.mode in (COMPRESS, OCR):
                self.stop_analysis.set()
                self.status.set("Cancelling…")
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
        if self.winfo_toplevel().install_jobs.closing:
            return
        self.running = True
        self.result = None
        self.set_busy(self, True)
        self._refresh_controls()
        self.status.set("Starting conversion…")
        self.footer.progress.configure(mode="indeterminate")
        self.footer.progress.start(30)
        threading.Thread(target=self._convert, args=(job,)).start()
        self.after(80, self._poll)

    def _conversion_job(self, files, parent):
        if self.mode == OCR:
            self.stop_analysis.clear()
            return partial(self.winfo_toplevel().ocr_job, files, parent, LANGUAGE_OPTIONS[self.language.get()],
                           self.auto_turn.get(), self.margins.get(), self.stop_analysis)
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
                           split_every=split_every, prompt=self._request_password,
                           filename_footer=self.pdf_output.get() == MERGE_PDFS and self.filename_footer.get())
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
                    self.footer.progress.start(30)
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
            if event.warnings:
                status += f" Review {len(event.warnings)} flagged page(s)."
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
        dialog.title("Conversion details" if self.mode == OCR else "Conversion errors")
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
        details.insert("1.0", "\n\n".join(self.result.errors + self.result.warnings))
        details.configure(state="disabled")


class ConversionFooter(ttk.Frame):
    """Keep the destination and actions mapped while the notebook changes pages."""

    def __init__(self, parent, close_window):
        super().__init__(parent, padding=(12, 8, 12, 0))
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
        self.show_errors = ttk.Button(actions, text="View errors", width=12, command=lambda: self.panel._show_errors())
        self.open_output = ttk.Button(actions, text="Open output folder", command=lambda: self.panel._open_output())
        self.convert = ttk.Button(actions, text="Convert", width=15, style="Primary.TButton", command=lambda: self.panel._start())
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
        if panel.mode == OCR:
            action = "Cancel" if panel.running else "Make searchable"
        if panel.mode == COMPRESS:
            action = "Cancel" if panel.running else "Analyze"
        if self.convert.cget("text") != action:
            self.convert.configure(text=action)
        self.browse.state(["disabled" if panel.running else "!disabled"])
        self.reset_output.state(["!disabled" if panel.output_parent and not panel.running else "disabled"])
        self.convert.state(["!disabled" if panel.files and (not panel.running or panel.mode in (COMPRESS, OCR)) else "disabled"])
        self.open_output.state(["!disabled" if panel.result else "disabled"])
        details = "Review pages" if panel.mode == OCR else "View errors"
        if self.show_errors.cget("text") != details:
            self.show_errors.configure(text=details)
        self.show_errors.state(["!disabled" if panel.result and (panel.result.errors or panel.result.warnings) else "disabled"])


def create_window(config_dir=None, *, ocr_job=None):
    root = TkinterDnD.Tk()
    config_dir = settings_directory() if config_dir is None else config_dir
    root.title("PDF Utils")
    root.geometry("882x620")
    # Keep several selectable rows visible above the shared options and footer.
    root.minsize(740, 560)
    content = ttk.Frame(root, padding=12)
    content.pack(fill="both", expand=True)
    header = ttk.Frame(content)
    header.pack(fill="x", pady=(0, 6))
    title_label = ttk.Label(header, text="PDF Utils", font=("TkDefaultFont", 18, "bold"))
    title_label.pack(side="left")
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
    root.ocr_job = ocr_job or searchable_copies
    root.lab_mode = ocr_job is not None

    def open_addons(requested=()):
        return show_addons(root, lambda: activate_tab(CAD_EXPORT), partial(toggle_tool, OFFICE),
                           partial(toggle_tool, CAD_EXPORT), config_dir, partial(toggle_tool, OCR), requested)

    addons = ttk.Button(header, text="Add-ons", command=open_addons)
    addons.pack(side="right", padx=(0, 14))
    root.install_jobs = InstallJobs(header, title_label)
    tabs = ttk.Notebook(content, height=1)
    root.tabs = tabs
    tabs.pack(fill="x")
    tabs.deck = ttk.Frame(content)
    tabs.deck.pack(fill="both", expand=True)
    tabs.deck.grid_propagate(False)
    tabs.deck.columnconfigure(0, weight=1)
    tabs.deck.rowconfigure(0, weight=1)

    normal = tkfont.nametofont("TkDefaultFont", root=root)
    tabs.bold_font = normal.copy()
    tabs.bold_font.configure(weight="bold")
    # Clam gives selected tabs their own padding, which shifts every neighbor.
    ttk.Style(root).map("TNotebook.Tab", padding=[], font=[("selected", tabs.bold_font), ("!selected", normal)])

    def add_tab(panel):
        small, large = panel.tab_icons
        tabs.add(panel, text=panel.mode, image=(small, "selected", large), compound="top")

    def attach_tab(panel):
        width = max(normal.measure(panel.mode), tabs.bold_font.measure(panel.mode))
        panel.tab_icons = tool_icons(root, panel.mode, width)
        add_tab(panel)
        panel.bind("<Destroy>", lambda event: panel.surface.destroy() if panel.surface.winfo_exists() else None)

    def switch_tab(event=None):
        if not tabs.select():
            return
        current = tabs.nametowidget(tabs.select())
        if footer.panel is current and current.surface.winfo_ismapped():
            return
        current.surface.grid()
        current.surface.tkraise()
        footer.show(current)
        # Exclude covered controls from keyboard traversal once the new panel is visible.
        for other in panels:
            if other is not current and other.surface.winfo_manager():
                other.surface.grid_remove()

    def set_busy(active, busy):
        addons.state(["disabled" if busy else "!disabled"])
        for tab in tabs.tabs():
            if tab != str(active):
                tabs.tab(tab, state="disabled" if busy else "normal")

    def activate_tab(mode):
        panel = next((item for item in panels if item.mode == mode), None)
        if panel is not None and mode == OCR:
            # Refresh the installed language choices in place and preserve queued scans.
            models = available_models()
            choices = [label for label, codes in LANGUAGE_OPTIONS.items() if models.issuperset(codes)]
            if choices:
                panel.language_box.configure(values=choices)
                if panel.language.get() not in choices:
                    panel.language.set(choices[0])
            if "osd" in models and panel.turn_box not in panel.settings_controls:
                panel.turn_hint.grid_remove()
                panel.turn_box.grid()
                panel.auto_turn.set(True)
                panel.settings_controls.append(panel.turn_box)
        if panel is None:
            panel = ConverterTab(tabs, mode, set_busy, config_dir)
            panel.footer = footer
            panels.append(panel)
            attach_tab(panel)
            align_settings()
        elif mode == CAD_EXPORT and (not panel.librecad or not panel.librecad.is_file()):
            panel.librecad = find_librecad()
            if panel.librecad:
                panel.librecad_label.set(str(panel.librecad))
        running = next((item for item in panels if item.running), None)
        if running:
            set_busy(running, True)
        elif not root.install_jobs.background:
            tabs.select(panel)

    hidden = {}

    def toggle_tool(mode, enabled):
        if mode == CAD_EXPORT:
            root.cad_visible = enabled
        if enabled:
            restored = hidden.pop(mode, None)
            if restored is not None:
                panels.append(restored)
                add_tab(restored)
                align_settings()
            activate_tab(mode)
            return
        for panel in panels:
            if panel.mode == mode:
                tabs.forget(panel)
                panel.surface.grid_remove()
                panels.remove(panel)
                hidden[mode] = panel
                switch_tab()
                align_settings()
                break

    def close_window():
        if root.grab_current() is not None:
            root.grab_current().bell()
            return
        if root.install_jobs.closing:
            return
        if any(panel.running for panel in panels):
            messagebox.showinfo("Conversion in progress", "Let the current conversion finish before closing.", parent=root)
        else:
            jobs = root.install_jobs
            if jobs.active:
                if not jobs.closing and messagebox.askyesno(
                        "Setup in progress", "Cancel all add-on installations and close PDF Utils?", parent=root):
                    if not jobs.active:
                        root.destroy()
                        return
                    jobs.closing = True
                    for stop in jobs.active.values():
                        stop.set()
                return
            root.destroy()

    footer = ConversionFooter(content, close_window)
    footer.pack(side="bottom", fill="x", before=tabs.deck)
    modes = [PDF_TO_IMAGES, IMAGES_TO_PDF, PDF_PASSWORDS, ORGANIZE_PDF, COMPRESS]
    requests = []
    if getattr(sys, "frozen", False) and sys.platform == "win32" and not sys.argv[1:]:
        # Windows Setup can request a guided setup on next GUI launch, even if "Open" was unticked.
        for tool in ("office", "ocr"):
            marker = Path(sys.executable).parent / (tool + ".request")
            if marker.is_file():
                try:
                    marker.unlink()
                except OSError:
                    continue
                requests.append(tool)
    if "office" in requests and find_office():
        try:
            set_office_enabled(True, config_dir)
            requests.remove("office")
        except OSError as error:
            messagebox.showwarning("Office to PDF", str(error), parent=root)
    if office_enabled(config_dir) and find_office():
        modes.append(OFFICE)
    root.cad_visible = cad_available() and cad_enabled(config_dir)
    if root.cad_visible:
        modes.append(CAD_EXPORT)
    if ocr_enabled(config_dir) and available_models():
        modes.append(OCR)
    panels = [
        ConverterTab(tabs, mode, set_busy, config_dir)
        for mode in modes
    ]
    for panel in panels:
        panel.footer = footer
        attach_tab(panel)
    tabs.bind("<<NotebookTabChanged>>", switch_tab)

    def space_tabs(event=None):
        # Distribute spare width evenly. Shrink back to the natural label width on small screens.
        if not panels or not hasattr(tabs, "natural_width") or not tabs.winfo_exists():
            return
        extra = (tabs.winfo_width() - tabs.natural_width) // (2 * len(panels))
        padding = max(7, min(30, 7 + extra))
        if padding != tabs.tab_padding:
            tabs.tab_padding = padding
            ttk.Style(root).configure("TNotebook.Tab", padding=(padding, 5))

    tabs.bind("<Configure>", space_tabs)

    def cycle_tab(event, step):
        if event.widget.winfo_toplevel() != root or root.grab_current():
            return
        names = tabs.tabs()
        if names and not any(panel.running for panel in panels):
            tabs.select(names[(tabs.index("current") + step) % len(names)])
            tabs.focus_set()
        return "break"

    root.bind("<Control-Tab>", lambda event: cycle_tab(event, 1))
    root.bind("<Control-Shift-Tab>", lambda event: cycle_tab(event, -1))

    def align_settings():
        root.update_idletasks()
        # Size for the optional tools too, including scaled system fonts.
        style = ttk.Style(root)
        style.configure("TNotebook.Tab", padding=(7, 5))
        root.update_idletasks()
        minimum = tabs.natural_width = tabs.winfo_reqwidth()
        tabs.tab_padding = 7
        settings_height = max(panel.settings.winfo_reqheight() for panel in panels)
        # Keep the header, file list and actions in the same position when an add-on is enabled.
        fixed = header.winfo_reqheight() + tabs.winfo_reqheight() + footer.winfo_reqheight() + settings_height
        widest = max(panel.settings.winfo_reqwidth() for panel in panels)
        root.minsize(max(740, minimum + 34, widest + 54, footer.winfo_reqwidth() + 24),
                     max(545, fixed + 210))
        root.after_idle(space_tabs)
        # Match the first two label/field pairs using the current font and display scale.
        image_panels = [panel for panel in panels if panel.mode in (PDF_TO_IMAGES, IMAGES_TO_PDF, CAD_EXPORT)]
        widths = [max(panel.image_options.grid_bbox(col, 0)[2] for panel in image_panels) for col in range(3)]
        for panel in panels:
            panel.surface.rowconfigure(2, minsize=settings_height + 14)
            if panel not in image_panels:
                continue
            for col, width in enumerate(widths):
                panel.image_options.columnconfigure(col, minsize=width)

    align_settings()
    switch_tab()
    def next_setup():
        if requests:
            dialog = open_addons([requests.pop(0)])
            def next_request(event):
                if event.widget is dialog and requests:
                    root.after_idle(next_setup)
            dialog.bind("<Destroy>", next_request)

    if requests:
        root.after(160, next_setup)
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
        # Exercise the same native Tk photo path used for the icons and page editor.
        from tab_icons import photo_image
        with Image.new("RGB", (37, 24), "white") as image:
            preview = photo_image(image, app)
            if preview.width() != 37 or preview.height() != 24:
                raise RuntimeError("The page preview is unavailable.")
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
