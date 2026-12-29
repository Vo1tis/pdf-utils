"""Window icons and the app-wide light/dark switch."""

import ctypes
import io
import math
import sys
import tkinter as tk
from pathlib import Path
from tkinter import messagebox, ttk

from PIL import Image, ImageDraw

from converter_settings import dark_mode_enabled, save_theme


def set_window_icon(root):
    icon = Path(__file__).with_name("assets") / "PDF-Utils.ico"
    if sys.platform == "win32":
        root.iconbitmap(default=str(icon))
        root.iconbitmap(str(icon))
    else:
        # Give the window manager the same size-specific artwork as Windows.
        with Image.open(icon) as source:
            icons = []
            for size in sorted(source.ico.sizes(), reverse=True):
                with io.BytesIO() as data:
                    source.ico.getimage(size).save(data, format="PNG")
                    icons.append(tk.PhotoImage(master=root, data=data.getvalue()))
            root.iconphoto(True, *icons)


def apply_palette(root, dark):
    if dark:
        background, field, button, hover = "#20242b", "#181c22", "#303641", "#404959"
        text, muted, border, accent = "#eef1f6", "#9aa6b8", "#495363", "#92b8ff"
        selected, highlighted = "#344e78", "#ffffff"
    else:
        background, field, button, hover = "#f5f6f8", "#ffffff", "#ffffff", "#e7edf5"
        text, muted, border, accent = "#222831", "#677282", "#bec7d3", "#28559a"
        selected, highlighted = "#28559a", "#ffffff"

    style = ttk.Style(root)
    root.configure(background=background)
    style.configure(".", background=background, foreground=text, fieldbackground=field,
                    bordercolor=border, darkcolor=border, lightcolor=background,
                    selectbackground=selected, selectforeground=highlighted,
                    troughcolor=field, arrowcolor=text, focuscolor=accent)
    style.map(".", foreground=[("disabled", muted)], arrowcolor=[("disabled", muted)])
    style.configure("TLabel", foreground=text, background=background)
    style.configure("TLabelframe", bordercolor=border, lightcolor=background, darkcolor=border)
    style.configure("TLabelframe.Label", foreground=text, background=background)
    style.configure("Subtle.TLabel", foreground=muted)
    style.configure("TSeparator", background=border, lightcolor=border, darkcolor=border)
    style.configure("Treeview.Heading", foreground=text, relief="flat", padding=(6, 4))
    style.configure("Treeview", borderwidth=0, padding=0)
    style.configure("Horizontal.TProgressbar", thickness=9, bordercolor=border)
    style.configure("TNotebook", background=background, borderwidth=0, lightcolor=background, darkcolor=background)
    style.configure("TNotebook.Tab", padding=(getattr(getattr(root, "tabs", None), "tab_padding", 7), 5),
                    lightcolor=border, darkcolor=border, bordercolor=border)
    for control in ("TRadiobutton", "TCheckbutton"):
        style.configure(control, background=background, foreground=text, indicatorbackground=field)
        style.map(control, background=[("disabled", background), ("active", hover), ("!active", background)],
                  foreground=[("disabled", muted), ("!disabled", text)],
                  indicatorbackground=[("disabled", button), ("selected", accent), ("active", button)],
                  indicatorforeground=[("selected", field), ("!selected", text)],
                  indicatorcolor=[("selected", accent), ("active", hover), ("!selected", field)],
                  lightcolor=[("active", hover), ("!active", background)],
                  darkcolor=[("active", hover), ("!active", background)])
    style.configure("Primary.TButton", background=selected, foreground="#ffffff", padding=(10, 5))
    style.map("Primary.TButton", background=[("disabled", border), ("pressed", "#234679"),
                                            ("active", "#3666a6"), ("!disabled", selected)],
              foreground=[("!disabled", "#ffffff")])
    style.configure("Tool.TButton", padding=(3, 1), width=3, font=("TkDefaultFont", 13))
    style.configure("TButton", padding=(6, 4))
    style.configure("Treeview", rowheight=max(23, round(root.winfo_fpixels("18p"))))
    style.map("TNotebook.Tab", bordercolor=[("selected", accent), ("active", accent), ("!active", border)],
              lightcolor=[("selected", background), ("!selected", field)],
              darkcolor=[("selected", background), ("!selected", field)],
              background=[("selected", background), ("active", hover), ("!selected", field)],
              foreground=[("disabled", muted), ("selected", accent), ("!selected", text)])
    for name in ("TButton", "Treeview.Heading"):
        style.configure(name, background=button, lightcolor=button, darkcolor=button)
        states = [("disabled", background), ("pressed", border), ("active", hover)]
        style.map(name, background=states, lightcolor=states, darkcolor=states, bordercolor=[("focus", accent)])
    style.configure("Treeview", background=field, fieldbackground=field, foreground=text)
    style.configure("Treeview.Heading", bordercolor=border)
    style.map("Treeview.Heading", foreground=[("disabled", muted), ("!disabled", text)],
              background=[("!disabled", button)], lightcolor=[("!disabled", button)],
              darkcolor=[("!disabled", button)], bordercolor=[("!disabled", border)])
    # Keep focus visible when hovering over fields in either theme.
    style.map("TButton", bordercolor=[("disabled", border), ("focus", accent), ("active", accent), ("!active", border)])
    style.configure("TCombobox", arrowcolor=text, arrowsize=13)
    style.configure("TSpinbox", arrowcolor=text)
    style.configure("TEntry", padding=(5, 3))
    style.map("Treeview", background=[("selected", selected)], foreground=[("selected", highlighted)])
    for name in ("TEntry", "TCombobox", "TSpinbox"):
        style.configure(name, insertcolor=text, fieldbackground=field, foreground=text)
        style.map(name, fieldbackground=[("disabled", background), ("readonly", field)],
                  foreground=[("disabled", muted), ("readonly", text)],
                  background=[("active", hover), ("!active", button)],
                  bordercolor=[("focus", accent)])
    style.configure("Horizontal.TProgressbar", background=accent, lightcolor=accent, darkcolor=accent,
                    troughcolor=field, bordercolor=border)
    style.configure("Vertical.TScrollbar", background=border, darkcolor=border, lightcolor=border)
    style.map("Vertical.TScrollbar", background=[("active", muted)])
    style.configure("Theme.TCheckbutton", background=background)
    style.map("Theme.TCheckbutton", background=[("active", background)])

    # Tk caches the popdown list after its first use, outside the ttk widget tree.
    for widget, options in {
        "Listbox": dict(background=field, foreground=text, selectBackground=selected, selectForeground=highlighted),
        "Text": dict(background=field, foreground=text, insertBackground=text,
                     selectBackground=selected, selectForeground=highlighted),
        "Toplevel": dict(background=background),
        "Frame": dict(background=background),
        "Canvas": dict(background=border, highlightBackground=border),
        "Menu": dict(background=field, foreground=text, activeBackground=hover, activeForeground=text),
    }.items():
        for option, color in options.items():
            root.option_add(f"*{widget}.{option}", color)

    def refresh(parent):
        for child in parent.winfo_children():
            if isinstance(child, ttk.Combobox):
                popup = f"{child}.popdown.f.l"
                if root.tk.call("winfo", "exists", popup):
                    root.tk.call(popup, "configure", "-background", field, "-foreground", text,
                                 "-selectbackground", selected, "-selectforeground", highlighted)
            elif isinstance(child, tk.Canvas):
                child.configure(background=border, highlightbackground=border)
            elif isinstance(child, tk.Text):
                child.configure(background=field, foreground=text, insertbackground=text,
                                selectbackground=selected, selectforeground=highlighted)
            elif isinstance(child, tk.Toplevel):
                child.configure(background=background)
            refresh(child)

    refresh(root)
    # Windows 10 can repaint just the caption text when forced into dark mode.
    # Leave the whole non-client area to the native theme on those builds.
    if sys.platform == "win32" and sys.getwindowsversion().build >= 22000:
        handle = ctypes.c_void_p(int(root.wm_frame(), 0))
        value = ctypes.c_int(dark)
        ctypes.windll.dwmapi.DwmSetWindowAttribute(handle, 20, ctypes.byref(value), ctypes.sizeof(value))


def switch_image(root, dark):
    scale = 4
    track = "#444e60" if dark else "#d7dfe9"
    thumb = "#252a35" if dark else "#ffffff"
    sun = "#c2cede" if dark else "#ab5a08"
    moon = "#c9d8ff" if dark else "#52637d"
    image = Image.new("RGBA", (68 * scale, 32 * scale))
    pen = ImageDraw.Draw(image)
    pen.rounded_rectangle((0, 0, image.width - 1, image.height - 1), radius=16 * scale, fill=track)
    x = 51 if dark else 17
    pen.circle((x * scale, 16 * scale), 13 * scale, fill=thumb)
    pen.circle((17 * scale, 16 * scale), 4 * scale, fill=sun)
    for index in range(8):
        angle = math.pi * index / 4
        ray = [((17 + r * math.cos(angle)) * scale, (16 + r * math.sin(angle)) * scale) for r in (6, 9)]
        pen.line(ray, fill=sun, width=6)
    pen.circle((51 * scale, 16 * scale), 8 * scale, fill=moon)
    pen.circle((54.5 * scale, 13.5 * scale), 7 * scale, fill=thumb if dark else track)
    width = round(68 * root.winfo_fpixels("1i") / 96)
    with io.BytesIO() as data:
        image.resize((width, round(width * 32 / 68)), Image.Resampling.LANCZOS).save(data, format="PNG")
        return tk.PhotoImage(master=root, data=data.getvalue())


def theme_switch(header, path):
    root = header.winfo_toplevel()
    style = ttk.Style(root)
    style.theme_use("clam")
    style.layout("Theme.TCheckbutton", [
        ("Checkbutton.focus", {"children": [("Checkbutton.label", {"sticky": "nswe"})]})
    ])
    dark = tk.BooleanVar(master=root, value=dark_mode_enabled(path))
    apply_palette(root, dark.get())

    def toggle():
        apply_palette(root, dark.get())
        try:
            save_theme(path, dark.get())
        except OSError as error:
            messagebox.showwarning("Could not save appearance", str(error), parent=root)

    button = ttk.Checkbutton(header, text="Dark mode", variable=dark, command=toggle,
                             style="Theme.TCheckbutton", cursor="hand2", takefocus=True)
    button.icons = (switch_image(root, False), switch_image(root, True))
    button.configure(image=(button.icons[0], "selected", button.icons[1]))
    return button
