"""
Design model for Embroidery Studio: objects, project files, digitizing of
images and text, and export to machine embroidery formats.
"""
from __future__ import annotations

import base64
import io
import json
import math
import os
import sys
import uuid
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple

import numpy as np
from PIL import Image, ImageDraw, ImageFont

import stitch_engine as se

Point = Tuple[float, float]

# Machine formats pyembroidery can write, as (label, extension).
EXPORT_FORMATS = [
    ("Brother PES", "pes"),
    ("Tajima DST", "dst"),
    ("Janome JEF", "jef"),
    ("Melco EXP", "exp"),
    ("Husqvarna/Viking VP3", "vp3"),
    ("Pfaff PEC", "pec"),
    ("Singer XXX", "xxx"),
    ("Barudan U01", "u01"),
    ("CSV stitch list", "csv"),
    ("SVG image", "svg"),
]
IMPORT_EXTENSIONS = ["pes", "dst", "jef", "exp", "vp3", "pec", "xxx", "vip", "hus", "sew", "u01", "csd", "10o", "100"]

DEFAULT_PALETTE = [
    "#000000", "#ffffff", "#c8102e", "#ff6f00", "#ffd100", "#2e7d32", "#00a3e0",
    "#0033a0", "#6a1b9a", "#e91e63", "#795548", "#9e9e9e", "#b8860b", "#00695c",
]

KIND_LABELS = {
    "run": "Running stitch",
    "satin": "Satin column",
    "fill": "Fill",
    "maskfill": "Fill (image/text)",
    "raw": "Imported stitches",
}


def binary_mask(img: Image.Image) -> Image.Image:
    """Hard-edged 0/255 'L' mask (soft anti-aliased edges become in or out)."""
    return img.convert("L").point(lambda v: 255 if v > 127 else 0)


# Line stitch styles for running-stitch objects: key -> (name, default settings)
LINE_STYLES = {
    "run": ("Running", {}),
    "triple": ("Triple (3 passes)", {}),
    "bold": ("Bold (5 passes)", {}),
    "satin": ("Satin line", {"line_width": 2.0}),
    "zigzag": ("Zigzag", {"line_width": 3.0, "spacing": 1.5}),
    "estitch": ("E-stitch (blanket)", {"line_width": 3.0, "spacing": 3.0}),
    "cross": ("Cross", {"line_width": 3.0, "spacing": 3.0}),
    "vstitch": ("V-stitch", {"line_width": 3.0, "spacing": 3.0}),
}


@dataclass
class EmbObject:
    kind: str                      # run | satin | fill | maskfill | raw
    color: str = "#000000"
    name: str = ""
    points: List[Point] = field(default_factory=list)       # run/satin path or fill outline
    holes: List[List[Point]] = field(default_factory=list)  # extra polygons for fill (even-odd)
    stitch_len: float = 2.5
    density: float = 0.4           # row spacing (fill) / zig-zag spacing (satin), mm
    width: float = 3.0             # satin width, mm
    angle: float = 0.0             # fill angle, degrees
    underlay: bool = True
    repeats: int = 1               # passes per stitch: 1 = thin, 3 = medium bean, 5 = bold bean
    line_width: float = 0.0        # width of satin and decorative line styles (mm)
    line_style: str = ""           # key of LINE_STYLES; "" = older file, derived from repeats/line_width
    spacing: float = 3.0           # distance between zigzag / E / cross / V repeats (mm)
    split: bool = True             # split satin stitches longer than split_len
    split_len: float = 7.0
    closed: bool = False           # closed running-stitch outline
    smooth: bool = False           # smooth curve through the points (run, satin, fill)
    corners: List[int] = field(default_factory=list)  # point indices kept as sharp corners
    # maskfill
    mask: Optional[Image.Image] = None
    origin: Point = (0.0, 0.0)
    res: float = 0.1               # mm per mask pixel
    start: Optional[Point] = None  # where the needle arrives from (keeps travel short)
    # raw (imported) stitches
    raw_blocks: List[List[Point]] = field(default_factory=list)
    visible: bool = True
    id: str = field(default_factory=lambda: uuid.uuid4().hex[:8])

    # ---------------------------------------------------------------- stitches
    def style(self) -> str:
        """Line style key for running-stitch objects (older files had only repeats/line_width)."""
        if self.line_style in LINE_STYLES:
            return self.line_style
        if self.line_width > 0:
            return "satin"
        return {3: "triple", 5: "bold"}.get(self.repeats, "run")

    def set_style(self, key: str) -> None:
        if key not in LINE_STYLES:
            return
        old = self.style()
        self.line_style = key
        self.repeats = {"triple": 3, "bold": 5}.get(key, 1)
        defaults = LINE_STYLES[key][1]
        # switching between styles keeps widths you chose, otherwise use the style's defaults
        if "line_width" in defaults and (self.line_width <= 0 or old in ("run", "triple", "bold")):
            self.line_width = defaults["line_width"]
        if "spacing" in defaults and (old != key):
            self.spacing = defaults["spacing"]

    def _split(self) -> float:
        return self.split_len if self.split else 0.0

    def path_points(self) -> List[Point]:
        """The outline as it is stitched: the points, or the smooth curve through them."""
        if self.smooth and self.kind in ("run", "satin", "fill") and len(self.points) >= 3:
            closed = self.kind == "fill" or (self.kind == "run" and self.closed)
            return se.smooth_path(self.points, closed, self.corners)
        return list(self.points)

    def blocks(self) -> List[List[Point]]:
        if self.kind == "run":
            style = self.style()
            if style in ("run", "triple", "bold") or len(self.points) < 2:
                return se.running_stitch(self.points, self.stitch_len, {"triple": 3, "bold": 5}.get(style, 1),
                                         self.closed, smooth=self.smooth, corners=self.corners)
            path = self.path_points()
            if self.closed and len(path) > 2:
                path = path + [path[0]]
            w = self.line_width if self.line_width > 0 else LINE_STYLES[style][1].get("line_width", 3.0)
            if style == "satin":
                return se.satin_column(path, w, self.density, underlay=w >= 1.5, split_len=self._split())
            if style == "zigzag":
                return se.zigzag_line(path, w, self.spacing)
            if style == "estitch":
                return se.e_stitch(path, w, self.spacing, self.stitch_len)
            if style == "cross":
                return se.cross_line(path, w, self.spacing)
            return se.v_line(path, w, self.spacing, self.stitch_len)
        if self.kind == "satin":
            return se.satin_column(self.path_points(), self.width, self.density, self.underlay,
                                   split_len=self._split())
        if self.kind == "fill":
            return se.fill_polygons([self.path_points()] + self.holes, self.density, self.stitch_len,
                                    self.angle, self.underlay)
        if self.kind == "maskfill" and self.mask is not None:
            return se.fill_mask(self.mask, self.origin, self.res, self.density, self.stitch_len,
                                self.angle, self.underlay, start=self.start)
        if self.kind == "raw":
            return [list(b) for b in self.raw_blocks]
        return []

    # ---------------------------------------------------------------- geometry
    def bbox(self) -> Tuple[float, float, float, float]:
        if self.kind == "maskfill" and self.mask is not None:
            w, h = self.mask.size
            return (self.origin[0], self.origin[1], self.origin[0] + w * self.res, self.origin[1] + h * self.res)
        pts = self.path_points() + [p for h in self.holes for p in h] + [p for b in self.raw_blocks for p in b]
        if not pts:
            return (0, 0, 0, 0)
        xs, ys = [p[0] for p in pts], [p[1] for p in pts]
        return (min(xs), min(ys), max(xs), max(ys))

    def move(self, dx: float, dy: float) -> None:
        self.points = [(x + dx, y + dy) for x, y in self.points]
        self.holes = [[(x + dx, y + dy) for x, y in h] for h in self.holes]
        self.raw_blocks = [[(x + dx, y + dy) for x, y in b] for b in self.raw_blocks]
        self.origin = (self.origin[0] + dx, self.origin[1] + dy)
        if self.start is not None:
            self.start = (self.start[0] + dx, self.start[1] + dy)

    def scale(self, factor: float) -> None:
        x0, y0, x1, y1 = self.bbox()
        cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
        f = lambda p: (cx + (p[0] - cx) * factor, cy + (p[1] - cy) * factor)
        self.points = [f(p) for p in self.points]
        self.holes = [[f(p) for p in h] for h in self.holes]
        self.raw_blocks = [[f(p) for p in b] for b in self.raw_blocks]
        if self.kind == "satin":
            self.width *= factor
        if self.kind == "run" and self.line_width > 0:
            self.line_width *= factor
        if self.kind == "run" and self.style() in ("zigzag", "estitch", "cross", "vstitch"):
            self.spacing *= factor
        if self.kind == "maskfill":
            self.origin = f(self.origin)
            self.res *= factor
        if self.start is not None:
            self.start = f(self.start)

    def scale_xy(self, sx: float, sy: float, anchor: Optional[Point] = None) -> None:
        """Resize by sx across and sy down, keeping anchor (default: the centre) in place.

        Widths that run across the stitching (satin width, line width, spacing)
        follow the average of the two factors."""
        x0, y0, x1, y1 = self.bbox()
        ax, ay = anchor if anchor is not None else ((x0 + x1) / 2, (y0 + y1) / 2)
        f = lambda p: (ax + (p[0] - ax) * sx, ay + (p[1] - ay) * sy)
        mean = math.sqrt(abs(sx * sy))
        self.points = [f(p) for p in self.points]
        self.holes = [[f(p) for p in h] for h in self.holes]
        self.raw_blocks = [[f(p) for p in b] for b in self.raw_blocks]
        if self.kind == "satin":
            self.width *= mean
        if self.kind == "run" and self.line_width > 0:
            self.line_width *= mean
        if self.kind == "run" and self.style() in ("zigzag", "estitch", "cross", "vstitch"):
            self.spacing *= mean
        if self.kind == "maskfill" and self.mask is not None:
            w, h = self.mask.size
            new_res = self.res * mean
            if abs(sx - sy) > 1e-6:          # stretched: resample the mask to the new shape
                nw = max(1, round(w * self.res * sx / new_res))
                nh = max(1, round(h * self.res * sy / new_res))
                self.mask = binary_mask(self.mask.convert("L").resize((nw, nh), Image.BILINEAR))
            self.res = new_res
            self.origin = f(self.origin)
        if self.start is not None:
            self.start = f(self.start)

    def rotate(self, degrees: float) -> None:
        x0, y0, x1, y1 = self.bbox()
        c = ((x0 + x1) / 2, (y0 + y1) / 2)
        self.points = se._rotate(self.points, degrees, c)
        self.holes = [se._rotate(h, degrees, c) for h in self.holes]
        self.raw_blocks = [se._rotate(b, degrees, c) for b in self.raw_blocks]
        if self.kind == "fill":
            self.angle = (self.angle + degrees) % 180
        if self.kind == "maskfill" and self.mask is not None:
            w, h = self.mask.size
            self.mask = self.mask.convert("L").rotate(-degrees, resample=Image.NEAREST, expand=True)
            nw, nh = self.mask.size
            self.origin = (c[0] - nw * self.res / 2, c[1] - nh * self.res / 2)
            self.angle = (self.angle + degrees) % 180
        self.start = None

    def label(self) -> str:
        return self.name or KIND_LABELS.get(self.kind, self.kind)

    # ---------------------------------------------------------------- (de)serialise
    def to_dict(self) -> dict:
        d = {k: getattr(self, k) for k in ("kind", "color", "name", "points", "holes", "stitch_len", "density",
                                           "width", "angle", "underlay", "repeats", "line_width", "line_style", "spacing", "split",
                                           "split_len", "closed", "smooth", "corners", "origin", "res",
                                           "raw_blocks", "visible", "id", "start")}
        if self.mask is not None:
            buf = io.BytesIO()
            binary_mask(self.mask).convert("1", dither=Image.Dither.NONE).save(buf, format="PNG")
            d["mask_png"] = base64.b64encode(buf.getvalue()).decode("ascii")
        return d

    @classmethod
    def from_dict(cls, d: dict) -> "EmbObject":
        d = dict(d)
        png = d.pop("mask_png", None)
        o = cls(**{k: v for k, v in d.items() if k in cls.__dataclass_fields__})
        o.points = [tuple(p) for p in o.points]
        o.holes = [[tuple(p) for p in h] for h in o.holes]
        o.raw_blocks = [[tuple(p) for p in b] for b in o.raw_blocks]
        o.origin = tuple(o.origin)
        if o.start is not None:
            o.start = tuple(o.start)
        if png:
            o.mask = Image.open(io.BytesIO(base64.b64decode(png))).convert("L")
        return o


@dataclass
class Background:
    """A picture shown behind the design for tracing. Never stitched or exported."""
    image: Image.Image
    x: float = 0.0                 # top-left corner, mm
    y: float = 0.0
    width: float = 80.0            # mm; height follows the picture's proportions
    transparency: float = 50.0     # 0 = solid picture, 100 = invisible
    visible: bool = True
    locked: bool = True

    MAX_SIDE = 2400                # keeps project files and redraws reasonable

    @property
    def height(self) -> float:
        return self.width * self.image.height / max(1, self.image.width)

    @classmethod
    def from_file(cls, path: str, hoop_w: float, hoop_h: float) -> "Background":
        img = Image.open(path)
        img.load()
        img = img.convert("RGBA")
        if max(img.size) > cls.MAX_SIDE:
            img.thumbnail((cls.MAX_SIDE, cls.MAX_SIDE), Image.LANCZOS)
        # fit inside 90 % of the hoop, centred
        w = min(hoop_w * 0.9, hoop_h * 0.9 * img.width / max(1, img.height))
        bg = cls(image=img, width=w)
        bg.x, bg.y = (hoop_w - w) / 2, (hoop_h - bg.height) / 2
        return bg

    def to_dict(self) -> dict:
        buf = io.BytesIO()
        self.image.save(buf, format="PNG", optimize=True)
        return {"png": base64.b64encode(buf.getvalue()).decode("ascii"), "x": self.x, "y": self.y,
                "width": self.width, "transparency": self.transparency, "visible": self.visible,
                "locked": self.locked}

    @classmethod
    def from_dict(cls, d: dict) -> "Background":
        img = Image.open(io.BytesIO(base64.b64decode(d["png"]))).convert("RGBA")
        return cls(image=img, x=d.get("x", 0), y=d.get("y", 0), width=d.get("width", 80),
                   transparency=d.get("transparency", 50), visible=d.get("visible", True),
                   locked=d.get("locked", True))


DEFAULT_FABRIC = "#fbfaf6"


@dataclass
class Design:
    objects: List[EmbObject] = field(default_factory=list)
    hoop_w: float = 100.0
    hoop_h: float = 100.0
    lock: bool = True
    fabric: str = DEFAULT_FABRIC
    background: Optional[Background] = None

    # ---------------------------------------------------------------- stitch plan
    def color_runs(self) -> List[Tuple[str, list]]:
        """[(colour, commands)], merging consecutive objects of the same colour."""
        runs: List[Tuple[str, list]] = []
        for o in self.objects:
            if not o.visible:
                continue
            blocks = [b for b in o.blocks() if b]
            if not blocks:
                continue
            if runs and runs[-1][0].lower() == o.color.lower():
                runs[-1][1].extend(blocks)
            else:
                runs.append((o.color, list(blocks)))
        out = []
        for color, blocks in runs:
            cmds = se.blocks_to_commands(blocks)
            if self.lock:
                cmds = se.lock_stitches(cmds)
            out.append((color, cmds))
        return out

    def fit_to(self, max_w: float, max_h: float) -> float:
        """Shrink every visible object together so the stitched design fits max_w x max_h mm.

        Returns the scale factor used (1.0 when the design already fits)."""
        st = self.stats()
        if not st["stitches"] or (st["width"] <= max_w and st["height"] <= max_h):
            return 1.0
        factor = 1.0
        for _ in range(4):  # satin/fill widths do not scale exactly with outlines: repeat until it fits
            st = self.stats()
            if st["width"] <= max_w and st["height"] <= max_h:
                break
            f = min(max_w / max(st["width"], 1e-6), max_h / max(st["height"], 1e-6)) * 0.995
            pts = [(k[1], k[2]) for _, c in self.color_runs() for k in c]
            cx = (min(p[0] for p in pts) + max(p[0] for p in pts)) / 2
            cy = (min(p[1] for p in pts) + max(p[1] for p in pts)) / 2
            for o in self.objects:
                if not o.visible:
                    continue
                x0, y0, x1, y1 = o.bbox()
                ox, oy = (x0 + x1) / 2, (y0 + y1) / 2
                o.scale(f)
                o.move((cx - ox) * (1 - f), (cy - oy) * (1 - f))
            factor *= f
        return factor

    def stats(self) -> Dict[str, float]:
        runs = self.color_runs()
        stitches = sum(1 for _, c in runs for k in c if k[0] == "stitch")
        trims = sum(1 for _, c in runs for k in c if k[0] == "trim") + len(runs)
        pts = [(k[1], k[2]) for _, c in runs for k in c]
        if pts:
            xs, ys = [p[0] for p in pts], [p[1] for p in pts]
            w, h = max(xs) - min(xs), max(ys) - min(ys)
        else:
            w = h = 0.0
        # rough sew-time estimate: 700 stitches/min plus 10 s per trim / colour change
        minutes = stitches / 700.0 + trims * 10 / 60.0
        return {"stitches": stitches, "colors": len(runs), "trims": trims, "width": w, "height": h,
                "minutes": minutes}

    # ---------------------------------------------------------------- project files
    def save(self, path: str) -> None:
        data = {"app": "EmbroideryStudio", "version": 1, "hoop": [self.hoop_w, self.hoop_h],
                "lock": self.lock, "fabric": self.fabric,
                "background": self.background.to_dict() if self.background else None,
                "objects": [o.to_dict() for o in self.objects]}
        with open(path, "w", encoding="utf-8") as f:
            json.dump(data, f)

    @classmethod
    def load(cls, path: str) -> "Design":
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
        d = cls(hoop_w=data["hoop"][0], hoop_h=data["hoop"][1], lock=data.get("lock", True),
                fabric=data.get("fabric", DEFAULT_FABRIC))
        if data.get("background"):
            d.background = Background.from_dict(data["background"])
        d.objects = [EmbObject.from_dict(o) for o in data["objects"]]
        return d

    # ---------------------------------------------------------------- machine files
    def to_pattern(self):
        import pyembroidery as pe
        runs = self.color_runs()
        pts = [(k[1], k[2]) for _, c in runs for k in c]
        if not pts:
            raise ValueError("The design has no stitches to export.")
        xs, ys = [p[0] for p in pts], [p[1] for p in pts]
        cx, cy = (min(xs) + max(xs)) / 2, (min(ys) + max(ys)) / 2  # centre the design on the hoop
        pat = pe.EmbPattern()
        for i, (color, cmds) in enumerate(runs):
            th = pe.EmbThread()
            th.set_color(int(color[1:3], 16), int(color[3:5], 16), int(color[5:7], 16))
            th.description = color
            pat.add_thread(th)
            if i > 0:
                pat.add_command(pe.COLOR_CHANGE)
            for cmd, x, y in cmds:
                X, Y = (x - cx) * 10.0, (y - cy) * 10.0  # pyembroidery units are 0.1 mm
                if cmd == "stitch":
                    pat.add_stitch_absolute(pe.STITCH, X, Y)
                elif cmd == "jump":
                    pat.add_stitch_absolute(pe.JUMP, X, Y)
                elif cmd == "trim":
                    pat.add_command(pe.TRIM)
        pat.add_command(pe.END)
        return pat

    def export(self, path: str) -> None:
        import pyembroidery as pe
        pat = self.to_pattern()
        # long stitches/jumps are split automatically to suit each machine format
        pe.write(pat, path, {"max_stitch": 121, "max_jump": 121, "full_jump": True})
        if path.lower().endswith((".pes", ".pec")):
            fix_pes_header(path, self.hoop_w, self.hoop_h)

    def check_export(self, path: str) -> dict:
        """Read an exported file back the way a machine would and report what it contains."""
        import pyembroidery as pe
        pat = pe.read(path)
        if pat is None or not pat.stitches:
            raise ValueError("The exported file could not be read back.")
        xs = [s[0] for s in pat.stitches if s[2] & 0xFF == pe.STITCH]
        ys = [s[1] for s in pat.stitches if s[2] & 0xFF == pe.STITCH]
        info = {"width": (max(xs) - min(xs)) / 10.0, "height": (max(ys) - min(ys)) / 10.0,
                "stitches": len(xs), "colors": pat.count_color_changes() + 1,
                "left": min(xs) / 10.0, "right": max(xs) / 10.0, "top": min(ys) / 10.0, "bottom": max(ys) / 10.0}
        if path.lower().endswith((".pes", ".pec")):
            pec = pec_extents(path)
            info.update(pec)
            if pec.get("pec_ok"):  # pyembroidery reads the start offset as a jump: use the machine's view
                info.update(width=pec["pec_width"], height=pec["pec_height"],
                            left=pec["pec_left"], top=pec["pec_top"],
                            right=pec["pec_left"] + pec["pec_width"], bottom=pec["pec_top"] + pec["pec_height"])
        return info


PES_SMALL_HOOP = (100.0, 100.0)  # 4x4 in field: Brother SE/PE/Innov-is small machines


def _pec_start(data: bytes):
    import struct
    if data[:4] == b"#PES":
        return struct.unpack_from("<I", data, 8)[0]
    if data[:8] == b"#PEC0001":
        return 8
    return None


def _pec_moves(data: bytes, i: int):
    """Decode PEC stitch data from byte i. Yields (dx, dy, is_jump); stops at the end marker."""
    while i < len(data):
        if data[i] == 0xFF:
            return
        if data[i] == 0xFE and i + 1 < len(data) and data[i + 1] == 0xB0:
            i += 3
            continue
        vals = []
        for _ in range(2):
            b = data[i]
            if b & 0x80:
                v = ((b & 0x0F) << 8) | data[i + 1]
                vals.append((v - 0x1000 if v > 0x7FF else v, b & 0x30))
                i += 2
            else:
                vals.append((b - 0x80 if b >= 0x40 else b, 0))
                i += 1
        yield vals[0][0], vals[1][0], bool(vals[0][1] or vals[1][1])
    raise ValueError("PEC stitch data has no end marker")


def fix_pes_header(path: str, hoop_w: float, hoop_h: float) -> None:
    """Make a pyembroidery .pes/.pec file match what Brother machines expect.

    1. Brother's PEC stitch block header has 4 more bytes than pyembroidery writes:
       the distance from the design's top-left corner to the starting point,
       stored as a long jump (0x9000 | value, high byte first).  Without them the
       machine takes the first stitch moves as that distance, so it draws the
       design shrunk and out of place and sews only part of it.
    2. pyembroidery marks every PES file as a 130 x 180 mm design with
       "scale to fit" on.  Designs that fit 100 x 100 mm are marked as 4x4
       designs (SE600/SE700, PE535 ...) and are never scaled.
    """
    import struct
    data = bytearray(open(path, "rb").read())
    pec = _pec_start(data)
    if pec is None:
        return
    blk = pec + 512
    if data[blk + 5:blk + 8] != b"\x31\xff\xf0":
        raise ValueError("Unexpected PEC layout")
    x = y = 0
    left = top = 0
    for dx, dy, _ in _pec_moves(data, blk + 16):
        x += dx
        y += dy
        left, top = min(left, x), min(top, y)
    offset = struct.pack(">HH", 0x9000 | (-left & 0x0FFF), 0x9000 | (-top & 0x0FFF))
    data[blk + 16:blk + 16] = offset
    length = int.from_bytes(data[blk + 2:blk + 5], "little") + 4  # graphics follow the stitch block
    data[blk + 2:blk + 5] = length.to_bytes(3, "little")
    if data[:8] == b"#PES0001":
        w, h = struct.unpack_from("<HH", data, blk + 8)  # design size in 0.1 mm
        small = w <= PES_SMALL_HOOP[0] * 10 and h <= PES_SMALL_HOOP[1] * 10
        struct.pack_into("<HH", data, 12, 0, 0 if small else 1)  # scale to fit off; hoop 0 = 100x100
    open(path, "wb").write(bytes(data))


def pec_extents(path: str) -> dict:
    """Decode the PEC stitch block (the part Brother machines actually sew) of a .pes/.pec file."""
    import struct
    data = open(path, "rb").read()
    pec = _pec_start(data)
    if pec is None:
        return {}
    blk = pec + 512
    hdr_w, hdr_h = struct.unpack_from("<HH", data, blk + 8)
    ox, oy = struct.unpack_from(">HH", data, blk + 16)
    if not (ox & 0xF000 == 0x9000 and oy & 0xF000 == 0x9000):
        return {"pec_ok": False, "pec_problem": "missing start offset"}
    # the machine starts at the design's top-left corner and moves by the offset
    x0, y0 = -(ox & 0x0FFF), -(oy & 0x0FFF)  # corner, relative to the starting point
    x = y = 0
    xs, ys = [], []
    try:
        for dx, dy, jump in _pec_moves(data, blk + 20):
            x += dx
            y += dy
            if not jump:
                xs.append(x)
                ys.append(y)
    except (ValueError, IndexError):
        return {"pec_ok": False, "pec_problem": "stitch data is cut short"}
    if not xs:
        return {"pec_ok": False, "pec_problem": "no stitches"}
    ok = min(xs) >= x0 - 1 and min(ys) >= y0 - 1  # nothing above or left of the corner
    return {"pec_ok": ok, "pec_stitches": len(xs), "pec_header_w": hdr_w / 10.0, "pec_header_h": hdr_h / 10.0,
            "pec_width": (max(xs) - min(xs)) / 10.0, "pec_height": (max(ys) - min(ys)) / 10.0,
            "pec_left": min(xs) / 10.0, "pec_top": min(ys) / 10.0}


# ---------------------------------------------------------------------------
# importing existing machine files
# ---------------------------------------------------------------------------
def import_embroidery(path: str) -> List[EmbObject]:
    """Read an existing embroidery file into one 'raw' object per colour."""
    import pyembroidery as pe
    pat = pe.read(path)
    if pat is None:
        raise ValueError("Could not read this embroidery file.")
    objs: List[EmbObject] = []
    for k, (stitches, thread) in enumerate(pat.get_as_colorblocks()):
        blocks, cur = [], []
        for x, y, cmd in stitches:
            cmd &= pe.COMMAND_MASK
            if cmd == pe.STITCH:
                cur.append((x / 10.0, y / 10.0))
            elif cmd in (pe.JUMP, pe.TRIM, pe.COLOR_CHANGE, pe.END):
                if len(cur) > 1:
                    blocks.append(cur)
                cur = []
                if cmd == pe.JUMP:
                    cur = []
        if len(cur) > 1:
            blocks.append(cur)
        if blocks:
            color = thread.hex_color() if thread is not None else DEFAULT_PALETTE[k % len(DEFAULT_PALETTE)]
            objs.append(EmbObject(kind="raw", color=color, raw_blocks=blocks,
                                  name=f"{os.path.basename(path)} #{k + 1}"))
    if not objs:
        raise ValueError("No stitches found in this file.")
    # shift so the design sits inside the positive quadrant
    x0 = min(o.bbox()[0] for o in objs)
    y0 = min(o.bbox()[1] for o in objs)
    for o in objs:
        o.move(10 - x0, 10 - y0)
    return objs


# ---------------------------------------------------------------------------
# auto-digitizing images
# ---------------------------------------------------------------------------
def digitize_image(path: str, width_mm: float, n_colors: int = 4, remove_bg: bool = True,
                   origin: Point = (10.0, 10.0), min_area_mm2: float = 3.0,
                   res: float = 0.1) -> List[EmbObject]:
    """Reduce an image to a few thread colours and make one fill object per colour.

    Specks and thin slivers (from JPEG noise and soft edges) are merged into the
    surrounding colour first: every tiny separate area would otherwise cost a
    trim and a jump on the machine.
    """
    img = Image.open(path)
    if img.mode in ("RGBA", "LA", "P"):
        img = img.convert("RGBA")
        bg = Image.new("RGBA", img.size, (255, 255, 255, 255))
        alpha = np.asarray(img)[:, :, 3]
        img = Image.alpha_composite(bg, img).convert("RGB")
    else:
        alpha = None
        img = img.convert("RGB")
    w_px = max(1, int(round(width_mm / res)))
    h_px = max(1, int(round(img.height * w_px / img.width)))
    img = img.resize((w_px, h_px), Image.LANCZOS)
    if alpha is not None:
        alpha = np.asarray(Image.fromarray(alpha).resize((w_px, h_px), Image.NEAREST))
    rgb = np.asarray(img, dtype=np.float32)
    opaque = (alpha > 127) if alpha is not None else np.ones(rgb.shape[:2], dtype=bool)
    centres = kmeans_colors(rgb[opaque], max(1, n_colors + (1 if remove_bg else 0)))
    idx = nearest_color_index(rgb, centres)
    pal = [int(round(v)) for c in centres for v in c]
    TRANSPARENT = 255
    if alpha is not None:
        idx[alpha <= 127] = TRANSPARENT
    idx = clean_label_image(idx, min_px=min_area_mm2 / (res * res), keep=TRANSPARENT)
    bg_labels = {TRANSPARENT}
    if remove_bg:
        border = np.concatenate([idx[0], idx[-1], idx[:, 0], idx[:, -1]])
        bg_labels.add(int(np.bincount(border).argmax()))
    labels = [int(l) for l in np.unique(idx) if int(l) not in bg_labels]
    objs = []
    cur = None
    # sew the largest areas first (usually the background shapes); each colour
    # starts where the previous one finished
    for lab in sorted(labels, key=lambda l: -(idx == l).sum()):
        m = idx == lab
        r, g, b = pal[3 * lab:3 * lab + 3]
        mask = Image.fromarray((m * 255).astype(np.uint8), "L")
        o = EmbObject(kind="maskfill", color=f"#{r:02x}{g:02x}{b:02x}", mask=mask, origin=origin,
                      res=res, stitch_len=3.0, density=0.4, angle=45.0, start=cur,
                      name=f"Image colour #{r:02x}{g:02x}{b:02x}")
        blocks = [bl for bl in o.blocks() if bl]
        if not blocks:
            continue
        cur = blocks[-1][-1]
        objs.append(o)
    if not objs:
        raise ValueError("No areas found. Try more colours or turn off background removal.")
    return objs


def kmeans_colors(pixels: np.ndarray, k: int, iters: int = 20, merge_dist: float = 40.0) -> np.ndarray:
    """Pick up to k distinct thread colours from an (N, 3) RGB array.

    k-means++ seeding finds small but distinct colours (thin black text on a
    big white area), and clusters closer than merge_dist are merged so JPEG
    noise never becomes an extra off-white thread.
    """
    rng = np.random.default_rng(7)
    px = pixels.reshape(-1, 3)
    if len(px) > 40000:
        px = px[rng.choice(len(px), 40000, replace=False)]
    if len(px) == 0:
        return np.zeros((1, 3), dtype=np.float32)
    centres = [px[rng.integers(len(px))]]
    for _ in range(1, k):
        d2 = np.min(((px[:, None, :] - np.array(centres)[None]) ** 2).sum(-1), axis=1)
        if d2.sum() <= 0:
            break
        centres.append(px[rng.choice(len(px), p=d2 / d2.sum())])
    c = np.array(centres, dtype=np.float32)
    for _ in range(iters):
        lab = np.argmin(((px[:, None, :] - c[None]) ** 2).sum(-1), axis=1)
        new = np.array([px[lab == j].mean(0) if np.any(lab == j) else c[j] for j in range(len(c))])
        if np.allclose(new, c, atol=0.5):
            c = new
            break
        c = new
    # merge near-duplicates (weighted by how many pixels each has)
    lab = np.argmin(((px[:, None, :] - c[None]) ** 2).sum(-1), axis=1)
    counts = np.bincount(lab, minlength=len(c)).astype(float)
    merged = True
    while merged and len(c) > 1:
        merged = False
        d = np.sqrt(((c[:, None] - c[None]) ** 2).sum(-1)) + np.eye(len(c)) * 1e9
        i, j = np.unravel_index(np.argmin(d), d.shape)
        if d[i, j] < merge_dist:
            w = counts[i] + counts[j]
            c[i] = (c[i] * counts[i] + c[j] * counts[j]) / max(w, 1)
            counts[i] = w
            c = np.delete(c, j, 0)
            counts = np.delete(counts, j)
            merged = True
    keep = counts > 0
    return c[keep]


def nearest_color_index(rgb: np.ndarray, centres: np.ndarray) -> np.ndarray:
    """Index of the nearest centre for every pixel of an (H, W, 3) image."""
    h, w, _ = rgb.shape
    flat = rgb.reshape(-1, 3)
    out = np.empty(len(flat), dtype=np.uint8)
    for s0 in range(0, len(flat), 200000):
        chunk = flat[s0:s0 + 200000]
        out[s0:s0 + 200000] = np.argmin(((chunk[:, None, :] - centres[None]) ** 2).sum(-1), axis=1)
    return out.reshape(h, w)


def clean_label_image(idx: np.ndarray, min_px: float, keep: Optional[int] = None) -> np.ndarray:
    """Merge specks and slivers of one colour into the colour around them."""
    from PIL import ImageFilter
    # 1. majority filter removes 1-2 pixel noise and thin anti-aliasing rings
    im = Image.fromarray(idx, "L")
    for _ in range(2):
        im = im.filter(ImageFilter.ModeFilter(5))
    out = np.asarray(im).copy()
    if keep is not None:
        out[idx == keep] = keep  # transparency is exact, never smoothed
    # 2. areas smaller than min_px take the most common colour bordering them
    for _ in range(3):
        changed = False
        for lab in np.unique(out):
            comps, n = se.label_components(out == lab)
            if n <= 0:
                continue
            sizes = np.bincount(comps.ravel())
            for c in np.flatnonzero(sizes[1:] < min_px) + 1:
                ys, xs = np.nonzero(comps == c)
                y0, y1 = max(0, ys.min() - 1), min(out.shape[0], ys.max() + 2)
                x0, x1 = max(0, xs.min() - 1), min(out.shape[1], xs.max() + 2)
                win = out[y0:y1, x0:x1]
                me = comps[y0:y1, x0:x1] == c
                ring = np.zeros_like(me)
                ring[1:, :] |= me[:-1, :]
                ring[:-1, :] |= me[1:, :]
                ring[:, 1:] |= me[:, :-1]
                ring[:, :-1] |= me[:, 1:]
                ring &= ~me
                neigh = win[ring]
                if neigh.size == 0:
                    continue
                win[me] = np.bincount(neigh).argmax()
                changed = True
        if not changed:
            break
    return out


# ---------------------------------------------------------------------------
# text
# ---------------------------------------------------------------------------
_FONT_CACHE: Optional[Dict[str, Tuple[str, int]]] = None
_REGULAR_STYLES = {"regular", "normal", "book", "roman", "plain", "standard"}


def _font_dirs() -> List[str]:
    if sys.platform.startswith("win"):
        return [os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "Fonts"),
                os.path.join(os.environ.get("LOCALAPPDATA", ""), "Microsoft", "Windows", "Fonts")]
    if sys.platform == "darwin":
        return ["/Library/Fonts", "/System/Library/Fonts", os.path.expanduser("~/Library/Fonts")]
    return ["/usr/share/fonts", "/usr/local/share/fonts", os.path.expanduser("~/.fonts"),
            os.path.expanduser("~/.local/share/fonts")]


def _registry_font_files() -> List[str]:
    """Font files Windows knows about, including ones installed outside the Fonts folders."""
    files: List[str] = []
    if not sys.platform.startswith("win"):
        return files
    try:
        import winreg
    except ImportError:
        return files
    key_path = r"SOFTWARE\Microsoft\Windows NT\CurrentVersion\Fonts"
    fonts_dir = _font_dirs()[0]
    for hive in (winreg.HKEY_LOCAL_MACHINE, winreg.HKEY_CURRENT_USER):
        try:
            with winreg.OpenKey(hive, key_path) as k:
                i = 0
                while True:
                    try:
                        _, val, _ = winreg.EnumValue(k, i)
                    except OSError:
                        break
                    i += 1
                    if isinstance(val, str):
                        files.append(val if os.path.isabs(val) else os.path.join(fonts_dir, val))
        except OSError:
            continue
    return files


FONT_EXTENSIONS = (".ttf", ".otf", ".ttc", ".otc")


def system_fonts(refresh: bool = False) -> Dict[str, Tuple[str, int]]:
    """Every installed font this app can stitch, as {"Family Style": (file, face index)}.

    Includes fonts installed for all users and just for the current user, and
    each face inside font collections (.ttc). Bitmap fonts (.fon) are skipped
    because they have no outlines to fill.
    """
    global _FONT_CACHE
    if _FONT_CACHE is not None and not refresh:
        return _FONT_CACHE
    files = set()
    for d in _font_dirs():
        if os.path.isdir(d):
            for root, _, names in os.walk(d):
                for fn in names:
                    if fn.lower().endswith(FONT_EXTENSIONS):
                        files.add(os.path.normcase(os.path.join(root, fn)))
    for f in _registry_font_files():
        if f.lower().endswith(FONT_EXTENSIONS) and os.path.exists(f):
            files.add(os.path.normcase(f))
    fonts: Dict[str, Tuple[str, int]] = {}
    for path in sorted(files):
        for index in range(64 if path.lower().endswith((".ttc", ".otc")) else 1):
            try:
                fam, style = ImageFont.truetype(path, 12, index=index).getname()
            except Exception:
                break
            if not fam:
                continue
            style = style or "Regular"
            name = fam if style.lower() in _REGULAR_STYLES else f"{fam} {style}"
            fonts.setdefault(name, (path, index))
    _FONT_CACHE = dict(sorted(fonts.items(), key=lambda kv: kv[0].lower()))
    return _FONT_CACHE


def load_font(font, px: int):
    """font: None, a file path, or a (path, face index) pair from system_fonts()."""
    try:
        if isinstance(font, (tuple, list)):
            return ImageFont.truetype(font[0], px, index=int(font[1]))
        if font:
            return ImageFont.truetype(font, px)
    except Exception:
        pass
    return ImageFont.load_default(size=px)


def text_object(text: str, font_spec, height_mm: float, origin: Point = (10.0, 10.0),
                color: str = "#000000", res: float = 0.05) -> EmbObject:
    """Render text into a fill object. height_mm is the capital-letter height.

    font_spec: None, a font file path, or a (path, face index) pair from system_fonts().
    """
    px = max(8, int(round(height_mm / res / 0.72)))  # cap height is roughly 72 % of the em size
    font = load_font(font_spec, px)
    lines = text.split("\n")
    dummy = ImageDraw.Draw(Image.new("L", (1, 1)))
    box = dummy.multiline_textbbox((0, 0), text, font=font, spacing=px // 5)
    w, h = box[2] - box[0] + 4, box[3] - box[1] + 4
    img = Image.new("L", (w, h), 0)
    ImageDraw.Draw(img).multiline_text((2 - box[0], 2 - box[1]), text, fill=255, font=font, spacing=px // 5)
    img = binary_mask(img)
    # thin strokes in small text are unstitchable; keep the full fill for them anyway
    return EmbObject(kind="maskfill", color=color, mask=img, origin=origin, res=res, stitch_len=2.5,
                     density=0.35, angle=45.0, underlay=height_mm >= 8,
                     name=f'Text "{lines[0][:20]}"')


def ellipse_points(cx: float, cy: float, rx: float, ry: float, n: int = 72) -> List[Point]:
    return [(cx + rx * math.cos(2 * math.pi * i / n), cy + ry * math.sin(2 * math.pi * i / n)) for i in range(n)]


def star_points(cx: float, cy: float, r: float, n: int = 5) -> List[Point]:
    pts = []
    for i in range(2 * n):
        rr = r if i % 2 == 0 else r * 0.45
        a = -math.pi / 2 + math.pi * i / n
        pts.append((cx + rr * math.cos(a), cy + rr * math.sin(a)))
    return pts


def heart_points(cx: float, cy: float, r: float, n: int = 80) -> List[Point]:
    pts = []
    for i in range(n):
        t = 2 * math.pi * i / n
        x = 16 * math.sin(t) ** 3
        y = -(13 * math.cos(t) - 5 * math.cos(2 * t) - 2 * math.cos(3 * t) - math.cos(4 * t))
        pts.append((cx + x * r / 16, cy + y * r / 16))
    return pts
