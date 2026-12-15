"""
Embroidery Studio - a desktop app for creating machine embroidery designs.

Draw running stitches, satin columns and fills, add text, auto-digitize
images, preview the stitch-out, and export to PES, DST, JEF, EXP, VP3 and
more. Run:  python embroidery_studio.py
"""
from __future__ import annotations

import copy
import json
import math
import os
import sys
import tkinter as tk
from tkinter import colorchooser, filedialog, messagebox, simpledialog, ttk

from PIL import Image, ImageDraw

import design as dz
import stitch_engine as se
import ui
from ui import THEMES, blend, luminance

APP_NAME = "Embroidery Studio"
PROJECT_EXT = ".emb.json"

STITCH_LENGTH_PRESETS = (("Short", 1.5), ("Normal", 2.5), ("Long", 4.0))


HOOPS = {
    "4 x 4 in (100 x 100 mm) - SE700": (100, 100),
    "5 x 7 in (130 x 180 mm)": (130, 180),
    "6 x 10 in (160 x 260 mm)": (160, 260),
    "8 x 8 in (200 x 200 mm)": (200, 200),
    "8 x 12 in (200 x 300 mm)": (200, 300),
    "Small (70 x 70 mm)": (70, 70),
}

UNITS = {"mm": ("mm", 1.0), "in": ("in", 25.4)}

TOOLS = [
    ("select", "Select", "V"),
    ("run", "Running", "R"),
    ("satin", "Satin", "S"),
    ("fill", "Fill shape", "F"),
    ("rect", "Rectangle", "B"),
    ("ellipse", "Ellipse", "E"),
    ("star", "Star", ""),
    ("heart", "Heart", ""),
    ("text", "Text", "T"),
]

TOOL_HINTS = {
    "select": "Click to select, drag to move, drag a handle to reshape, Ctrl+click a handle to switch corner/curve. "
              "Arrow keys nudge.",
    "run": "Click to add points (Ctrl+click = sharp corner). Click the last point to finish, or the first point "
           "to close a loop. Esc cancels.",
    "satin": "Click along the centre of the column (Ctrl+click = sharp corner). Click the last point to finish, "
             "or the first point to close it.",
    "fill": "Click around the shape (Ctrl+click = sharp corner). Click the first or last point to close it.",
    "rect": "Drag to draw a filled rectangle.",
    "ellipse": "Drag to draw a filled ellipse.",
    "star": "Drag from the centre outwards to draw a filled star.",
    "heart": "Drag from the centre outwards to draw a filled heart.",
    "text": "Click where the text should start.",
}


def to_photo(img: Image.Image) -> tk.PhotoImage:
    """Show a Pillow image in Tk without PIL.ImageTk (Tk reads PPM natively,
    which keeps the packaged .exe free of Pillow's Tk bridge)."""
    import io
    buf = io.BytesIO()
    img.convert("RGB").save(buf, format="PPM")
    return tk.PhotoImage(data=buf.getvalue(), format="PPM")


def settings_path() -> str:
    if sys.platform.startswith("win"):
        base = os.environ.get("APPDATA") or os.path.expanduser("~")
        return os.path.join(base, "EmbroideryStudio", "settings.json")
    return os.path.join(os.path.expanduser("~"), ".config", "embroidery-studio", "settings.json")


def load_settings() -> dict:
    try:
        with open(settings_path(), encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {}


def save_settings(data: dict) -> None:
    try:
        os.makedirs(os.path.dirname(settings_path()), exist_ok=True)
        with open(settings_path(), "w", encoding="utf-8") as f:
            json.dump(data, f, indent=1)
    except Exception:
        pass


def set_titlebar_dark(win: tk.Misc, dark: bool) -> None:
    """Dark window title bar on Windows 10 (20H1+) and Windows 11."""
    if not sys.platform.startswith("win"):
        return
    try:
        import ctypes
        win.update_idletasks()
        hwnd = ctypes.windll.user32.GetParent(win.winfo_id())
        val = ctypes.c_int(1 if dark else 0)
        for attr in (20, 19):  # DWMWA_USE_IMMERSIVE_DARK_MODE (new id, then pre-20H1 id)
            if ctypes.windll.dwmapi.DwmSetWindowAttribute(hwnd, attr, ctypes.byref(val), ctypes.sizeof(val)) == 0:
                break
        # nudge Windows to repaint the frame
        w, h = win.winfo_width(), win.winfo_height()
        win.geometry(f"{w + 1}x{h}")
        win.geometry(f"{w}x{h}")
    except Exception:
        pass


def enable_windows_dpi() -> None:
    if sys.platform.startswith("win"):
        try:
            import ctypes
            ctypes.windll.shcore.SetProcessDpiAwareness(1)
        except Exception:
            pass


class App:
    def __init__(self, root: tk.Tk):
        self.root = root
        self.design = dz.Design()
        self.path: str | None = None
        self.dirty = False
        self.undo_stack: list = []
        self.redo_stack: list = []
        self.cache: dict = {}            # object id -> blocks
        self.selected: dz.EmbObject | None = None
        self.tool = tk.StringVar(value="select")
        self.current_color = "#c8102e"
        self.show_stitches = tk.BooleanVar(value=True)
        self.show_grid = tk.BooleanVar(value=True)
        self.scale = 5.0                 # pixels per mm
        self.offset = [40.0, 40.0]
        self.draft: list = []            # points being drawn
        self.drag = None
        self.hover = None
        self._ctrl = False
        self.settings = load_settings()
        self.dark = tk.BooleanVar(value=bool(self.settings.get("dark", False)))
        self.draw_curves = tk.BooleanVar(value=bool(self.settings.get("curves", True)))
        self.draft_corners: set = set()
        self.preview_w = tk.DoubleVar(value=float(self.settings.get("preview_width", 100)))
        self.show_numbers = tk.BooleanVar(value=bool(self.settings.get("grid_numbers", True)))
        self.units = tk.StringVar(value=self.settings.get("units", "mm") if self.settings.get("units") in UNITS
                                  else "mm")
        self._bg_key = None
        self._bg_photo = None
        self.P = THEMES["light"]
        self.themed: list = []           # custom-drawn widgets repainted on theme change

        self.fonts = ui.setup_fonts(root)
        self.style = ttk.Style()
        self._menus()
        self._layout()
        self._bind_keys()
        self.apply_theme(save=False)
        self.set_tool("select")
        self.refresh_all()
        self.root.after(50, self.zoom_fit)
        self.root.protocol("WM_DELETE_WINDOW", self.quit)

    # ------------------------------------------------------------------ setup
    def apply_theme(self, save: bool = True):
        """Switch between light and dark mode."""
        dark = self.dark.get()
        P = self.P = THEMES["dark" if dark else "light"]
        ui.style_ttk(self.root, self.style, P, dark, self.fonts)
        # plain Tk widgets, now and for windows opened later
        opts = {"*Text.background": P["field"], "*Text.foreground": P["fieldfg"],
                "*Text.insertBackground": P["fg"], "*Text.selectBackground": P["select"],
                "*Listbox.background": P["field"], "*Listbox.foreground": P["fieldfg"],
                "*Listbox.selectBackground": P["select"], "*Listbox.selectForeground": P["selectfg"],
                "*Toplevel.background": P["bg"], "*Canvas.background": P["bg"],
                "*Menu.background": P["field"], "*Menu.foreground": P["fg"],
                "*Menu.activeBackground": P["select"], "*Menu.activeForeground": P["selectfg"],
                "*Menu.relief": "flat", "*Menu.borderWidth": 1,
                "*TCombobox*Listbox.background": P["field"], "*TCombobox*Listbox.foreground": P["fieldfg"],
                "*TCombobox*Listbox.selectBackground": P["select"],
                "*TCombobox*Listbox.selectForeground": P["selectfg"],
                "*TCombobox*Listbox.font": self.fonts["body"]}
        for k, v in opts.items():
            self.root.option_add(k, v)
        self.root.configure(bg=P["border"])
        self.listbox.configure(bg=P["bg"], fg=P["fieldfg"], selectbackground=P["select"],
                               selectforeground=P["selectfg"], highlightthickness=0, bd=0)
        self.canvas.configure(bg=P["canvas"])
        for f in self.lines:
            f.configure(bg=P["border"])
        for w in self.themed:
            if isinstance(w, ui.ScrollPanel):
                w.recolor(P["bg"])
            else:
                w.paint()
        for m in self.menus:
            try:
                m.configure(bg=P["field"], fg=P["fg"], activebackground=P["select"],
                            activeforeground=P["selectfg"], selectcolor=P["fg"])
            except tk.TclError:
                pass
        for w in [self.root] + [t for t in self.root.winfo_children() if isinstance(t, tk.Toplevel)]:
            set_titlebar_dark(w, dark)
        if save:
            self.settings["dark"] = dark
            save_settings(self.settings)
        self._bg_key = None
        self.refresh_all()

    def toggle_dark(self):
        self.dark.set(not self.dark.get())
        self.apply_theme()

    def restore_hint(self):
        self.hint.set(TOOL_HINTS.get(self.tool.get(), ""))

    def set_numbers(self):
        self.settings["grid_numbers"] = self.show_numbers.get()
        save_settings(self.settings)
        self.numbers_btn.checked = self.show_numbers.get()
        self.numbers_btn.paint()
        self.redraw()

    def toggle_numbers(self):
        self.show_numbers.set(not self.show_numbers.get())
        if self.show_numbers.get() and not self.show_grid.get():
            self.show_grid.set(True)
        self.set_numbers()

    def set_units(self, u: str | None = None):
        if u:
            self.units.set(u)
        self.settings["units"] = self.units.get()
        save_settings(self.settings)
        self.units_btn.paint()
        self.refresh_all()

    def fmt_len(self, mm: float, digits: int | None = None) -> str:
        """A length in the chosen units, e.g. '48.2 mm' or '1.90 in'."""
        name, f = UNITS[self.units.get()]
        d = digits if digits is not None else (1 if name == "mm" else 2)
        return f"{mm / f:.{d}f} {name}"

    def fmt_size(self, w: float, h: float) -> str:
        name, f = UNITS[self.units.get()]
        d = 1 if name == "mm" else 2
        return f"{w / f:.{d}f} × {h / f:.{d}f} {name}"

    def make_dialog(self, title: str) -> tk.Toplevel:
        d = tk.Toplevel(self.root)
        d.title(title)
        d.transient(self.root)
        d.configure(bg=self.P["bg"])
        d.after(20, lambda: set_titlebar_dark(d, self.dark.get()))
        return d

    def _menus(self):
        m = tk.Menu(self.root)
        f = tk.Menu(m, tearoff=0)
        self.menus = [m, f]
        f.add_command(label="New", accelerator="Ctrl+N", command=self.new)
        f.add_command(label="Open Project...", accelerator="Ctrl+O", command=self.open_project)
        f.add_command(label="Save Project", accelerator="Ctrl+S", command=self.save)
        f.add_command(label="Save Project As...", command=self.save_as)
        f.add_separator()
        f.add_command(label="Import Image (auto-digitize)...", accelerator="Ctrl+I", command=self.import_image)
        f.add_command(label="Import Embroidery File...", command=self.import_embroidery)
        f.add_command(label="Load Tracing Image...", command=self.load_background)
        f.add_separator()
        f.add_command(label="Export Machine File...", accelerator="Ctrl+E", command=self.export)
        f.add_separator()
        f.add_command(label="Exit", command=self.quit)
        m.add_cascade(label="File", menu=f)

        e = tk.Menu(m, tearoff=0)
        self.menus.append(e)
        e.add_command(label="Undo", accelerator="Ctrl+Z", command=self.undo)
        e.add_command(label="Redo", accelerator="Ctrl+Y", command=self.redo)
        e.add_separator()
        e.add_command(label="Duplicate", accelerator="Ctrl+D", command=self.duplicate)
        e.add_command(label="Delete", accelerator="Del", command=self.delete)
        e.add_separator()
        e.add_command(label="Rotate 90°", command=lambda: self.rotate_sel(90))
        e.add_command(label="Rotate...", command=self.rotate_prompt)
        e.add_command(label="Resize...", command=self.resize_prompt)
        e.add_command(label="Mirror Horizontally", command=self.mirror_sel)
        e.add_command(label="Center in Hoop", command=self.center_sel)
        e.add_separator()
        e.add_command(label="Sew Earlier", accelerator="Ctrl+Up", command=lambda: self.reorder(-1))
        e.add_command(label="Sew Later", accelerator="Ctrl+Down", command=lambda: self.reorder(1))
        m.add_cascade(label="Edit", menu=e)

        v = tk.Menu(m, tearoff=0)
        self.menus.append(v)
        v.add_command(label="Zoom In", accelerator="+", command=lambda: self.zoom(1.25))
        v.add_command(label="Zoom Out", accelerator="-", command=lambda: self.zoom(0.8))
        v.add_command(label="Fit Hoop", accelerator="0", command=self.zoom_fit)
        v.add_separator()
        v.add_checkbutton(label="Show Stitches (off = outlines)", variable=self.show_stitches,
                          command=self.redraw)
        v.add_checkbutton(label="Show Grid", variable=self.show_grid, command=self.redraw)
        v.add_checkbutton(label="Show Grid Numbers", variable=self.show_numbers, command=self.set_numbers)
        um = tk.Menu(v, tearoff=0)
        self.menus.append(um)
        um.add_radiobutton(label="Millimetres (mm)", value="mm", variable=self.units, command=self.set_units)
        um.add_radiobutton(label="Inches (in)", value="in", variable=self.units, command=self.set_units)
        v.add_cascade(label="Units", menu=um)
        pv = tk.Menu(v, tearoff=0)
        self.menus.append(pv)
        for label, val in (("Fine (50%)", 50), ("True thread width (100%)", 100), ("Bold (200%)", 200)):
            pv.add_radiobutton(label=label, value=val, variable=self.preview_w,
                               command=self.preview_width_changed)
        v.add_cascade(label="Stitch Preview Thickness", menu=pv)
        v.add_checkbutton(label="Dark Mode", variable=self.dark, command=self.apply_theme)
        v.add_command(label="Fabric Colour...", command=self.choose_fabric)
        v.add_separator()
        v.add_command(label="Stitch-out Simulation...", accelerator="F5", command=self.simulate)
        v.add_command(label="Design Information...", command=self.info)
        m.add_cascade(label="View", menu=v)

        h = tk.Menu(m, tearoff=0)
        self.menus.append(h)
        h.add_command(label="Quick Start", command=self.help)
        h.add_command(label="About", command=lambda: messagebox.showinfo(
            "About", f"{APP_NAME}\nCreate machine embroidery designs.\n\n"
                     "Exports PES, DST, JEF, EXP, VP3, PEC, XXX, U01."))
        m.add_cascade(label="Help", menu=h)
        self.root.config(menu=m)

    def _layout(self):
        P = self.P
        self.lines = []                  # 1-pixel divider lines

        def line(parent, side, **kw):
            f = tk.Frame(parent, height=1, width=1, bg=P["border"])
            f.pack(side=side, fill="y" if side in ("left", "right") else "x", **kw)
            self.lines.append(f)
            return f

        # ---- top toolbar
        bar = ttk.Frame(self.root, padding=(10, 6))
        bar.pack(side="top", fill="x")
        line(self.root, "top")

        def btn(icon, cmd, tip, **kw):
            b = ui.IconButton(bar, icon, cmd, tip, app=self, **kw)
            b.pack(side="left", padx=1)
            self.themed.append(b)
            return b

        def gap():
            g = tk.Frame(bar, width=1, height=22, bg=P["border"])
            g.pack(side="left", padx=8)
            self.lines.append(g)

        ttk.Label(bar, text="Embroidery Studio", style="Title.TLabel").pack(side="left", padx=(2, 14))
        btn("new", self.new, "New design  (Ctrl+N)")
        btn("open", lambda: self.open_project(), "Open project  (Ctrl+O)")
        btn("save", self.save, "Save project  (Ctrl+S)")
        gap()
        btn("undo", self.undo, "Undo  (Ctrl+Z)")
        btn("redo", self.redo, "Redo  (Ctrl+Y)")
        gap()
        btn("image", self.import_image, "Import an image and auto-digitize it  (Ctrl+I)")
        btn("trace", self.load_background, "Load a tracing image to draw over")
        gap()
        btn("zoom_out", lambda: self.zoom(0.8), "Zoom out  (-)")
        btn("zoom_in", lambda: self.zoom(1.25), "Zoom in  (+)")
        btn("fit", self.zoom_fit, "Fit the hoop in the window  (0)")
        gap()
        self.numbers_btn = btn("ruler", self.toggle_numbers, "Show or hide the size numbers on the grid")
        self.numbers_btn.checked = self.show_numbers.get()
        self.units_btn = ui.IconButton(bar, "ruler", lambda: self.set_units("in" if self.units.get() == "mm"
                                                                             else "mm"),
                                       "Switch units between millimetres and inches", app=self, size=34)
        self.units_btn.paint = lambda b=self.units_btn: self._paint_units(b)
        self.units_btn.pack(side="left", padx=1)
        self.themed.append(self.units_btn)
        ttk.Button(bar, text="Export", style="Accent.TButton", command=self.export).pack(side="right")
        sim = ttk.Button(bar, text="\u25b6  Simulate", command=self.simulate)
        sim.pack(side="right", padx=8)
        b = ui.IconButton(bar, lambda: "sun" if self.dark.get() else "moon", self.toggle_dark,
                          "Switch between light and dark mode", app=self)
        b.pack(side="right", padx=4)
        self.themed.append(b)

        # ---- status bar
        self.status = tk.StringVar()
        self.hint = tk.StringVar()
        sbar = ttk.Frame(self.root, padding=(12, 4))
        sbar.pack(side="bottom", fill="x")
        line(self.root, "bottom")
        ttk.Label(sbar, textvariable=self.hint, style="Status.TLabel").pack(side="left")
        self.preview_lbl = ttk.Label(sbar, width=5, anchor="e", style="Status.TLabel")
        self.preview_lbl.pack(side="right")
        ttk.Scale(sbar, from_=25, to=300, variable=self.preview_w, orient="horizontal", length=110,
                  command=lambda v: self.preview_width_changed()).pack(side="right", padx=6)
        ttk.Label(sbar, text="Stitch preview", style="Status.TLabel").pack(side="right")
        g = tk.Frame(sbar, width=1, height=14, bg=P["border"])
        g.pack(side="right", padx=10)
        self.lines.append(g)
        ttk.Label(sbar, textvariable=self.status, style="Status.TLabel").pack(side="right")
        self.preview_lbl.config(text=f"{self.preview_w.get():.0f}%")

        # ---- left side bar
        lp = self.left_panel = ui.ScrollPanel(self.root, self, width=244)
        lp.pack(side="left", fill="y")
        self.themed.append(lp)
        line(self.root, "left")
        left = ttk.Frame(lp.body, padding=(12, 10, 10, 10))
        left.pack(fill="both", expand=True)

        def head(text, top=14):
            ttk.Label(left, text=text.upper(), style="Head.TLabel").pack(anchor="w", pady=(top, 6))

        head("Tools", 0)
        tg = ttk.Frame(left)
        tg.pack(anchor="w")
        self.tiles = []
        for i, (key, label, short) in enumerate(TOOLS):
            t = ui.ToolTile(tg, self, key, label.replace("Fill shape", "Fill"), short)
            t.grid(row=i // 3, column=i % 3, padx=(0, 4), pady=(0, 4))
            self.tiles.append(t)
            self.themed.append(t)
        ttk.Checkbutton(left, text="Smooth curves", variable=self.draw_curves,
                        command=self.toggle_curves).pack(anchor="w", pady=(4, 0))

        head("Thread colour")
        self.swatches = ui.SwatchRow(left, self, dz.DEFAULT_PALETTE, command=self.pick_color)
        self.swatches.current = self.current_color
        self.swatches.pack(anchor="w")
        self.themed.append(self.swatches)
        row = ttk.Frame(left)
        row.pack(anchor="w", fill="x", pady=(6, 0))
        self.color_swatch = ui.Swatch(row, self, self.current_color, command=self.custom_color)
        self.color_swatch.pack(side="left")
        self.themed.append(self.color_swatch)
        ttk.Button(row, text="Custom colour...", style="Small.TButton", command=self.custom_color).pack(
            side="left", padx=8)

        head("Hoop & fabric")
        self.hoop_var = tk.StringVar(value=list(HOOPS)[0])
        cb = ttk.Combobox(left, textvariable=self.hoop_var, values=list(HOOPS), state="readonly", width=20)
        cb.pack(anchor="w", fill="x")
        cb.bind("<<ComboboxSelected>>", self.change_hoop)
        fr = ttk.Frame(left)
        fr.pack(anchor="w", fill="x", pady=(6, 0))
        ttk.Label(fr, text="Fabric").pack(side="left")
        self.fabric_swatch = ui.Swatch(fr, self, self.design.fabric, command=self.choose_fabric)
        self.fabric_swatch.pack(side="left", padx=8)
        self.themed.append(self.fabric_swatch)
        ttk.Button(fr, text="Reset", style="Small.TButton",
                   command=lambda: self.set_fabric(dz.DEFAULT_FABRIC)).pack(side="left")

        head("Tracing image")
        self._build_background_panel(left)

        # ---- right side bar: objects + properties
        right = ttk.Frame(self.root, width=300)
        right.pack(side="right", fill="y")
        right.pack_propagate(False)
        line(self.root, "right")
        top = ttk.Frame(right, padding=(12, 10, 12, 0))
        top.pack(fill="x")
        ttk.Label(top, text="OBJECTS  \u00b7  SEWING ORDER", style="Head.TLabel").pack(anchor="w", pady=(0, 6))
        lf = ttk.Frame(top)
        lf.pack(fill="x")
        self.listbox = tk.Listbox(lf, activestyle="none", exportselection=False, height=7,
                                  font=self.fonts["body"])
        sb = ttk.Scrollbar(lf, orient="vertical", command=self.listbox.yview, style="Slim.Vertical.TScrollbar")
        self.listbox.config(yscrollcommand=sb.set)
        self.listbox.pack(side="left", fill="both", expand=True)
        sb.pack(side="right", fill="y")
        self.listbox.bind("<<ListboxSelect>>", self.on_list_select)
        br = ttk.Frame(top)
        br.pack(fill="x", pady=(6, 0))
        for text, cmd in (("\u25b2", lambda: self.reorder(-1)), ("\u25bc", lambda: self.reorder(1))):
            ttk.Button(br, text=text, width=3, style="Small.TButton", command=cmd).pack(side="left", padx=(0, 4))
        ttk.Button(br, text="Duplicate", style="Small.TButton", command=self.duplicate).pack(side="left", padx=(0, 4))
        ttk.Button(br, text="Delete", style="Small.TButton", command=self.delete).pack(side="left")
        line(right, "top", pady=(10, 0))
        ttk.Label(right, text="PROPERTIES", style="Head.TLabel", padding=(12, 10, 12, 4)).pack(anchor="w")
        self.props_panel = ui.ScrollPanel(right, self, width=276)
        self.props_panel.pack(fill="both", expand=True, padx=(12, 4), pady=(0, 8))
        self.themed.append(self.props_panel)
        self.props = self.props_panel.body

        # ---- canvas
        self.canvas = tk.Canvas(self.root, bg=P["canvas"], highlightthickness=0, cursor="crosshair")
        self.canvas.pack(side="left", fill="both", expand=True)
        c = self.canvas
        c.bind("<Button-1>", self.on_down)
        c.bind("<B1-Motion>", self.on_drag)
        c.bind("<ButtonRelease-1>", self.on_up)
        c.bind("<Double-Button-1>", lambda e: self.finish_draft())
        c.bind("<Button-3>", lambda e: self.finish_draft())
        c.bind("<Motion>", self.on_motion)
        c.bind("<Configure>", lambda e: self.redraw())
        c.bind("<MouseWheel>", self.on_wheel)
        c.bind("<Button-4>", lambda e: self.zoom(1.15, e.x, e.y))
        c.bind("<Button-5>", lambda e: self.zoom(1 / 1.15, e.x, e.y))
        c.bind("<Button-2>", self.pan_start)
        c.bind("<B2-Motion>", self.pan_move)

    def _paint_units(self, b):
        """The units switch in the toolbar: 'mm' or 'in' as text."""
        P = self.P
        b.delete("all")
        b.configure(bg=P["bg"], width=44)
        b.w = 44
        if b.hover or b.down:
            ui.rounded_rect(b, 1, 1, b.w - 1, b.size - 1, 8, fill=P["buttonpress"] if b.down else P["buttonhover"],
                            outline="")
        b.create_text(b.w / 2, b.size / 2, text=self.units.get(), fill=P["fg"],
                      font=(self.fonts["family"], self.fonts["body"][1], "bold"))

    def _build_background_panel(self, parent):
        r1 = ttk.Frame(parent)
        r1.pack(fill="x", pady=(0, 2))
        ttk.Button(r1, text="Load...", style="Small.TButton", command=self.load_background).pack(side="left")
        self.bg_remove_btn = ttk.Button(r1, text="Remove", style="Small.TButton", command=self.remove_background)
        self.bg_remove_btn.pack(side="left", padx=4)
        r2 = ttk.Frame(parent)
        r2.pack(fill="x")
        self.bg_show = tk.BooleanVar(value=True)
        self.bg_lock = tk.BooleanVar(value=True)
        self.bg_show_cb = ttk.Checkbutton(r2, text="Show", variable=self.bg_show, command=self.bg_changed)
        self.bg_show_cb.pack(side="left")
        self.bg_lock_cb = ttk.Checkbutton(r2, text="Lock in place", variable=self.bg_lock, command=self.bg_changed)
        self.bg_lock_cb.pack(side="left", padx=8)
        r3 = ttk.Frame(parent)
        r3.pack(fill="x", pady=2)
        ttk.Label(r3, text="Transparency").pack(side="left")
        self.bg_trans = tk.DoubleVar(value=50)
        self.bg_trans_lbl = ttk.Label(r3, text="50%", width=5, anchor="e")
        self.bg_trans_lbl.pack(side="right")
        self.bg_scale = ttk.Scale(parent, from_=0, to=95, variable=self.bg_trans, orient="horizontal",
                                  command=lambda v: self.bg_changed())
        self.bg_scale.pack(fill="x")
        r4 = ttk.Frame(parent)
        r4.pack(fill="x", pady=2)
        ttk.Label(r4, text="Width").pack(side="left")
        self.bg_width = tk.StringVar(value="80")
        self.bg_width_sp = ttk.Spinbox(r4, textvariable=self.bg_width, from_=5, to=500, increment=5, width=7,
                                       command=self.bg_resize)
        self.bg_width_sp.pack(side="left", padx=4)
        self.bg_width_sp.bind("<Return>", lambda e: self.bg_resize())
        self.bg_width_sp.bind("<FocusOut>", lambda e: self.bg_resize())
        ttk.Label(r4, text="mm").pack(side="left")
        self.bg_widgets = [self.bg_remove_btn, self.bg_show_cb, self.bg_lock_cb, self.bg_scale, self.bg_width_sp]

    def update_bg_panel(self):
        bg = self.design.background
        for w in self.bg_widgets:
            w.state(["!disabled"] if bg else ["disabled"])
        if bg:
            self.bg_show.set(bg.visible)
            self.bg_lock.set(bg.locked)
            self.bg_trans.set(bg.transparency)
            self.bg_width.set(f"{bg.width:.0f}")
        self.bg_trans_lbl.config(text=f"{self.bg_trans.get():.0f}%")

    def load_background(self):
        path = filedialog.askopenfilename(title="Load tracing image", filetypes=[
            ("Images", "*.png *.jpg *.jpeg *.bmp *.gif *.tif *.tiff *.webp"), ("All files", "*.*")])
        if not path:
            return
        try:
            bg = dz.Background.from_file(path, self.design.hoop_w, self.design.hoop_h)
        except Exception as ex:
            messagebox.showerror(APP_NAME, f"Could not open this image:\n{ex}")
            return
        bg.transparency = self.bg_trans.get() if self.design.background else 50.0
        self.design.background = bg
        self.dirty = True
        self._bg_key = None
        self.update_bg_panel()
        self.redraw()
        self.update_title()
        self.hint.set("Tracing image loaded. Untick \u201cLock in place\u201d to drag it with the Select tool. "
                      "It is never stitched or exported.")

    def remove_background(self):
        if self.design.background and messagebox.askyesno(APP_NAME, "Remove the tracing image?"):
            self.design.background = None
            self.dirty = True
            self.update_bg_panel()
            self.redraw()
            self.update_title()

    def bg_changed(self):
        bg = self.design.background
        self.bg_trans_lbl.config(text=f"{self.bg_trans.get():.0f}%")
        if not bg:
            return
        bg.visible, bg.locked = self.bg_show.get(), self.bg_lock.get()
        bg.transparency = float(self.bg_trans.get())
        self.dirty = True
        self.redraw()
        self.update_title()

    def bg_resize(self):
        bg = self.design.background
        try:
            w = float(self.bg_width.get())
        except ValueError:
            return
        if not bg or w < 1 or abs(w - bg.width) < 0.01:
            return
        cx, cy = bg.x + bg.width / 2, bg.y + bg.height / 2
        bg.width = w
        bg.x, bg.y = cx - bg.width / 2, cy - bg.height / 2
        self.dirty = True
        self.redraw()

    def choose_fabric(self):
        c = colorchooser.askcolor(color=self.design.fabric, title="Fabric colour")[1]
        if c:
            self.set_fabric(c)

    def set_fabric(self, c):
        self.design.fabric = c
        self.fabric_swatch.config(bg=c)
        self.dirty = True
        self._bg_key = None
        self.refresh_all()

    def toggle_curves(self):
        self.settings["curves"] = self.draw_curves.get()
        save_settings(self.settings)
        self.redraw_draft()

    def preview_width_changed(self):
        v = round(self.preview_w.get() / 5) * 5
        self.preview_lbl.config(text=f"{v:.0f}%")
        if getattr(self, "_last_preview", None) == v:
            return
        self._last_preview = v
        self.settings["preview_width"] = v
        save_settings(self.settings)
        self.redraw()

    def set_line_style(self, key: str):
        o = self.selected
        if o is None or o.kind != "run" or key not in dz.LINE_STYLES:
            return
        self.settings["line_style"] = key      # new lines use the last style picked
        save_settings(self.settings)
        if o.style() == key:
            return
        self.snapshot()
        auto = {"Running stitch", "Curved running stitch"} | {
            n for k in dz.LINE_STYLES for n in (self._style_name(k, False), self._style_name(k, True))}
        o.set_style(key)
        if o.name in auto or not o.name:
            o.name = self._style_name(key, o.smooth)
        self.invalidate(o)
        self.refresh_all()

    @staticmethod
    def _style_name(key: str, curved: bool) -> str:
        base = dz.LINE_STYLES[key][0].split(" (")[0]
        base = base if key in ("satin", "estitch") or key == "run" else f"{base} line"
        if key == "run":
            base = "Running stitch"
        elif key == "estitch":
            base = "E-stitch line"
        if base[1:2] != "-":                      # keep "E-stitch" / "V-stitch" capitalised
            base = base[0].lower() + base[1:]
        return f"Curved {base}" if curved else base[0].upper() + base[1:]

    def style_icon(self, parent, key: str, selected: bool) -> tk.Canvas:
        """A small button showing the real stitches of a line style."""
        P = self.P
        W, H, k = 54, 30, 3.4                      # pixels, pixels per mm
        cv = tk.Canvas(parent, width=W, height=H, bg=P["field"], highlightthickness=2, cursor="hand2",
                       highlightbackground=P["accent"] if selected else P["border"],
                       highlightcolor=P["accent"] if selected else P["border"])
        o = dz.EmbObject(kind="run", points=[(1.2, 4.4), (14.6, 4.4)], stitch_len=2.0)
        o.set_style(key)
        if key == "satin":
            o.line_width, o.density = 2.4, 0.6
        elif key == "zigzag":
            o.line_width, o.spacing = 3.4, 1.3
        elif key in ("estitch", "cross", "vstitch"):
            o.line_width, o.spacing = (3.0 if key == "estitch" else 3.4), 2.6
        ink = P["fieldfg"]
        lw = {"triple": 2, "bold": 3}.get(key, 1)
        for b in o.blocks():
            if key == "estitch":                  # its prongs all go to one side: centre the icon
                b = [(x, y - 1.5) for x, y in b]
            pts = [v for x, y in b for v in (x * k, y * k)]
            if len(pts) >= 4:
                cv.create_line(*pts, fill=ink, width=lw)
            if key in ("run", "triple", "bold"):
                for x, y in b[:: (1 if key == "run" else {"triple": 3, "bold": 5}[key])]:
                    cv.create_oval(x * k - lw, y * k - lw, x * k + lw, y * k + lw, fill=ink, outline="")
        cv.bind("<Button-1>", lambda e: self.set_line_style(key))
        cv.bind("<Enter>", lambda e: self.hint.set(f"Line style: {dz.LINE_STYLES[key][0]}"))
        cv.bind("<Leave>", lambda e: self.hint.set(TOOL_HINTS.get(self.tool.get(), "")))
        return cv

    def _bind_keys(self):
        r = self.root
        r.bind("<Control-n>", lambda e: self.new())
        r.bind("<Control-o>", lambda e: self.open_project())
        r.bind("<Control-s>", lambda e: self.save())
        r.bind("<Control-i>", lambda e: self.import_image())
        r.bind("<Control-e>", lambda e: self.export())
        r.bind("<Control-z>", lambda e: self.undo())
        r.bind("<Control-y>", lambda e: self.redo())
        r.bind("<Control-d>", lambda e: self.duplicate())
        r.bind("<Control-Up>", lambda e: self.reorder(-1))
        r.bind("<Control-Down>", lambda e: self.reorder(1))
        r.bind("<F5>", lambda e: self.simulate())
        r.bind("<Return>", self._key_return)
        r.bind("<Escape>", lambda e: self.cancel_draft())
        r.bind("<Delete>", self._key_delete)
        for key, dx, dy in (("Left", -1, 0), ("Right", 1, 0), ("Up", 0, -1), ("Down", 0, 1)):
            r.bind(f"<{key}>", lambda e, dx=dx, dy=dy: self.nudge(dx, dy, e))
        r.bind("<Key>", self._key_char)

    def _typing(self) -> bool:
        w = self.root.focus_get()
        return isinstance(w, (tk.Entry, ttk.Entry, tk.Text, ttk.Combobox, ttk.Spinbox))

    def _key_char(self, e):
        if self._typing() or e.state & 0x4:
            return
        ch = e.char.lower()
        for key, _, short in TOOLS:
            if short and ch == short.lower():
                self.tool.set(key)
                self.set_tool(key)
                return
        if ch in "+=":
            self.zoom(1.25)
        elif ch == "-":
            self.zoom(0.8)
        elif ch == "0":
            self.zoom_fit()

    def _key_return(self, e):
        if not self._typing():
            self.finish_draft()

    def _key_delete(self, e):
        if not self._typing():
            self.delete()

    # ------------------------------------------------------------------ helpers
    def to_screen(self, x, y):
        return x * self.scale + self.offset[0], y * self.scale + self.offset[1]

    def to_mm(self, sx, sy):
        return (sx - self.offset[0]) / self.scale, (sy - self.offset[1]) / self.scale

    def blocks_of(self, o: dz.EmbObject):
        if o.id not in self.cache:
            self.cache[o.id] = o.blocks()
        return self.cache[o.id]

    def invalidate(self, o: dz.EmbObject | None = None):
        if o is None:
            self.cache.clear()
        else:
            self.cache.pop(o.id, None)

    def _state(self):
        objs = self.design.objects
        return copy.deepcopy(objs), (objs.index(self.selected) if self.selected in objs else None)

    def snapshot(self):
        self.undo_stack.append(self._state())
        del self.undo_stack[:-60]
        self.redo_stack.clear()
        self.dirty = True
        self.update_title()

    def _restore(self, state):
        objs, sel = state
        self.design.objects = objs
        self.selected = objs[sel] if sel is not None and sel < len(objs) else None
        self.invalidate()
        self.refresh_all()

    def undo(self):
        if not self.undo_stack:
            return
        self.redo_stack.append(self._state())
        self._restore(self.undo_stack.pop())

    def redo(self):
        if not self.redo_stack:
            return
        self.undo_stack.append(self._state())
        self._restore(self.redo_stack.pop())

    def update_title(self):
        name = os.path.basename(self.path) if self.path else "Untitled"
        self.root.title(f"{'*' if self.dirty else ''}{name} - {APP_NAME}")

    def add_object(self, o: dz.EmbObject, select=True):
        self.snapshot()
        self.design.objects.append(o)
        if select:
            self.selected = o
        self.refresh_all()

    # ------------------------------------------------------------------ tools & colours
    def set_tool(self, key):
        self.cancel_draft()
        self.tool.set(key)
        self.hint.set(TOOL_HINTS.get(key, ""))
        self.canvas.config(cursor="arrow" if key == "select" else "crosshair")
        self._cursor = None
        for t in getattr(self, "tiles", []):
            t.paint()

    def pick_color(self, c):
        self.current_color = c
        self.color_swatch.config(bg=c)
        self.swatches.paint(c)
        if self.selected is not None:
            self.snapshot()
            self.selected.color = c
            self.refresh_all()

    def custom_color(self):
        c = colorchooser.askcolor(color=self.current_color, title="Thread colour")[1]
        if c:
            self.pick_color(c)

    def change_hoop(self, _=None):
        self.design.hoop_w, self.design.hoop_h = HOOPS[self.hoop_var.get()]
        self.zoom_fit()

    # ------------------------------------------------------------------ mouse
    def on_down(self, e):
        self.canvas.focus_set()
        x, y = self.to_mm(e.x, e.y)
        t = self.tool.get()
        self._ctrl = bool(e.state & 0x4)
        if t == "select":
            h = self.handle_at(e.x, e.y)
            if h:
                self.start_resize(h, e)
                return
            self.select_at(e.x, e.y, x, y)
        elif t in ("run", "satin", "fill"):
            target = self._snap_target(e.x, e.y)
            if target:
                self.finish_draft(close=(target == "first"))
                return
            if e.state & 0x4:  # Ctrl: sharp corner
                self.draft_corners.add(len(self.draft))
            self.draft.append((x, y))
            self.redraw()
        elif t in ("rect", "ellipse", "star", "heart"):
            self.drag = ("shape", x, y, x, y)
        elif t == "text":
            self.text_dialog(x, y)

    def on_drag(self, e):
        if not self.drag:
            return
        x, y = self.to_mm(e.x, e.y)
        kind = self.drag[0]
        if kind == "resize" and self.selected:
            self.update_resize(e)
            self.redraw()
            d = self.drag[1]
            x0, y0, x1, y1 = d["box"]
            self.hint.set(f"Resizing to {self.fmt_size((x1 - x0) * d['sx'], (y1 - y0) * d['sy'])}.  "
                          "Shift = free (corners), Alt = from the centre.")
            return
        if kind == "shape":
            self.drag = ("shape", self.drag[1], self.drag[2], x, y)
            self.redraw()
        elif kind == "move" and self.selected:
            _, lx, ly, moved = self.drag
            if not moved:
                self.snapshot()
            self.selected.move(x - lx, y - ly)
            self.drag = ("move", x, y, True)
            self.invalidate(self.selected)
            self.redraw()
        elif kind == "bg" and self.design.background:
            _, lx, ly = self.drag
            self.design.background.x += x - lx
            self.design.background.y += y - ly
            self.drag = ("bg", x, y)
            self.dirty = True
            self.redraw()
        elif kind == "vertex" and self.selected:
            _, idx, moved = self.drag
            if not moved:
                self.snapshot()
            self.selected.points[idx] = (x, y)
            self.drag = ("vertex", idx, True)
            self.invalidate(self.selected)
            self.redraw()

    def on_up(self, e):
        d, self.drag = self.drag, None
        if not d:
            return
        if d[0] == "shape":
            _, x0, y0, x1, y1 = d
            if abs(x1 - x0) < 1 and abs(y1 - y0) < 1:
                self.redraw()
                return
            self.add_object(self.make_shape(self.tool.get(), x0, y0, x1, y1))
        elif d[0] in ("move", "vertex"):
            self.refresh_all()
        elif d[0] == "resize":
            r = d[1]
            o = self.selected
            self.restore_hint()
            if o is not None and r["moved"] and r["anchor"] and (abs(r["sx"] - 1) > 1e-4 or abs(r["sy"] - 1) > 1e-4):
                self.snapshot()
                self.root.config(cursor="watch")
                self.root.update_idletasks()
                o.scale_xy(r["sx"], r["sy"], r["anchor"])
                self.invalidate(o)
                self.root.config(cursor="")
            self.refresh_all()

    def _snap_target(self, sx, sy):
        """'first' or 'last' when the mouse is on a point that finishes the drawing."""
        t = self.tool.get()
        if not self.draft or t not in ("run", "satin", "fill"):
            return None
        need = 3 if t == "fill" else 2
        if len(self.draft) < need:
            return None
        near = lambda p: math.dist(self.to_screen(*p), (sx, sy)) <= 8
        if near(self.draft[0]) and len(self.draft) >= (3 if t != "run" else 2):
            return "first"
        if near(self.draft[-1]):
            return "last"
        return None

    def on_motion(self, e):
        x, y = self.to_mm(e.x, e.y)
        name, k = UNITS[self.units.get()]
        d = 1 if name == "mm" else 2
        self.status_pos = f"{x / k:.{d}f}, {y / k:.{d}f} {name}"
        self.update_status()
        if self.tool.get() == "select" and not self.drag:
            h = self.handle_at(e.x, e.y)
            cur = self.handle_cursor(h) if h else "arrow"
            if cur != getattr(self, "_cursor", None):
                self._cursor = cur
                self.canvas.config(cursor=cur)
                if h:
                    self.hint.set("Drag to resize. Corners keep the proportions (Shift = free), "
                                  "Alt = resize from the centre.")
                else:
                    self.restore_hint()
        if self.draft:
            target = self._snap_target(e.x, e.y)
            if target != getattr(self, "snap", None):
                self.snap = target
                self.canvas.config(cursor="hand2" if target else "crosshair")
                t = self.tool.get()
                if target == "last":
                    self.hint.set("Click to finish here.")
                elif target == "first":
                    self.hint.set("Click to close the shape." if t == "fill" else "Click to close it into a loop.")
                else:
                    self.hint.set(TOOL_HINTS.get(t, ""))
            self.hover = {"first": self.draft[0], "last": self.draft[-1]}.get(target, (x, y))
            self.redraw_draft()

    def on_wheel(self, e):
        self.zoom(1.15 if e.delta > 0 else 1 / 1.15, e.x, e.y)

    def pan_start(self, e):
        self._pan = (e.x, e.y)

    def pan_move(self, e):
        self.offset[0] += e.x - self._pan[0]
        self.offset[1] += e.y - self._pan[1]
        self._pan = (e.x, e.y)
        self.redraw()

    def zoom(self, f, cx=None, cy=None):
        if cx is None:
            cx, cy = self.canvas.winfo_width() / 2, self.canvas.winfo_height() / 2
        mx, my = self.to_mm(cx, cy)
        self.scale = max(0.5, min(80.0, self.scale * f))
        self.offset = [cx - mx * self.scale, cy - my * self.scale]
        self.redraw()

    def zoom_fit(self):
        w, h = max(100, self.canvas.winfo_width()), max(100, self.canvas.winfo_height())
        s = min((w - 60) / self.design.hoop_w, (h - 60) / self.design.hoop_h)
        self.scale = max(0.5, s)
        self.offset = [(w - self.design.hoop_w * s) / 2, (h - self.design.hoop_h * s) / 2]
        self.redraw()

    def select_at(self, sx, sy, x, y):
        # vertex handle of the current selection first
        o = self.selected
        if o is not None and o.kind in ("run", "satin", "fill") and len(o.points) <= 60:
            for i, p in enumerate(o.points):
                px, py = self.to_screen(*p)
                if abs(px - sx) <= 6 and abs(py - sy) <= 6:
                    if self._ctrl and o.smooth:
                        self.snapshot()
                        o.corners = sorted(set(o.corners) ^ {i})
                        self.invalidate(o)
                        self.refresh_all()
                        return
                    self.drag = ("vertex", i, False)
                    return
        hits = []
        tol = 4 / self.scale
        for o in reversed(self.design.objects):
            if not o.visible:
                continue
            x0, y0, x1, y1 = o.bbox()
            if x0 - tol <= x <= x1 + tol and y0 - tol <= y <= y1 + tol:
                hits.append(((x1 - x0) * (y1 - y0), o))
        bg = self.design.background
        if hits:
            hits.sort(key=lambda h: h[0])
            self.selected = hits[0][1]
            self.drag = ("move", x, y, False)
        else:
            self.selected = None
            if bg and bg.visible and not bg.locked and bg.x <= x <= bg.x + bg.width and bg.y <= y <= bg.y + bg.height:
                self.drag = ("bg", x, y)
        self.refresh_all()

    def nudge(self, dx, dy, e):
        if self._typing() or self.selected is None:
            return
        step = 0.1 if e.state & 0x1 else 0.5
        self.snapshot()
        self.selected.move(dx * step, dy * step)
        self.invalidate(self.selected)
        self.refresh_all()

    # ------------------------------------------------------------------ drawing new objects
    def make_shape(self, tool, x0, y0, x1, y1):
        if tool == "rect":
            pts = [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]
            name = "Rectangle"
        elif tool == "ellipse":
            pts = dz.ellipse_points((x0 + x1) / 2, (y0 + y1) / 2, abs(x1 - x0) / 2, abs(y1 - y0) / 2)
            name = "Ellipse"
        elif tool == "star":
            pts = dz.star_points(x0, y0, math.hypot(x1 - x0, y1 - y0))
            name = "Star"
        else:
            pts = dz.heart_points(x0, y0, math.hypot(x1 - x0, y1 - y0))
            name = "Heart"
        return dz.EmbObject(kind="fill", color=self.current_color, points=pts, name=name, angle=45.0)

    def finish_draft(self, close: bool = False):
        """Turn the points being drawn into an object. close=True joins the
        end back to the first point (a loop)."""
        t = self.tool.get()
        pts, corners = [], []
        for i, p in enumerate(self.draft):  # drop duplicate clicks (double-click adds the last point twice)
            if not pts or math.dist(pts[-1], p) > 0.3:
                pts.append(p)
            if i in self.draft_corners:
                corners.append(len(pts) - 1)
        self.draft, self.hover, self.draft_corners, self.snap = [], None, set(), None
        self.canvas.config(cursor="crosshair")
        self.hint.set(TOOL_HINTS.get(t, ""))
        need = 3 if t == "fill" else 2
        if t not in ("run", "satin", "fill") or len(pts) < need:
            self.redraw()
            return
        names = {"run": "Running stitch", "satin": "Satin column", "fill": "Fill shape"}
        if close and t == "satin" and len(pts) >= 3:
            pts.append(pts[0])           # a satin ring: end where it started
            corners.append(len(pts) - 1)
            corners.append(0)
        smooth = self.draw_curves.get() and len(pts) >= 3
        if smooth:
            names = {"run": "Curved running stitch", "satin": "Curved satin", "fill": "Curved fill shape"}
        o = dz.EmbObject(kind=t, color=self.current_color, points=pts, name=names[t],
                         density=0.4, angle=45.0 if t == "fill" else 0.0,
                         smooth=smooth, corners=sorted(set(corners)) if smooth else [])
        if t == "run":
            o.set_style(self.settings.get("line_style", "run") if self.settings.get("line_style") in dz.LINE_STYLES
                        else "run")
            o.closed = close
            if o.style() != "run":
                o.name = self._style_name(o.style(), o.smooth)
        self.add_object(o)

    def cancel_draft(self):
        self.draft, self.hover, self.drag, self.draft_corners = [], None, None, set()
        self.snap = None
        if hasattr(self, "canvas"):
            self.canvas.config(cursor="arrow" if self.tool.get() == "select" else "crosshair")
        if hasattr(self, "canvas"):
            self.redraw()

    # ------------------------------------------------------------------ rendering
    def redraw(self):
        c = self.canvas
        c.delete("all")
        P = self.P
        fabric = self.design.fabric
        contrast = "#000000" if luminance(fabric) > 0.5 else "#ffffff"
        hw, hh = self.design.hoop_w, self.design.hoop_h
        x0, y0 = self.to_screen(0, 0)
        x1, y1 = self.to_screen(hw, hh)
        for d, t in ((14, 0.10), (9, 0.18), (5, 0.30), (2, 0.45)):   # soft shadow under the hoop
            c.create_rectangle(x0 - d / 2, y0 + d / 3, x1 + d / 2, y1 + d, fill=blend(P["canvas"], P["shadow"], t),
                               outline="")
        c.create_rectangle(x0, y0, x1, y1, fill=fabric, outline=P["hoopline"])
        self.draw_background()
        if self.show_grid.get():
            self.draw_grid(x0, y0, x1, y1, fabric, contrast)

        # 100 % = about the width of a 40 wt thread (0.4 mm) at the current zoom
        width = max(1, round(0.4 * self.scale * self.preview_w.get() / 100.0))
        for o in self.design.objects:
            if not o.visible:
                continue
            if self.show_stitches.get():
                w = width
                if o.kind == "run" and o.line_width <= 0 and o.repeats > 1:
                    # 3 or 5 layers of thread spread into a visibly thicker line
                    w = max(width + 1, round(width * (1 + 0.35 * (o.repeats - 1))))
                tf = self.resize_tf() if (o is self.selected and self.drag and self.drag[0] == "resize") else None
                for b in self.blocks_of(o):
                    if len(b) < 2:
                        continue
                    if tf:
                        b = [tf(p) for p in b]
                    coords = [v for p in b for v in self.to_screen(*p)]
                    c.create_line(*coords, fill=o.color, width=w, capstyle="round", joinstyle="round")
            else:
                self.draw_outline(o)

        if self.selected is not None and self.selected in self.design.objects:
            o = self.selected
            acc = P["accent"]
            resizing = self.drag and self.drag[0] == "resize"
            if resizing:
                self.draw_resize_preview()
            else:
                hs = self.resize_handles(o)
                bx0, by0, bx1, by1 = self.handle_box(o)
                c.create_rectangle(bx0, by0, bx1, by1, outline=acc, dash=(4, 3))
                for name, (hx, hy) in hs.items():
                    c.create_rectangle(hx - 4, hy - 4, hx + 4, hy + 4, fill=P["handle"], outline=acc, width=1.5)
            if o.kind in ("run", "satin", "fill") and not resizing:
                path = o.path_points()
                closed = o.kind == "fill" or (o.kind == "run" and o.closed)
                pts = [v for p in path + (path[:1] if closed else []) for v in self.to_screen(*p)]
                if len(pts) >= 4:
                    c.create_line(*pts, fill=acc, dash=(2, 2))
                if o.smooth and len(o.points) > 1:  # control polygon
                    ctrl = [v for p in o.points for v in self.to_screen(*p)]
                    c.create_line(*ctrl, fill=blend(acc, fabric, 0.55), dash=(1, 3))
                if len(o.points) <= 60:
                    corners = set(o.corners)
                    for i, p in enumerate(o.points):
                        px, py = self.to_screen(*p)
                        if o.smooth and i not in corners:
                            c.create_oval(px - 4, py - 4, px + 4, py + 4, fill=P["handle"], outline=acc)
                        else:
                            c.create_rectangle(px - 4, py - 4, px + 4, py + 4, fill=P["handle"], outline=acc)

        if self.drag and self.drag[0] == "shape":
            _, a, b, cc, d = self.drag
            o = self.make_shape(self.tool.get(), a, b, cc, d)
            pts = [v for p in o.points for v in self.to_screen(*p)]
            if len(pts) >= 6:
                c.create_polygon(*pts, outline=self.current_color, fill="", dash=(4, 2), width=2)
        self.redraw_draft()

    def draw_grid(self, x0, y0, x1, y1, fabric, contrast):
        """Grid lines every 10 mm (or 1/2 inch), with optional size numbers along the top and left."""
        c, P = self.canvas, self.P
        hw, hh = self.design.hoop_w, self.design.hoop_h
        name, k = UNITS[self.units.get()]
        steps = (5, 10, 20, 50, 100) if name == "mm" else (0.25, 0.5, 1, 2, 4)
        step = next((v for v in steps if v * k * self.scale >= 34), steps[-1])
        grid, centre = blend(fabric, contrast, 0.08), blend(fabric, contrast, 0.18)
        n = 1
        while n * step * k < hw - 1e-6:
            sx, _ = self.to_screen(n * step * k, 0)
            c.create_line(sx, y0, sx, y1, fill=grid)
            n += 1
        n = 1
        while n * step * k < hh - 1e-6:
            _, sy = self.to_screen(0, n * step * k)
            c.create_line(x0, sy, x1, sy, fill=grid)
            n += 1
        cx, cy = self.to_screen(hw / 2, hh / 2)
        c.create_line(cx, y0, cx, y1, fill=centre, dash=(4, 4))
        c.create_line(x0, cy, x1, cy, fill=centre, dash=(4, 4))
        if not self.show_numbers.get():
            return
        font = self.fonts["tiny"]
        col = P["ruler"]
        cw, ch = c.winfo_width(), c.winfo_height()
        ty = y0 - 6 if y0 - 6 >= 16 else 16          # keep the numbers on screen when scrolled
        tx = x0 - 7 if x0 - 7 >= 34 else 34
        label = lambda v: f"{v:g}"
        n = 0
        while n * step * k <= hw + 1e-6:
            sx, _ = self.to_screen(n * step * k, 0)
            if 0 <= sx <= cw and n:
                if ty == y0 - 6:
                    c.create_line(sx, y0 - 3, sx, y0, fill=P["hoopline"])
                c.create_text(sx, ty, text=label(round(n * step, 4)), fill=col, font=font, anchor="s")
            n += 1
        n = 0
        while n * step * k <= hh + 1e-6:
            _, sy = self.to_screen(0, n * step * k)
            if 0 <= sy <= ch and n:
                if tx == x0 - 7:
                    c.create_line(x0 - 3, sy, x0, sy, fill=P["hoopline"])
                c.create_text(tx, sy, text=label(round(n * step, 4)), fill=col, font=font, anchor="e")
            n += 1
        if ty == y0 - 6 and tx == x0 - 7:
            c.create_text(x0 - 6, y0 - 5, text=name, fill=col, font=(self.fonts["family"], font[1], "bold"),
                          anchor="se")

    # ------------------------------------------------------------------ resize handles
    HANDLE_PAD = 8

    def handle_box(self, o):
        x0, y0, x1, y1 = o.bbox()
        sx0, sy0 = self.to_screen(x0, y0)
        sx1, sy1 = self.to_screen(x1, y1)
        p = self.HANDLE_PAD
        return sx0 - p, sy0 - p, sx1 + p, sy1 + p

    def resize_handles(self, o) -> dict:
        """Screen positions of the 8 resize handles around an object."""
        x0, y0, x1, y1 = o.bbox()
        bx0, by0, bx1, by1 = self.handle_box(o)
        mx, my = (bx0 + bx1) / 2, (by0 + by1) / 2
        flat_h, flat_w = (y1 - y0) < 0.3, (x1 - x0) < 0.3    # straight lines: only the handles that make sense
        hs = {}
        if not flat_h and not flat_w:
            hs.update(nw=(bx0, by0), ne=(bx1, by0), se=(bx1, by1), sw=(bx0, by1))
        if not flat_h and bx1 - bx0 >= 48:
            hs.update(n=(mx, by0), s=(mx, by1))
        if not flat_w and by1 - by0 >= 48:
            hs.update(e=(bx1, my), w=(bx0, my))
        if flat_h:
            hs.update(e=(bx1, my), w=(bx0, my))
        if flat_w:
            hs.update(n=(mx, by0), s=(mx, by1))
        return hs

    def handle_at(self, sx, sy):
        o = self.selected
        if o is None or o not in self.design.objects or self.tool.get() != "select":
            return None
        for name, (hx, hy) in self.resize_handles(o).items():
            if abs(hx - sx) <= 6 and abs(hy - sy) <= 6:
                return name
        return None

    HANDLE_CURSORS = {
        "win": {"nw": "size_nw_se", "se": "size_nw_se", "ne": "size_ne_sw", "sw": "size_ne_sw",
                "n": "size_ns", "s": "size_ns", "e": "size_we", "w": "size_we"},
        "x11": {"nw": "top_left_corner", "se": "bottom_right_corner", "ne": "top_right_corner",
                "sw": "bottom_left_corner", "n": "sb_v_double_arrow", "s": "sb_v_double_arrow",
                "e": "sb_h_double_arrow", "w": "sb_h_double_arrow"},
    }

    def handle_cursor(self, name):
        return self.HANDLE_CURSORS["win" if sys.platform.startswith("win") else "x11"][name]

    def start_resize(self, handle, e):
        box = self.selected.bbox()
        x0, y0, x1, y1 = box
        mx, my = self.to_mm(e.x, e.y)
        # the handles sit a little outside the object: remember where it was grabbed so it doesn't jump
        gx = mx - (x1 if "e" in handle else x0) if ("e" in handle or "w" in handle) else 0.0
        gy = my - (y1 if "s" in handle else y0) if ("n" in handle or "s" in handle) else 0.0
        self.drag = ("resize", {"handle": handle, "box": box, "sx": 1.0, "sy": 1.0, "grab": (gx, gy),
                                "anchor": None, "moved": False, "mouse": (e.x, e.y)})

    def update_resize(self, e):
        d = self.drag[1]
        x, y = self.to_mm(e.x, e.y)
        x, y = x - d["grab"][0], y - d["grab"][1]
        h = d["handle"]
        x0, y0, x1, y1 = d["box"]
        w0, h0 = x1 - x0, y1 - y0
        centred = bool(e.state & (0x20000 | 0x0008))     # Alt (Windows / X11)
        free = bool(e.state & 0x0001)                    # Shift
        ax = (x0 + x1) / 2 if (centred or ("e" not in h and "w" not in h)) else (x0 if "e" in h else x1)
        ay = (y0 + y1) / 2 if (centred or ("n" not in h and "s" not in h)) else (y0 if "s" in h else y1)
        mn = 1.0                                         # smallest size, mm
        sx = sy = 1.0
        if ("e" in h or "w" in h) and w0 > 1e-6:
            nw = 2 * abs(x - ax) if centred else ((x - ax) if "e" in h else (ax - x))
            sx = max(mn, nw) / w0
        if ("n" in h or "s" in h) and h0 > 1e-6:
            nh = 2 * abs(y - ay) if centred else ((y - ay) if "s" in h else (ay - y))
            sy = max(mn, nh) / h0
        if len(h) == 2 and not free and w0 > 1e-6 and h0 > 1e-6:
            # corners keep the proportions: follow the mouse along the diagonal
            cx = x1 if "e" in h else x0
            cy = y1 if "s" in h else y0
            vx, vy = cx - ax, cy - ay
            f = ((x - ax) * vx + (y - ay) * vy) / max(1e-9, vx * vx + vy * vy)
            f = max(f, mn / min(w0, h0))
            sx = sy = f
        sx, sy = min(sx, 40.0), min(sy, 40.0)
        d.update(sx=sx, sy=sy, anchor=(ax, ay), moved=True, mouse=(e.x, e.y))

    def resize_tf(self):
        d = self.drag[1]
        if not d.get("anchor"):
            return None
        (ax, ay), sx, sy = d["anchor"], d["sx"], d["sy"]
        return lambda p: (ax + (p[0] - ax) * sx, ay + (p[1] - ay) * sy)

    def draw_resize_preview(self):
        c, P = self.canvas, self.P
        d = self.drag[1]
        x0, y0, x1, y1 = d["box"]
        tf = self.resize_tf() or (lambda p: p)
        (a, b), (cc, dd) = tf((x0, y0)), tf((x1, y1))
        sx0, sy0 = self.to_screen(min(a, cc), min(b, dd))
        sx1, sy1 = self.to_screen(max(a, cc), max(b, dd))
        c.create_rectangle(sx0, sy0, sx1, sy1, outline=P["accent"], width=1.5, dash=(4, 3))
        text = self.fmt_size(abs(cc - a), abs(dd - b))
        mx, my = d.get("mouse", (sx1, sy1))
        f = self.fonts["small"]
        tid = c.create_text(mx + 16, my + 18, text=text, fill="#ffffff", font=f, anchor="nw")
        bx0, by0, bx1, by1 = c.bbox(tid)
        cw, ch = c.winfo_width(), c.winfo_height()
        dx = -(bx1 - bx0) - 40 if bx1 + 10 > cw else 0      # keep the size label on screen
        dy = -(by1 - by0) - 44 if by1 + 8 > ch else 0
        if dx or dy:
            c.move(tid, dx, dy)
            bx0, by0, bx1, by1 = c.bbox(tid)
        bg = ui.rounded_rect(c, bx0 - 7, by0 - 3, bx1 + 7, by1 + 3, 7, fill=ui.ACCENT_BUTTON[
            "dark" if self.dark.get() else "light"][0], outline="")
        c.tag_raise(tid, bg)

    def draw_background(self):
        """Tracing picture, blended with the fabric colour by its transparency."""
        bg = self.design.background
        if not bg or not bg.visible:
            return
        c = self.canvas
        sx0, sy0 = self.to_screen(bg.x, bg.y)
        sx1, sy1 = self.to_screen(bg.x + bg.width, bg.y + bg.height)
        hx0, hy0 = self.to_screen(0, 0)
        hx1, hy1 = self.to_screen(self.design.hoop_w, self.design.hoop_h)
        cw, ch = c.winfo_width(), c.winfo_height()
        vx0, vy0 = max(sx0, hx0, 0), max(sy0, hy0, 0)       # visible part: inside hoop and window
        vx1, vy1 = min(sx1, hx1, cw), min(sy1, hy1, ch)
        if vx1 - vx0 < 1 or vy1 - vy0 < 1:
            return
        vx0, vy0, vx1, vy1 = int(vx0), int(vy0), int(math.ceil(vx1)), int(math.ceil(vy1))
        key = (id(bg.image), round(sx0, 2), round(sy0, 2), round(sx1, 2), round(sy1, 2), vx0, vy0, vx1, vy1,
               round(bg.transparency, 1), self.design.fabric)
        if key != self._bg_key:
            img = bg.image
            fx = img.width / (sx1 - sx0)
            fy = img.height / (sy1 - sy0)
            box = (min(max(0.0, (vx0 - sx0) * fx), img.width), min(max(0.0, (vy0 - sy0) * fy), img.height),
                   min(max(0.0, (vx1 - sx0) * fx), img.width), min(max(0.0, (vy1 - sy0) * fy), img.height))
            size = (vx1 - vx0, vy1 - vy0)
            part = img.resize(size, Image.BILINEAR, box=box)
            base = Image.new("RGBA", size, self.design.fabric)
            shown = Image.blend(base, Image.alpha_composite(base, part), 1 - bg.transparency / 100.0)
            self._bg_photo = to_photo(shown)
            self._bg_key = key
        c.create_image(vx0, vy0, image=self._bg_photo, anchor="nw")
        if not bg.locked:
            c.create_rectangle(sx0, sy0, sx1, sy1, outline=self.P["accent"], dash=(6, 3), width=2)

    def draw_outline(self, o):
        c = self.canvas
        if o.kind in ("run", "satin") and len(o.points) > 1:
            path = o.path_points() + (o.path_points()[:1] if o.kind == "run" and o.closed else [])
            pts = [v for p in path for v in self.to_screen(*p)]
            w = max(1, o.width * self.scale) if o.kind == "satin" else 2
            c.create_line(*pts, fill=o.color, width=w, capstyle="round", joinstyle="round")
        elif o.kind == "fill":
            for k, poly in enumerate([o.path_points()] + o.holes):
                pts = [v for p in poly for v in self.to_screen(*p)]
                c.create_polygon(*pts, fill=o.color if k == 0 else self.design.fabric, outline=self.P["hoopline"])
        else:  # mask / raw: fall back to stitches
            for b in self.blocks_of(o):
                if len(b) > 1:
                    c.create_line(*[v for p in b for v in self.to_screen(*p)], fill=o.color)

    def redraw_draft(self):
        c = self.canvas
        c.delete("draft")
        if not self.draft:
            return
        t = self.tool.get()
        pts = list(self.draft) + ([self.hover] if self.hover else [])
        if self.draw_curves.get() and len(pts) >= 3:
            pts = se.smooth_path(pts, t == "fill", self.draft_corners)
        if t == "fill" and len(pts) > 2:
            pts.append(pts[0])
        coords = [v for p in pts for v in self.to_screen(*p)]
        if len(coords) >= 4:
            w = max(1, 3.0 * self.scale) if t == "satin" else 2
            c.create_line(*coords, fill=self.current_color, width=w, dash=(4, 2) if w <= 2 else None,
                          tags="draft", capstyle="round", joinstyle="round", stipple="gray50" if w > 2 else "")
        snap = getattr(self, "snap", None)
        if snap:
            px, py = self.to_screen(*(self.draft[0] if snap == "first" else self.draft[-1]))
            c.create_oval(px - 8, py - 8, px + 8, py + 8, outline=self.P["accent"], width=2, tags="draft")
        for i, p in enumerate(self.draft):
            px, py = self.to_screen(*p)
            if i in self.draft_corners or not self.draw_curves.get():
                c.create_rectangle(px - 3, py - 3, px + 3, py + 3, fill=self.P["handle"],
                                   outline=self.current_color, tags="draft")
            else:
                c.create_oval(px - 3, py - 3, px + 3, py + 3, fill=self.P["handle"], outline=self.current_color,
                              tags="draft")

    def refresh_list(self):
        lb = self.listbox
        lb.delete(0, "end")
        for i, o in enumerate(self.design.objects):
            lb.insert("end", f" {i + 1:>2}. ● {o.label()}")
            low = abs(luminance(o.color) - luminance(self.P["bg"])) < 0.08
            lb.itemconfig(i, foreground=self.P["muted"] if low else o.color)
        if self.selected in self.design.objects:
            i = self.design.objects.index(self.selected)
            lb.selection_set(i)
            lb.see(i)

    def refresh_all(self):
        self.update_bg_panel()
        self.fabric_swatch.config(bg=self.design.fabric)
        self.refresh_list()
        self.build_props()
        self.redraw()
        self.update_status()
        self.update_title()

    def update_status(self):
        if not hasattr(self, "_stat_key") or self._stat_key != self._design_key():
            self._stat_key = self._design_key()
            stitches = 0
            colors = 0
            last = None
            for o in self.design.objects:
                if not o.visible:
                    continue
                n = sum(len(b) for b in self.blocks_of(o))
                if n:
                    stitches += n
                    if o.color.lower() != last:
                        colors += 1
                        last = o.color.lower()
            self._stat_text = f"{stitches:,} stitches  •  {colors} colour{'s' if colors != 1 else ''}"
        self.status.set(f"{self._stat_text}  •  {getattr(self, 'status_pos', '')}")

    def _design_key(self):
        return tuple((o.id, o.color, o.visible, o.id in self.cache) for o in self.design.objects) + (len(self.cache),)

    def on_list_select(self, _):
        sel = self.listbox.curselection()
        if sel:
            self.selected = self.design.objects[sel[0]]
            self.build_props()
            self.redraw()

    # ------------------------------------------------------------------ properties panel
    def build_props(self):
        for w in self.props.winfo_children():
            w.destroy()
        o = self.selected
        if getattr(self, "_props_for", None) is not o:
            self._props_for = o
            self.props_panel.canvas.yview_moveto(0)
        if o is None or o not in self.design.objects:
            ttk.Label(self.props, text="Select an object to edit its settings.", style="Muted.TLabel",
                      wraplength=240).pack(anchor="w")
            return
        f = self.props
        f.columnconfigure(1, weight=1)
        self._pvars = {}
        row = 0

        def add(label, key, kind="float", **kw):
            nonlocal row
            ttk.Label(f, text=label).grid(row=row, column=0, sticky="w", pady=2)
            val = getattr(o, key)
            if kind == "bool":
                v = tk.BooleanVar(value=val)
                ttk.Checkbutton(f, variable=v, command=self.apply_props).grid(row=row, column=1, sticky="w")
            elif kind == "choice":
                v = tk.StringVar(value=str(val))
                cb = ttk.Combobox(f, textvariable=v, values=kw["values"], state="readonly", width=10)
                cb.grid(row=row, column=1, sticky="we")
                cb.bind("<<ComboboxSelected>>", lambda e: self.apply_props())
            elif kind == "str":
                v = tk.StringVar(value=val)
                en = ttk.Entry(f, textvariable=v)
                en.grid(row=row, column=1, sticky="we")
                en.bind("<Return>", lambda e: self.apply_props())
                en.bind("<FocusOut>", lambda e: self.apply_props())
            else:
                v = tk.StringVar(value=f"{val:g}")
                sp = ttk.Spinbox(f, textvariable=v, from_=kw.get("lo", 0), to=kw.get("hi", 100),
                                 increment=kw.get("step", 0.1), width=8, command=self.apply_props)
                sp.grid(row=row, column=1, sticky="we")
                sp.bind("<Return>", lambda e: self.apply_props())
                sp.bind("<FocusOut>", lambda e: self.apply_props())
                if "unit" in kw:
                    ttk.Label(f, text=kw["unit"]).grid(row=row, column=2, sticky="w", padx=2)
            self._pvars[key] = (v, kind)
            row += 1

        ttk.Label(f, text=dz.KIND_LABELS.get(o.kind, o.kind), style="Accent.TLabel").grid(
            row=row, column=0, columnspan=3, sticky="w", pady=(0, 4))
        row += 1
        add("Name", "name", "str")
        ttk.Label(f, text="Colour").grid(row=row, column=0, sticky="w", pady=2)
        sw = ui.Swatch(f, self, o.color, w=46, command=self.custom_color)
        sw.grid(row=row, column=1, sticky="w")
        row += 1
        if o.kind in ("run", "satin", "fill") and len(o.points) >= 3:
            add("Smooth curve", "smooth", "bool")
        def add_stitch_length(lo=1.0, hi=7.0):
            """Stitch length: number box, slider and Short / Normal / Long presets."""
            nonlocal row
            add("Stitch length", "stitch_len", lo=lo, hi=hi, step=0.1, unit="mm")
            v = self._pvars["stitch_len"][0]
            fr = ttk.Frame(f)
            fr.grid(row=row, column=0, columnspan=3, sticky="we", pady=(0, 2))
            row += 1
            sc = ttk.Scale(fr, from_=lo, to=hi, value=o.stitch_len, orient="horizontal",
                           command=lambda val: v.set(f"{float(val):.1f}"))
            sc.pack(fill="x", pady=(0, 3))
            sc.bind("<ButtonRelease-1>", lambda e: self.apply_props())
            presets = ttk.Frame(fr)
            presets.pack(fill="x")
            for i, (name, mm) in enumerate(STITCH_LENGTH_PRESETS):
                presets.columnconfigure(i, weight=1, uniform="p")
                pb = ttk.Button(presets, text=name,
                                command=lambda mm=mm: (v.set(f"{mm:g}"), sc.set(mm), self.apply_props()))
                pb.grid(row=0, column=i, sticky="we", padx=1)
                pb.bind("<Enter>", lambda e, n=name, mm=mm: self.hint.set(f"{n} stitches: {mm:g} mm"))
                pb.bind("<Leave>", lambda e: self.hint.set(TOOL_HINTS.get(self.tool.get(), "")))

        if o.kind == "run":
            style = o.style()
            ttk.Label(f, text="Line style").grid(row=row, column=0, sticky="w", pady=(4, 2))
            ttk.Label(f, text=dz.LINE_STYLES[style][0], style="Accent.TLabel").grid(
                row=row, column=1, columnspan=2, sticky="w", pady=(4, 2))
            row += 1
            gal = ttk.Frame(f)
            gal.grid(row=row, column=0, columnspan=3, sticky="w", pady=(0, 4))
            row += 1
            for i, key in enumerate(dz.LINE_STYLES):
                self.style_icon(gal, key, key == style).grid(row=i // 4, column=i % 4, padx=2, pady=2)
            if style == "satin":
                add("Line width", "line_width", lo=0.8, hi=8, step=0.1, unit="mm")
                add("Density", "density", lo=0.2, hi=1.5, step=0.05, unit="mm")
                add("Split long stitches", "split", "bool")
            elif style in ("zigzag", "estitch", "cross", "vstitch"):
                add("Width", "line_width", lo=0.8, hi=10, step=0.5, unit="mm")
                add("Spacing", "spacing", lo=0.5, hi=10, step=0.5, unit="mm")
                if style in ("estitch", "vstitch"):
                    add_stitch_length()
            else:
                add_stitch_length()
            add("Closed loop", "closed", "bool")
        elif o.kind == "satin":
            add("Width", "width", lo=1, hi=12, step=0.5, unit="mm")
            add("Density", "density", lo=0.2, hi=1.5, step=0.05, unit="mm")
            add("Underlay", "underlay", "bool")
            add("Split long stitches", "split", "bool")
        elif o.kind in ("fill", "maskfill"):
            add("Row spacing", "density", lo=0.2, hi=2, step=0.05, unit="mm")
            add_stitch_length()
            add("Angle", "angle", lo=0, hi=179, step=5, unit="°")
            add("Underlay", "underlay", "bool")
        add("Visible", "visible", "bool")

        x0, y0, x1, y1 = o.bbox()
        n = sum(len(b) for b in self.blocks_of(o))
        ttk.Label(f, text=f"Size {self.fmt_size(x1 - x0, y1 - y0)}\n{n:,} stitches",
                  style="Muted.TLabel").grid(row=row, column=0, columnspan=3, sticky="w", pady=(6, 0))
        row += 1
        btns = ttk.Frame(f)
        btns.grid(row=row, column=0, columnspan=3, sticky="w", pady=6)
        ttk.Button(btns, text="Resize", width=8, command=self.resize_prompt).pack(side="left")
        ttk.Button(btns, text="Rotate", width=8, command=self.rotate_prompt).pack(side="left", padx=3)
        ttk.Button(btns, text="Center", width=8, command=self.center_sel).pack(side="left")

    def apply_props(self):
        o = self.selected
        if o is None or not hasattr(self, "_pvars"):
            return
        new = {}
        for key, (v, kind) in self._pvars.items():
            try:
                if kind == "bool":
                    new[key] = bool(v.get())
                elif kind == "choice":
                    new[key] = int(v.get())
                elif kind == "str":
                    new[key] = v.get()
                else:
                    new[key] = float(v.get())
            except (ValueError, tk.TclError):
                continue
        # keep values in sensible machine ranges
        limits = {"stitch_len": (0.8, 12.0), "density": (0.15, 5.0), "width": (0.5, 15.0), "angle": (-360, 360),
                  "line_width": (0.5, 12.0), "spacing": (0.4, 20.0)}
        for k, (lo, hi) in limits.items():
            if k in new:
                new[k] = min(hi, max(lo, new[k]))
        if all(getattr(o, k) == v for k, v in new.items()):
            return
        self.snapshot()
        for k, v in new.items():
            setattr(o, k, v)
        self.invalidate(o)
        self.refresh_list()
        self.redraw()
        self.update_status()

    # ------------------------------------------------------------------ edit commands
    def delete(self):
        if self.selected in self.design.objects:
            self.snapshot()
            self.design.objects.remove(self.selected)
            self.selected = None
            self.refresh_all()

    def duplicate(self):
        if self.selected in self.design.objects:
            o = copy.deepcopy(self.selected)
            o.id = dz.uuid.uuid4().hex[:8]
            o.move(5, 5)
            self.add_object(o)

    def reorder(self, d):
        objs = self.design.objects
        if self.selected not in objs:
            return
        i = objs.index(self.selected)
        j = i + d
        if 0 <= j < len(objs):
            self.snapshot()
            objs[i], objs[j] = objs[j], objs[i]
            self.refresh_all()

    def _transform(self, fn):
        if self.selected not in self.design.objects:
            messagebox.showinfo(APP_NAME, "Select an object first.")
            return
        self.snapshot()
        fn(self.selected)
        self.invalidate(self.selected)
        self.refresh_all()

    def rotate_sel(self, deg):
        self._transform(lambda o: o.rotate(deg))

    def rotate_prompt(self):
        if self.selected is None:
            return
        v = simpledialog.askfloat(APP_NAME, "Rotate clockwise by (degrees):", initialvalue=90, parent=self.root)
        if v:
            self.rotate_sel(v)

    def resize_prompt(self):
        if self.selected is None:
            return
        x0, y0, x1, y1 = self.selected.bbox()
        w = x1 - x0
        v = simpledialog.askfloat(APP_NAME, f"New width in mm (now {w:.1f} mm):", initialvalue=round(w, 1),
                                  minvalue=1, maxvalue=1000, parent=self.root)
        if v and w > 0:
            self._transform(lambda o: o.scale(v / w))

    def mirror_sel(self):
        def mirror(o):
            x0, _, x1, _ = o.bbox()
            f = lambda p: (x0 + x1 - p[0], p[1])
            o.points = [f(p) for p in o.points]
            o.holes = [[f(p) for p in h] for h in o.holes]
            o.raw_blocks = [[f(p) for p in b] for b in o.raw_blocks]
            if o.mask is not None:
                from PIL import ImageOps
                o.mask = ImageOps.mirror(o.mask)
            o.angle = (180 - o.angle) % 180
        self._transform(mirror)

    def center_sel(self):
        def center(o):
            x0, y0, x1, y1 = o.bbox()
            o.move(self.design.hoop_w / 2 - (x0 + x1) / 2, self.design.hoop_h / 2 - (y0 + y1) / 2)
        self._transform(center)

    # ------------------------------------------------------------------ dialogs
    def text_dialog(self, x, y):
        self.root.config(cursor="watch")
        self.root.update()
        fonts = dz.system_fonts()            # scanned once, then cached
        self.root.config(cursor="")
        names = list(fonts)
        d = self.make_dialog("Add Text")
        d.grab_set()
        d.resizable(False, False)
        P = self.P
        frm = ttk.Frame(d, padding=12)
        frm.pack(fill="both")
        frm.columnconfigure(1, weight=1)
        ttk.Label(frm, text="Text (Enter for a new line):").grid(row=0, column=0, columnspan=2, sticky="w")
        txt = tk.Text(frm, width=44, height=3, font=(self.fonts["family"], 11), relief="flat", bd=6,
                      highlightthickness=1, highlightbackground=P["strong"], highlightcolor=P["accent"])
        txt.grid(row=1, column=0, columnspan=2, sticky="we", pady=4)
        txt.focus_set()
        ttk.Label(frm, text=f"Font ({len(names)} installed)").grid(row=2, column=0, sticky="w", pady=(6, 0))
        search = tk.StringVar()
        se_entry = ttk.Entry(frm, textvariable=search)
        se_entry.grid(row=2, column=1, sticky="we", pady=(6, 0))
        ttk.Label(frm, text="Type to search", style="Muted.TLabel").grid(row=3, column=1, sticky="w")
        lf = ttk.Frame(frm)
        lf.grid(row=4, column=0, columnspan=2, sticky="we", pady=4)
        lb = tk.Listbox(lf, height=9, exportselection=False, activestyle="none", bd=0, highlightthickness=1,
                        highlightbackground=P["strong"], highlightcolor=P["strong"], font=self.fonts["body"])
        sb = ttk.Scrollbar(lf, orient="vertical", command=lb.yview)
        lb.config(yscrollcommand=sb.set)
        lb.pack(side="left", fill="both", expand=True)
        sb.pack(side="right", fill="y")
        preview = ttk.Label(frm, anchor="w")
        preview.grid(row=5, column=0, columnspan=2, sticky="we", pady=4)
        ttk.Label(frm, text="Letter height (mm)").grid(row=6, column=0, sticky="w")
        hv = tk.StringVar(value=str(self.settings.get("text_height", 12)))
        ttk.Spinbox(frm, textvariable=hv, from_=5, to=150, increment=1, width=8).grid(row=6, column=1, sticky="w")
        ttk.Label(frm, text="Tip: letters under about 6 mm tall, and very thin or script fonts,\n"
                            "are hard to stitch as fills.",
                  style="Muted.TLabel").grid(row=7, column=0, columnspan=2, sticky="w", pady=(4, 0))
        shown: list = []
        last = self.settings.get("font")
        prefs = [last, "Arial Bold", "Arial", "Segoe UI Bold", "DejaVu Sans Bold", "DejaVu Sans"]
        current = {"name": next((n for n in prefs if n in fonts), names[0] if names else None)}

        def fill_list(*_):
            q = search.get().strip().lower()
            shown[:] = [n for n in names if all(w in n.lower() for w in q.split())]
            lb.delete(0, "end")
            for n in shown:
                lb.insert("end", n)
            if current["name"] in shown:
                i = shown.index(current["name"])
                lb.selection_set(i)
                lb.see(i)
            elif shown:
                lb.selection_set(0)
                current["name"] = shown[0]
            draw_preview()

        def draw_preview(*_):
            name = current["name"]
            sample = txt.get("1.0", "end").strip().split("\n")[0][:40] or "AaBbCc 123"
            font = dz.load_font(fonts.get(name), 40)
            W, H = 420, 64
            im = Image.new("RGB", (W, H), P["field"])
            ImageDraw.Draw(im).text((8, H // 2), sample, font=font, fill=P["fieldfg"], anchor="lm")
            preview._img = to_photo(im)
            preview.config(image=preview._img)

        def on_pick(_=None):
            sel = lb.curselection()
            if sel:
                current["name"] = shown[sel[0]]
                draw_preview()

        search.trace_add("write", fill_list)
        lb.bind("<<ListboxSelect>>", on_pick)
        txt.bind("<KeyRelease>", draw_preview)

        def ok():
            text = txt.get("1.0", "end").rstrip("\n")
            if not text.strip():
                d.destroy()
                return
            try:
                h = float(hv.get())
            except ValueError:
                h = 12
            name = current["name"]
            self.settings.update(font=name, text_height=h)
            save_settings(self.settings)
            self.root.config(cursor="watch")
            self.root.update()
            o = dz.text_object(text, fonts.get(name), h, origin=(x, y), color=self.current_color)
            if name:
                o.name = f'Text "{text.splitlines()[0][:16]}" ({name})'
            self.root.config(cursor="")
            d.destroy()
            self.add_object(o)
            self.tool.set("select")
            self.set_tool("select")

        b = ttk.Frame(frm)
        b.grid(row=8, column=0, columnspan=2, sticky="e", pady=(10, 0))
        ttk.Button(b, text="Add", command=ok).pack(side="left", padx=4)
        ttk.Button(b, text="Cancel", command=d.destroy).pack(side="left")
        fill_list()

    def import_image(self):
        path = filedialog.askopenfilename(title="Import image", filetypes=[
            ("Images", "*.png *.jpg *.jpeg *.bmp *.gif *.tif *.tiff *.webp"), ("All files", "*.*")])
        if not path:
            return
        d = self.make_dialog("Auto-digitize Image")
        d.grab_set()
        frm = ttk.Frame(d, padding=12)
        frm.pack()
        ttk.Label(frm, text=os.path.basename(path), style="Head.TLabel").grid(row=0, column=0, columnspan=3, sticky="w")
        wv = tk.StringVar(value=str(round(self.design.hoop_w * 0.8)))
        cv = tk.StringVar(value="4")
        av = tk.StringVar(value="3")
        bg = tk.BooleanVar(value=True)
        ttk.Label(frm, text="Design width").grid(row=1, column=0, sticky="w", pady=2)
        ttk.Spinbox(frm, textvariable=wv, from_=10, to=400, increment=5, width=8).grid(row=1, column=1, sticky="w")
        ttk.Label(frm, text="mm").grid(row=1, column=2, sticky="w")
        ttk.Label(frm, text="Thread colours (up to)").grid(row=2, column=0, sticky="w", pady=2)
        ttk.Spinbox(frm, textvariable=cv, from_=1, to=12, increment=1, width=8).grid(row=2, column=1, sticky="w")
        ttk.Label(frm, text="Ignore details smaller than").grid(row=3, column=0, sticky="w", pady=2)
        ttk.Spinbox(frm, textvariable=av, from_=0, to=50, increment=1, width=8).grid(row=3, column=1, sticky="w")
        ttk.Label(frm, text="mm\u00b2").grid(row=3, column=2, sticky="w")
        ttk.Checkbutton(frm, text="Remove background", variable=bg).grid(row=4, column=0, columnspan=3, sticky="w")
        ttk.Label(frm, text="Each separate area costs a trim and jump, so tiny specks are merged\n"
                            "into the colour around them. Raise the setting to remove more.\n"
                            "Works best with logos and clip-art that have flat colours.",
                  style="Muted.TLabel").grid(row=5, column=0, columnspan=3, sticky="w", pady=(6, 0))

        def ok():
            try:
                w, n, area = float(wv.get()), int(cv.get()), float(av.get())
            except ValueError:
                return
            d.destroy()
            self.root.config(cursor="watch")
            self.root.update()
            try:
                objs = dz.digitize_image(path, w, n, bg.get(), min_area_mm2=max(0.0, area),
                                         origin=(self.design.hoop_w * 0.1, self.design.hoop_h * 0.1))
            except Exception as ex:
                self.root.config(cursor="")
                messagebox.showerror(APP_NAME, f"Could not digitize this image:\n{ex}")
                return
            self.snapshot()
            self.design.objects.extend(objs)
            self.selected = objs[0]
            self.refresh_all()
            self.root.config(cursor="")
            runs = dz.Design(objects=objs, lock=False).color_runs()
            jumps = sum(1 for _, cmds in runs for k in cmds if k[0] == "jump") - len(runs)
            self.hint.set(f"Digitized into {len(runs)} colour{'s' if len(runs) != 1 else ''} "
                          f"with {max(0, jumps)} jump{'s' if jumps != 1 else ''} between separate areas.")

        b = ttk.Frame(frm)
        b.grid(row=6, column=0, columnspan=3, sticky="e", pady=(10, 0))
        ttk.Button(b, text="Digitize", command=ok).pack(side="left", padx=4)
        ttk.Button(b, text="Cancel", command=d.destroy).pack(side="left")

    def import_embroidery(self):
        pats = " ".join(f"*.{e}" for e in dz.IMPORT_EXTENSIONS)
        path = filedialog.askopenfilename(title="Import embroidery file",
                                          filetypes=[("Embroidery files", pats), ("All files", "*.*")])
        if not path:
            return
        try:
            objs = dz.import_embroidery(path)
        except Exception as ex:
            messagebox.showerror(APP_NAME, f"Could not read this file:\n{ex}")
            return
        self.snapshot()
        self.design.objects.extend(objs)
        self.selected = objs[0]
        self.refresh_all()

    def info(self):
        s = self.design.stats()
        warn = ""
        if s["width"] > self.design.hoop_w or s["height"] > self.design.hoop_h:
            warn = "\n\n⚠ The design is larger than the selected hoop."
        messagebox.showinfo("Design Information",
                            f"Stitches: {s['stitches']:,}\nColours: {s['colors']}\n"
                            f"Trims: {s['trims']}\nSize: {s['width']:.1f} × {s['height']:.1f} mm\n"
                            f"Estimated sewing time: {s['minutes']:.0f} min{warn}")

    def help(self):
        messagebox.showinfo("Quick Start", (
            "1. Pick a thread colour on the left.\n"
            "2. Choose a tool: Running stitch for lines, Satin for borders and lettering strokes, "
            "Fill or the shape tools for areas, or Text.\n"
            "3. Or use File > Import Image to auto-digitize a logo.\n"
            "4. Select an object to change its density, angle, width and order.\n"
            "5. Press F5 to watch the stitch-out simulation.\n"
            "6. File > Export Machine File to save PES (Brother), DST (Tajima), "
            "JEF (Janome), EXP, VP3 and more.\n\n"
            "Mouse wheel zooms, middle-button drag pans."))

    # ------------------------------------------------------------------ simulation
    def simulate(self):
        runs = self.design.color_runs()
        if not runs:
            messagebox.showinfo(APP_NAME, "Nothing to simulate yet.")
            return
        sim = Simulator(self.root, self.design, runs, self.preview_w.get() / 100.0)
        sim.after(20, lambda: set_titlebar_dark(sim, self.dark.get()))

    # ------------------------------------------------------------------ files
    def confirm_discard(self) -> bool:
        if not self.dirty:
            return True
        r = messagebox.askyesnocancel(APP_NAME, "Save changes to the current design?")
        if r is None:
            return False
        if r:
            return self.save()
        return True

    def new(self):
        if not self.confirm_discard():
            return
        self.design = dz.Design(hoop_w=self.design.hoop_w, hoop_h=self.design.hoop_h)
        self._bg_key = None
        self.path, self.dirty, self.selected = None, False, None
        self.undo_stack.clear()
        self.redo_stack.clear()
        self.invalidate()
        self.refresh_all()

    def open_project(self, path=None):
        if not self.confirm_discard():
            return
        path = path or filedialog.askopenfilename(
            title="Open project", filetypes=[("Embroidery Studio project", f"*{PROJECT_EXT} *.json")])
        if not path:
            return
        try:
            self.design = dz.Design.load(path)
        except Exception as ex:
            messagebox.showerror(APP_NAME, f"Could not open project:\n{ex}")
            return
        self.path, self.dirty, self.selected = path, False, None
        self._bg_key = None
        self.undo_stack.clear()
        self.redo_stack.clear()
        for name, (w, h) in HOOPS.items():
            if (w, h) == (self.design.hoop_w, self.design.hoop_h):
                self.hoop_var.set(name)
        self.invalidate()
        self.refresh_all()
        self.zoom_fit()

    def save(self) -> bool:
        if not self.path:
            return self.save_as()
        try:
            self.design.save(self.path)
        except Exception as ex:
            messagebox.showerror(APP_NAME, f"Could not save:\n{ex}")
            return False
        self.dirty = False
        self.update_title()
        return True

    def save_as(self) -> bool:
        path = filedialog.asksaveasfilename(title="Save project", defaultextension=PROJECT_EXT,
                                            filetypes=[("Embroidery Studio project", f"*{PROJECT_EXT}")])
        if not path:
            return False
        self.path = path
        return self.save()

    def export(self):
        if not any(o.visible for o in self.design.objects):
            messagebox.showinfo(APP_NAME, "Add something to the design before exporting.")
            return
        types = [(f"{label} (*.{ext})", f"*.{ext}") for label, ext in dz.EXPORT_FORMATS]
        base = os.path.splitext(os.path.splitext(os.path.basename(self.path))[0])[0] if self.path else "design"
        path = filedialog.asksaveasfilename(title="Export machine embroidery file", filetypes=types,
                                            defaultextension=".pes", initialfile=base + ".pes")
        if not path:
            return
        if not os.path.splitext(path)[1]:
            path += ".pes"
        ext = os.path.splitext(path)[1].lower().lstrip(".")
        if ext not in {e for _, e in dz.EXPORT_FORMATS}:
            messagebox.showerror(APP_NAME, f"Unsupported format: .{ext}")
            return
        s = self.design.stats()
        hw, hh = self.design.hoop_w, self.design.hoop_h
        if s["width"] > hw + 0.05 or s["height"] > hh + 0.05:
            ans = messagebox.askyesnocancel(
                APP_NAME,
                f"The design is {s['width']:.1f} × {s['height']:.1f} mm, but the selected hoop is "
                f"{hw:g} × {hh:g} mm.\n\nThe machine will refuse it or sew only part of it.\n\n"
                f"Shrink the design to fit the hoop before exporting?\n"
                f"(Yes = shrink, No = export as it is, Cancel = stop)")
            if ans is None:
                return
            if ans:
                self.snapshot()
                self.design.fit_to(hw - 1.0, hh - 1.0)
                self.invalidate()
                self.refresh_all()
        try:
            self.root.config(cursor="watch")
            self.root.update()
            self.design.export(path)
            info = self.design.check_export(path)
        except Exception as ex:
            messagebox.showerror(APP_NAME, f"Export failed:\n{ex}")
            return
        finally:
            self.root.config(cursor="")
        s = self.design.stats()
        lines = [f"Exported {os.path.basename(path)}", "",
                 f"Design: {s['width']:.1f} × {s['height']:.1f} mm, {s['stitches']:,} stitches, {s['colors']} colours",
                 f"File read back: {info['width']:.1f} × {info['height']:.1f} mm, centred on the hoop"]
        problem = abs(info["width"] - s["width"]) > 0.5 or abs(info["height"] - s["height"]) > 0.5
        if "pec_width" in info:
            lines.append(f"Brother machine data: {info['pec_width']:.1f} × {info['pec_height']:.1f} mm, "
                         f"{info['pec_stitches']:,} stitches")
            problem |= (not info["pec_ok"] or abs(info["pec_width"] - s["width"]) > 0.5
                        or abs(info["pec_height"] - s["height"]) > 0.5)
        if s["width"] > hw + 0.05 or s["height"] > hh + 0.05:
            lines += ["", f"⚠ The design is larger than the selected {hw:g} × {hh:g} mm hoop."]
        if problem:
            lines += ["", "⚠ The file read back does not match the design. Please report this."]
            messagebox.showwarning(APP_NAME, "\n".join(lines))
        else:
            lines += ["", "Your machine should show the same size on its screen."]
            messagebox.showinfo(APP_NAME, "\n".join(lines))

    def quit(self):
        if self.confirm_discard():
            self.root.destroy()


class Simulator(tk.Toplevel):
    """Animated stitch-out preview."""

    def __init__(self, master, design: dz.Design, runs, width_factor: float = 1.0):
        super().__init__(master)
        self.title("Stitch-out Simulation")
        self.geometry("720x760")
        self.runs = runs
        # flatten to (colour, cmd, x, y)
        self.seq = [(col, c[0], c[1], c[2]) for col, cmds in runs for c in cmds]
        self.i = 0
        self.playing = True
        self.speed = tk.IntVar(value=40)
        top = ttk.Frame(self, padding=6)
        top.pack(fill="x")
        self.btn = ttk.Button(top, text="Pause", width=8, command=self.toggle)
        self.btn.pack(side="left")
        ttk.Button(top, text="Restart", command=self.restart).pack(side="left", padx=4)
        ttk.Button(top, text="Show all", command=self.finish).pack(side="left")
        ttk.Label(top, text="Speed").pack(side="left", padx=(12, 2))
        ttk.Scale(top, from_=1, to=400, variable=self.speed, orient="horizontal", length=180).pack(side="left")
        self.info = tk.StringVar()
        ttk.Label(top, textvariable=self.info).pack(side="right")
        self.canvas = tk.Canvas(self, bg=design.fabric, highlightthickness=0)
        self.canvas.pack(fill="both", expand=True)
        pts = [(s[2], s[3]) for s in self.seq]
        xs, ys = [p[0] for p in pts], [p[1] for p in pts]
        self.bounds = (min(xs), min(ys), max(xs), max(ys))
        self.thread_w = 1
        self.width_factor = width_factor
        self.canvas.bind("<Configure>", lambda e: self.restart())
        self.after(100, self.tick)

    def tf(self, x, y):
        w, h = self.canvas.winfo_width(), self.canvas.winfo_height()
        x0, y0, x1, y1 = self.bounds
        s = min((w - 40) / max(1, x1 - x0), (h - 40) / max(1, y1 - y0))
        return 20 + (x - x0) * s + (w - 40 - (x1 - x0) * s) / 2, 20 + (y - y0) * s + (h - 40 - (y1 - y0) * s) / 2

    def toggle(self):
        self.playing = not self.playing
        self.btn.config(text="Pause" if self.playing else "Play")
        if self.playing:
            self.tick()

    def restart(self):
        w, h = self.canvas.winfo_width(), self.canvas.winfo_height()
        x0, y0, x1, y1 = self.bounds
        s = min((w - 40) / max(1, x1 - x0), (h - 40) / max(1, y1 - y0))
        self.thread_w = max(1, round(0.4 * s * self.width_factor))
        self.canvas.delete("all")
        self.i = 0
        if not self.playing:
            self.toggle()

    def finish(self):
        self.step(len(self.seq))

    def step(self, n):
        c = self.canvas
        end = min(len(self.seq), self.i + n)
        c.delete("needle")
        while self.i < end:
            col, cmd, x, y = self.seq[self.i]
            if cmd == "stitch" and self.i > 0 and self.seq[self.i - 1][1] in ("stitch", "jump"):
                px, py = self.tf(*self.seq[self.i - 1][2:])
                c.create_line(px, py, *self.tf(x, y), fill=col, width=self.thread_w)
            self.i += 1
        if self.i < len(self.seq):
            x, y = self.tf(*self.seq[self.i][2:])
            c.create_oval(x - 4, y - 4, x + 4, y + 4, outline="#d00", width=2, tags="needle")
        done = sum(1 for s in self.seq[:self.i] if s[1] == "stitch")
        total = sum(1 for s in self.seq if s[1] == "stitch")
        self.info.set(f"{done:,} / {total:,} stitches")

    def tick(self):
        if not self.winfo_exists() or not self.playing:
            return
        self.step(int(self.speed.get()))
        if self.i >= len(self.seq):
            self.playing = False
            self.btn.config(text="Play")
            return
        self.after(30, self.tick)


def main():
    enable_windows_dpi()
    root = tk.Tk()
    sw, sh = root.winfo_screenwidth(), root.winfo_screenheight()
    w, h = min(1280, sw - 40), min(800, sh - 110)   # leave room for the taskbar and title bar
    root.geometry(f"{w}x{h}+{max(0, (sw - w) // 2)}+{max(0, (sh - h - 60) // 2)}")
    root.minsize(min(900, w), min(600, h))
    if sys.platform.startswith("win"):
        try:
            root.state("zoomed")   # start maximized on Windows
        except tk.TclError:
            pass
    try:
        here = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
        ico = os.path.join(here, "assets", "icon.ico")
        if sys.platform.startswith("win") and os.path.exists(ico):
            root.iconbitmap(ico)
    except Exception:
        pass
    app = App(root)
    if len(sys.argv) > 1 and os.path.exists(sys.argv[1]):
        arg = sys.argv[1]
        if arg.lower().endswith(".json"):
            app.open_project(arg)
        else:
            try:
                objs = dz.import_embroidery(arg)
                app.design.objects.extend(objs)
                app.refresh_all()
            except Exception:
                pass
    root.mainloop()


if __name__ == "__main__":
    main()
