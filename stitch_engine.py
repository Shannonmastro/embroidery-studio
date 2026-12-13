"""
Stitch generation engine for Embroidery Studio.

All coordinates are in millimetres, with X to the right and Y down (screen
convention). Each generator returns a list of *blocks*; a block is a list of
(x, y) needle points sewn continuously. Moving between blocks is a "travel"
(a short run stitch, or a trim plus a jump when it is long).
"""
from __future__ import annotations

import math
from typing import Iterable, List, Sequence, Tuple

import numpy as np
from PIL import Image

Point = Tuple[float, float]
Block = List[Point]

# Gaps between blocks longer than this (mm) become trim + jump. Travel that
# stays inside a shape is joined earlier by connect_blocks().
JUMP_THRESHOLD = 1.0


# --------------------------------------------------------------------------
# geometry helpers
# --------------------------------------------------------------------------
def _dist(a: Point, b: Point) -> float:
    return math.hypot(b[0] - a[0], b[1] - a[1])


def _rotate(pts: Iterable[Point], angle_deg: float, origin: Point = (0.0, 0.0)) -> List[Point]:
    a = math.radians(angle_deg)
    c, s = math.cos(a), math.sin(a)
    ox, oy = origin
    return [(ox + (x - ox) * c - (y - oy) * s, oy + (x - ox) * s + (y - oy) * c) for x, y in pts]


def _subdivide(a: Point, b: Point, max_len: float) -> List[Point]:
    """Points from a (exclusive) to b (inclusive) no farther apart than max_len."""
    d = _dist(a, b)
    n = max(1, math.ceil(d / max_len - 1e-9))
    return [(a[0] + (b[0] - a[0]) * i / n, a[1] + (b[1] - a[1]) * i / n) for i in range(1, n + 1)]


def _resample(pts: Sequence[Point], spacing: float) -> List[Point]:
    """Evenly spaced points along a polyline (including both ends)."""
    if len(pts) < 2:
        return list(pts)
    seglens = [_dist(pts[i], pts[i + 1]) for i in range(len(pts) - 1)]
    total = sum(seglens)
    if total == 0:
        return [pts[0]]
    n = max(1, round(total / spacing))
    out, seg, seg_start = [], 0, 0.0
    for i in range(n + 1):
        t = total * i / n
        while seg < len(seglens) - 1 and t > seg_start + seglens[seg]:
            seg_start += seglens[seg]
            seg += 1
        L = seglens[seg] or 1e-9
        f = min(1.0, max(0.0, (t - seg_start) / L))
        a, b = pts[seg], pts[seg + 1]
        out.append((a[0] + (b[0] - a[0]) * f, a[1] + (b[1] - a[1]) * f))
    return out


def point_in_polygons(p: Point, polys) -> bool:
    """Even-odd test against several polygons (nested ones are holes)."""
    x, y = p
    inside = False
    for poly in polys:
        n = len(poly)
        for i in range(n):
            (x0, y0), (x1, y1) = poly[i], poly[(i + 1) % n]
            if (y0 > y) != (y1 > y) and x < x0 + (y - y0) * (x1 - x0) / (y1 - y0):
                inside = not inside
    return inside


def connect_blocks(blocks: List[Block], inside, run_len: float = 2.5, step: float = 0.25) -> List[Block]:
    """Join consecutive blocks with travel stitches when the straight path
    between them stays inside the shape, so travel is hidden under the fill.
    Blocks that cannot be joined that way stay separate (trim + jump later)."""
    out: List[Block] = []
    for b in blocks:
        if not b:
            continue
        if out:
            a, c = out[-1][-1], b[0]
            d = _dist(a, c)
            n = max(1, int(d / step))
            if d <= 0.6 or all(inside((a[0] + (c[0] - a[0]) * i / n, a[1] + (c[1] - a[1]) * i / n))
                               for i in range(1, n)):
                out[-1] = out[-1] + _subdivide(a, c, run_len)[:-1] + list(b)
                continue
        out.append(list(b))
    return out


def polygon_area(pts: Sequence[Point]) -> float:
    return 0.5 * abs(sum(pts[i][0] * pts[(i + 1) % len(pts)][1] - pts[(i + 1) % len(pts)][0] * pts[i][1]
                         for i in range(len(pts))))


# --------------------------------------------------------------------------
# running stitch
# --------------------------------------------------------------------------
def running_stitch(points: Sequence[Point], stitch_len: float = 2.5, repeats: int = 1,
                   closed: bool = False) -> List[Block]:
    """Running stitch along a polyline. repeats=3 gives a bean (triple) stitch."""
    pts = list(points) + ([points[0]] if closed and len(points) > 2 else [])
    if len(pts) < 2:
        return []
    path = [pts[0]]
    for i in range(len(pts) - 1):
        path += _subdivide(pts[i], pts[i + 1], stitch_len)
    if repeats >= 3:
        bean = [path[0]]
        for i in range(1, len(path)):
            bean += [path[i], path[i - 1], path[i]]
        path = bean
    return [path]


# --------------------------------------------------------------------------
# satin column
# --------------------------------------------------------------------------
def satin_column(points: Sequence[Point], width: float = 3.0, density: float = 0.4,
                 underlay: bool = True, pull_comp: float = 0.2) -> List[Block]:
    """Zig-zag satin column centred on a polyline."""
    if len(points) < 2:
        return []
    centre = _resample(points, density / 2.0)  # two needle drops per density step
    half = width / 2.0 + pull_comp / 2.0
    block: Block = []
    if underlay:
        # centre-walk underlay out to the end, satin comes back over it
        block += [centre[0]]
        for i in range(len(centre) - 1):
            block += _subdivide(centre[i], centre[i + 1], 2.0)
        centre = centre[::-1]
    for i, p in enumerate(centre):
        a = centre[max(0, i - 1)]
        b = centre[min(len(centre) - 1, i + 1)]
        dx, dy = b[0] - a[0], b[1] - a[1]
        L = math.hypot(dx, dy) or 1e-9
        nx, ny = -dy / L, dx / L
        side = 1 if i % 2 == 0 else -1
        block.append((p[0] + nx * half * side, p[1] + ny * half * side))
    return [block]


# --------------------------------------------------------------------------
# fill (tatami)
# --------------------------------------------------------------------------
def _rows_from_polygons(polys: Sequence[Sequence[Point]], spacing: float) -> List[Tuple[float, List[Tuple[float, float]]]]:
    """Horizontal scanline intersections, even-odd rule (inner polygons become holes)."""
    edges = []
    for poly in polys:
        n = len(poly)
        for i in range(n):
            (x0, y0), (x1, y1) = poly[i], poly[(i + 1) % n]
            if y0 != y1:
                edges.append((x0, y0, x1, y1))
    if not edges:
        return []
    ymin = min(min(e[1], e[3]) for e in edges)
    ymax = max(max(e[1], e[3]) for e in edges)
    rows = []
    y = ymin + spacing / 2.0
    while y < ymax:
        xs = []
        for x0, y0, x1, y1 in edges:
            if (y0 <= y < y1) or (y1 <= y < y0):
                xs.append(x0 + (y - y0) * (x1 - x0) / (y1 - y0))
        xs.sort()
        segs = [(xs[i], xs[i + 1]) for i in range(0, len(xs) - 1, 2) if xs[i + 1] - xs[i] > 0.05]
        if segs:
            rows.append((y, segs))
        y += spacing
    return rows


def _chain_rows(rows, stitch_len: float, min_seg: float = 0.3) -> List[Block]:
    """Join scanline segments into back-and-forth sections with tatami offsets."""
    rows = [(y, [s for s in segs if s[1] - s[0] >= min_seg]) for y, segs in rows]
    used = [[False] * len(segs) for _, segs in rows]
    blocks: List[Block] = []
    while True:
        start = next(((r, i) for r in range(len(rows)) for i in range(len(rows[r][1])) if not used[r][i]), None)
        if start is None:
            break
        r, i = start
        chain = []
        cur_x = rows[r][1][i][0]
        while True:
            used[r][i] = True
            chain.append((r, i))
            seg = rows[r][1][i]
            cur_x = seg[1] if len(chain) % 2 == 1 else seg[0]
            nr = r + 1
            if nr >= len(rows):
                break
            cands = [j for j, s in enumerate(rows[nr][1])
                     if not used[nr][j] and s[0] < seg[1] and s[1] > seg[0]]
            if not cands:
                break
            i = min(cands, key=lambda j: min(abs(rows[nr][1][j][0] - cur_x), abs(rows[nr][1][j][1] - cur_x)))
            r = nr
        block: Block = []
        for k, (r, i) in enumerate(chain):
            y = rows[r][0]
            x0, x1 = rows[r][1][i]
            offset = (r % 3) * stitch_len / 3.0
            xs = [x0]
            g = math.floor((x0 + offset) / stitch_len) + 1
            while g * stitch_len - offset < x1 - 0.3:
                x = g * stitch_len - offset
                if x - x0 > 0.3:
                    xs.append(x)
                g += 1
            xs.append(x1)
            if k % 2 == 1:
                xs.reverse()
            block += [(x, y) for x in xs]
        blocks.append(block)
    return blocks


def fill_polygons(polys: Sequence[Sequence[Point]], density: float = 0.4, stitch_len: float = 3.0,
                  angle: float = 0.0, underlay: bool = True) -> List[Block]:
    """Tatami fill of one or more polygons (even-odd: nested polygons are holes)."""
    polys = [list(p) for p in polys if len(p) >= 3]
    if not polys:
        return []
    out: List[Block] = []
    if underlay:
        out += _fill_at_angle(polys, max(density * 5, 2.0), stitch_len, angle + 90)
    out += _fill_at_angle(polys, density, stitch_len, angle)
    return connect_blocks(out, lambda p: point_in_polygons(p, polys))


def _fill_at_angle(polys, spacing, stitch_len, angle):
    rot = [_rotate(p, -angle) for p in polys]
    blocks = _chain_rows(_rows_from_polygons(rot, spacing), stitch_len)
    return [_rotate(b, angle) for b in blocks]


def _rows_from_mask(mask: np.ndarray, res: float, spacing: float):
    """Scanline segments (in mask-local mm) from a boolean pixel mask."""
    h, w = mask.shape
    rows = []
    y = spacing / 2.0
    while y < h * res:
        row = mask[min(h - 1, int(y / res))]
        padded = np.concatenate(([False], row, [False])).astype(np.int8)
        d = np.diff(padded)
        starts, ends = np.where(d == 1)[0], np.where(d == -1)[0]
        segs = [(s * res, e * res) for s, e in zip(starts, ends)]
        if segs:
            rows.append((y, segs))
        y += spacing
    return rows


def fill_mask(mask: Image.Image, origin: Point, res: float, density: float = 0.4,
              stitch_len: float = 3.0, angle: float = 0.0, underlay: bool = True) -> List[Block]:
    """Tatami fill of a bitmap mask. mask: PIL 'L' or '1' image, res = mm per pixel."""
    out: List[Block] = []
    passes = ([(max(density * 5, 2.0), angle + 90)] if underlay else []) + [(density, angle)]
    w, h = mask.size
    cx, cy = w / 2.0, h / 2.0
    for spacing, ang in passes:
        # rotating the mask by +ang (PIL turns counter-clockwise on screen) aligns
        # the requested stitch direction with the horizontal scanlines
        rm = mask.convert("L").rotate(ang, resample=Image.NEAREST, expand=True)
        arr = np.asarray(rm) > 127
        rw, rh = rm.size
        a = math.radians(ang)
        c, s = math.cos(a), math.sin(a)
        for block in _chain_rows(_rows_from_mask(arr, res, spacing), stitch_len):
            pts = []
            for x, y in block:
                u, v = x / res - rw / 2.0, y / res - rh / 2.0  # rotated-image pixels from centre
                ox, oy = u * c - v * s + cx, u * s + v * c + cy  # original pixels
                pts.append((origin[0] + ox * res, origin[1] + oy * res))
            out.append(pts)
    # inside test with ~1 px tolerance, because stitch ends sit on the edge
    from PIL import ImageFilter
    grown = np.asarray(mask.convert("L").filter(ImageFilter.MaxFilter(3))) > 127

    def inside(p):
        px, py = int((p[0] - origin[0]) / res), int((p[1] - origin[1]) / res)
        return 0 <= px < w and 0 <= py < h and bool(grown[py, px])

    return connect_blocks(out, inside)


# --------------------------------------------------------------------------
# assembling a full design
# --------------------------------------------------------------------------
def blocks_to_commands(blocks: Sequence[Block], run_len: float = 2.5):
    """Flatten blocks into (cmd, x, y) commands for one colour.

    cmd is 'stitch', 'jump' or 'trim'. Short travels become run stitches;
    long ones become trim + jump.
    """
    cmds = []
    last = None
    for b in blocks:
        if not b:
            continue
        if last is None:
            cmds.append(("jump", b[0][0], b[0][1]))
            cmds.append(("stitch", b[0][0], b[0][1]))
        elif _dist(last, b[0]) > JUMP_THRESHOLD:
            cmds.append(("trim", last[0], last[1]))
            cmds.append(("jump", b[0][0], b[0][1]))
            cmds.append(("stitch", b[0][0], b[0][1]))
        else:
            for p in _subdivide(last, b[0], run_len):
                cmds.append(("stitch", p[0], p[1]))
        for p in b[1:]:
            cmds.append(("stitch", p[0], p[1]))
        last = b[-1]
    # drop zero-length stitches
    out = []
    for c in cmds:
        if out and c[0] == "stitch" and out[-1][0] == "stitch" and _dist(out[-1][1:], c[1:]) < 0.05:
            continue
        out.append(c)
    return out


def _tie(at: Point, toward: Point) -> List[tuple]:
    dx, dy = toward[0] - at[0], toward[1] - at[1]
    L = math.hypot(dx, dy)
    if L < 1e-6:
        return []
    ux, uy = dx / L * 0.5, dy / L * 0.5
    p = (at[0] + ux, at[1] + uy)
    return [("stitch", p[0], p[1]), ("stitch", at[0], at[1])] * 2


def lock_stitches(cmds):
    """Add small tie-in stitches after each jump and tie-off stitches before
    each trim and at the end, so the thread does not unravel."""
    out = []
    for k, c in enumerate(cmds):
        if c[0] == "trim":
            prev = [o for o in out if o[0] == "stitch"]
            if len(prev) >= 2:
                out += _tie(prev[-1][1:], prev[-2][1:])
        out.append(c)
        if c[0] == "stitch" and k > 0 and cmds[k - 1][0] == "jump":
            nxt = next((n for n in cmds[k + 1:] if n[0] == "stitch" and _dist(n[1:], c[1:]) > 0.3), None)
            if nxt:
                out += _tie(c[1:], nxt[1:])
    stitches = [o for o in out if o[0] == "stitch"]
    if len(stitches) >= 2:
        out += _tie(stitches[-1][1:], stitches[-2][1:])
    return out
