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


def _catmull_rom(pts: Sequence[Point], closed: bool, step: float) -> List[Point]:
    """Centripetal Catmull-Rom spline through pts (no loops or cusps)."""
    n = len(pts)
    if n < 3:
        return list(pts) + ([pts[0]] if closed and n else [])
    if closed:
        ext = [pts[-1]] + list(pts) + [pts[0], pts[1]]
        nseg = n
    else:
        # mirror the end points so the curve starts and ends on them
        p0 = (2 * pts[0][0] - pts[1][0], 2 * pts[0][1] - pts[1][1])
        pn = (2 * pts[-1][0] - pts[-2][0], 2 * pts[-1][1] - pts[-2][1])
        ext = [p0] + list(pts) + [pn]
        nseg = n - 1
    out = [ext[1]]
    for i in range(nseg):
        P0, P1, P2, P3 = ext[i], ext[i + 1], ext[i + 2], ext[i + 3]
        t0 = 0.0
        t1 = t0 + max(_dist(P0, P1), 1e-6) ** 0.5
        t2 = t1 + max(_dist(P1, P2), 1e-6) ** 0.5
        t3 = t2 + max(_dist(P2, P3), 1e-6) ** 0.5
        k = max(2, math.ceil(_dist(P1, P2) * 1.3 / step))
        for j in range(1, k + 1):
            t = t1 + (t2 - t1) * j / k

            def lerp(A, B, ta, tb):
                if tb - ta < 1e-12:
                    return A
                fa, fb = (tb - t) / (tb - ta), (t - ta) / (tb - ta)
                return (A[0] * fa + B[0] * fb, A[1] * fa + B[1] * fb)
            A1, A2, A3 = lerp(P0, P1, t0, t1), lerp(P1, P2, t1, t2), lerp(P2, P3, t2, t3)
            B1, B2 = lerp(A1, A2, t0, t2), lerp(A2, A3, t1, t3)
            out.append(lerp(B1, B2, t1, t2))
    return out


def smooth_path(points: Sequence[Point], closed: bool = False, corners: Iterable[int] = (),
                step: float = 0.5) -> List[Point]:
    """Smooth curve through the points, keeping sharp corners at the given indices.

    Returns a dense polyline (about one point per `step` mm). For a closed path
    the first point is not repeated at the end.
    """
    pts = list(points)
    n = len(pts)
    if n < 3:
        return pts
    cs = sorted({i % n for i in corners})
    if closed and not cs:
        out = _catmull_rom(pts, True, step)
        return out[:-1]
    if closed:
        # start at a corner and treat the loop as an open path back to it
        pts = pts[cs[0]:] + pts[:cs[0]] + [pts[cs[0]]]
        cs = sorted({(i - cs[0]) % n for i in cs} | {n})
    else:
        cs = sorted(set(cs) | {0, n - 1})
    out: List[Point] = [pts[0]]
    for a, b in zip(cs, cs[1:]):
        piece = pts[a:b + 1]
        if len(piece) < 2:
            continue
        seg = _catmull_rom(piece, False, step) if len(piece) >= 3 else [piece[0]] + _subdivide(piece[0], piece[1], step)
        out += seg[1:]
    return out[:-1] if closed else out


def label_components(arr: np.ndarray):
    """8-connected labelling of a boolean array, without SciPy.

    Returns (labels, count) where labels is an int32 array, 0 = background.
    """
    h, w = arr.shape
    parent: List[int] = [0]

    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    runs_by_row = []
    prev: List[Tuple[int, int, int]] = []
    for y in range(h):
        row = arr[y]
        if not row.any():
            runs_by_row.append([])
            prev = []
            continue
        d = np.diff(np.concatenate(([0], row.view(np.int8) if row.dtype == bool else row.astype(np.int8), [0])))
        starts, ends = np.flatnonzero(d == 1), np.flatnonzero(d == -1)
        cur = []
        j = 0
        for s0, e0 in zip(starts.tolist(), ends.tolist()):
            lab = len(parent)
            parent.append(lab)
            while j < len(prev) and prev[j][1] < s0:   # prev run ends before this one (8-conn: e >= s)
                j += 1
            k = j
            while k < len(prev) and prev[k][0] <= e0:  # overlaps, including diagonal touch
                ra, rb = find(lab), find(prev[k][2])
                if ra != rb:
                    parent[max(ra, rb)] = min(ra, rb)
                k += 1
            cur.append((s0, e0, lab))
        runs_by_row.append(cur)
        prev = cur
    roots = {}
    labels = np.zeros((h, w), dtype=np.int32)
    for y, runs in enumerate(runs_by_row):
        for s0, e0, lab in runs:
            r = find(lab)
            if r not in roots:
                roots[r] = len(roots) + 1
            labels[y, s0:e0] = roots[r]
    return labels, len(roots)


class InsideRouter:
    """Finds travel paths that stay inside a shape, so travel stitches are
    hidden under the fill instead of needing a trim and jump."""

    def __init__(self, inside_grid: np.ndarray, origin: Point, cell: float, inside_fn):
        self.g = inside_grid
        self.origin = origin
        self.cell = cell
        self.inside = inside_fn

    @classmethod
    def from_mask(cls, mask: np.ndarray, origin: Point, res: float, inside_fn, cell: float = 0.5):
        f = max(1, int(round(cell / res)))
        h, w = mask.shape
        H, W = -(-h // f), -(-w // f)
        pad = np.zeros((H * f, W * f), dtype=np.float32)
        pad[:h, :w] = mask
        frac = pad.reshape(H, f, W, f).mean(axis=(1, 3))
        return cls(frac >= 0.75, origin, f * res, inside_fn)

    def _cell(self, p):
        return int((p[1] - self.origin[1]) / self.cell), int((p[0] - self.origin[0]) / self.cell)

    def _nearest_inside(self, rc, radius=3):
        r, c = rc
        H, W = self.g.shape
        best = None
        for dr in range(-radius, radius + 1):
            for dc in range(-radius, radius + 1):
                rr, cc = r + dr, c + dc
                if 0 <= rr < H and 0 <= cc < W and self.g[rr, cc]:
                    d = dr * dr + dc * dc
                    if best is None or d < best[0]:
                        best = (d, (rr, cc))
        return best[1] if best else None

    def _line_inside(self, a, b, step=0.25):
        n = max(1, int(_dist(a, b) / step))
        return all(self.inside((a[0] + (b[0] - a[0]) * i / n, a[1] + (b[1] - a[1]) * i / n)) for i in range(1, n))

    def route(self, a: Point, b: Point):
        """List of points from a to b staying inside, or None."""
        s, t = self._nearest_inside(self._cell(a)), self._nearest_inside(self._cell(b))
        if s is None or t is None:
            return None
        g = self.g
        H, W = g.shape
        dist = np.full((H, W), -1, dtype=np.int32)
        dist[s] = 0
        front = np.zeros((H, W), dtype=bool)
        front[s] = True
        k = 0
        while dist[t] < 0:
            k += 1
            grow = front.copy()
            grow[1:, :] |= front[:-1, :]
            grow[:-1, :] |= front[1:, :]
            grow[:, 1:] |= front[:, :-1]
            grow[:, :-1] |= front[:, 1:]
            grow[1:, 1:] |= front[:-1, :-1]
            grow[:-1, :-1] |= front[1:, 1:]
            grow[1:, :-1] |= front[:-1, 1:]
            grow[:-1, 1:] |= front[1:, :-1]
            new = grow & g & (dist < 0)
            if not new.any():
                return None
            dist[new] = k
            front = new
        # walk back from t to s
        cells = [t]
        r, c = t
        while dist[r, c] > 0:
            d = dist[r, c]
            nxt = None
            for dr, dc in ((-1, 0), (1, 0), (0, -1), (0, 1), (-1, -1), (-1, 1), (1, -1), (1, 1)):
                rr, cc = r + dr, c + dc
                if 0 <= rr < H and 0 <= cc < W and dist[rr, cc] == d - 1:
                    nxt = (rr, cc)
                    break
            r, c = nxt
            cells.append(nxt)
        cells.reverse()
        pts = [a] + [(self.origin[0] + (cc + 0.5) * self.cell, self.origin[1] + (rr + 0.5) * self.cell)
                     for rr, cc in cells] + [b]
        # string-pulling: skip ahead to the farthest point still reachable in a straight line
        out = [pts[0]]
        i = 0
        while i < len(pts) - 1:
            j = len(pts) - 1
            while j > i + 1 and not self._line_inside(pts[i], pts[j]):
                j -= 1
            out.append(pts[j])
            i = j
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


def connect_blocks(blocks: List[Block], inside, run_len: float = 2.5, step: float = 0.25,
                   router: "InsideRouter | None" = None, max_detour: float = 4.0) -> List[Block]:
    """Join consecutive blocks with travel stitches that stay inside the shape,
    so travel is hidden under the fill. A straight line is used when it stays
    inside; otherwise the router finds a path around holes and corners.
    Blocks that cannot be joined stay separate (trim + jump later)."""
    out: List[Block] = []
    for b in blocks:
        if not b:
            continue
        if out:
            a, c = out[-1][-1], b[0]
            d = _dist(a, c)
            n = max(1, int(d / step))
            path = None
            if d <= 0.6 or all(inside((a[0] + (c[0] - a[0]) * i / n, a[1] + (c[1] - a[1]) * i / n))
                               for i in range(1, n)):
                path = [a, c]
            elif router is not None:
                path = router.route(a, c)
                if path is not None:
                    L = sum(_dist(path[i], path[i + 1]) for i in range(len(path) - 1))
                    if L > max_detour * d + 10.0:
                        path = None
            if path is not None:
                travel: List[Point] = []
                for i in range(len(path) - 1):
                    travel += _subdivide(path[i], path[i + 1], run_len)
                out[-1] = out[-1] + travel[:-1] + list(b)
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
                   closed: bool = False, smooth: bool = False, corners: Iterable[int] = ()) -> List[Block]:
    """Running stitch along a polyline, or along a smooth curve through the
    points when smooth=True. repeats=3 gives a bean (triple) stitch."""
    if smooth and len(points) >= 3:
        curve = smooth_path(points, closed, corners, step=0.25)
        if closed:
            curve = curve + [curve[0]]
        # even stitch lengths along the curve, with needle drops on sharp corners
        cs = sorted({i % len(points) for i in corners}) if corners else []
        if cs:
            keys = [min(range(len(curve)), key=lambda k: _dist(curve[k], points[i])) for i in cs]
            keys = sorted(set([0, len(curve) - 1] + keys))
            path = [curve[0]]
            for a, b in zip(keys, keys[1:]):
                path += _resample(curve[a:b + 1], stitch_len)[1:]
        else:
            path = _resample(curve, stitch_len)
        pts = path
    else:
        pts = list(points) + ([points[0]] if closed and len(points) > 2 else [])
    if len(pts) < 2:
        return []
    path = [pts[0]]
    for i in range(len(pts) - 1):
        path += _subdivide(pts[i], pts[i + 1], stitch_len)
    if repeats >= 3:
        # bean stitch: every stitch is sewn forward and back, so 3 or 5 layers of thread
        r = repeats if repeats % 2 == 1 else repeats + 1
        bean = [path[0]]
        for i in range(1, len(path)):
            bean += [path[i], path[i - 1]] * ((r - 1) // 2) + [path[i]]
        path = bean
    return [path]


# --------------------------------------------------------------------------
# satin column
# --------------------------------------------------------------------------
def satin_column(points: Sequence[Point], width: float = 3.0, density: float = 0.4,
                 underlay: bool = True, pull_comp: float = 0.2, split_len: float = 0.0) -> List[Block]:
    """Zig-zag satin column centred on a polyline.

    split_len > 0 splits stitches longer than that (wide satins) into shorter
    ones with staggered needle drops, so long loose threads cannot snag.
    """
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
        nx, ny = _normal(centre, i)
        side = 1 if i % 2 == 0 else -1
        q = (p[0] + nx * half * side, p[1] + ny * half * side)
        if split_len > 0 and block and _dist(block[-1], q) > split_len:
            a = block[-1]
            n = math.ceil(_dist(a, q) / split_len)
            stagger = 0.5 if (i // 2) % 2 else 0.0   # neighbouring splits never line up
            for k in range(1, n):
                f = min(0.95, (k - 0.5 + stagger) / n) if stagger else k / n
                block.append((a[0] + (q[0] - a[0]) * f, a[1] + (q[1] - a[1]) * f))
        block.append(q)
    return [block]


def _normal(pts: Sequence[Point], i: int) -> Point:
    """Unit normal (pointing left of travel) at point i of a polyline."""
    a = pts[max(0, i - 1)]
    b = pts[min(len(pts) - 1, i + 1)]
    dx, dy = b[0] - a[0], b[1] - a[1]
    L = math.hypot(dx, dy) or 1e-9
    return -dy / L, dx / L


def _offset(p: Point, n: Point, d: float) -> Point:
    return (p[0] + n[0] * d, p[1] + n[1] * d)


# --------------------------------------------------------------------------
# decorative line stitches
# --------------------------------------------------------------------------
def zigzag_line(points: Sequence[Point], width: float = 3.0, spacing: float = 1.5) -> List[Block]:
    """Open zig-zag: needle drops alternate sides every `spacing` mm along the line."""
    if len(points) < 2:
        return []
    c = _resample(points, spacing)
    h = width / 2.0
    return [[_offset(p, _normal(c, i), h if i % 2 == 0 else -h) for i, p in enumerate(c)]]


def e_stitch(points: Sequence[Point], width: float = 3.0, spacing: float = 3.0,
             stitch_len: float = 2.5) -> List[Block]:
    """Blanket (E) stitch: a running baseline with a prong out to one side every
    `spacing` mm. The usual edge for appliqué."""
    if len(points) < 2:
        return []
    c = _resample(points, spacing)
    block: Block = [c[0]]
    for i in range(len(c)):
        if i > 0:
            block += _subdivide(c[i - 1], c[i], stitch_len)
        tip = _offset(c[i], _normal(c, i), width)
        block += [tip, c[i]]
    return [block]


def cross_line(points: Sequence[Point], width: float = 3.0, spacing: float = 3.0) -> List[Block]:
    """Chain of X shapes: a zig-zag out along the line and the mirrored zig-zag
    back, so every cell gets both diagonals."""
    if len(points) < 2:
        return []
    c = _resample(points, spacing)
    h = width / 2.0
    out = [_offset(p, _normal(c, i), h if i % 2 == 0 else -h) for i, p in enumerate(c)]
    back = [_offset(p, _normal(c, i), -h if i % 2 == 0 else h) for i, p in enumerate(c)][::-1]
    return [out + back]


def v_line(points: Sequence[Point], width: float = 3.0, spacing: float = 3.0,
           stitch_len: float = 2.5) -> List[Block]:
    """Running baseline with a V (two prongs, one each side) every `spacing` mm."""
    if len(points) < 2:
        return []
    c = _resample(points, spacing)
    h = width / 2.0
    block: Block = [c[0]]
    for i in range(len(c)):
        if i > 0:
            block += _subdivide(c[i - 1], c[i], stitch_len)
        if i == len(c) - 1:
            break
        nx, ny = _normal(c, i)
        mid = ((c[i][0] + c[i + 1][0]) / 2, (c[i][1] + c[i + 1][1]) / 2)
        block += [_offset(mid, (nx, ny), h), c[i], _offset(mid, (nx, ny), -h), c[i]]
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
    inside = lambda p: point_in_polygons(p, polys)
    return connect_blocks(out, inside, router=_router_for_polygons(polys, inside))


def _router_for_polygons(polys, inside, res: float = 0.1):
    from PIL import ImageDraw
    xs = [p[0] for poly in polys for p in poly]
    ys = [p[1] for poly in polys for p in poly]
    x0, y0 = min(xs) - 1, min(ys) - 1
    w, h = int((max(xs) - x0 + 1) / res) + 1, int((max(ys) - y0 + 1) / res) + 1
    if w * h > 9_000_000:  # very large shapes: coarser raster
        res *= math.sqrt(w * h / 9_000_000)
        w, h = int((max(xs) - x0 + 1) / res) + 1, int((max(ys) - y0 + 1) / res) + 1
    acc = np.zeros((h, w), dtype=bool)
    for poly in polys:  # even-odd: XOR each polygon in
        one = Image.new("1", (w, h), 0)
        ImageDraw.Draw(one).polygon([((x - x0) / res, (y - y0) / res) for x, y in poly], fill=1)
        acc ^= np.asarray(one, dtype=bool)
    return InsideRouter.from_mask(acc, (x0, y0), res, inside)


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


def _fill_mask_pass(sub: Image.Image, origin: Point, res: float, spacing: float, stitch_len: float,
                    ang: float) -> List[Block]:
    """One fill pass of a mask at one angle, returned in design millimetres."""
    w, h = sub.size
    cx, cy = w / 2.0, h / 2.0
    # rotating the mask by +ang (PIL turns counter-clockwise on screen) aligns
    # the requested stitch direction with the horizontal scanlines
    rm = sub.rotate(ang, resample=Image.NEAREST, expand=True)
    arr = np.asarray(rm) > 127
    rw, rh = rm.size
    a = math.radians(ang)
    c, s = math.cos(a), math.sin(a)
    out = []
    for block in _chain_rows(_rows_from_mask(arr, res, spacing), stitch_len):
        pts = []
        for x, y in block:
            u, v = x / res - rw / 2.0, y / res - rh / 2.0  # rotated-image pixels from centre
            ox, oy = u * c - v * s + cx, u * s + v * c + cy  # original pixels
            pts.append((origin[0] + ox * res, origin[1] + oy * res))
        out.append(pts)
    return out


def fill_mask(mask: Image.Image, origin: Point, res: float, density: float = 0.4,
              stitch_len: float = 3.0, angle: float = 0.0, underlay: bool = True,
              start: "Point | None" = None, min_area: float = 0.5) -> List[Block]:
    """Tatami fill of a bitmap mask. mask: PIL 'L' or '1' image, res = mm per pixel.

    Each separate area is sewn completely (underlay, then top stitching) before
    moving on, areas are visited nearest-first, and travel inside an area is
    routed around holes. This keeps trims and jumps to a minimum.
    """
    from PIL import ImageFilter
    full = np.asarray(mask.convert("L")) > 127
    labels, n = label_components(full)
    if n == 0:
        return []
    # inside test with ~1 px tolerance, because stitch ends sit on the edge
    grown = np.asarray(mask.convert("L").filter(ImageFilter.MaxFilter(3))) > 127
    H, W = full.shape

    def inside(p):
        px, py = int((p[0] - origin[0]) / res), int((p[1] - origin[1]) / res)
        return 0 <= px < W and 0 <= py < H and bool(grown[py, px])

    comps = []
    min_px = min_area / (res * res)
    for lab in range(1, n + 1):
        ys, xs = np.nonzero(labels == lab)
        if len(ys) < min_px:
            continue
        y0, y1, x0, x1 = ys.min(), ys.max() + 1, xs.min(), xs.max() + 1
        comps.append((lab, x0, y0, x1, y1,
                      (origin[0] + xs.mean() * res, origin[1] + ys.mean() * res)))
    cur = start if start is not None else (origin[0], origin[1])
    out: List[Block] = []
    remaining = comps[:]
    while remaining:
        # nearest area next (distance to its bounding box)
        def gap(cmp):
            _, x0, y0, x1, y1, _c = cmp
            bx0, by0 = origin[0] + x0 * res, origin[1] + y0 * res
            bx1, by1 = origin[0] + x1 * res, origin[1] + y1 * res
            dx = max(bx0 - cur[0], 0, cur[0] - bx1)
            dy = max(by0 - cur[1], 0, cur[1] - by1)
            return math.hypot(dx, dy)
        cmp = min(remaining, key=gap)
        remaining.remove(cmp)
        lab, x0, y0, x1, y1, _c = cmp
        pad = 1
        x0p, y0p = max(0, x0 - pad), max(0, y0 - pad)
        x1p, y1p = min(W, x1 + pad), min(H, y1 + pad)
        submask = labels[y0p:y1p, x0p:x1p] == lab
        sub = Image.fromarray((submask * 255).astype(np.uint8), "L")
        sorigin = (origin[0] + x0p * res, origin[1] + y0p * res)
        blocks: List[Block] = []
        if underlay:
            blocks += _fill_mask_pass(sub, sorigin, res, max(density * 5, 2.0), stitch_len, angle + 90)
        blocks += _fill_mask_pass(sub, sorigin, res, density, stitch_len, angle)
        blocks = [b for b in blocks if b]
        if not blocks:
            continue
        # start the area from the end nearest to where the needle is
        if _dist(cur, blocks[0][0]) > _dist(cur, blocks[0][-1]) and len(blocks) == 1:
            blocks[0] = blocks[0][::-1]
        sgrown = grown[y0p:y1p, x0p:x1p] & (np.isin(labels[y0p:y1p, x0p:x1p], (0, lab)))
        sh, sw = sgrown.shape

        def sinside(p, sgrown=sgrown, sorigin=sorigin, sh=sh, sw=sw):
            px, py = int((p[0] - sorigin[0]) / res), int((p[1] - sorigin[1]) / res)
            return 0 <= px < sw and 0 <= py < sh and bool(sgrown[py, px])

        router = InsideRouter.from_mask(submask, sorigin, res, sinside)
        joined = connect_blocks(blocks, sinside, router=router)
        out += joined
        cur = out[-1][-1]
    return out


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
