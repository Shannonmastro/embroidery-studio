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


# ---------------------------------------------------------------- curves
def test_smooth_path_passes_through_points_and_keeps_corners():
    pts = [(0, 0), (10, 10), (20, 0), (30, 10)]
    curve = se.smooth_path(pts, corners=[2])
    for p in pts:
        assert min(math.dist(p, q) for q in curve) < 0.05
    # dense and smooth: no long straight jumps between curve points
    assert max(math.dist(a, b) for a, b in zip(curve, curve[1:])) < 1.0
    # the corner point is an actual vertex of the curve
    assert any(math.dist(q, (20, 0)) < 1e-9 for q in curve)


def test_smooth_running_stitch_even_lengths():
    pts = [(0, 0), (15, 20), (30, 0), (45, 20)]
    b = se.running_stitch(pts, 2.5, smooth=True)[0]
    gaps = [math.dist(b[i], b[i + 1]) for i in range(len(b) - 1)]
    assert max(gaps) <= 2.5 + 1e-6 and min(gaps) > 1.5
    straight = se.running_stitch(pts, 2.5)[0]
    assert len(b) != len(straight)  # the curve really is different from the polyline


def test_closed_smooth_fill():
    o = dz.EmbObject(kind="fill", points=[(0, 0), (20, 0), (20, 20), (0, 20)], smooth=True, underlay=False)
    x0, y0, x1, y1 = o.bbox()
    assert x1 - x0 > 19 and len(o.path_points()) > 40
    assert o.blocks()


# ---------------------------------------------------------------- fewer jumps
def test_label_components():
    a = np.zeros((20, 20), bool)
    a[1:5, 1:5] = True
    a[10:15, 10:15] = True
    a[15, 15] = True          # diagonal touch joins (8-connected)
    lab, n = se.label_components(a)
    assert n == 2 and lab[15, 15] == lab[10, 10]


def test_u_shape_mask_is_one_continuous_block():
    img = Image.new("L", (300, 300), 0)
    ImageDraw.Draw(img).polygon([(0, 0), (60, 0), (60, 240), (240, 240), (240, 0), (300, 0), (300, 300), (0, 300)],
                                fill=255)
    for ang in (0, 45, 90):
        blocks = se.fill_mask(img, (0, 0), 0.1, angle=ang)
        assert len(blocks) == 1, (ang, len(blocks))


def test_separate_areas_sewn_one_after_another():
    img = Image.new("L", (400, 100), 0)
    d = ImageDraw.Draw(img)
    for x in (0, 150, 300):
        d.rectangle((x, 0, x + 80, 80), fill=255)
    blocks = se.fill_mask(img, (0, 0), 0.1, angle=45)
    assert len(blocks) == 3   # underlay + top of each square in one go: 2 jumps total
    xs = [sum(p[0] for p in b) / len(b) for b in blocks]
    assert xs == sorted(xs)   # nearest first, left to right


def test_kmeans_finds_small_distinct_colours():
    rng = np.random.default_rng(0)
    img = np.full((200, 200, 3), 250.0)
    img[20:40, 20:180] = (10, 10, 10)        # thin black bar
    img[100:110, 50:60] = (200, 0, 0)        # small red patch
    img += rng.normal(0, 4, img.shape)       # JPEG-like noise
    c = dz.kmeans_colors(img.reshape(-1, 3), 4)
    assert len(c) == 3                       # noise never becomes an extra colour
    assert any(np.abs(x - (10, 10, 10)).max() < 15 for x in c)
    assert any(np.abs(x - (200, 0, 0)).max() < 15 for x in c)


def test_digitize_noisy_logo_has_few_jumps(tmp_path):
    from PIL import ImageFont
    im = Image.new("RGB", (900, 300), "white")
    d = ImageDraw.Draw(im)
    d.rounded_rectangle((10, 10, 890, 290), radius=40, outline=(200, 0, 0), width=24)
    d.text((450, 150), "ABC", font=ImageFont.load_default(size=150), fill=(0, 0, 0), anchor="mm")
    p = tmp_path / "logo.jpg"
    im.save(p, quality=55)
    objs = dz.digitize_image(str(p), 100, 3)
    runs = dz.Design(objects=objs).color_runs()
    jumps = sum(1 for _, c in runs for k in c if k[0] == "jump") - len(runs)
    assert len(runs) == 2
    assert jumps <= 4   # frame (1 area) + three letters: at most 2 jumps, a little slack


# ---------------------------------------------------------------- fonts, tracing image, fabric
def test_system_fonts_named_faces():
    fonts = dz.system_fonts(refresh=True)
    if not fonts:
        pytest.skip("no fonts installed")
    name, (path, index) = next(iter(fonts.items()))
    assert os.path.exists(path) and isinstance(index, int)
    o = dz.text_object("Ab", (path, index), 10)
    assert o.blocks()


def test_background_and_fabric_saved_in_project(tmp_path):
    pic = tmp_path / "trace.png"
    Image.new("RGB", (400, 200), "red").save(pic)
    d = dz.Design(fabric="#112233")
    d.background = dz.Background.from_file(str(pic), 100, 100)
    d.background.transparency = 70
    assert d.background.width == pytest.approx(90) and d.background.height == pytest.approx(45)
    d.objects.append(dz.EmbObject(kind="run", points=[(0, 0), (5, 5)]))
    f = tmp_path / "p.emb.json"
    d.save(str(f))
    d2 = dz.Design.load(str(f))
    assert d2.fabric == "#112233"
    assert d2.background.transparency == 70 and d2.background.image.size == (400, 200)
    # the tracing image is never stitched
    assert d2.stats()["stitches"] == d.stats()["stitches"]


# ---------------------------------------------------------------- line thickness
def test_bold_bean_has_five_layers():
    single = se.running_stitch([(0, 0), (10, 0)], 2.5)[0]
    bold = se.running_stitch([(0, 0), (10, 0)], 2.5, repeats=5)[0]
    assert len(bold) == 1 + 5 * (len(single) - 1)
    assert bold[-1] == single[-1]


def test_satin_line_thickness_and_save(tmp_path):
    o = dz.EmbObject(kind="run", points=[(0, 0), (30, 0)], line_width=3.0)
    ys = [p[1] for b in o.blocks() for p in b]
    assert max(ys) - min(ys) == pytest.approx(3.0 + 0.2, abs=0.05)  # width plus pull compensation
    d = dz.Design(objects=[o])
    f = tmp_path / "t.emb.json"
    d.save(str(f))
    assert dz.Design.load(str(f)).objects[0].line_width == 3.0
    o.scale(2)
    assert o.line_width == 6.0


# ---------------------------------------------------------------- line styles
@pytest.mark.parametrize("style", list(dz.LINE_STYLES))
def test_every_line_style_stitches_and_exports(style, tmp_path):
    o = dz.EmbObject(kind="run", points=[(0, 0), (20, 10), (40, 0)], smooth=True)
    o.set_style(style)
    blocks = o.blocks()
    pts = [p for b in blocks for p in b]
    assert len(pts) > 10
    w = dz.LINE_STYLES[style][1].get("line_width", 0)
    # stitches stay within the line's width of the path
    path = o.path_points()
    for p in pts:
        assert min(math.dist(p, q) for q in path) <= max(w, 0.3) + 0.5
    d = dz.Design(objects=[o])
    d.export(str(tmp_path / "x.dst"))


def test_e_stitch_prongs_on_one_side_and_cross_has_both_diagonals():
    e = se.e_stitch([(0, 0), (30, 0)], width=3, spacing=3)[0]
    ys = {round(p[1], 6) for p in e}
    assert ys == {0.0, 3.0} or ys == {0.0, -3.0}            # baseline + prong tips only
    x = se.cross_line([(0, 0), (30, 0)], width=4, spacing=3)[0]
    ups = sum(1 for a, b in zip(x, x[1:]) if b[1] > a[1])
    downs = sum(1 for a, b in zip(x, x[1:]) if b[1] < a[1])
    assert abs(ups - downs) <= 2 and ups >= 9      # 30 mm at 3 mm spacing: ~10 diagonals each way


def test_split_satin_limits_stitch_length():
    wide = se.satin_column([(0, 0), (30, 0)], width=12, underlay=False, split_len=7.0)[0]
    assert max(math.dist(a, b) for a, b in zip(wide, wide[1:])) <= 7.0 + 1e-6
    unsplit = se.satin_column([(0, 0), (30, 0)], width=12, underlay=False)[0]
    assert max(math.dist(a, b) for a, b in zip(unsplit, unsplit[1:])) > 12


def test_old_project_thickness_maps_to_styles():
    assert dz.EmbObject.from_dict({"kind": "run", "repeats": 3}).style() == "triple"
    assert dz.EmbObject.from_dict({"kind": "run", "repeats": 5}).style() == "bold"
    assert dz.EmbObject.from_dict({"kind": "run", "line_width": 2.0}).style() == "satin"
    assert dz.EmbObject.from_dict({"kind": "run"}).style() == "run"


def test_pes_header_marks_small_designs_as_4x4(tmp_path):
    import struct
    d = dz.Design(objects=[dz.EmbObject(kind="run", color="#123456", points=[(20, 30), (80, 30), (80, 70), (20, 70)],
                                  closed=True)])
    p = str(tmp_path / "small.pes")
    d.export(p)
    raw = open(p, "rb").read()
    assert struct.unpack_from("<HH", raw, 12) == (0, 0)  # no scale-to-fit, 100x100 hoop
    info = d.check_export(p)
    assert info["pec_ok"] and abs(info["pec_width"] - 60) < 0.2 and abs(info["pec_height"] - 40) < 0.2
    assert abs(info["left"] + 30) < 0.2 and abs(info["top"] + 20) < 0.2  # centred on the hoop
    big = dz.Design(objects=[dz.EmbObject(kind="run", color="#123456", points=[(0, 0), (120, 0), (120, 150)])])
    p2 = str(tmp_path / "big.pes")
    big.export(p2)
    assert struct.unpack_from("<HH", open(p2, "rb").read(), 12) == (0, 1)


def test_fit_to_shrinks_design_into_hoop():
    d = dz.Design(objects=[
        dz.EmbObject(kind="run", color="#000000", points=[(0, 0), (150, 0), (150, 60)]),
        dz.EmbObject(kind="satin", color="#ff0000", points=[(10, 80), (140, 80)], width=4),
    ])
    assert d.stats()["width"] > 100
    f = d.fit_to(99, 99)
    st = d.stats()
    assert f < 1 and st["width"] <= 99 and st["height"] <= 99 and st["width"] > 90
    assert d.fit_to(99, 99) == 1.0


def test_pec_block_has_brother_start_offset(tmp_path):
    import struct
    d = dz.Design(objects=[dz.EmbObject(kind="run", color="#123456", points=[(20, 30), (80, 30), (80, 70), (20, 70)],
                                        closed=True)])
    for ext in ("pes", "pec"):
        p = str(tmp_path / f"o.{ext}")
        d.export(p)
        raw = open(p, "rb").read()
        blk = dz._pec_start(raw) + 512
        assert struct.unpack_from(">HH", raw, blk + 16) == (0x9000 | 300, 0x9000 | 200)  # corner -> centre
        info = dz.pec_extents(p)
        assert info["pec_ok"] and abs(info["pec_left"] + 30) < 0.2 and abs(info["pec_top"] + 20) < 0.2
        # graphics offset still points just past the stitch data
        gfx = blk + int.from_bytes(raw[blk + 2:blk + 5], "little")
        assert raw[gfx - 1] == 0xFF
        objs = dz.import_embroidery(p)  # pyembroidery can still read it
        x0, y0, x1, y1 = dz.Design(objects=objs).stats()["width"], 0, 0, 0
        assert abs(x0 - 60) < 0.5


def test_scale_xy_stretches_text_and_shapes():
    t = dz.text_object("AB", None, 10, origin=(10, 10), color="#000000")
    x0, y0, x1, y1 = t.bbox()
    w, h = x1 - x0, y1 - y0
    t.scale_xy(2.0, 1.0, anchor=(x0, y0))          # stretch width only, from the left edge
    a0, b0, a1, b1 = t.bbox()
    assert abs((a1 - a0) - 2 * w) < 0.3 and abs((b1 - b0) - h) < 0.3
    assert abs(a0 - x0) < 0.2 and abs(b0 - y0) < 0.2
    assert sum(len(b) for b in t.blocks()) > 0
    t.scale_xy(0.5, 0.5)                            # proportional shrink keeps the shape
    c0, d0, c1, d1 = t.bbox()
    assert abs((c1 - c0) - w) < 0.3 and abs((d1 - d0) - h / 2) < 0.3
    s = dz.EmbObject(kind="satin", points=[(0, 0), (40, 0)], width=4)
    s.scale_xy(1.5, 1.5, anchor=(0, 0))
    assert s.points[-1] == (60, 0) and abs(s.width - 6) < 1e-9
    f = dz.EmbObject(kind="fill", points=[(0, 0), (20, 0), (20, 10), (0, 10)])
    f.scale_xy(0.5, 2.0, anchor=(20, 10))
    assert f.bbox() == (10, -10, 20, 10)
