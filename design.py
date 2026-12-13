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
    repeats: int = 1               # 1 = single run, 3 = bean stitch
    closed: bool = False           # closed running-stitch outline
    # maskfill
    mask: Optional[Image.Image] = None
    origin: Point = (0.0, 0.0)
    res: float = 0.1               # mm per mask pixel
    # raw (imported) stitches
    raw_blocks: List[List[Point]] = field(default_factory=list)
    visible: bool = True
    id: str = field(default_factory=lambda: uuid.uuid4().hex[:8])

    # ---------------------------------------------------------------- stitches
    def blocks(self) -> List[List[Point]]:
        if self.kind == "run":
            return se.running_stitch(self.points, self.stitch_len, self.repeats, self.closed)
        if self.kind == "satin":
            return se.satin_column(self.points, self.width, self.density, self.underlay)
        if self.kind == "fill":
            return se.fill_polygons([self.points] + self.holes, self.density, self.stitch_len,
                                    self.angle, self.underlay)
        if self.kind == "maskfill" and self.mask is not None:
            return se.fill_mask(self.mask, self.origin, self.res, self.density, self.stitch_len,
                                self.angle, self.underlay)
        if self.kind == "raw":
            return [list(b) for b in self.raw_blocks]
        return []

    # ---------------------------------------------------------------- geometry
    def bbox(self) -> Tuple[float, float, float, float]:
        if self.kind == "maskfill" and self.mask is not None:
            w, h = self.mask.size
            return (self.origin[0], self.origin[1], self.origin[0] + w * self.res, self.origin[1] + h * self.res)
        pts = list(self.points) + [p for h in self.holes for p in h] + [p for b in self.raw_blocks for p in b]
        if not pts:
            return (0, 0, 0, 0)
        xs, ys = [p[0] for p in pts], [p[1] for p in pts]
        return (min(xs), min(ys), max(xs), max(ys))

    def move(self, dx: float, dy: float) -> None:
        self.points = [(x + dx, y + dy) for x, y in self.points]
        self.holes = [[(x + dx, y + dy) for x, y in h] for h in self.holes]
        self.raw_blocks = [[(x + dx, y + dy) for x, y in b] for b in self.raw_blocks]
        self.origin = (self.origin[0] + dx, self.origin[1] + dy)

    def scale(self, factor: float) -> None:
        x0, y0, x1, y1 = self.bbox()
        cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
        f = lambda p: (cx + (p[0] - cx) * factor, cy + (p[1] - cy) * factor)
        self.points = [f(p) for p in self.points]
        self.holes = [[f(p) for p in h] for h in self.holes]
        self.raw_blocks = [[f(p) for p in b] for b in self.raw_blocks]
        if self.kind == "satin":
            self.width *= factor
        if self.kind == "maskfill":
            self.origin = f(self.origin)
            self.res *= factor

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

    def label(self) -> str:
        return self.name or KIND_LABELS.get(self.kind, self.kind)

    # ---------------------------------------------------------------- (de)serialise
    def to_dict(self) -> dict:
        d = {k: getattr(self, k) for k in ("kind", "color", "name", "points", "holes", "stitch_len", "density",
                                           "width", "angle", "underlay", "repeats", "closed", "origin", "res",
                                           "raw_blocks", "visible", "id")}
        if self.mask is not None:
            buf = io.BytesIO()
            self.mask.convert("1").save(buf, format="PNG")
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
        if png:
            o.mask = Image.open(io.BytesIO(base64.b64decode(png))).convert("L")
        return o


@dataclass
class Design:
    objects: List[EmbObject] = field(default_factory=list)
    hoop_w: float = 100.0
    hoop_h: float = 100.0
    lock: bool = True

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
                "lock": self.lock, "objects": [o.to_dict() for o in self.objects]}
        with open(path, "w", encoding="utf-8") as f:
            json.dump(data, f)

    @classmethod
    def load(cls, path: str) -> "Design":
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
        d = cls(hoop_w=data["hoop"][0], hoop_h=data["hoop"][1], lock=data.get("lock", True))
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
                   origin: Point = (10.0, 10.0), min_area_mm2: float = 2.0,
                   res: float = 0.1) -> List[EmbObject]:
    """Reduce an image to a few thread colours and make one fill object per colour."""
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
    q = img.quantize(colors=max(1, n_colors + (1 if remove_bg else 0)), method=Image.Quantize.MEDIANCUT,
                     dither=Image.Dither.NONE)
    idx = np.asarray(q)
    pal = q.getpalette()
    labels = np.unique(idx)
    bg_label = None
    if remove_bg:
        border = np.concatenate([idx[0], idx[-1], idx[:, 0], idx[:, -1]])
        bg_label = int(np.bincount(border).argmax())
    objs = []
    min_px = min_area_mm2 / (res * res)
    # sew the largest areas first (usually the background shapes)
    for lab in sorted(labels, key=lambda l: -(idx == l).sum()):
        if lab == bg_label:
            continue
        m = idx == lab
        if alpha is not None:
            m &= alpha > 127
        if m.sum() < min_px:
            continue
        m = _clean_mask(m)
        r, g, b = pal[3 * lab:3 * lab + 3]
        mask = Image.fromarray((m * 255).astype(np.uint8), "L")
        objs.append(EmbObject(kind="maskfill", color=f"#{r:02x}{g:02x}{b:02x}", mask=mask, origin=origin,
                              res=res, stitch_len=3.0, density=0.4, angle=45.0,
                              name=f"Image colour #{r:02x}{g:02x}{b:02x}"))
    if not objs:
        raise ValueError("No areas found. Try more colours or turn off background removal.")
    return objs


def _clean_mask(m: np.ndarray) -> np.ndarray:
    """Remove single-pixel speckles with a small opening (erode then dilate)."""
    from PIL import ImageFilter
    im = Image.fromarray((m * 255).astype(np.uint8), "L")
    im = im.filter(ImageFilter.MinFilter(3)).filter(ImageFilter.MaxFilter(3))
    return np.asarray(im) > 127


# ---------------------------------------------------------------------------
# text
# ---------------------------------------------------------------------------
def system_fonts() -> Dict[str, str]:
    """Map of font display name -> file path for TrueType fonts on this machine."""
    dirs = []
    if sys.platform.startswith("win"):
        dirs += [os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "Fonts"),
                 os.path.join(os.environ.get("LOCALAPPDATA", ""), "Microsoft", "Windows", "Fonts")]
    elif sys.platform == "darwin":
        dirs += ["/Library/Fonts", "/System/Library/Fonts", os.path.expanduser("~/Library/Fonts")]
    else:
        dirs += ["/usr/share/fonts", "/usr/local/share/fonts", os.path.expanduser("~/.fonts")]
    fonts = {}
    for d in dirs:
        if not os.path.isdir(d):
            continue
        for root, _, files in os.walk(d):
            for fn in files:
                if fn.lower().endswith((".ttf", ".otf")):
                    fonts[os.path.splitext(fn)[0]] = os.path.join(root, fn)
    return dict(sorted(fonts.items(), key=lambda kv: kv[0].lower()))


def text_object(text: str, font_path: Optional[str], height_mm: float, origin: Point = (10.0, 10.0),
                color: str = "#000000", res: float = 0.05) -> EmbObject:
    """Render text into a fill object. height_mm is the capital-letter height."""
    px = max(8, int(round(height_mm / res / 0.72)))  # cap height is roughly 72 % of the em size
    try:
        font = ImageFont.truetype(font_path, px) if font_path else ImageFont.load_default(size=px)
    except Exception:
        font = ImageFont.load_default(size=px)
    lines = text.split("\n")
    dummy = ImageDraw.Draw(Image.new("L", (1, 1)))
    box = dummy.multiline_textbbox((0, 0), text, font=font, spacing=px // 5)
    w, h = box[2] - box[0] + 4, box[3] - box[1] + 4
    img = Image.new("L", (w, h), 0)
    ImageDraw.Draw(img).multiline_text((2 - box[0], 2 - box[1]), text, fill=255, font=font, spacing=px // 5)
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
