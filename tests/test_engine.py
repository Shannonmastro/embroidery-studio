import math, os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import numpy as np
import pytest
from PIL import Image, ImageDraw
import pyembroidery as pe
import stitch_engine as se
import design as dz


def max_gap(block):
    return max(math.dist(block[i], block[i + 1]) for i in range(len(block) - 1))


def point_in_poly(p, poly):
    x, y = p; inside = False
    for i in range(len(poly)):
        (x0, y0), (x1, y1) = poly[i], poly[(i + 1) % len(poly)]
        if (y0 > y) != (y1 > y) and x < x0 + (y - y0) * (x1 - x0) / (y1 - y0):
            inside = not inside
    return inside


def test_running_stitch_length():
    b = se.running_stitch([(0, 0), (10, 0), (10, 7)], 2.5)[0]
    assert b[0] == (0, 0) and b[-1] == (10, 7)
    assert max_gap(b) <= 2.5 + 1e-9


def test_bean_stitch_triples():
    single = se.running_stitch([(0, 0), (10, 0)], 2.5)[0]
    bean = se.running_stitch([(0, 0), (10, 0)], 2.5, repeats=3)[0]
    assert len(bean) == 1 + 3 * (len(single) - 1)


def test_satin_width():
    b = se.satin_column([(0, 0), (20, 0)], width=4, density=0.4, underlay=False, pull_comp=0)[0]
    ys = [p[1] for p in b]
    assert max(ys) == pytest.approx(2.0) and min(ys) == pytest.approx(-2.0)
    assert len(b) > 90  # about two needle drops per 0.4 mm


@pytest.mark.parametrize("angle", [0, 30, 45, 90, 135])
def test_fill_stays_inside_and_covers(angle):
    sq = [(0, 0), (20, 0), (20, 20), (0, 20)]
    blocks = se.fill_polygons([sq], density=0.4, stitch_len=3, angle=angle, underlay=False)
    pts = [p for b in blocks for p in b]
    assert all(-0.01 <= x <= 20.01 and -0.01 <= y <= 20.01 for x, y in pts)
    # a convex shape should be one continuous section
    assert len(blocks) == 1
    assert max_gap(blocks[0]) <= 3.0 + 0.6


def test_fill_hole_is_empty():
    outer = [(0, 0), (30, 0), (30, 30), (0, 30)]
    hole = [(10, 10), (20, 10), (20, 20), (10, 20)]
    blocks = se.fill_polygons([outer, hole], underlay=False)
    pts = [p for b in blocks for p in b]
    assert not any(10.5 < x < 19.5 and 10.5 < y < 19.5 for x, y in pts)
    # no stitch may cross the hole
    for b in blocks:
        for a, c in zip(b, b[1:]):
            mid = ((a[0] + c[0]) / 2, (a[1] + c[1]) / 2)
            assert not (11 < mid[0] < 19 and 11 < mid[1] < 19)


@pytest.mark.parametrize("angle", [0, 45, 90, 120])
def test_mask_fill_matches_mask(angle):
    img = Image.new("L", (200, 100), 0)
    ImageDraw.Draw(img).ellipse((20, 10, 180, 90), fill=255)
    blocks = se.fill_mask(img, origin=(5, 5), res=0.1, angle=angle, underlay=False)
    pts = [p for b in blocks for p in b]
    assert len(pts) > 100
    arr = np.asarray(img) > 0
    bad = 0
    for x, y in pts:
        px, py = int((x - 5) / 0.1), int((y - 5) / 0.1)
        win = arr[max(0, py - 3):py + 4, max(0, px - 3):px + 4]
        if not win.any():
            bad += 1
    assert bad == 0


def test_design_export_roundtrip(tmp_path):
    d = dz.Design()
    d.objects.append(dz.EmbObject(kind="fill", color="#ff0000", points=dz.ellipse_points(50, 50, 20, 15)))
    d.objects.append(dz.EmbObject(kind="satin", color="#0000ff", points=[(20, 80), (80, 80)], width=4))
    d.objects.append(dz.EmbObject(kind="run", color="#0000ff", points=[(20, 20), (80, 20)]))
    st = d.stats()
    assert st["colors"] == 2 and st["stitches"] > 500
    for ext in ["pes", "dst", "jef", "exp", "vp3", "xxx"]:
        f = tmp_path / f"t.{ext}"
        d.export(str(f))
        assert f.stat().st_size > 100
        pat = pe.read(str(f))
        assert pat.count_stitches() > 500
        assert pat.count_color_changes() >= 1 or ext in ("dst", "exp")
        x0, y0, x1, y1 = pat.bounds()
        assert abs((x1 - x0) / 10 - 60) < 2  # 60 mm wide design


def test_project_save_load(tmp_path):
    d = dz.Design()
    d.objects.append(dz.text_object("Hi", None, 10))
    d.objects.append(dz.EmbObject(kind="run", points=[(0, 0), (5, 5)], repeats=3))
    p = tmp_path / "x.emb.json"
    d.save(str(p))
    d2 = dz.Design.load(str(p))
    assert d2.stats()["stitches"] == d.stats()["stitches"]


def test_digitize_image_and_import(tmp_path):
    img = Image.new("RGB", (300, 200), "white")
    dr = ImageDraw.Draw(img)
    dr.rectangle((20, 20, 140, 180), fill=(200, 0, 0))
    dr.ellipse((160, 30, 280, 170), fill=(0, 0, 200))
    p = tmp_path / "logo.png"; img.save(p)
    objs = dz.digitize_image(str(p), width_mm=60, n_colors=2)
    assert len(objs) == 2
    d = dz.Design(objects=objs)
    out = tmp_path / "logo.dst"; d.export(str(out))
    back = dz.import_embroidery(str(out))
    assert sum(len(b) for o in back for b in o.raw_blocks) > 1000


def test_transforms():
    o = dz.EmbObject(kind="fill", points=[(0, 0), (10, 0), (10, 10), (0, 10)])
    o.move(5, 5); assert o.bbox() == (5, 5, 15, 15)
    o.scale(2); assert o.bbox() == pytest.approx((0, 0, 20, 20))
    t = dz.text_object("A", None, 10)
    t.rotate(90)
    assert t.blocks()


def test_travel_stays_inside_or_jumps():
    # a U shape: travel from one arm to the other must not cross the gap
    u = [(0, 0), (5, 0), (5, 15), (15, 15), (15, 0), (20, 0), (20, 20), (0, 20)]
    blocks = se.fill_polygons([u], angle=0, underlay=True)
    for b in blocks:
        for a, c in zip(b, b[1:]):
            mid = ((a[0] + c[0]) / 2, (a[1] + c[1]) / 2)
            assert not (5.5 < mid[0] < 14.5 and mid[1] < 14.5), (a, c)
