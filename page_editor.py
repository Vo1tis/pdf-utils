"""Edit page order and orientation while previewing one source page at a time."""

from contextlib import closing
from tkinter import StringVar, simpledialog, ttk

from tab_icons import photo_image

from pdf_organizer import Page, PagePlan, parse_pages


class PageEditor(simpledialog.Dialog):
    def __init__(self, parent, source, document, plan=None):
        self.document = document
        self.count = len(document)
        if not self.count:
            raise ValueError("This PDF has no pages.")
        if plan and plan.count != self.count:
            plan = None
        self.pages = list(plan.pages) if plan else self._original()
        super().__init__(parent.winfo_toplevel(), f"Edit pages · {source.name}")

    def _original(self):
        return [Page(i) for i in range(1, self.count + 1)]

    def body(self, master):
        self.configure(background=ttk.Style(self).lookup(".", "background"))
        content = ttk.Frame(master, padding=(14, 10, 14, 0))
        content.pack(fill="both", expand=True)
        content.columnconfigure(0, weight=1)
        content.rowconfigure(1, weight=1)
        content.columnconfigure(1, weight=1)
        self.summary = StringVar()
        ttk.Label(content, textvariable=self.summary).grid(row=0, column=0, sticky="w", pady=(0, 6))
        ttk.Label(content, text="Preview").grid(row=0, column=1, sticky="w", padx=(14, 0), pady=(0, 6))
        table = ttk.Frame(content)
        table.grid(row=1, column=0, sticky="nsew")
        self.table = ttk.Treeview(table, columns=("order", "page", "rotation"), show="headings", height=10)
        for column, title, size in (("order", "Order", 65), ("page", "Original page", 112),
                                    ("rotation", "Rotation", 85)):
            self.table.heading(column, text=title, anchor="w")
            self.table.column(column, width=size, anchor="w")
        scrollbar = ttk.Scrollbar(table, orient="vertical", command=self.table.yview)
        scrollbar.pack(side="right", fill="y")
        self.table.configure(yscrollcommand=scrollbar.set)
        self.table.pack(fill="both", expand=True)
        self.table.bind("<<TreeviewSelect>>", self._queue_preview)
        self.table.bind("<Control-a>", lambda event: self._select_rows(0, 1) or "break")
        self.table.bind("<Delete>", lambda _: self._remove())
        frame = ttk.Frame(content, width=240, height=260, relief="sunken", borderwidth=1)
        frame.grid(row=1, column=1, sticky="nsew", padx=(14, 0))
        frame.pack_propagate(False)
        self.preview = ttk.Label(frame, anchor="center", justify="center", wraplength=210)
        self.preview.pack(fill="both", expand=True)
        self.preview.bind("<Configure>", self._size_preview)
        self.pending_preview = None
        tools = ttk.Frame(content)
        tools.grid(row=2, column=0, columnspan=2, sticky="ew", pady=(10, 0))
        self.tools = []
        for symbol, hint, command in (
            ("↑", "Move up", lambda: self._move(-1)), ("↓", "Move down", lambda: self._move(1)),
            ("↶", "Rotate left 90°", lambda: self._rotate(-90)), ("↷", "Rotate right 90°", lambda: self._rotate(90)),
            ("×", "Remove selected pages", self._remove),
        ):
            button = ttk.Button(tools, text=symbol, style="Tool.TButton", command=command)
            button.pack(side="left", padx=(0, 10 if len(self.tools) in (1, 3) else 4))
            self.tools.append(button)
            self._hint(button, hint)
        self.keep = ttk.Button(tools, text="Keep selected", command=self._keep)
        self.keep.pack(side="left", padx=(5, 0))
        self._hint(self.keep, "Keep only the selected pages, in their current order.")
        selection = ttk.Frame(content)
        selection.grid(row=3, column=0, columnspan=2, sticky="w", pady=(8, 0))
        ttk.Label(selection, text="Select by order").pack(side="left", padx=(0, 8))
        for label, offset, step in (("Odd pages", 0, 2), ("Even pages", 1, 2), ("Select all", 0, 1)):
            ttk.Button(selection, text=label, command=lambda start=offset, stride=step: self._select_rows(start, stride)
                       ).pack(side="left", padx=(0, 5))
        select = ttk.Frame(content)
        select.grid(row=4, column=0, columnspan=2, sticky="ew", pady=(12, 0))
        ttk.Label(select, text="Original pages").pack(side="left", padx=(0, 8))
        self.ranges = ttk.Entry(select, width=18)
        self.ranges.pack(side="left", fill="x", expand=True)
        self.ranges.bind("<Return>", self._apply_range)
        ttk.Button(select, text="Apply range", command=self._apply_range).pack(side="left", padx=(6, 0))
        self.tip = "Use Ctrl or Shift to select pages, or enter a range above (e.g. 4, 1-3)."
        self.note = StringVar(value=self.tip)
        ttk.Label(content, textvariable=self.note, width=1, wraplength=485, anchor="nw").grid(
            row=5, column=0, columnspan=2, sticky="nsew", pady=(6, 0))
        content.rowconfigure(5, minsize=44)
        self.table.bind("<<TreeviewSelect>>", self._selection_changed, add=True)
        self._refresh([self.pages[0].number])
        return self.table

    def buttonbox(self):
        ttk.Separator(self).pack(fill="x", padx=16)
        actions = ttk.Frame(self, padding=(16, 12))
        actions.pack(fill="x")
        ttk.Button(actions, text="Reset all", command=self._reset).pack(side="left")
        ttk.Button(actions, text="Cancel", command=self.cancel).pack(side="right")
        ttk.Button(actions, text="Done", style="Primary.TButton", command=self.ok).pack(side="right", padx=(0, 8))
        self.bind("<Destroy>", self._discard_preview)
        self.bind("<Escape>", self.cancel)
        self.bind("<Control-Return>", lambda event: self.ok())
        self.update_idletasks()
        # Establish the minimum once. Changing a preview or note must not resize the dialog.
        self.minsize(self.winfo_reqwidth(), self.winfo_reqheight())
        # Simpledialog measures only after body and actions exist. Anchor once, then let
        # the user decide how much room to give the preview.
        self.geometry(f"{self.winfo_reqwidth()}x{self.winfo_reqheight()}")
        self.resizable(True, True)

    def _hint(self, button, text):
        def show(event):
            self.previous_note = self.note.get()
            self.note.set(text)

        def restore(event):
            if self.note.get() == text:
                self.note.set(self.previous_note)

        for event in ("<Enter>", "<FocusIn>"):
            button.bind(event, show)
        for event in ("<Leave>", "<FocusOut>"):
            button.bind(event, restore)

    def _selection_changed(self, event):
        selected = self.table.selection()
        for button in self.tools:
            button.state(["!disabled" if selected else "disabled"])
        can_filter = 0 < len(selected) < len(self.pages)
        for button in (self.keep, self.tools[-1]):
            button.state(["!disabled" if can_filter else "disabled"])

    def _keep(self):
        selected = set(map(int, self.table.selection()))
        if not selected:
            self.note.set("Select at least one page to keep.")
            return
        self.pages = [page for page in self.pages if page.number in selected]
        self.ranges.delete(0, "end")
        self._refresh([self.pages[0].number])
        self.note.set("Only the chosen pages remain. Reset all restores the original document.")

    def _refresh(self, selected):
        self.summary.set(f"Keeping {len(self.pages)} of {self.count} pages")
        self.table.delete(*self.table.get_children())
        for index, item in enumerate(self.pages, 1):
            self.table.insert("", "end", iid=str(item.number), values=(index, item.number, f"{item.rotation}°"))
        if selected:
            self.table.selection_set([str(number) for number in selected])
            self.table.focus(str(selected[0]))
            self.table.see(str(selected[0]))

    def _discard_preview(self, event):
        if event.widget is self and self.pending_preview:
            self.after_cancel(self.pending_preview)

    def _queue_preview(self, event):
        # Moving through a long document with an arrow key shouldn't render every intermediate page.
        if self.pending_preview:
            self.after_cancel(self.pending_preview)
        self.pending_preview = self.after(45, self._render_preview)

    def _size_preview(self, event):
        if self.pending_preview:
            self.after_cancel(self.pending_preview)
        self.pending_preview = self.after(75, self._render_preview)

    def _render_preview(self):
        self.pending_preview = None
        self._preview(None)

    def _preview(self, _event):
        selected = self.table.selection()
        if not selected:
            return
        number = int(selected[0])
        item = next(p for p in self.pages if p.number == number)
        try:
            with closing(self.document[number - 1]) as page:
                width, height = page.get_size()
                if item.rotation % 180:
                    width, height = height, width
                available = self.preview.winfo_width(), self.preview.winfo_height()
                scale = min(max(180, available[0] - 18) / width, max(180, available[1] - 18) / height, 2)
                with closing(page.render(scale=scale, rotation=item.rotation, rev_byteorder=True)) as bitmap:
                    with bitmap.to_pil() as image:
                        self.photo = photo_image(image, self)
            self.preview.configure(image=self.photo, text="")
        except Exception:
            self.preview.configure(image="", text=f"Preview unavailable for page {number}.")

    def _move(self, step):
        selected = set(map(int, self.table.selection()))
        indices = range(1, len(self.pages)) if step < 0 else range(len(self.pages) - 2, -1, -1)
        for i in indices:
            if self.pages[i].number in selected and self.pages[i + step].number not in selected:
                self.pages[i], self.pages[i + step] = self.pages[i + step], self.pages[i]
        self._refresh([p.number for p in self.pages if p.number in selected])

    def _select_rows(self, start, stride):
        rows = self.table.get_children()[start::stride]
        self.table.selection_set(rows)
        if rows:
            self.table.focus(rows[0])
            self.table.see(rows[0])
        else:
            self.preview.configure(image="", text="No matching pages")
        self.table.focus_set()

    def _rotate(self, degrees):
        selected = set(map(int, self.table.selection()))
        self.pages = [Page(p.number, (p.rotation + degrees) % 360) if p.number in selected else p for p in self.pages]
        self._refresh([p.number for p in self.pages if p.number in selected])

    def _remove(self):
        selected = self.table.selection()
        if not selected:
            return
        if len(selected) == len(self.pages):
            self.note.set("Keep at least one page, or remove the whole file from the main list.")
            return
        index = self.table.index(selected[0])
        numbers = set(map(int, selected))
        self.pages = [p for p in self.pages if p.number not in numbers]
        self._refresh([self.pages[min(index, len(self.pages) - 1)].number])

    def _reset(self):
        self.ranges.delete(0, "end")
        self.pages = self._original()
        self._refresh([1])
        self.note.set("Restored every page in its original orientation and order.")

    def _apply_range(self, _event=None):
        try:
            order = parse_pages(self.ranges.get(), self.count)
        except ValueError as error:
            self.note.set(str(error))
            self.ranges.focus_set()
        else:
            current = {item.number: item for item in self.pages}
            self.pages = [current.get(number, Page(number)) for number in order]
            self.ranges.delete(0, "end")
            self._refresh(order[:1])
            self.note.set("Page order updated. Choose Done to keep these edits.")
        return "break"

    def validate(self):
        if self.ranges.get().strip():
            self._apply_range()
            return not self.ranges.get().strip()
        return True

    def apply(self):
        self.result = PagePlan(self.count, tuple(self.pages))
