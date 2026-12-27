"""Edit page order and orientation while previewing one source page at a time."""

from contextlib import closing
from tkinter import StringVar, simpledialog, ttk

from PIL import ImageTk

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
        content = ttk.Frame(master, padding=(10, 6, 10, 0))
        content.pack(fill="both", expand=True)
        content.columnconfigure(0, weight=1)
        content.rowconfigure(1, weight=1)
        self.summary = StringVar()
        ttk.Label(content, textvariable=self.summary).grid(row=0, column=0, sticky="w", pady=(0, 6))
        ttk.Label(content, text="Preview").grid(row=0, column=1, sticky="w", padx=(14, 0), pady=(0, 6))
        table = ttk.Frame(content)
        table.grid(row=1, column=0, sticky="nsew")
        self.table = ttk.Treeview(table, columns=("order", "page", "rotation"), show="headings", height=11)
        for column, title, size in (("order", "Order", 65), ("page", "Original page", 112),
                                    ("rotation", "Rotation", 85)):
            self.table.heading(column, text=title, anchor="w")
            self.table.column(column, width=size, anchor="w")
        scrollbar = ttk.Scrollbar(table, orient="vertical", command=self.table.yview)
        scrollbar.pack(side="right", fill="y")
        self.table.configure(yscrollcommand=scrollbar.set)
        self.table.pack(fill="both", expand=True)
        self.table.bind("<<TreeviewSelect>>", self._preview)
        self.table.bind("<Delete>", lambda _: self._remove())
        frame = ttk.Frame(content, width=212, height=236, relief="sunken", borderwidth=1)
        frame.grid(row=1, column=1, sticky="nsew", padx=(14, 0))
        frame.pack_propagate(False)
        self.preview = ttk.Label(frame, anchor="center", justify="center", wraplength=198)
        self.preview.pack(fill="both", expand=True)
        selection = ttk.Frame(content)
        selection.grid(row=2, column=0, columnspan=2, sticky="w", pady=(8, 0))
        ttk.Label(selection, text="Select by order").pack(side="left", padx=(0, 8))
        for label, offset, step in (("Odd pages", 0, 2), ("Even pages", 1, 2), ("Select all", 0, 1)):
            ttk.Button(selection, text=label, command=lambda start=offset, stride=step: self._select_rows(start, stride)
                       ).pack(side="left", padx=(0, 5))

        tools = ttk.Frame(content)
        tools.grid(row=3, column=0, columnspan=2, sticky="ew", pady=(10, 0))
        for text, command in (("Move up", lambda: self._move(-1)), ("Move down", lambda: self._move(1)),
                              ("Rotate left", lambda: self._rotate(-90)), ("Rotate right", lambda: self._rotate(90)),
                              ("Remove", self._remove)):
            ttk.Button(tools, text=text, command=command).pack(side="left", padx=(0, 5))
        select = ttk.Frame(content)
        select.grid(row=4, column=0, columnspan=2, sticky="ew", pady=(12, 0))
        ttk.Label(select, text="Keep in order").pack(side="left", padx=(0, 8))
        self.ranges = ttk.Entry(select, width=20)
        self.ranges.pack(side="left", fill="x", expand=True)
        self.ranges.bind("<Return>", self._apply_range)
        ttk.Button(select, text="Apply", command=self._apply_range).pack(side="left", padx=6)
        ttk.Button(select, text="Reset all", command=self._reset).pack(side="left")
        self.note = StringVar(value="Enter original page numbers, e.g. 4, 1-3. Use Ctrl or Shift to select several rows.")
        ttk.Label(content, textvariable=self.note, wraplength=530).grid(
            row=5, column=0, columnspan=2, sticky="w", pady=(6, 0))
        self._refresh([self.pages[0].number])
        return self.table

    def buttonbox(self):
        actions = ttk.Frame(self, padding=(14, 8, 14, 12))
        actions.pack(fill="x")
        ttk.Button(actions, text="Cancel", command=self.cancel).pack(side="right")
        ttk.Button(actions, text="Done", command=self.ok).pack(side="right", padx=(0, 6))
        self.bind("<Escape>", self.cancel)

    def _refresh(self, selected):
        self.summary.set(f"Keeping {len(self.pages)} of {self.count} pages")
        self.table.delete(*self.table.get_children())
        for index, item in enumerate(self.pages, 1):
            self.table.insert("", "end", iid=str(item.number), values=(index, item.number, f"{item.rotation}°"))
        if selected:
            self.table.selection_set([str(number) for number in selected])
            self.table.focus(str(selected[0]))
            self.table.see(str(selected[0]))

    def _preview(self, _event):
        selected = self.table.selection()
        if not selected:
            return
        number = int(selected[0])
        item = next(p for p in self.pages if p.number == number)
        try:
            with closing(self.document[number - 1]) as page:
                width, height = page.get_size()
                scale = min(200 / max(width, height), 2)
                with closing(page.render(scale=scale, rotation=item.rotation, rev_byteorder=True)) as bitmap:
                    with bitmap.to_pil() as image:
                        self.photo = ImageTk.PhotoImage(image, master=self)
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
        selected = list(map(int, self.table.selection()))
        self.pages = [Page(p.number, (p.rotation + degrees) % 360) if p.number in selected else p for p in self.pages]
        self._refresh(selected)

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
            self.note.set("Page order updated. Click Done to keep these edits.")
        return "break"

    def validate(self):
        if self.ranges.get().strip():
            self._apply_range()
            return not self.ranges.get().strip()
        return True

    def apply(self):
        self.result = PagePlan(self.count, tuple(self.pages))
