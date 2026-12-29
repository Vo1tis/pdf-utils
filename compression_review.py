"""Let the user compare the measured results before publishing any copies."""

import io
import tkinter as tk
from contextlib import closing
from tkinter import simpledialog, ttk

import pypdfium2 as pdfium

from pdf_compression import batches, total, size_label


class CompressionReview(simpledialog.Dialog):
    def __init__(self, parent, plan):
        self.plan = plan
        self.index = -1
        self.page = 0
        self.zoom = 1
        self.center = (0.5, 0.5)
        self.photos = []
        self.groups = batches(plan.balanced, plan.target) if plan.can_batch() else []
        self._render_id = None
        super().__init__(parent.winfo_toplevel(), "Review compression")

    def destroy(self):
        if self._render_id:
            self.after_cancel(self._render_id)
        super().destroy()

    def body(self, master):
        plan = self.plan
        body = ttk.Frame(master, padding=(12, 6, 12, 0))
        body.pack(fill="both", expand=True)
        body.columnconfigure(0, weight=1)
        body.rowconfigure(4, weight=1)
        before = total(plan.sources)
        balanced = total(plan.balanced)
        count = len(plan.sources)
        scope = "per PDF" if plan.per_file else "combined"
        target = f"{size_label(plan.target)} {scope}" if plan.target is not None else "No size target"
        title = f"{count} PDF{'s' if count != 1 else ''}   ·   {size_label(before)} before   ·   {target}"
        ttk.Label(body, text=title, font=("TkDefaultFont", 12, "bold")).grid(sticky="w", pady=(0, 6))
        self.choice = tk.StringVar(master=self, value="balanced")
        options = ttk.Frame(body)
        options.grid(row=1, column=0, sticky="ew")
        options.columnconfigure(1, weight=1)
        self.warning = tk.StringVar(master=self)

        def option(key, text, detail):
            row = options.grid_size()[1]
            ttk.Radiobutton(options, text=text, value=key, variable=self.choice,
                            command=self._update_choice).grid(row=row, column=0, sticky="w", pady=3)
            ttk.Label(options, text=detail, wraplength=430).grid(row=row, column=1, sticky="w", padx=(16, 0))

        def outcome(items):
            if plan.per_file:
                fits = sum(item.size <= plan.target for item in items)
                return f"{fits} of {count} within target"
            return "Within target" if plan.within_limit(items) else "Over target"

        if self.groups:
            parts = []
            for group in self.groups[:2]:
                subtotal = sum(plan.balanced[i].size for i in group)
                noun = "PDF" if len(group) == 1 else "PDFs"
                parts.append(f"{len(group)} {noun} at {size_label(subtotal)}")
            summary = "   +   ".join(parts) if len(self.groups) == 2 else f"{size_label(balanced)} across {len(self.groups)} folders"
            option("batches", f"Keep more detail   ·   {len(self.groups)} batches", summary)
            self.choice.set("smaller" if plan.smaller and plan.within_limit(plan.smaller) else "batches")
        elif plan.target is None:
            option("balanced", "Balanced", f"{size_label(balanced)} total   ·   No size target")
        elif plan.within_limit(plan.sources):
            option("balanced", "Already within target", "Save unchanged copies")
        else:
            label = "Keep more detail" if plan.smaller else "Balanced"
            option("balanced", label, f"{size_label(balanced)} total   ·   {outcome(plan.balanced)}")
        if plan.smaller:
            fits_together = not plan.per_file and count > 1 and plan.within_limit(plan.smaller)
            label = "Send together   ·   1 batch" if fits_together else "Stronger compression"
            option("smaller", label, f"{size_label(total(plan.smaller))} total   ·   {outcome(plan.smaller)}")
        ttk.Label(body, textvariable=self.warning, wraplength=680, justify="left").grid(
            row=2, column=0, sticky="w", pady=(4, 6))
        listing = ttk.Frame(body)
        listing.grid(row=3, column=0, sticky="ew")
        columns = ["File", "Before", "Balanced"]
        if self.groups:
            columns.append("Batch")
        if plan.smaller:
            columns.append("Stronger")
        if plan.per_file and plan.target is not None:
            columns.append("Selected")
        self.table = ttk.Treeview(listing, columns=columns, show="headings", selectmode="browse", height=5)
        for col in columns:
            align = "w" if col == "File" else "e"
            self.table.heading(col, text=col, anchor=align)
            self.table.column(col, width=260 if col == "File" else 104, anchor=align, stretch=col == "File")
        bar = ttk.Scrollbar(listing, orient="vertical", command=self.table.yview)
        bar.pack(side="right", fill="y")
        self.table.configure(yscrollcommand=bar.set)
        self.table.pack(fill="both", expand=True)
        assignments = {}
        for number, group in enumerate(self.groups, 1):
            for i in group:
                assignments[i] = number
        self.assignments = assignments
        for i, source in enumerate(plan.sources):
            item = plan.balanced[i]
            values = [source.path.name, size_label(source.size), size_label(item.size)]
            if self.groups:
                values.append(assignments[i])
            if plan.smaller:
                values.append(size_label(plan.smaller[i].size))
            self.table.insert("", "end", iid=str(i), values=values)
        self.table.bind("<<TreeviewSelect>>", self._select_file)
        self.details = tk.StringVar()
        ttk.Label(body, textvariable=self.details, wraplength=680).grid(row=4, column=0, sticky="w", pady=(6, 0))
        self.images = []
        previews = ttk.Frame(body)
        previews.grid(row=5, column=0, sticky="ew", pady=(4, 6))
        for col, label in enumerate(("Original", "Selected result")):
            previews.columnconfigure(col, weight=1, uniform="preview")
            ttk.Label(previews, text=label).grid(row=0, column=col)
            pane = tk.Canvas(previews, width=310, height=198, background=ttk.Style(self).lookup(".", "bordercolor"), highlightthickness=0, cursor="crosshair")
            pane.grid(row=1, column=col, sticky="ew", padx=3)
            pane.bind("<Button-1>", self._zoom_at)
            self.images.append(pane)
        controls = ttk.Frame(body)
        controls.grid(row=6, column=0, sticky="ew")
        self.prev = ttk.Button(controls, text="Previous", command=lambda: self._turn(-1))
        self.prev.pack(side="left")
        self.counter = ttk.Label(controls)
        self.counter.pack(side="left", padx=8)
        self.next = ttk.Button(controls, text="Next", command=lambda: self._turn(1))
        self.next.pack(side="left")
        ttk.Button(controls, text="Fit page", command=lambda: self._turn(0)).pack(side="right")
        ttk.Label(controls, text="Click either preview to inspect detail.").pack(side="right", padx=10)
        results = plan.smaller or plan.balanced
        changed = max(range(len(plan.sources)), key=lambda i: (
            results[i].method == "Reduced resolution", plan.sources[i].size - results[i].size))
        self.table.selection_set(str(changed))
        self.table.see(str(changed))
        self._select_file()
        return self.table

    def buttonbox(self):
        actions = ttk.Frame(self, padding=(18, 8, 18, 12))
        actions.pack(fill="x")
        ttk.Button(actions, text="Cancel", command=self.cancel).pack(side="right")
        self.save = ttk.Button(actions, command=self.ok)
        self.save.pack(side="right", padx=(0, 8))
        self.bind("<Escape>", self.cancel)
        self._update_choice()

    def _items(self):
        return self.plan.smaller if self.choice.get() == "smaller" else self.plan.balanced

    def _update_choice(self):
        choice = self.choice.get()
        action = "Save copies"
        items = self._items()
        limit = self.plan.target
        if limit is None:
            text = "Balanced keeps image dimensions. Check JPEG quality before saving."
        elif choice == "batches":
            text = "One folder per batch. Every PDF stays whole. Image dimensions stay the same."
            action = "Save batches"
        elif self.plan.per_file:
            over = 0
            for i, item in enumerate(items):
                too_large = item.size > limit
                self.table.set(str(i), "Selected", "Over target" if too_large else "Within target")
                over += int(too_large)
            text = "Each PDF fits its own limit."
            if over:
                text = f"{over} of {len(items)} exceed the individual limit. Saving includes every file."
                action = "Save over target"
        elif not self.plan.within_limit(items):
            text = "The combined size exceeds the target. Every PDF stays whole."
            if any(item.size > limit for item in items):
                text = "At least one PDF exceeds the target on its own. Every PDF stays whole."
            action = "Save over target"
        else:
            text = "Save all PDFs together in one folder. Check fine print before saving."
        if choice == "smaller":
            reduced = sum(item.method == "Reduced resolution" for item in items)
            if reduced:
                text += f" Lower resolution in {reduced} of {len(items)} PDFs."
        self.warning.set(text)
        self.save.configure(text=action)
        # Show a document affected by the quality choice on first open.
        if self.index >= 0:
            self._show()

    def _select_file(self, event=None):
        selection = self.table.selection()
        if not selection or self.index == int(selection[0]):
            return
        self.index = int(selection[0])
        self.page = 0
        self._turn(0)

    def _turn(self, step):
        self.page += step
        self.zoom = 1
        self.center = (0.5, 0.5)
        self._show()

    def _zoom_at(self, event):
        if self._render_id or not self.photos:
            return
        photo = self.photos[0]
        x = (event.x - event.widget.winfo_width() / 2) / photo.width()
        y = (event.y - event.widget.winfo_height() / 2) / photo.height()
        self.center = tuple(min(1, max(0, c + delta / self.zoom)) for c, delta in zip(self.center, (x, y)))
        self.zoom = min(self.zoom * 2, 16)
        self._show()

    def _show(self):
        # Coalesce fast keyboard navigation; PDFium stays on the UI thread.
        if getattr(self, "_render_id", None):
            self.after_cancel(self._render_id)
        self._render_id = self.after(50, self._render_pair)

    def _render_pair(self):
        self._render_id = None
        source = self.plan.sources[self.index]
        item = self._items()[self.index]
        info = f"{source.path.name[:58]}   ·   {item.method}"
        if item.method == "Reduced resolution":
            info += "   ·   Check small text"
        if self.choice.get() == "batches":
            number = self.assignments[self.index]
            group = self.groups[number - 1]
            size = sum(self.plan.balanced[j].size for j in group)
            info += f"   ·   Batch {number}: {len(group)} files, {size_label(size)}"
        self.details.set(info)
        self.photos.clear()
        for pane in self.images:
            pane.delete("all")
        try:
            for pane, copy in zip(self.images, (source, item)):
                with closing(pdfium.PdfDocument(copy.path)) as pdf, closing(pdf[self.page]) as page:
                    count = len(pdf)
                    w, h = page.get_size()
                    scale = min(310 / w, 198 / h) * self.zoom
                    dx, dy = max(0, w - 310 / scale), max(0, h - 198 / scale)
                    left = min(dx, max(0, self.center[0] * w - 155 / scale))
                    top = min(dy, max(0, self.center[1] * h - 99 / scale))
                    crop = (left, dy - top, dx - left, top)
                    with closing(page.render(scale=scale, crop=crop)) as bitmap, bitmap.to_pil() as image, io.BytesIO() as data:
                        image.save(data, format="PNG")
                        photo = tk.PhotoImage(master=pane, data=data.getvalue())
                    self.photos.append(photo)
                    pane.create_image(max(310, pane.winfo_width()) // 2, 99, image=photo)
            self.counter.configure(text=f"{self.page + 1} / {count}")
            self.prev.state(["disabled" if self.page == 0 else "!disabled"])
            self.next.state(["disabled" if self.page + 1 >= count else "!disabled"])
        except Exception:
            self.counter.configure(text="Preview unavailable")
            self.prev.state(["disabled"])
            self.next.state(["disabled"])

    def apply(self):
        self.result = self.choice.get()
