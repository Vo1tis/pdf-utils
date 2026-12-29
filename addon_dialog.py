"""CAD setup runs only after a user approves the listed downloads."""

import queue
import sys
import threading
import time
import webbrowser
from functools import partial
import tkinter as tk
from pathlib import Path
from tkinter import messagebox, ttk

from converter_settings import set_office_enabled, office_enabled, settings_directory, cad_enabled, set_cad_enabled
from office_conversion import find_office
from office_addon import office_packages, install_office, missing_libraries
from converter_settings import ocr_enabled, set_ocr_enabled
import ocr_addon

from cad_addon import Cancelled, install, missing_packages


def _addon_list(catalog):
    """Keep the headings and footer fixed while the rows grow."""
    header = ttk.Frame(catalog)
    header.pack(fill="x")
    for col, heading in enumerate(("Add-on", "Status")):
        ttk.Label(header, text=heading).grid(row=0, column=col, sticky="w", padx=(0, 20))
    ttk.Separator(catalog).pack(fill="x", pady=(6, 9))

    viewport = ttk.Frame(catalog)
    viewport.pack(fill="both", expand=True)
    viewport.columnconfigure(0, weight=1)
    viewport.rowconfigure(0, weight=1)
    dialog = catalog.winfo_toplevel()
    background = ttk.Style(catalog).lookup("TFrame", "background") or dialog.cget("background")
    canvas = tk.Canvas(viewport, width=1, height=1, highlightthickness=0, borderwidth=0, background=background)
    canvas.grid(row=0, column=0, sticky="nsew")
    bar = ttk.Scrollbar(viewport, orient="vertical", command=canvas.yview)
    canvas.configure(yscrollcommand=bar.set)
    listing = ttk.Frame(canvas)
    listing.columnconfigure(0, weight=1)
    window = canvas.create_window(0, 0, window=listing, anchor="nw")

    def measure(event):
        height = listing.winfo_reqheight()
        limit = catalog.winfo_screenheight() // 3
        canvas.configure(width=listing.winfo_reqwidth(), height=min(height, limit),
                         scrollregion=(0, 0, event.width, height))
        header.columnconfigure(0, minsize=listing.grid_bbox(0, 0)[2])
        if height > limit:
            bar.grid(row=0, column=1, sticky="ns", padx=(8, 0))
        else:
            bar.grid_remove()
            canvas.yview_moveto(0)

    listing.bind("<Configure>", measure)
    canvas.bind("<Configure>", lambda event: canvas.itemconfigure(window, width=event.width))

    def scroll(event):
        if not bar.winfo_ismapped():
            return
        if event.keysym in ("Prior", "Next"):
            canvas.yview_scroll(-1 if event.keysym == "Prior" else 1, "pages")
        else:
            direction = -1 if event.num == 4 or event.delta > 0 else 1
            canvas.yview_scroll(direction, "units")
        return "break"

    def reveal(event):
        if not bar.winfo_ismapped() or event.widget.master is not listing:
            return
        top = canvas.canvasy(0)
        height = canvas.winfo_height()
        y = event.widget.winfo_y()
        bottom = y + event.widget.winfo_height()
        if y < top or bottom > top + height:
            canvas.yview_moveto((y if y < top else bottom - height) / listing.winfo_height())

    for sequence in ("<MouseWheel>", "<Button-4>", "<Button-5>", "<Prior>", "<Next>"):
        dialog.bind(sequence, scroll, add="+")
    dialog.bind("<FocusIn>", reveal, add="+")
    return listing


class InstallJobs:
    """Keep the workers and their controls alive independently of the setup dialog."""

    def __init__(self, header, title_label):
        self.header = header
        self.title_label = title_label
        self.active = {}
        self.closing = False
        self.background = False

    def start(self, title, packages, installer, activate):
        if title in self.active or len(self.active) >= 2 or self.closing:
            return False
        card = ttk.Frame(self.header)
        self.title_label.pack_forget()
        card.pack(side="left", fill="x", expand=True, padx=(0, 10))
        card.columnconfigure(0, weight=1)
        short = {"Office to PDF": "Office", "CAD export": "CAD", ocr_addon.OCR_LABEL: "OCR"}.get(title, title)
        label = ttk.Label(card, text=short, width=1, anchor="w")
        label.grid(row=0, column=0, sticky="ew")
        meter = ttk.Progressbar(card, length=80)
        meter.grid(row=1, column=0, sticky="ew", pady=(3, 0))
        stop = threading.Event()
        self.active[title] = stop
        events = queue.SimpleQueue()
        started = time.monotonic()

        def cancel():
            stop.set()
            button.state(["disabled"])

        button = ttk.Button(card, text="Cancel", width=7, command=cancel)
        button.grid(row=0, column=1, rowspan=2, padx=(6, 0))

        def report(message, fraction=None):
            events.put(("progress", message, fraction))

        report.show_bytes = True

        def worker():
            try:
                installer(packages, report, stop)
            except Cancelled:
                events.put(("cancelled", "", None))
            except Exception as error:
                events.put(("error", str(error), None))
            else:
                events.put(("done", "", None))

        phase = "Starting…"
        moving = False

        def poll():
            nonlocal phase, moving
            latest = None
            for _ in range(120):
                try:
                    kind, message, fraction = events.get_nowait()
                except queue.Empty:
                    break
                if kind == "progress":
                    latest = message, fraction
                    continue
                meter.stop()
                card.destroy()
                del self.active[title]
                if not self.active:
                    self.title_label.pack(side="left")
                root = self.header.winfo_toplevel()
                if self.closing:
                    if not self.active:
                        root.destroy()
                    return
                if kind == "done":
                    self.background = True
                    try:
                        activate()
                    finally:
                        self.background = False
                root.event_generate("<<InstallFinished>>", when="tail")
                if kind == "error":
                    messagebox.showerror(title, f"Setup couldn’t finish.\n\n{message}", parent=root.grab_current() or root)
                return
            if latest:
                phase, fraction = latest
                if fraction is None:
                    if not moving:
                        meter.configure(mode="indeterminate")
                        meter.start()
                        moving = True
                else:
                    if moving:
                        meter.stop()
                        moving = False
                    meter.configure(mode="determinate", value=fraction * 100)
            if stop.is_set():
                phase = "Cancelling…"
                button.state(["disabled"])
            elapsed = int(time.monotonic() - started)
            label.configure(text=f"{short}  ·  {elapsed // 60}:{elapsed % 60:02}  ·  {phase}")
            card.after(120, poll)

        threading.Thread(target=worker, daemon=True).start()
        poll()
        return True


def show_addons(root, activate, toggle_office, toggle_cad=None, config_dir=None, toggle_ocr=None, requested=()):
    config_dir = config_dir or settings_directory()
    dialog = tk.Toplevel(root)
    dialog.title("Add-ons")
    dialog.resizable(False, False)
    dialog.transient(root)
    catalog = ttk.Frame(dialog, padding=18)
    catalog.pack(fill="both", expand=True)
    ttk.Label(catalog, text="Add-ons", font=("TkDefaultFont", 14, "bold")).pack(anchor="w")
    hint = ("Two installations are running. Wait for one to finish before starting another."
            if len(root.install_jobs.active) >= 2 else "Disable hides a tab. Enable brings it back with its tools ready.")
    ttk.Label(catalog, text=hint).pack(anchor="w", pady=(3, 16))
    listing = _addon_list(catalog)

    save_office = partial(set_office_enabled, directory=config_dir)

    jobs = root.install_jobs

    def change(save, callback, enabled):
        try:
            save(enabled)
        except OSError as error:
            messagebox.showwarning("Could not save add-on settings", str(error), parent=dialog if dialog.winfo_exists() else root)
            return
        if dialog.winfo_exists():
            dialog.destroy()
        callback(enabled)

    def enable_cad():
        change(lambda enabled: set_cad_enabled(config_dir, enabled),
               toggle_cad or (lambda enabled: activate()), True)

    def select_cad():
        catalog.pack_forget()
        show_cad_setup(dialog, catalog, enable_cad)

    def office_setup():
        def complete():
            if find_office():
                change(save_office, toggle_office, True)
            else:
                messagebox.showwarning("Office to PDF", "Could not find LibreOffice. Check the installation.", parent=root)

        catalog.pack_forget()
        choices = office_packages()
        missing = missing_libraries()
        if choices and missing:
            def proceed():
                if find_office():
                    complete()
                else:
                    office_setup()

            guide(dialog, catalog, "Office to PDF",
                  "Some Linux desktop libraries are missing. Install these with your system package manager "
                  "and check again to continue with the private download. You can also install LibreOffice instead.",
                  lambda: find_office() or not missing_libraries(), proceed,
                  "https://www.libreoffice.org/download/download-libreoffice/", linux_packages=missing)
        elif choices:
            show_packages(dialog, catalog, complete, title="Office to PDF",
                          summary="Convert documents, slides and spreadsheets with a private copy of LibreOffice.",
                          packages=choices, installer=install_office, source="The Document Foundation and GitHub",
                          extra="Allow about 2.5 GB of free space. You can also install LibreOffice yourself and click Check again.",
                          local_check=find_office)
        else:
            guide(dialog, catalog, "Office to PDF", "Install LibreOffice Writer, Calc and Impress using your system’s package manager.",
                  find_office, complete, "https://www.libreoffice.org/download/download-libreoffice/")

    def ocr_setup():
        catalog.pack_forget()
        def complete():
            change(lambda value: set_ocr_enabled(config_dir, value), toggle_ocr, True)

        def choose():
            choose_models(dialog, catalog, complete)

        if sys.platform != "win32" and not ocr_addon.find_engine():
            guide(dialog, catalog, ocr_addon.OCR_LABEL, "Install Tesseract 5 using your distribution’s package manager. "
                  "On Ubuntu, the package is tesseract-ocr. Then choose the languages you need.",
                  ocr_addon.find_engine, choose, "https://tesseract-ocr.github.io/tessdoc/Installation.html",
                  linux_packages=("tesseract-ocr",))
        else:
            choose()

    def row(title, detail, status, action, command):
        if title in jobs.active:
            stop = jobs.active[title]
            status, action, command = ("Cancelling" if stop.is_set() else "In progress"), "Cancel", stop.set
        index = listing.grid_size()[1]
        if index:
            ttk.Separator(listing).grid(row=index, column=0, columnspan=4, sticky="ew", pady=12)
            index += 1
        ttk.Label(listing, text=title, font=("TkDefaultFont", 10, "bold")).grid(row=index, column=0, sticky="w")
        ttk.Label(listing, text=detail).grid(row=index+1, column=0, sticky="w", padx=(0, 22))
        ttk.Label(listing, text=status).grid(row=index, column=1, rowspan=2, sticky="w", padx=(0, 20))
        button = ttk.Button(listing, text=action, command=command, width=11)
        if title in jobs.active and jobs.active[title].is_set():
            button.state(["disabled"])
        elif title not in jobs.active and len(jobs.active) >= 2 and action.startswith("Set up"):
            button.state(["disabled"])
        button.grid(row=index, column=2, rowspan=2)
        return button

    packages = missing_packages()
    enabled = cad_enabled(config_dir)
    status = "Setup needed" if packages else "Enabled" if enabled else "Disabled"
    button = row("CAD export", "DWG and DXF via LibreCAD and LibreDWG", status,
                 "Set up..." if packages else "Disable" if enabled else "Enable",
                 select_cad if packages else lambda: change(
                     lambda value: set_cad_enabled(config_dir, value), toggle_cad or (lambda _: activate()), not enabled))
    if "CAD export" not in jobs.active and packages and enabled and getattr(root, "cad_visible", False):
        ttk.Button(listing, text="Disable", width=11,
                   command=lambda: change(lambda value: set_cad_enabled(config_dir, value), toggle_cad, False)
                   ).grid(row=button.grid_info()["row"], column=3, rowspan=2, padx=(6, 0))

    office = find_office()
    active = bool(office and office_enabled(config_dir))
    row("Office to PDF", "Documents, spreadsheets and slides via LibreOffice",
        "Enabled" if active else "Disabled" if office else "Needs LibreOffice",
        "Disable" if active else "Enable" if office else "Set up…",
        (lambda: change(save_office, toggle_office, not active)) if office else office_setup)
    if toggle_ocr:
        ready = bool(ocr_addon.available_models())
        visible = ready and ocr_enabled(config_dir)
        ocr_button = row(ocr_addon.OCR_LABEL, "Offline recognition via Tesseract",
                         "Enabled" if visible else "Disabled" if ready else "Setup needed",
                         "Disable" if visible else "Enable" if ready else "Set up…",
                         (lambda: change(lambda value: set_ocr_enabled(config_dir, value), toggle_ocr, not visible))
                         if ready else ocr_setup)
        if ready and ocr_addon.OCR_LABEL not in jobs.active and len(jobs.active) < 2:
            ttk.Button(listing, text="Languages…", command=ocr_setup).grid(
                row=ocr_button.grid_info()["row"], column=3, rowspan=2, padx=(6, 0))

    ttk.Separator(catalog).pack(fill="x", pady=(14, 12))
    ttk.Button(catalog, text="Close", command=dialog.destroy).pack(anchor="e")
    dialog.bind("<Escape>", lambda event: dialog.destroy())

    def refresh(event):
        if catalog.winfo_manager():
            dialog.destroy()
            show_addons(root, activate, toggle_office, toggle_cad, config_dir, toggle_ocr)
        else:
            catalog.stale = True

    catalog.bind("<Map>", lambda e: refresh(e) if getattr(catalog, "stale", False) else None)
    binding = root.bind("<<InstallFinished>>", refresh, add="+")
    dialog.bind("<Destroy>", lambda event: root.unbind("<<InstallFinished>>", binding)
                if event.widget is dialog else None, add="+")
    center(dialog)
    dialog.grab_set()
    button.focus_set()
    if "office" in requested and not office:
        office_setup()
    elif "ocr" in requested and toggle_ocr:
        ocr_setup()
    return dialog


def center(dialog):
    root = dialog.master
    dialog.update_idletasks()
    left = root.winfo_rootx() + (root.winfo_width() - dialog.winfo_reqwidth()) // 2
    top = root.winfo_rooty() + (root.winfo_height() - dialog.winfo_reqheight()) // 2
    dialog.geometry(f"+{max(0, left)}+{max(0, top)}")


def guide(dialog, catalog, title, detail, find, complete, url, linux_packages=()):
    body = ttk.Frame(dialog, padding=18)
    body.pack(fill="both", expand=True)
    ttk.Label(body, text=title, font=("TkDefaultFont", 14, "bold")).pack(anchor="w")
    info = tk.StringVar(value=detail)
    ttk.Label(body, textvariable=info, wraplength=410, justify="left").pack(anchor="w", pady=14)

    def back():
        body.destroy()
        catalog.pack(fill="both", expand=True)
        center(dialog)

    def retry():
        if find():
            body.destroy()
            complete()
        else:
            info.set(detail + " The program still couldn't be found.")
            center(dialog)

    buttons = ttk.Frame(body)
    buttons.pack(fill="x")
    ttk.Button(buttons, text="Back", command=back).pack(side="left")
    ttk.Button(buttons, text="Check again", command=retry).pack(side="right")
    if linux_packages:
        packages = ", ".join(linux_packages)
        ttk.Label(body, text=packages, wraplength=410).pack(anchor="w", before=buttons, pady=(0, 10))
        if Path("/etc/debian_version").exists():
            import shutil
            if shutil.which("apturl"):
                ttk.Button(buttons, text="Open package manager…", command=lambda: webbrowser.open(
                    "apt:" + ",".join(linux_packages))).pack(side="right", padx=8)
            else:
                command = tk.StringVar(value="sudo apt install " + " ".join(linux_packages))
                ttk.Entry(body, textvariable=command, state="readonly").pack(before=buttons, fill="x", pady=(0, 12))
                def copy_command():
                    dialog.clipboard_clear()
                    dialog.clipboard_append(command.get())
                    copy_button.configure(text="Copied")
                copy_button = ttk.Button(buttons, text="Copy command", command=copy_command)
                copy_button.pack(side="right", padx=8)
    else:
        ttk.Button(buttons, text="Download page…", command=lambda: webbrowser.open(url)).pack(side="right", padx=8)
    center(dialog)


def choose_models(dialog, catalog, complete):
    existing = ocr_addon.available_models()
    body = ttk.Frame(dialog, padding=18)
    body.pack(fill="both", expand=True)
    ttk.Label(body, text=ocr_addon.OCR_LABEL, font=("TkDefaultFont", 14, "bold")).pack(anchor="w")
    ttk.Label(body, text="Choose the languages you read. All recognition runs on this computer.").pack(
        anchor="w", pady=(6, 12))
    options = {}
    for key, name in ocr_addon.NAMES.items():
        value = options[key] = tk.BooleanVar(value=key in existing or (not existing and key == "eng"))
        button = ttk.Checkbutton(body, text=name + ("  ·  installed" if key in existing else ""), variable=value)
        button.pack(anchor="w", pady=3)
        if key in existing:
            button.state(["disabled"])
    info = tk.StringVar()
    ttk.Label(body, textvariable=info, wraplength=410).pack(anchor="w", pady=(8, 4))

    def back():
        body.destroy()
        catalog.pack(fill="both", expand=True)
        center(dialog)

    def prepare():
        try:
            packages = ocr_addon.requested_packages([key for key, var in options.items() if var.get()])
        except ValueError as error:
            info.set(str(error))
            center(dialog)
            return
        body.destroy()
        if not packages:
            complete()
            return
        show_packages(dialog, catalog, complete, title=ocr_addon.OCR_LABEL, summary="Search for text in scans offline.",
                      packages=packages, installer=ocr_addon.setup, source="GitHub and 7-Zip",
                      extra="Private Tesseract files are stored under your PDF Utils settings.")

    actions = ttk.Frame(body)
    actions.pack(fill="x", pady=(10, 0))
    ttk.Button(actions, text="Back", command=back).pack(side="left")
    ttk.Button(actions, text="Continue", command=prepare).pack(side="right")
    center(dialog)


def show_cad_setup(dialog, catalog, activate):
    show_packages(dialog, catalog, activate, title="CAD export", summary="Export DWG and DXF to PDF, PNG or JPEG.",
                  packages=missing_packages(), installer=install, source="GitHub and 7-Zip",
                  extra="The tools are private to PDF Utils. Your system PATH stays the same.",
                  components=("CAD export", "LibreCAD", "LibreDWG"))


def show_packages(dialog, catalog, activate, *, title, summary, packages, installer, source, extra,
                  components=(), local_check=None):
    """One consent / verification / cancellation flow for all private downloads."""
    body = ttk.Frame(dialog, padding=18)
    body.pack(fill="both", expand=True)
    ttk.Label(body, text=title, font=("TkDefaultFont", 14, "bold")).pack(anchor="w")
    ttk.Label(body, text=summary, wraplength=410, justify="left").pack(anchor="w", pady=(3, 12))
    status = tk.StringVar()
    online = []

    def component(name, detail):
        row = ttk.Frame(body)
        row.pack(fill="x", pady=2)
        ttk.Label(row, text=name).pack(side="left")
        ttk.Label(row, text=detail).pack(side="right", padx=(24, 0))

    missing = {package.title for package in packages}
    for component_name in components:
        if component_name not in missing:
            component(component_name, "Already installed")
    for package in packages:
        local = (Path(sys.executable).parent / package.filename).is_file()
        if local:
            detail = "Use local archive" if package.filename.endswith((".zip", ".tar.gz")) else "Use local file"
        else:
            online.append(package)
            detail = f"Download   {package.size / 1e6:.1f} MB"
        label = "7-Zip extractor" if package.title == "7-Zip bootstrap" else package.title
        if package.title == "lessmsi extractor":
            label = "Helper to unpack LibreOffice"
        component(label, detail)

    if online:
        amount = sum(item.size for item in online) / 1e6
        prompt = f"Download {amount:.1f} MB from {source}? Your documents stay on this computer."
    elif packages:
        prompt = "Install the local files without an internet connection?"
    else:
        prompt = f"{title} is ready."
    if packages:
        prompt += "\n\n" + extra
    ttk.Label(body, text=prompt, wraplength=390, justify="left").pack(anchor="w", pady=(12, 4))
    ttk.Label(body, textvariable=status, width=47, wraplength=390, justify="left").pack(anchor="w", pady=4)
    actions = ttk.Frame(body)
    actions.pack(fill="x", pady=(10, 0))

    def back():
        body.destroy()
        catalog.pack(fill="both", expand=True)
        center(dialog)

    def start():
        if local_check and local_check():
            activate()
        elif dialog.master.install_jobs.start(title, packages, installer, activate):
            dialog.destroy()
        else:
            status.set("Two installations are running. Wait for one to finish, then try again.")

    def recheck():
        if local_check():
            activate()
        else:
            status.set("LibreOffice was not found. Finish installing it or choose Download and install.")

    previous = ttk.Button(actions, text="Back", command=back)
    previous.pack(side="left")
    if local_check:
        retry = ttk.Button(actions, text="Check again", command=recheck)
        retry.pack(side="left", padx=(6, 0))
    dismiss = ttk.Button(actions, text="Cancel" if packages else "Close", command=dialog.destroy)
    dismiss.pack(side="right")
    if packages:
        accept = ttk.Button(actions, text="Download and install" if online else "Install", command=start)
        accept.pack(side="right", padx=(0, 8))
    center(dialog)
    dismiss.focus_set()
