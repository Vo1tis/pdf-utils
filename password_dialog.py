"""Password prompts run on the Tk thread, even when a worker opens the PDF."""

import queue
from dataclasses import dataclass, field
from pathlib import Path
from tkinter import simpledialog, ttk

from conversions import CancelBatch, validate_new_password


@dataclass
class PasswordRequest:
    source: Path
    index: int
    total: int
    retry: bool
    reply: queue.Queue = field(default_factory=queue.Queue, repr=False)


class PasswordDialog(simpledialog.Dialog):
    def __init__(self, parent, *, request=None, count=1):
        self.request = request
        self.count = count
        self.skipped = False
        super().__init__(parent.winfo_toplevel(), "Password required" if request else "Add password")

    def body(self, master):
        area = ttk.Frame(master, padding=(12, 8, 12, 0))
        area.pack(fill="both", expand=True)
        area.columnconfigure(1, weight=1)
        request = self.request
        if request:
            title = f"File {request.index} of {request.total}  ·  {request.source.name}"
            detail = str(request.source.absolute().parent)
        else:
            title = "Choose a new password"
            detail = (f"This password will protect all {self.count} selected PDFs."
                      if self.count > 1 else "You’ll need this password to open the new copy.")
        ttk.Label(area, text=title, font=("TkDefaultFont", 11, "bold"), wraplength=410).grid(
            row=0, column=0, columnspan=2, sticky="w")
        ttk.Label(area, text=detail, wraplength=410).grid(
            row=1, column=0, columnspan=2, sticky="w", pady=(3, 10))
        self.fields = []
        labels = ["Password"] if request else ["New password", "Confirm password"]
        for row, label in enumerate(labels, 2):
            ttk.Label(area, text=label).grid(row=row, column=0, sticky="w", padx=(0, 10), pady=3)
            entry = ttk.Entry(area, show="•", exportselection=False, width=32)
            entry.grid(row=row, column=1, sticky="ew", pady=3)
            self.fields.append(entry)
        self.feedback = ttk.Label(area, wraplength=410)
        self.feedback.grid(row=4, column=0, columnspan=2, sticky="w", pady=(6, 0))
        if request and request.retry:
            self.feedback.configure(text="Incorrect password. Try again.")
        return self.fields[0]

    def buttonbox(self):
        row = ttk.Frame(self, padding=(16, 5, 16, 14))
        row.pack(fill="x")
        ttk.Button(row, text="Cancel batch" if self.request else "Cancel", command=self.cancel).pack(side="right")
        if self.request:
            ttk.Button(row, text="Skip file", command=self.skip).pack(side="right", padx=(0, 6))
        ttk.Button(row, text="Open" if self.request else "Protect", command=self.ok).pack(side="right", padx=(0, 6))
        self.bind("<Return>", self.ok)
        self.bind("<Escape>", self.cancel)

    def skip(self):
        self.skipped = True
        self.cancel()

    def validate(self):
        password = self.fields[0].get()
        if not password:
            self.feedback.configure(text="Enter a password.")
            return False
        if not self.request:
            try:
                validate_new_password(password)
            except ValueError as error:
                self.feedback.configure(text=str(error))
                return False
            if password != self.fields[1].get():
                self.feedback.configure(text="The passwords don’t match. Please try again.")
                return False
        return True

    def apply(self):
        self.result = self.fields[0].get()

    def destroy(self):
        for entry in self.fields:
            entry.delete(0, "end")
        super().destroy()


def answer_request(parent, request):
    # Always release the worker, even if Tk fails while creating the dialog.
    answer = CancelBatch()
    try:
        dialog = PasswordDialog(parent, request=request)
        if dialog.skipped or dialog.result is not None:
            answer = dialog.result
    finally:
        request.reply.put(answer)
