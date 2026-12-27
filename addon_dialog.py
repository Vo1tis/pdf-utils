"""CAD setup runs only after a user approves the listed downloads."""

import queue
import sys
import threading
import webbrowser
import tkinter as tk
from pathlib import Path
from tkinter import messagebox, ttk

from converter_settings import set_office_enabled, office_enabled
from office_conversion import find_office

from cad_addon import Cancelled, install, missing_packages


def show_addons(root, activate, toggle_office):
    dialog = tk.Toplevel(root)
    dialog.title("Add-ons")
    dialog.resizable(False, False)
    dialog.transient(root)
    catalog = ttk.Frame(dialog, padding=18)
    catalog.pack(fill="both", expand=True)
    ttk.Label(catalog, text="Add-ons", font=("TkDefaultFont", 14, "bold")).pack(anchor="w")
    ttk.Label(catalog, text="Choose the tools you want to add to PDF Utils.").pack(anchor="w", pady=(3, 16))
    listing = ttk.Frame(catalog)
    listing.pack(fill="x")
    listing.columnconfigure(0, weight=1)
    for col, heading in enumerate(("Add-on", "Status")):
        ttk.Label(listing, text=heading).grid(row=0, column=col, sticky="w", padx=(0, 20))
    ttk.Separator(listing).grid(row=1, column=0, columnspan=3, sticky="ew", pady=(6, 9))

    def select_cad():
        catalog.pack_forget()
        show_cad_setup(dialog, catalog, activate)

    packages = missing_packages()
    status = "Available" if any(item.title == "CAD export" for item in packages) else (
        "Setup needed" if packages else "Installed")
    ttk.Label(listing, text="CAD export", font=("TkDefaultFont", 10, "bold")).grid(row=2, column=0, sticky="w")
    ttk.Label(listing, text="DWG and DXF to PDF or images").grid(row=3, column=0, sticky="w", padx=(0, 26))
    ttk.Label(listing, text=status).grid(row=2, column=1, rowspan=2, sticky="w", padx=(0, 20))
    button = ttk.Button(listing, text="Set up..." if packages else "Details...", command=select_cad)
    button.grid(row=2, column=2, rowspan=2)
    def select_office():
        if not available and not enabled:
            url = "https://www.libreoffice.org/download/download-libreoffice/"
            if messagebox.askyesno(
                "Office to PDF", "PDF Utils uses LibreOffice on this computer. Install Writer, Calc and Impress, "
                "then reopen Add-ons.\n\nOpen the LibreOffice download page?", parent=dialog
            ):
                if not webbrowser.open(url):
                    messagebox.showinfo("LibreOffice download", url, parent=dialog)
            return
        try:
            set_office_enabled(not enabled)
        except OSError as error:
            messagebox.showwarning("Could not save add-on settings", str(error), parent=dialog)
            return
        dialog.destroy()
        toggle_office(not enabled)

    available = find_office()
    enabled = office_enabled()
    ttk.Separator(listing).grid(row=4, column=0, columnspan=3, sticky="ew", pady=10)
    ttk.Label(listing, text="Office to PDF", font=("TkDefaultFont", 10, "bold")).grid(row=5, column=0, sticky="w")
    ttk.Label(listing, text="Word, Excel and PowerPoint via LibreOffice").grid(row=6, column=0, sticky="w", padx=(0, 20))
    state = "Enabled" if enabled and available else "Available" if available else "Needs LibreOffice"
    ttk.Label(listing, text=state).grid(row=5, column=1, rowspan=2, sticky="w", padx=(0, 20))
    action = "Disable" if enabled else "Enable" if available else "Details…"
    ttk.Button(listing, text=action, command=select_office).grid(row=5, column=2, rowspan=2)
    ttk.Separator(catalog).pack(fill="x", pady=(14, 12))
    ttk.Button(catalog, text="Close", command=dialog.destroy).pack(anchor="e")
    dialog.bind("<Escape>", lambda event: dialog.destroy())
    center(dialog)
    dialog.grab_set()
    button.focus_set()


def center(dialog):
    root = dialog.master
    dialog.update_idletasks()
    left = root.winfo_rootx() + (root.winfo_width() - dialog.winfo_reqwidth()) // 2
    top = root.winfo_rooty() + (root.winfo_height() - dialog.winfo_reqheight()) // 2
    dialog.geometry(f"+{max(0, left)}+{max(0, top)}")


def show_cad_setup(dialog, catalog, activate):
    body = ttk.Frame(dialog, padding=18)
    body.pack(fill="both", expand=True)
    ttk.Label(body, text="CAD export", font=("TkDefaultFont", 14, "bold")).pack(anchor="w")
    ttk.Label(body, text="Export DWG and DXF drawings to PDF, PNG or JPEG.").pack(anchor="w", pady=(3, 12))
    packages = missing_packages()
    status = tk.StringVar()
    online = []
    def component(name, detail):
        row = ttk.Frame(body)
        row.pack(fill="x", pady=2)
        ttk.Label(row, text=name).pack(side="left")
        ttk.Label(row, text=detail).pack(side="right", padx=(24, 0))

    missing = {package.title for package in packages}
    for title in ("CAD export", "LibreCAD", "LibreDWG"):
        if title not in missing:
            component(title, "Already installed")
    for package in packages:
        local = (Path(sys.executable).parent / package.filename).is_file()
        if local:
            detail = "Use local archive" if package.filename.endswith((".zip", ".tar.gz")) else "Use local file"
        else:
            online.append(package)
            detail = f"Download   {package.size / 1e6:.1f} MB"
        label = "7-Zip extractor" if package.title == "7-Zip bootstrap" else package.title
        component(label, detail)

    if online:
        amount = sum(item.size for item in online) / 1e6
        prompt = (f"Allow PDF Utils to download {amount:.1f} MB from GitHub?\n"
                  "You’ll need an internet connection during setup. Your drawings stay on this computer.")
    elif packages:
        prompt = "Install the local files without an internet connection?"
    else:
        prompt = "CAD support is ready."
    if packages:
        prompt += "\n\nMissing tools are saved privately for PDF Utils. Your system PATH stays the same."
    ttk.Label(body, text=prompt, wraplength=390, justify="left").pack(anchor="w", pady=(12, 4))
    ttk.Label(body, textvariable=status, wraplength=390, justify="left").pack(anchor="w", pady=4)
    meter = ttk.Progressbar(body, mode="indeterminate", length=390)
    actions = ttk.Frame(body)
    actions.pack(fill="x", pady=(10, 0))
    events = queue.SimpleQueue()
    cancel = threading.Event()
    running = False

    def back():
        dialog.protocol("WM_DELETE_WINDOW", dialog.destroy)
        dialog.bind("<Escape>", lambda event: dialog.destroy())
        body.destroy()
        catalog.pack(fill="both", expand=True)
        center(dialog)

    def close():
        if running:
            cancel.set()
            status.set("Cancelling…")
            dismiss.state(["disabled"])
        else:
            dialog.destroy()

    def worker():
        try:
            install(packages, lambda message: events.put(("progress", message)), cancel)
        except Cancelled:
            events.put(("cancelled", ""))
        except Exception as error:
            events.put(("error", str(error)))
        else:
            events.put(("done", ""))

    def poll():
        nonlocal running
        while not events.empty():
            kind, message = events.get()
            if kind == "progress":
                if not cancel.is_set():
                    status.set(message)
                continue
            running = False
            meter.stop()
            meter.pack_forget()
            if kind == "cancelled":
                dialog.destroy()
                return
            if kind == "done":
                activate()
                dialog.destroy()
                return
            status.set(f"CAD setup couldn’t finish.\n{message}")
            previous.state(["!disabled"])
            accept.state(["!disabled"])
            dismiss.state(["!disabled"])
            return
        dialog.after(100, poll)

    def start():
        nonlocal running
        if running:
            return
        running = True
        previous.state(["disabled"])
        cancel.clear()
        accept.state(["disabled"])
        meter.pack(before=actions, fill="x")
        meter.start()
        threading.Thread(target=worker, daemon=True).start()
        poll()

    previous = ttk.Button(actions, text="Back", command=back)
    previous.pack(side="left")
    dismiss = ttk.Button(actions, text="Cancel" if packages else "Close", command=close)
    dismiss.pack(side="right")
    if packages:
        accept = ttk.Button(actions, text="Download and install" if online else "Install", command=start)
        accept.pack(side="right", padx=(0, 8))
    dialog.protocol("WM_DELETE_WINDOW", close)
    dialog.bind("<Escape>", lambda event: close())
    center(dialog)
    dismiss.focus_set()
