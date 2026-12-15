"""
Modern-looking building blocks for the Tkinter interface: colour themes,
rounded button images, line icons drawn on canvases, icon buttons, tool
tiles, a colour swatch row and a scrollable side panel.

Everything is drawn with Tk and Pillow only, so the packaged .exe needs
nothing extra.
"""
from __future__ import annotations

import base64
import io
import math
import sys
import tkinter as tk
from tkinter import font as tkfont
from tkinter import ttk

from PIL import Image, ImageDraw

THEMES = {
    "light": dict(
        bg="#ffffff", fg="#1f2328", muted="#6b7280", field="#ffffff", fieldfg="#111827",
        select="#e0e7ff", selectfg="#1e1b4b", border="#e7e8ec", strong="#d3d6dc",
        button="#f2f3f5", buttonhover="#e7e9ed", buttonpress="#dadde3",
        canvas="#eceef2", shadow="#bfc4cc", hoopline="#a3a9b3", ruler="#6b7280",
        accent="#4f46e5", accenthover="#4338ca", accentfg="#ffffff", accentsoft="#eef0ff",
        handle="#ffffff", tilehover="#f2f3f5"),
    "dark": dict(
        bg="#1f2023", fg="#e6e7ea", muted="#9ca3af", field="#2a2c31", fieldfg="#e6e7ea",
        select="#3b3f8f", selectfg="#ffffff", border="#2e3035", strong="#40444b",
        button="#2c2e33", buttonhover="#363940", buttonpress="#41454d",
        canvas="#141518", shadow="#050506", hoopline="#555a63", ruler="#9ca3af",
        accent="#818cf8", accenthover="#6366f1", accentfg="#ffffff", accentsoft="#2b2d4a",
        handle="#ffffff", tilehover="#2c2e33"),
}
# filled buttons use a slightly deeper accent so white text stays readable in dark mode
ACCENT_BUTTON = {"light": ("#4f46e5", "#4338ca", "#3730a3"), "dark": ("#5b5ff0", "#6c70f5", "#4b4fd8")}


def blend(c1: str, c2: str, t: float) -> str:
    """Mix two #rrggbb colours: t=0 gives c1, t=1 gives c2."""
    a = [int(c1[i:i + 2], 16) for i in (1, 3, 5)]
    b = [int(c2[i:i + 2], 16) for i in (1, 3, 5)]
    return "#" + "".join(f"{round(x + (y - x) * t):02x}" for x, y in zip(a, b))


def luminance(c: str) -> float:
    r, g, b = (int(c[i:i + 2], 16) / 255 for i in (1, 3, 5))
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


# ---------------------------------------------------------------------------- fonts
def pick_font_family(root: tk.Misc) -> str:
    families = set(tkfont.families(root))
    for name in ("Segoe UI Variable Text", "Segoe UI", "SF Pro Text", "Helvetica Neue", "Inter", "Cantarell",
                 "Ubuntu", "Noto Sans", "DejaVu Sans"):
        if name in families:
            return name
    return tkfont.nametofont("TkDefaultFont", root).actual("family")


def setup_fonts(root: tk.Misc) -> dict:
    """Use one clean UI font everywhere. Returns the font tuples used by the app."""
    fam = pick_font_family(root)
    size = 10 if sys.platform.startswith("win") else 10
    for name in ("TkDefaultFont", "TkTextFont", "TkMenuFont", "TkHeadingFont", "TkCaptionFont",
                 "TkSmallCaptionFont", "TkIconFont", "TkTooltipFont"):
        try:
            tkfont.nametofont(name, root).configure(family=fam, size=size)
        except tk.TclError:
            pass
    return {"family": fam, "body": (fam, size), "small": (fam, size - 1), "tiny": (fam, size - 2),
            "head": (fam, size - 1, "bold"), "title": (fam, size + 1, "bold"), "mono": (fam, size - 1)}


# ---------------------------------------------------------------------------- images
def photo_from_pil(img: Image.Image) -> tk.PhotoImage:
    """PNG keeps transparency (Tk 8.6 reads PNG natively, no PIL.ImageTk needed)."""
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return tk.PhotoImage(data=base64.b64encode(buf.getvalue()).decode("ascii"), format="png")


def rounded_image(w: int, h: int, r: int, fill: str, outline: str | None = None, ss: int = 4) -> tk.PhotoImage:
    """An anti-aliased rounded rectangle with transparent corners."""
    big = Image.new("RGBA", (w * ss, h * ss), (0, 0, 0, 0))
    d = ImageDraw.Draw(big)
    d.rounded_rectangle((0, 0, w * ss - 1, h * ss - 1), radius=r * ss, fill=fill,
                        outline=outline, width=ss if outline else 0)
    return photo_from_pil(big.resize((w, h), Image.LANCZOS))


def check_image(d: int, on: bool, P: dict, ss: int = 4) -> tk.PhotoImage:
    """A rounded tick box: an outline when off, an accent square with a white tick when on."""
    big = Image.new("RGBA", (d * ss, d * ss), (0, 0, 0, 0))
    dr = ImageDraw.Draw(big)
    box = (ss, ss, d * ss - ss - 1, d * ss - ss - 1)
    if on:
        dr.rounded_rectangle(box, radius=4 * ss, fill=P["accent"])
        dr.line([(d * ss * .28, d * ss * .52), (d * ss * .44, d * ss * .68), (d * ss * .74, d * ss * .34)],
                fill="#ffffff", width=int(2.2 * ss), joint="curve")
    else:
        dr.rounded_rectangle(box, radius=4 * ss, fill=P["field"], outline=P["strong"], width=int(1.5 * ss))
    return photo_from_pil(big.resize((d, d), Image.LANCZOS))


def radio_image(d: int, on: bool, P: dict, ss: int = 4) -> tk.PhotoImage:
    big = Image.new("RGBA", (d * ss, d * ss), (0, 0, 0, 0))
    dr = ImageDraw.Draw(big)
    box = (ss, ss, d * ss - ss - 1, d * ss - ss - 1)
    if on:
        dr.ellipse(box, fill=P["accent"])
        m = d * ss * .32
        dr.ellipse((m, m, d * ss - m, d * ss - m), fill="#ffffff")
    else:
        dr.ellipse(box, fill=P["field"], outline=P["strong"], width=int(1.5 * ss))
    return photo_from_pil(big.resize((d, d), Image.LANCZOS))


def circle_image(d: int, fill: str, outline: str | None = None, ss: int = 4) -> tk.PhotoImage:
    big = Image.new("RGBA", (d * ss, d * ss), (0, 0, 0, 0))
    ImageDraw.Draw(big).ellipse((ss, ss, d * ss - ss - 1, d * ss - ss - 1), fill=fill, outline=outline,
                                width=2 * ss if outline else 0)
    return photo_from_pil(big.resize((d, d), Image.LANCZOS))


def rounded_rect(canvas: tk.Canvas, x0, y0, x1, y1, r, **kw):
    """A rounded rectangle on a canvas (smoothed polygon)."""
    r = max(0, min(r, (x1 - x0) / 2, (y1 - y0) / 2))
    pts = [x0 + r, y0, x1 - r, y0, x1, y0, x1, y0 + r, x1, y1 - r, x1, y1, x1 - r, y1, x0 + r, y1,
           x0, y1, x0, y1 - r, x0, y0 + r, x0, y0]
    return canvas.create_polygon(pts, smooth=True, splinesteps=12, **kw)


# ---------------------------------------------------------------------------- icons
def _star(cx, cy, r, n=5, inner=0.45):
    pts = []
    for i in range(n * 2):
        a = -math.pi / 2 + i * math.pi / n
        rr = r if i % 2 == 0 else r * inner
        pts += [cx + rr * math.cos(a), cy + rr * math.sin(a)]
    return pts


def _heart(cx, cy, r):
    pts = []
    for i in range(40):
        t = 2 * math.pi * i / 40
        x = 16 * math.sin(t) ** 3
        y = -(13 * math.cos(t) - 5 * math.cos(2 * t) - 2 * math.cos(3 * t) - math.cos(4 * t))
        pts += [cx + x * r / 17, cy + y * r / 17 + r * 0.05]
    return pts


def draw_icon(c: tk.Canvas, name: str, cx: float, cy: float, s: float, color: str, bg: str = "") -> None:
    """Simple line icons, drawn centred on (cx, cy) in a box s pixels wide."""
    h = s / 2
    lw = max(1.5, s / 12)
    L = dict(fill=color, width=lw, capstyle="round", joinstyle="round")
    x0, y0, x1, y1 = cx - h, cy - h, cx + h, cy + h
    if name == "new":
        f = s * 0.28
        c.create_line(cx + h * 0.55 - f, y0 + s * 0.08, cx - h * 0.55, y0 + s * 0.08, cx - h * 0.55, y1 - s * 0.08,
                      cx + h * 0.55, y1 - s * 0.08, cx + h * 0.55, y0 + s * 0.08 + f, cx + h * 0.55 - f,
                      y0 + s * 0.08, cx + h * 0.55 - f, y0 + s * 0.08 + f, cx + h * 0.55, y0 + s * 0.08 + f, **L)
    elif name == "open":
        c.create_line(x0 + s * .06, y0 + s * .22, x0 + s * .38, y0 + s * .22, x0 + s * .48, y0 + s * .32,
                      x1 - s * .1, y0 + s * .32, x1 - s * .1, y1 - s * .16, x0 + s * .06, y1 - s * .16,
                      x0 + s * .06, y0 + s * .22, **L)
        c.create_line(x0 + s * .06, y0 + s * .44, x1 - s * .1, y0 + s * .44, **L)
    elif name == "save":
        c.create_line(x0 + s * .12, y0 + s * .12, x1 - s * .26, y0 + s * .12, x1 - s * .12, y0 + s * .26,
                      x1 - s * .12, y1 - s * .12, x0 + s * .12, y1 - s * .12, x0 + s * .12, y0 + s * .12, **L)
        c.create_line(x0 + s * .3, y0 + s * .12, x0 + s * .3, y0 + s * .34, x1 - s * .36, y0 + s * .34,
                      x1 - s * .36, y0 + s * .12, **L)
        c.create_line(x0 + s * .3, y1 - s * .12, x0 + s * .3, y1 - s * .38, x1 - s * .3, y1 - s * .38,
                      x1 - s * .3, y1 - s * .12, **L)
    elif name in ("undo", "redo"):
        k = 1 if name == "undo" else -1
        # arc from one side over the top, then down to a tail
        arc = []
        for i in range(13):
            a = math.pi * i / 12
            arc += [cx - k * math.cos(a) * h * 0.55, cy + s * 0.1 - math.sin(a) * h * 0.55]
        c.create_line(*arc, cx + k * h * 0.55, cy + s * 0.32, smooth=True, **L)
        ax, ay = cx - k * h * 0.55, cy + s * 0.1
        c.create_line(ax - k * s * .14, ay - s * .12, ax, ay, ax + k * s * .16, ay - s * .1, **L)
    elif name in ("zoom_in", "zoom_out"):
        r = s * 0.27
        ox, oy = cx - s * .07, cy - s * .07
        c.create_oval(ox - r, oy - r, ox + r, oy + r, outline=color, width=lw)
        c.create_line(ox + r * .72, oy + r * .72, x1 - s * .1, y1 - s * .1, **L)
        c.create_line(ox - r * .5, oy, ox + r * .5, oy, **L)
        if name == "zoom_in":
            c.create_line(ox, oy - r * .5, ox, oy + r * .5, **L)
    elif name == "fit":
        a, b = s * .14, s * .3
        for sx, sy in ((x0 + a, y0 + a), (x1 - a, y0 + a), (x1 - a, y1 - a), (x0 + a, y1 - a)):
            dx = b if sx < cx else -b
            dy = b if sy < cy else -b
            c.create_line(sx + dx, sy, sx, sy, sx, sy + dy, **L)
    elif name in ("image", "trace"):
        c.create_line(x0 + s * .1, y0 + s * .18, x1 - s * .1, y0 + s * .18, x1 - s * .1, y1 - s * .18,
                      x0 + s * .1, y1 - s * .18, x0 + s * .1, y0 + s * .18, dash=(3, 2) if name == "trace" else None,
                      **L)
        c.create_line(x0 + s * .2, y1 - s * .26, cx - s * .05, cy - s * .02, cx + s * .1, cy + s * .12,
                      cx + s * .2, cy + s * .03, x1 - s * .2, y1 - s * .26, **L)
        c.create_oval(cx + s * .1, y0 + s * .28, cx + s * .24, y0 + s * .42, outline=color, width=lw)
    elif name == "play":
        c.create_polygon(cx - s * .2, cy - s * .28, cx + s * .28, cy, cx - s * .2, cy + s * .28, fill=color,
                         outline=color, width=lw, joinstyle="round")
    elif name == "export":
        c.create_line(cx, y0 + s * .1, cx, cy + s * .14, **L)
        c.create_line(cx - s * .2, cy - s * .06, cx, cy + s * .14, cx + s * .2, cy - s * .06, **L)
        c.create_line(x0 + s * .12, cy + s * .14, x0 + s * .12, y1 - s * .12, x1 - s * .12, y1 - s * .12,
                      x1 - s * .12, cy + s * .14, **L)
    elif name == "moon":
        r = s * .36
        c.create_oval(cx - r, cy - r, cx + r, cy + r, fill=color, outline="")
        c.create_oval(cx - r + s * .2, cy - r - s * .08, cx + r + s * .2, cy + r - s * .08, fill=bg, outline="")
    elif name == "sun":
        r = s * .17
        c.create_oval(cx - r, cy - r, cx + r, cy + r, outline=color, width=lw)
        for i in range(8):
            a = i * math.pi / 4
            c.create_line(cx + math.cos(a) * s * .3, cy + math.sin(a) * s * .3, cx + math.cos(a) * s * .42,
                          cy + math.sin(a) * s * .42, **L)
    elif name == "ruler":
        c.create_line(x0 + s * .08, cy - s * .16, x1 - s * .08, cy - s * .16, x1 - s * .08, cy + s * .16,
                      x0 + s * .08, cy + s * .16, x0 + s * .08, cy - s * .16, **L)
        for i in range(1, 6):
            x = x0 + s * .08 + i * (s * .84) / 6
            c.create_line(x, cy - s * .16, x, cy - s * (.02 if i % 2 else -.04), **L)
    elif name == "select":
        c.create_polygon(cx - s * .2, cy - s * .36, cx - s * .2, cy + s * .26, cx - s * .04, cy + s * .1,
                         cx + s * .08, cy + s * .36, cx + s * .17, cy + s * .32, cx + s * .05, cy + s * .06,
                         cx + s * .26, cy + s * .06, fill=color, outline=color, width=1, joinstyle="round")
    elif name == "run":
        pts = []
        for i in range(25):
            t = i / 24
            pts += [x0 + s * .08 + t * s * .84, cy + math.sin(t * math.pi * 2) * s * .22]
        c.create_line(*pts, smooth=True, dash=(4, 3), **L)
    elif name == "satin":
        pts = []
        n = 9
        for i in range(n):
            x = x0 + s * .14 + i * (s * .72) / (n - 1)
            pts += [x, cy - s * .22 if i % 2 == 0 else cy + s * .22]
        c.create_line(*pts, fill=color, width=max(1.2, lw * .8), joinstyle="miter")
    elif name == "fill":
        a = s * .3
        rounded_rect(c, cx - a, cy - a, cx + a, cy + a, s * .08, outline=color, fill="", width=lw)
        for k in range(-2, 3):
            off = k * a * 0.5
            xa, ya = cx - a + max(0, off), cy + a - max(0, -off)
            xb, yb = cx + a - max(0, -off), cy - a + max(0, off)
            c.create_line(xa + 2, ya - 2, xb - 2, yb + 2, fill=color, width=1)
    elif name == "rect":
        rounded_rect(c, cx - s * .34, cy - s * .24, cx + s * .34, cy + s * .24, s * .06, outline=color, fill="",
                     width=lw)
    elif name == "ellipse":
        c.create_oval(cx - s * .34, cy - s * .25, cx + s * .34, cy + s * .25, outline=color, width=lw)
    elif name == "star":
        c.create_polygon(*_star(cx, cy + s * .03, s * .38), outline=color, fill="", width=lw, joinstyle="round")
    elif name == "heart":
        c.create_polygon(*_heart(cx, cy, s * .36), outline=color, fill="", width=lw, smooth=True,
                         joinstyle="round")
    elif name == "text":
        c.create_text(cx, cy, text="T", fill=color, font=("Georgia", max(8, int(s * .62)), "bold"))


# ---------------------------------------------------------------------------- widgets
class IconButton(tk.Canvas):
    """A flat icon button that shows a rounded highlight when hovered or pressed."""

    def __init__(self, master, icon: str, command, tip: str = "", size: int = 34, app=None, text: str = ""):
        self.app, self.icon, self.command, self.tip, self.text = app, icon, command, tip, text
        self.size = size
        tw = 0
        if text:
            tw = tkfont.Font(font=app.fonts["body"]).measure(text) + 10
        self.w = size + tw
        super().__init__(master, width=self.w, height=size, highlightthickness=0, bd=0, cursor="hand2")
        self.hover = self.down = False
        self.checked = False
        self.bind("<Enter>", self._enter)
        self.bind("<Leave>", self._leave)
        self.bind("<ButtonPress-1>", lambda e: self._press(True))
        self.bind("<ButtonRelease-1>", self._release)
        self.paint()

    def _enter(self, _):
        self.hover = True
        self.paint()
        if self.app and self.tip:
            self.app.hint.set(self.tip)

    def _leave(self, _):
        self.hover = self.down = False
        self.paint()
        if self.app:
            self.app.restore_hint()

    def _press(self, v):
        self.down = v
        self.paint()

    def _release(self, e):
        inside = 0 <= e.x < self.w and 0 <= e.y < self.size
        self.down = False
        self.paint()
        if inside and self.command:
            self.command()

    def paint(self):
        P = self.app.P
        bg = P["bg"]
        self.delete("all")
        self.configure(bg=bg)
        if self.down or self.hover or self.checked:
            col = P["buttonpress"] if self.down else (P["accentsoft"] if self.checked and not self.hover
                                                      else P["buttonhover"])
            rounded_rect(self, 1, 1, self.w - 1, self.size - 1, 8, fill=col, outline="")
        fg = P["accent"] if self.checked else P["fg"]
        icon = self.icon() if callable(self.icon) else self.icon
        draw_icon(self, icon, self.size / 2, self.size / 2, self.size * 0.56, fg,
                  bg=P["buttonhover"] if self.hover else (P["accentsoft"] if self.checked else bg))
        if self.text:
            self.create_text(self.size - 2, self.size / 2, text=self.text, anchor="w", fill=fg,
                             font=self.app.fonts["body"])


class ToolTile(tk.Canvas):
    """A tool button: icon over a short label; the active tool is a filled accent tile."""

    def __init__(self, master, app, key: str, label: str, short: str, w: int = 66, h: int = 52):
        super().__init__(master, width=w, height=h, highlightthickness=0, bd=0, cursor="hand2")
        self.app, self.key, self.label, self.short, self.w, self.h = app, key, label, short, w, h
        self.hover = False
        self.bind("<Enter>", lambda e: self._hover(True))
        self.bind("<Leave>", lambda e: self._hover(False))
        self.bind("<Button-1>", lambda e: app.set_tool(key))
        self.paint()

    def _hover(self, v):
        self.hover = v
        self.paint()
        if v:
            k = f"  ({self.short})" if self.short else ""
            self.app.hint.set(f"{self.label} tool{k}")
        else:
            self.app.restore_hint()

    def paint(self):
        P = self.app.P
        active = self.app.tool.get() == self.key
        self.delete("all")
        self.configure(bg=P["bg"])
        if active:
            rounded_rect(self, 1, 1, self.w - 1, self.h - 1, 10, fill=P["accentsoft"], outline=P["accent"],
                         width=1.5)
        elif self.hover:
            rounded_rect(self, 1, 1, self.w - 1, self.h - 1, 10, fill=P["tilehover"], outline="")
        fg = P["accent"] if active else P["fg"]
        draw_icon(self, self.key, self.w / 2, 19, 22, fg, bg=P["accentsoft"] if active else P["bg"])
        self.create_text(self.w / 2, self.h - 11, text=self.label, fill=fg if active else P["muted"],
                         font=self.app.fonts["tiny"])


class SwatchRow(tk.Canvas):
    """Round thread-colour swatches; the current colour gets a ring."""

    def __init__(self, master, app, colors, per_row: int = 7, d: int = 20, gap: int = 6, command=None):
        self.app, self.colors, self.per_row, self.d, self.gap = app, list(colors), per_row, d, gap
        self.command = command
        rows = (len(colors) + per_row - 1) // per_row
        step = d + gap
        super().__init__(master, width=per_row * step + 2, height=rows * step + 2, highlightthickness=0, bd=0,
                         cursor="hand2")
        self.current = None
        self.bind("<Button-1>", self._click)
        self.paint()

    def _pos(self, i):
        step = self.d + self.gap
        return 2 + (i % self.per_row) * step + self.d / 2, 2 + (i // self.per_row) * step + self.d / 2

    def _click(self, e):
        for i, c in enumerate(self.colors):
            x, y = self._pos(i)
            if math.hypot(e.x - x, e.y - y) <= self.d / 2 + 2:
                if self.command:
                    self.command(c)
                return

    def paint(self, current: str | None = None):
        if current is not None:
            self.current = current
        P = self.app.P
        self.delete("all")
        self.configure(bg=P["bg"])
        r = self.d / 2 - 2
        for i, c in enumerate(self.colors):
            x, y = self._pos(i)
            if self.current and c.lower() == self.current.lower():
                self.create_oval(x - r - 3, y - r - 3, x + r + 3, y + r + 3, outline=P["accent"], width=2)
            ring = P["strong"] if abs(luminance(c) - luminance(P["bg"])) < 0.12 else c
            self.create_oval(x - r, y - r, x + r, y + r, fill=c, outline=ring)


class Swatch(tk.Canvas):
    """A single rounded colour chip."""

    def __init__(self, master, app, color: str, w: int = 34, h: int = 22, command=None):
        super().__init__(master, width=w, height=h, highlightthickness=0, bd=0,
                         cursor="hand2" if command else "")
        self.app, self.color, self.w, self.h = app, color, w, h
        if command:
            self.bind("<Button-1>", lambda e: command())
        self.paint()

    def set(self, color: str):
        self.color = color
        self.paint()

    # Tk-style config(bg=...) used by older code paths
    def config(self, **kw):
        if "bg" in kw:
            self.set(kw.pop("bg"))
        if kw:
            super().config(**kw)

    configure = config

    def paint(self):
        P = self.app.P
        self.delete("all")
        super().configure(bg=P["bg"])
        rounded_rect(self, 1, 1, self.w - 1, self.h - 1, 6, fill=self.color, outline=P["strong"])


class ScrollPanel(ttk.Frame):
    """A frame whose content (self.body) scrolls when it is taller than the window."""

    def __init__(self, master, app, width: int, **kw):
        super().__init__(master, **kw)
        self.app = app
        self.canvas = tk.Canvas(self, highlightthickness=0, bd=0, width=width)
        self.sb = ttk.Scrollbar(self, orient="vertical", command=self.canvas.yview, style="Slim.Vertical.TScrollbar")
        self.canvas.configure(yscrollcommand=self.sb.set)
        self.canvas.pack(side="left", fill="both", expand=True)
        self.body = ttk.Frame(self.canvas)
        self._win = self.canvas.create_window(0, 0, window=self.body, anchor="nw")
        self.body.bind("<Configure>", self.fit)
        self.canvas.bind("<Configure>", lambda e: (self.canvas.itemconfigure(self._win, width=e.width), self.fit()))
        self.bind("<Enter>", self._bind_wheel)
        self.bind("<Leave>", self._unbind_wheel)

    def fit(self, _=None):
        b = self.body
        self.canvas.configure(scrollregion=(0, 0, b.winfo_reqwidth(), b.winfo_reqheight()))
        if b.winfo_reqheight() > self.canvas.winfo_height() + 2:
            if not self.sb.winfo_ismapped():
                self.sb.pack(side="right", fill="y")
        elif self.sb.winfo_ismapped():
            self.sb.pack_forget()
            self.canvas.yview_moveto(0)

    def _wheel(self, e):
        if self.sb.winfo_ismapped():
            step = -1 if (getattr(e, "num", 0) == 4 or getattr(e, "delta", 0) > 0) else 1
            self.canvas.yview_scroll(step * 2, "units")

    def _bind_wheel(self, _):
        r = self.app.root
        r.bind_all("<MouseWheel>", self._wheel)
        r.bind_all("<Button-4>", self._wheel)
        r.bind_all("<Button-5>", self._wheel)

    def _unbind_wheel(self, _):
        r = self.app.root
        for ev in ("<MouseWheel>", "<Button-4>", "<Button-5>"):
            r.unbind_all(ev)

    def recolor(self, bg: str):
        self.canvas.configure(bg=bg)


# ---------------------------------------------------------------------------- ttk theme
_IMAGES: dict = {}


def style_ttk(root: tk.Misc, style: ttk.Style, P: dict, dark: bool, fonts: dict) -> None:
    """Flat, rounded ttk styling built on the 'clam' theme."""
    st = style
    st.theme_use("clam")
    key = "dark" if dark else "light"
    acc, acc_h, acc_p = ACCENT_BUTTON[key]
    if key not in _IMAGES:
        imgs = {
            "btn": rounded_image(24, 24, 7, P["button"]),
            "btn_h": rounded_image(24, 24, 7, P["buttonhover"]),
            "btn_p": rounded_image(24, 24, 7, P["buttonpress"]),
            "btn_d": rounded_image(24, 24, 7, blend(P["button"], P["bg"], 0.5)),
            "acc": rounded_image(24, 24, 7, acc),
            "acc_h": rounded_image(24, 24, 7, acc_h),
            "acc_p": rounded_image(24, 24, 7, acc_p),
            "knob": circle_image(16, P["bg"] if not dark else "#e6e7ea", acc),
            "knob_h": circle_image(16, P["accentsoft"] if not dark else "#ffffff", acc_h),
            "chk": check_image(18, False, P), "chk_on": check_image(18, True, P),
            "rad": radio_image(18, False, P), "rad_on": radio_image(18, True, P),
        }
        _IMAGES[key] = imgs
        st.element_create(f"{key}.btn", "image", imgs["btn"], ("disabled", imgs["btn_d"]),
                          ("pressed", imgs["btn_p"]), ("active", imgs["btn_h"]), border=8, padding=0,
                          sticky="nsew")
        st.element_create(f"{key}.acc", "image", imgs["acc"], ("disabled", imgs["btn_d"]),
                          ("pressed", imgs["acc_p"]), ("active", imgs["acc_h"]), border=8, padding=0,
                          sticky="nsew")
        st.element_create(f"{key}.chk", "image", imgs["chk"], ("selected", imgs["chk_on"]), sticky="")
        st.element_create(f"{key}.rad", "image", imgs["rad"], ("selected", imgs["rad_on"]), sticky="")
        st.element_create(f"{key}.slider", "image", imgs["knob"], ("pressed", imgs["knob_h"]),
                          ("active", imgs["knob_h"]), sticky="")
    body = fonts["body"]
    st.configure(".", background=P["bg"], foreground=P["fg"], fieldbackground=P["field"], font=body,
                 bordercolor=P["strong"], darkcolor=P["bg"], lightcolor=P["bg"], troughcolor=P["border"],
                 selectbackground=P["select"], selectforeground=P["selectfg"], insertcolor=P["fg"],
                 arrowcolor=P["muted"], focuscolor=P["accent"], relief="flat")
    st.map(".", background=[("disabled", P["bg"])], foreground=[("disabled", P["muted"])])

    for name, el in (("TButton", f"{key}.btn"), ("Accent.TButton", f"{key}.acc")):
        st.layout(name, [(el, {"sticky": "nsew", "children": [
            ("Button.padding", {"sticky": "nsew", "children": [("Button.label", {"sticky": "nsew"})]})]})])
    st.configure("TButton", padding=(12, 5), foreground=P["fg"], anchor="center", background=P["bg"])
    st.map("TButton", foreground=[("disabled", P["muted"])], background=[("active", P["bg"])])
    st.configure("Accent.TButton", padding=(16, 6), foreground="#ffffff", font=(fonts["family"], body[1], "bold"))
    st.map("Accent.TButton", foreground=[("disabled", P["muted"])])
    st.configure("Small.TButton", padding=(9, 3), font=fonts["small"])

    for w in ("TEntry", "TSpinbox", "TCombobox"):
        st.configure(w, fieldbackground=P["field"], foreground=P["fieldfg"], background=P["bg"],
                     bordercolor=P["strong"], lightcolor=P["field"], darkcolor=P["field"], arrowcolor=P["muted"],
                     insertcolor=P["fg"], padding=(6, 3), arrowsize=12)
        st.map(w, bordercolor=[("focus", P["accent"])], lightcolor=[("focus", P["accent"])],
               darkcolor=[("focus", P["accent"])], arrowcolor=[("active", P["fg"])],
               background=[("active", P["bg"]), ("pressed", P["bg"])])
    st.map("TCombobox", fieldbackground=[("readonly", P["field"])], foreground=[("readonly", P["fieldfg"])],
           selectbackground=[("readonly", P["field"])], selectforeground=[("readonly", P["fieldfg"])])

    for w, el in (("TCheckbutton", "chk"), ("TRadiobutton", "rad")):
        base = w[1:]
        st.layout(w, [(f"{base}.padding", {"sticky": "nswe", "children": [
            (f"{key}.{el}", {"side": "left", "sticky": ""}),
            (f"{base}.label", {"side": "left", "sticky": "nswe"})]})])
        st.configure(w, background=P["bg"], foreground=P["fg"], indicatorbackground=P["field"],
                     indicatorforeground=P["accentfg"], upperbordercolor=P["strong"], lowerbordercolor=P["strong"],
                     indicatormargin=(0, 0, 6, 0), padding=(0, 2, 6, 2), focuscolor=P["bg"])
        st.map(w, background=[("active", P["bg"])],
               indicatorbackground=[("selected", P["accent"]), ("pressed", P["select"])],
               indicatorforeground=[("selected", "#ffffff")],
               upperbordercolor=[("selected", P["accent"])], lowerbordercolor=[("selected", P["accent"])])

    # slim scrollbars without arrow buttons
    for orient, side in (("Vertical", "ns"), ("Horizontal", "ew")):
        st.layout(f"Slim.{orient}.TScrollbar", [(f"{orient}.Scrollbar.trough", {"sticky": side, "children": [
            (f"{orient}.Scrollbar.thumb", {"expand": "1", "sticky": "nswe"})]})])
        st.layout(f"{orient}.TScrollbar", st.layout(f"Slim.{orient}.TScrollbar"))
    st.configure("TScrollbar", troughcolor=P["bg"], background=P["strong"], bordercolor=P["bg"],
                 lightcolor=P["strong"], darkcolor=P["strong"], arrowsize=9, gripcount=0, relief="flat")
    st.map("TScrollbar", background=[("active", P["muted"]), ("pressed", P["muted"])],
           lightcolor=[("active", P["muted"])], darkcolor=[("active", P["muted"])])
    for name in ("Slim.Vertical.TScrollbar", "Slim.Horizontal.TScrollbar"):
        st.configure(name, troughcolor=P["bg"], background=P["strong"], bordercolor=P["bg"],
                     lightcolor=P["strong"], darkcolor=P["strong"], arrowsize=9, gripcount=0)
        st.map(name, background=[("active", P["muted"])])

    # sliders: thin track, round knob
    st.layout("Horizontal.TScale", [("Horizontal.Scale.trough", {"sticky": "ew", "children": [
        (f"{key}.slider", {"side": "left", "sticky": ""})]})])
    st.configure("Horizontal.TScale", troughcolor=P["strong"], background=P["bg"], bordercolor=P["bg"],
                 lightcolor=P["strong"], darkcolor=P["strong"], troughrelief="flat", borderwidth=0,
                 sliderlength=16, groovewidth=4)

    st.configure("TSeparator", background=P["border"])
    st.configure("TLabelframe", background=P["bg"], bordercolor=P["border"])
    st.configure("TLabelframe.Label", background=P["bg"], foreground=P["fg"])
    st.configure("TFrame", background=P["bg"])
    st.configure("Canvas.TFrame", background=P["canvas"])
    st.configure("TLabel", background=P["bg"], foreground=P["fg"])
    st.configure("Head.TLabel", font=fonts["head"], foreground=P["muted"])
    st.configure("Title.TLabel", font=fonts["title"], foreground=P["fg"])
    st.configure("Muted.TLabel", foreground=P["muted"], font=fonts["small"])
    st.configure("Accent.TLabel", foreground=P["accent"], font=(fonts["family"], body[1], "bold"))
    st.configure("Status.TLabel", foreground=P["muted"], font=fonts["small"])
    st.configure("Chip.TLabel", foreground=P["accent"], background=P["accentsoft"], font=fonts["small"],
                 padding=(6, 1))
