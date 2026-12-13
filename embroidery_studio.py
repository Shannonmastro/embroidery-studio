"""
Embroidery Studio - a desktop app for creating machine embroidery designs.

Draw running stitches, satin columns and fills, add text, auto-digitize
images, preview the stitch-out, and export to PES, DST, JEF, EXP, VP3 and
more. Run:  python embroidery_studio.py
"""
from __future__ import annotations

import copy
import math
import os
import sys
import tkinter as tk
from tkinter import colorchooser, filedialog, messagebox, simpledialog, ttk

import design as dz

APP_NAME = "Embroidery Studio"
PROJECT_EXT = ".emb.json"

HOOPS = {
    "4 x 4 in (100 x 100 mm)": (100, 100),
    "5 x 7 in (130 x 180 mm)": (130, 180),
    "6 x 10 in (160 x 260 mm)": (160, 260),
    "8 x 8 in (200 x 200 mm)": (200, 200),
    "8 x 12 in (200 x 300 mm)": (200, 300),
    "Small (70 x 70 mm)": (70, 70),
}

TOOLS = [
    ("select", "Select / Move", "V"),
    ("run", "Running stitch", "R"),
    ("satin", "Satin column", "S"),
    ("fill", "Fill shape", "F"),
    ("rect", "Rectangle", "B"),
    ("ellipse", "Ellipse", "E"),
    ("star", "Star", ""),
    ("heart", "Heart", ""),
    ("text", "Text", "T"),
]

TOOL_HINTS = {
    "select": "Click an object to select it, drag to move it, drag a square handle to reshape. Arrow keys nudge.",
    "run": "Click to add points. Double-click, right-click or Enter to finish. Esc cancels.",
    "satin": "Click along the centre line of the column. Double-click, right-click or Enter to finish.",
    "fill": "Click the corners of the shape. Double-click, right-click or Enter to close it.",
    "rect": "Drag to draw a filled rectangle.",
    "ellipse": "Drag to draw a filled ellipse.",
    "star": "Drag from the centre outwards to draw a filled star.",
    "heart": "Drag from the centre outwards to draw a filled heart.",
    "text": "Click where the text should start.",
}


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

        self._style()
        self._menus()
        self._layout()
        self._bind_keys()
        self.set_tool("select")
        self.refresh_all()
        self.root.after(50, self.zoom_fit)
        self.root.protocol("WM_DELETE_WINDOW", self.quit)

    # ------------------------------------------------------------------ setup
    def _style(self):
        st = ttk.Style()
        if sys.platform.startswith("win") and "vista" in st.theme_names():
            st.theme_use("vista")
        elif "clam" in st.theme_names():
            st.theme_use("clam")
        st.configure("Tool.TRadiobutton", padding=(8, 5))
        st.configure("Head.TLabel", font=("Segoe UI", 10, "bold"))

    def _menus(self):
        m = tk.Menu(self.root)
        f = tk.Menu(m, tearoff=0)
        f.add_command(label="New", accelerator="Ctrl+N", command=self.new)
        f.add_command(label="Open Project...", accelerator="Ctrl+O", command=self.open_project)
        f.add_command(label="Save Project", accelerator="Ctrl+S", command=self.save)
        f.add_command(label="Save Project As...", command=self.save_as)
        f.add_separator()
        f.add_command(label="Import Image (auto-digitize)...", accelerator="Ctrl+I", command=self.import_image)
        f.add_command(label="Import Embroidery File...", command=self.import_embroidery)
        f.add_separator()
        f.add_command(label="Export Machine File...", accelerator="Ctrl+E", command=self.export)
        f.add_separator()
        f.add_command(label="Exit", command=self.quit)
        m.add_cascade(label="File", menu=f)

        e = tk.Menu(m, tearoff=0)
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
        v.add_command(label="Zoom In", accelerator="+", command=lambda: self.zoom(1.25))
        v.add_command(label="Zoom Out", accelerator="-", command=lambda: self.zoom(0.8))
        v.add_command(label="Fit Hoop", accelerator="0", command=self.zoom_fit)
        v.add_separator()
        v.add_checkbutton(label="Show Stitches (off = outlines)", variable=self.show_stitches,
                          command=self.redraw)
        v.add_checkbutton(label="Show Grid", variable=self.show_grid, command=self.redraw)
        v.add_separator()
        v.add_command(label="Stitch-out Simulation...", accelerator="F5", command=self.simulate)
        v.add_command(label="Design Information...", command=self.info)
        m.add_cascade(label="View", menu=v)

        h = tk.Menu(m, tearoff=0)
        h.add_command(label="Quick Start", command=self.help)
        h.add_command(label="About", command=lambda: messagebox.showinfo(
            "About", f"{APP_NAME}\nCreate machine embroidery designs.\n\n"
                     "Exports PES, DST, JEF, EXP, VP3, PEC, XXX, U01."))
        m.add_cascade(label="Help", menu=h)
        self.root.config(menu=m)

    def _layout(self):
        # left tool bar
        left = ttk.Frame(self.root, padding=6)
        left.pack(side="left", fill="y")
        ttk.Label(left, text="Tools", style="Head.TLabel").pack(anchor="w", pady=(0, 4))
        for key, label, short in TOOLS:
            text = f"{label}" + (f"  ({short})" if short else "")
            ttk.Radiobutton(left, text=text, value=key, variable=self.tool, style="Tool.TRadiobutton",
                            command=lambda k=key: self.set_tool(k)).pack(fill="x")
        ttk.Separator(left).pack(fill="x", pady=8)
        ttk.Label(left, text="Thread colour", style="Head.TLabel").pack(anchor="w")
        pal = ttk.Frame(left)
        pal.pack(anchor="w", pady=4)
        for i, c in enumerate(dz.DEFAULT_PALETTE):
            b = tk.Label(pal, bg=c, width=2, height=1, relief="raised", bd=1, cursor="hand2")
            b.grid(row=i // 7, column=i % 7, padx=1, pady=1)
            b.bind("<Button-1>", lambda e, c=c: self.pick_color(c))
        row = ttk.Frame(left)
        row.pack(anchor="w", fill="x", pady=2)
        self.color_swatch = tk.Label(row, bg=self.current_color, width=4, relief="sunken", bd=1)
        self.color_swatch.pack(side="left")
        ttk.Button(row, text="Custom...", command=self.custom_color).pack(side="left", padx=4)
        ttk.Separator(left).pack(fill="x", pady=8)
        ttk.Label(left, text="Hoop", style="Head.TLabel").pack(anchor="w")
        self.hoop_var = tk.StringVar(value=list(HOOPS)[0])
        cb = ttk.Combobox(left, textvariable=self.hoop_var, values=list(HOOPS), state="readonly", width=24)
        cb.pack(anchor="w", pady=2)
        cb.bind("<<ComboboxSelected>>", self.change_hoop)
        ttk.Separator(left).pack(fill="x", pady=8)
        ttk.Button(left, text="▶  Simulate stitch-out", command=self.simulate).pack(fill="x", pady=2)
        ttk.Button(left, text="⬇  Export machine file", command=self.export).pack(fill="x", pady=2)

        # right panel: objects + properties
        right = ttk.Frame(self.root, padding=6, width=300)
        right.pack(side="right", fill="y")
        right.pack_propagate(False)
        ttk.Label(right, text="Objects (sewing order)", style="Head.TLabel").pack(anchor="w")
        lf = ttk.Frame(right)
        lf.pack(fill="x", pady=4)
        self.listbox = tk.Listbox(lf, activestyle="none", exportselection=False, height=9,
                                  font=("Segoe UI", 9))
        sb = ttk.Scrollbar(lf, orient="vertical", command=self.listbox.yview)
        self.listbox.config(yscrollcommand=sb.set)
        self.listbox.pack(side="left", fill="both", expand=True)
        sb.pack(side="right", fill="y")
        self.listbox.bind("<<ListboxSelect>>", self.on_list_select)
        br = ttk.Frame(right)
        br.pack(fill="x")
        ttk.Button(br, text="▲", width=3, command=lambda: self.reorder(-1)).pack(side="left")
        ttk.Button(br, text="▼", width=3, command=lambda: self.reorder(1)).pack(side="left", padx=2)
        ttk.Button(br, text="Copy", width=6, command=self.duplicate).pack(side="left", padx=2)
        ttk.Button(br, text="Delete", width=7, command=self.delete).pack(side="left")
        ttk.Separator(right).pack(fill="x", pady=8)
        ttk.Label(right, text="Properties", style="Head.TLabel").pack(anchor="w")
        self.props = ttk.Frame(right)
        self.props.pack(fill="both", expand=True, pady=4)

        # status bar
        self.status = tk.StringVar()
        self.hint = tk.StringVar()
        bar = ttk.Frame(self.root, relief="sunken", padding=(6, 2))
        bar.pack(side="bottom", fill="x")
        ttk.Label(bar, textvariable=self.hint).pack(side="left")
        ttk.Label(bar, textvariable=self.status).pack(side="right")

        # canvas
        self.canvas = tk.Canvas(self.root, bg="#d9d9d9", highlightthickness=0, cursor="crosshair")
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

    def pick_color(self, c):
        self.current_color = c
        self.color_swatch.config(bg=c)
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
        if t == "select":
            self.select_at(e.x, e.y, x, y)
        elif t in ("run", "satin", "fill"):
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

    def on_motion(self, e):
        x, y = self.to_mm(e.x, e.y)
        self.status_pos = f"{x:6.1f}, {y:6.1f} mm"
        self.update_status()
        if self.draft:
            self.hover = (x, y)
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
        if o is not None and o.kind in ("run", "satin", "fill"):
            for i, p in enumerate(o.points):
                px, py = self.to_screen(*p)
                if abs(px - sx) <= 6 and abs(py - sy) <= 6:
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
        if hits:
            hits.sort(key=lambda h: h[0])
            self.selected = hits[0][1]
            self.drag = ("move", x, y, False)
        else:
            self.selected = None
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

    def finish_draft(self):
        t = self.tool.get()
        pts = []
        for p in self.draft:  # drop duplicate clicks (double-click adds the last point twice)
            if not pts or math.dist(pts[-1], p) > 0.3:
                pts.append(p)
        self.draft, self.hover = [], None
        need = 3 if t == "fill" else 2
        if t not in ("run", "satin", "fill") or len(pts) < need:
            self.redraw()
            return
        names = {"run": "Running stitch", "satin": "Satin column", "fill": "Fill shape"}
        o = dz.EmbObject(kind=t, color=self.current_color, points=pts, name=names[t],
                         density=0.4, angle=45.0 if t == "fill" else 0.0)
        self.add_object(o)

    def cancel_draft(self):
        self.draft, self.hover, self.drag = [], None, None
        if hasattr(self, "canvas"):
            self.redraw()

    # ------------------------------------------------------------------ rendering
    def redraw(self):
        c = self.canvas
        c.delete("all")
        hw, hh = self.design.hoop_w, self.design.hoop_h
        x0, y0 = self.to_screen(0, 0)
        x1, y1 = self.to_screen(hw, hh)
        c.create_rectangle(x0 + 4, y0 + 4, x1 + 4, y1 + 4, fill="#b0b0b0", outline="")
        c.create_rectangle(x0, y0, x1, y1, fill="#fbfaf6", outline="#666")
        if self.show_grid.get():
            step = 10 if self.scale > 2 else 50
            for gx in range(step, int(hw), step):
                sx, _ = self.to_screen(gx, 0)
                c.create_line(sx, y0, sx, y1, fill="#ece9e0")
            for gy in range(step, int(hh), step):
                _, sy = self.to_screen(0, gy)
                c.create_line(x0, sy, x1, sy, fill="#ece9e0")
            cx, cy = self.to_screen(hw / 2, hh / 2)
            c.create_line(cx, y0, cx, y1, fill="#e0d6c0", dash=(4, 4))
            c.create_line(x0, cy, x1, cy, fill="#e0d6c0", dash=(4, 4))

        width = max(1, round(0.4 * self.scale))  # about the width of a 40 wt thread
        for o in self.design.objects:
            if not o.visible:
                continue
            if self.show_stitches.get():
                for b in self.blocks_of(o):
                    if len(b) < 2:
                        continue
                    coords = [v for p in b for v in self.to_screen(*p)]
                    c.create_line(*coords, fill=o.color, width=width)
            else:
                self.draw_outline(o)

        if self.selected is not None and self.selected in self.design.objects:
            o = self.selected
            bx0, by0, bx1, by1 = o.bbox()
            sx0, sy0 = self.to_screen(bx0, by0)
            sx1, sy1 = self.to_screen(bx1, by1)
            c.create_rectangle(sx0 - 3, sy0 - 3, sx1 + 3, sy1 + 3, outline="#0078d7", dash=(4, 2))
            if o.kind in ("run", "satin", "fill"):
                pts = [v for p in o.points for v in self.to_screen(*p)]
                if len(o.points) > 1:
                    c.create_line(*(pts + (pts[:2] if o.kind == "fill" else [])), fill="#0078d7", dash=(2, 2))
                if len(o.points) <= 40:
                    for p in o.points:
                        px, py = self.to_screen(*p)
                        c.create_rectangle(px - 4, py - 4, px + 4, py + 4, fill="white", outline="#0078d7")

        if self.drag and self.drag[0] == "shape":
            _, a, b, cc, d = self.drag
            o = self.make_shape(self.tool.get(), a, b, cc, d)
            pts = [v for p in o.points for v in self.to_screen(*p)]
            if len(pts) >= 6:
                c.create_polygon(*pts, outline=self.current_color, fill="", dash=(4, 2), width=2)
        self.redraw_draft()

    def draw_outline(self, o):
        c = self.canvas
        if o.kind in ("run", "satin") and len(o.points) > 1:
            pts = [v for p in o.points for v in self.to_screen(*p)]
            w = max(1, o.width * self.scale) if o.kind == "satin" else 2
            c.create_line(*pts, fill=o.color, width=w, capstyle="round", joinstyle="round")
        elif o.kind == "fill":
            for poly in [o.points] + o.holes:
                pts = [v for p in poly for v in self.to_screen(*p)]
                c.create_polygon(*pts, fill=o.color if poly is o.points else "#fbfaf6", outline="#333")
        else:  # mask / raw: fall back to stitches
            for b in self.blocks_of(o):
                if len(b) > 1:
                    c.create_line(*[v for p in b for v in self.to_screen(*p)], fill=o.color)

    def redraw_draft(self):
        c = self.canvas
        c.delete("draft")
        if not self.draft:
            return
        pts = list(self.draft) + ([self.hover] if self.hover else [])
        if self.tool.get() == "fill" and len(pts) > 2:
            pts.append(pts[0])
        coords = [v for p in pts for v in self.to_screen(*p)]
        if len(coords) >= 4:
            w = max(1, 3.0 * self.scale) if self.tool.get() == "satin" else 2
            c.create_line(*coords, fill=self.current_color, width=w, dash=(4, 2) if w <= 2 else None,
                          tags="draft", capstyle="round", joinstyle="round", stipple="gray50" if w > 2 else "")
        for p in self.draft:
            px, py = self.to_screen(*p)
            c.create_oval(px - 3, py - 3, px + 3, py + 3, fill="white", outline=self.current_color, tags="draft")

    def refresh_list(self):
        lb = self.listbox
        lb.delete(0, "end")
        for i, o in enumerate(self.design.objects):
            lb.insert("end", f" {i + 1:>2}. ● {o.label()}")
            lb.itemconfig(i, foreground=o.color if o.color.lower() not in ("#ffffff", "#fbfaf6") else "#888")
        if self.selected in self.design.objects:
            i = self.design.objects.index(self.selected)
            lb.selection_set(i)
            lb.see(i)

    def refresh_all(self):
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
        if o is None or o not in self.design.objects:
            ttk.Label(self.props, text="Select an object to edit its settings.", foreground="#666",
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

        ttk.Label(f, text=dz.KIND_LABELS.get(o.kind, o.kind), foreground="#0078d7").grid(
            row=row, column=0, columnspan=3, sticky="w", pady=(0, 4))
        row += 1
        add("Name", "name", "str")
        ttk.Label(f, text="Colour").grid(row=row, column=0, sticky="w", pady=2)
        sw = tk.Label(f, bg=o.color, width=6, relief="sunken", bd=1, cursor="hand2")
        sw.grid(row=row, column=1, sticky="w")
        sw.bind("<Button-1>", lambda e: self.custom_color())
        row += 1
        if o.kind == "run":
            add("Stitch length", "stitch_len", lo=1, hi=7, step=0.1, unit="mm")
            add("Passes", "repeats", "choice", values=["1", "3"])
            add("Closed loop", "closed", "bool")
        elif o.kind == "satin":
            add("Width", "width", lo=1, hi=12, step=0.5, unit="mm")
            add("Density", "density", lo=0.2, hi=1.5, step=0.05, unit="mm")
            add("Underlay", "underlay", "bool")
        elif o.kind in ("fill", "maskfill"):
            add("Row spacing", "density", lo=0.2, hi=2, step=0.05, unit="mm")
            add("Stitch length", "stitch_len", lo=1, hi=7, step=0.1, unit="mm")
            add("Angle", "angle", lo=0, hi=179, step=5, unit="°")
            add("Underlay", "underlay", "bool")
        add("Visible", "visible", "bool")

        x0, y0, x1, y1 = o.bbox()
        n = sum(len(b) for b in self.blocks_of(o))
        ttk.Label(f, text=f"Size {x1 - x0:.1f} × {y1 - y0:.1f} mm\n{n:,} stitches",
                  foreground="#666").grid(row=row, column=0, columnspan=3, sticky="w", pady=(6, 0))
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
        limits = {"stitch_len": (0.8, 12.0), "density": (0.15, 5.0), "width": (0.5, 15.0), "angle": (-360, 360)}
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
        d = tk.Toplevel(self.root)
        d.title("Add Text")
        d.transient(self.root)
        d.grab_set()
        d.resizable(False, False)
        frm = ttk.Frame(d, padding=12)
        frm.pack(fill="both")
        ttk.Label(frm, text="Text (Enter for a new line):").grid(row=0, column=0, columnspan=2, sticky="w")
        txt = tk.Text(frm, width=34, height=3, font=("Segoe UI", 11))
        txt.grid(row=1, column=0, columnspan=2, pady=4)
        txt.focus_set()
        fonts = dz.system_fonts()
        names = list(fonts)
        pref = next((n for n in ("arialbd", "Arial Bold", "arial", "DejaVuSans-Bold", "DejaVuSans") if n in fonts),
                    names[0] if names else "")
        ttk.Label(frm, text="Font").grid(row=2, column=0, sticky="w")
        fv = tk.StringVar(value=pref)
        ttk.Combobox(frm, textvariable=fv, values=names, width=28).grid(row=2, column=1, sticky="we", pady=2)
        ttk.Label(frm, text="Letter height (mm)").grid(row=3, column=0, sticky="w")
        hv = tk.StringVar(value="12")
        ttk.Spinbox(frm, textvariable=hv, from_=5, to=150, increment=1, width=8).grid(row=3, column=1, sticky="w")
        ttk.Label(frm, text="Tip: letters under about 6 mm tall are hard to stitch as fills.",
                  foreground="#666").grid(row=4, column=0, columnspan=2, sticky="w", pady=(4, 0))

        def ok():
            text = txt.get("1.0", "end").rstrip("\n")
            if not text.strip():
                d.destroy()
                return
            try:
                h = float(hv.get())
            except ValueError:
                h = 12
            self.root.config(cursor="watch")
            self.root.update()
            o = dz.text_object(text, fonts.get(fv.get()), h, origin=(x, y), color=self.current_color)
            self.root.config(cursor="")
            d.destroy()
            self.add_object(o)
            self.tool.set("select")
            self.set_tool("select")

        b = ttk.Frame(frm)
        b.grid(row=5, column=0, columnspan=2, sticky="e", pady=(10, 0))
        ttk.Button(b, text="Add", command=ok).pack(side="left", padx=4)
        ttk.Button(b, text="Cancel", command=d.destroy).pack(side="left")

    def import_image(self):
        path = filedialog.askopenfilename(title="Import image", filetypes=[
            ("Images", "*.png *.jpg *.jpeg *.bmp *.gif *.tif *.tiff *.webp"), ("All files", "*.*")])
        if not path:
            return
        d = tk.Toplevel(self.root)
        d.title("Auto-digitize Image")
        d.transient(self.root)
        d.grab_set()
        frm = ttk.Frame(d, padding=12)
        frm.pack()
        ttk.Label(frm, text=os.path.basename(path), style="Head.TLabel").grid(row=0, column=0, columnspan=2, sticky="w")
        wv = tk.StringVar(value=str(round(self.design.hoop_w * 0.8)))
        cv = tk.StringVar(value="4")
        bg = tk.BooleanVar(value=True)
        ttk.Label(frm, text="Design width (mm)").grid(row=1, column=0, sticky="w", pady=2)
        ttk.Spinbox(frm, textvariable=wv, from_=10, to=400, increment=5, width=8).grid(row=1, column=1, sticky="w")
        ttk.Label(frm, text="Thread colours").grid(row=2, column=0, sticky="w", pady=2)
        ttk.Spinbox(frm, textvariable=cv, from_=1, to=12, increment=1, width=8).grid(row=2, column=1, sticky="w")
        ttk.Checkbutton(frm, text="Remove background", variable=bg).grid(row=3, column=0, columnspan=2, sticky="w")
        ttk.Label(frm, text="Works best with logos and clip-art that have\nflat colours and a plain background.",
                  foreground="#666").grid(row=4, column=0, columnspan=2, sticky="w", pady=(6, 0))

        def ok():
            try:
                w, n = float(wv.get()), int(cv.get())
            except ValueError:
                return
            d.destroy()
            self.root.config(cursor="watch")
            self.root.update()
            try:
                objs = dz.digitize_image(path, w, n, bg.get(), origin=(self.design.hoop_w * 0.1, self.design.hoop_h * 0.1))
            except Exception as ex:
                self.root.config(cursor="")
                messagebox.showerror(APP_NAME, f"Could not digitize this image:\n{ex}")
                return
            self.snapshot()
            self.design.objects.extend(objs)
            self.selected = objs[0]
            self.refresh_all()
            self.root.config(cursor="")

        b = ttk.Frame(frm)
        b.grid(row=5, column=0, columnspan=2, sticky="e", pady=(10, 0))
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
        Simulator(self.root, self.design, runs)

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
        try:
            self.root.config(cursor="watch")
            self.root.update()
            self.design.export(path)
        except Exception as ex:
            messagebox.showerror(APP_NAME, f"Export failed:\n{ex}")
            return
        finally:
            self.root.config(cursor="")
        s = self.design.stats()
        warn = ""
        if s["width"] > self.design.hoop_w or s["height"] > self.design.hoop_h:
            warn = "\n\n⚠ The design is larger than the selected hoop."
        messagebox.showinfo(APP_NAME, f"Exported {os.path.basename(path)}\n\n{s['stitches']:,} stitches, "
                                      f"{s['colors']} colours, {s['width']:.1f} × {s['height']:.1f} mm{warn}")

    def quit(self):
        if self.confirm_discard():
            self.root.destroy()


class Simulator(tk.Toplevel):
    """Animated stitch-out preview."""

    def __init__(self, master, design: dz.Design, runs):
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
        self.canvas = tk.Canvas(self, bg="#fbfaf6", highlightthickness=0)
        self.canvas.pack(fill="both", expand=True)
        pts = [(s[2], s[3]) for s in self.seq]
        xs, ys = [p[0] for p in pts], [p[1] for p in pts]
        self.bounds = (min(xs), min(ys), max(xs), max(ys))
        self.thread_w = 1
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
        self.thread_w = max(1, round(0.4 * s))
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
    root.geometry("1280x800")
    root.minsize(900, 600)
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
