"""The elevation's lines in perspective, on the synthetic box of test_inspect_elevation (10 x 6 x 3.5 m, a window on the south wall)."""
import json
import math

from types import SimpleNamespace

import numpy as np
import pytest
from PIL import Image

from test_inspect_elevation import C, CHECK, U, ZERO_Y, drawn_segments, make_brief, write_project
from wenart2.build import recipe
from wenart2.inspect import __main__ as cli
from wenart2.inspect import drawn as dr
from wenart2.render import cameras, guide

W, H = 1536, 1024


@pytest.fixture(scope="module")
def built():
    brief = make_brief()
    model = recipe.build(brief)
    return brief, model, recipe.to_json(model.prisms)


def camera(position, target=(0.0, 0.0, 1.7), lens=30.0, shift_x=0.0, shift_y=0.0):
    return {"id": "ext_a", "kind": "exterior", "position": list(position), "target": list(target), "lens": lens, "sensor": 36.0,
            "shift_x": shift_x, "shift_y": shift_y, "clip": [0.3, 800.0], "aspect": W / H, "resolution": [W, H]}


def depth_of(cam, boxes):
    """Camera-axis depth of axis-aligned boxes (x0, y0, z0, x1, y1, z1), by ray casting (no shift): the Blender Z pass of a box scene."""
    f, r, u = (np.array(v) for v in cameras._basis(cam["position"], cam["target"]))
    th = cameras.SENSOR / 2 / cam["lens"]
    tv = th / cam["aspect"]
    px = (np.arange(W) + 0.5) / W * 2 - 1
    py = 1 - (np.arange(H) + 0.5) / H * 2
    d = f + (px[None, :, None] * th) * r + (py[:, None, None] * tv) * u          # (H, W, 3); d . f = 1, so t is the camera depth
    o = np.array(cam["position"], float)
    z = np.full((H, W), 1e10)
    for b in boxes:
        lo, hi = (np.array(b[:3]) - o), (np.array(b[3:]) - o)
        with np.errstate(divide="ignore", invalid="ignore"):
            t1, t2 = lo / d, hi / d
        tn, tf = np.nanmax(np.minimum(t1, t2), axis=-1), np.nanmin(np.maximum(t1, t2), axis=-1)
        z = np.where((tn <= tf) & (tn > 0), np.minimum(z, tn), z)
    return z


def write_view(build, cam, boxes):
    folder = build / "views" / cam["id"]
    folder.mkdir(parents=True, exist_ok=True)
    z = depth_of(cam, boxes)
    d16, near, far = guide.depth_png(z)
    guide.write_png(folder / "depth.png", d16)
    guide.write_png(folder / "lines.png", np.full((H, W), 255, np.uint8))
    (build / "cameras.json").write_text(json.dumps([{**cam, "depth_range_m": [near, far]}]))
    return folder


def box_of(prisms):
    pts = [np.array(p["ext"], float) for p in prisms if p["cls"] != "ground"]
    lo, hi = np.vstack(pts).min(0), np.vstack(pts).max(0)
    return (lo[0], lo[1], 0.0, hi[0], hi[1], max(p["z1"] for p in prisms if p["cls"] != "ground"))


def setup(tmp_path, built, cam, segs=None, boxes=None):
    tmp_path.mkdir(parents=True, exist_ok=True)
    root = write_project(tmp_path, built, drawn_segments() if segs is None else segs)
    folder = write_view(root / "build", cam, [box_of(built[2])] if boxes is None else boxes)
    return root, folder


def run(root):
    return dr.run(root / "build", root / "check", root / "ingest")


SOUTH_EAST = (11.0, -26.0, 1.7)          # south of the box (the front, the sheet's side "down") and a bit east


def dark(img, u, v, r=2):
    """Is there a black pixel within r px of (u, v)?"""
    a = np.asarray(img) < 128
    y0, x0 = int(round(v)), int(round(u))
    return bool(a[max(y0 - r, 0): y0 + r + 1, max(x0 - r, 0): x0 + r + 1].any())


def test_project_many_is_project():
    cam = camera((11.0, -26.0, 1.7), shift_x=-0.05, shift_y=0.1)
    rng = np.random.default_rng(1)
    P = rng.uniform([-6, -5, 0], [6, 5, 4], (20, 3))
    x, y, z = dr.project_many(cam, P)
    for i, p in enumerate(P):
        want = cameras.project(cam, p)
        assert (x[i], y[i], z[i]) == pytest.approx(want, abs=1e-9)


def test_the_drawn_window_lands_where_project_puts_it(tmp_path, built):
    cam = camera(SOUTH_EAST)
    root, folder = setup(tmp_path, built, cam)
    res = run(root)
    info = res["views"]["ext_a"]
    assert info["sheets"]["e1"]["faces_camera"] and info["drawn"] > 20 and info["occlusion"] == "depth.png"
    img = Image.open(folder / "drawn.png")
    assert img.size == (W, H) and img.mode == "L"
    # the window of the elevation: 2.0 .. 3.2 m along the front wall (world x -3 .. -1.8), 0.9 .. 2.3 m high, on the wall (y -3)
    corners = [(x, -3.0, z) for x in (-3.0, -1.8) for z in (0.9, 2.3)]
    for c in corners:
        px, py, _ = cameras.project(cam, c)
        assert dark(img, (px + 1) / 2 * W, (1 - py) / 2 * H, 2), c
    # along the top edge too: the middle of every edge
    for a, b in (((-3, 0.9), (-1.8, 0.9)), ((-3, 2.3), (-1.8, 2.3)), ((-3, 0.9), (-3, 2.3)), ((-1.8, 0.9), (-1.8, 2.3))):
        px, py, _ = cameras.project(cam, ((a[0] + b[0]) / 2, -3.0, (a[1] + b[1]) / 2))
        assert dark(img, (px + 1) / 2 * W, (1 - py) / 2 * H, 2)
    # the corners of the building's front face are there as well, and the rest of the picture is white
    assert (np.asarray(img) < 128).mean() < 0.05


def test_lines_drawn_adds_to_lines_in_the_same_polarity(tmp_path, built):
    cam = camera(SOUTH_EAST)
    root, folder = setup(tmp_path, built, cam)
    run(root)
    drawn_img, both = np.asarray(Image.open(folder / "drawn.png")), np.asarray(Image.open(folder / "lines_drawn.png"))
    assert both.shape == drawn_img.shape and np.array_equal(both, drawn_img)         # the lines picture was blank here
    # a lines picture with a mark of its own keeps it, and the result reads as black lines on white for lines_control
    lines = np.full((H, W), 255, np.uint8)
    lines[100:110, 100:400] = 0
    out = dr.add_to_lines(lines, drawn_img)
    assert (out[100:110, 100:400] == 0).all() and ((out < 128) | (drawn_img < 128)).sum() == (out < 128).sum()
    from wenart2.paint.controls import line_mask
    assert line_mask(out).sum() == (out < 128).sum()
    # the reverse polarity (white lines on black) stays so
    inv = dr.add_to_lines(255 - lines, drawn_img)
    assert np.array_equal(inv, 255 - out)


def test_a_dimension_line_beside_the_building_is_dropped(tmp_path, built):
    cam = camera(SOUTH_EAST)
    root, folder = setup(tmp_path, built, cam)
    base = run(root)["views"]["ext_a"]
    X = lambda m: (C + m) / U                                   # noqa: E731
    Y = lambda h: ZERO_Y + h / U                                # noqa: E731
    dims = np.array([(X(11.0), Y(0.0), X(11.0), Y(3.5)),        # a vertical dimension line 1 m beside the right wall
                     (X(0.0), Y(4.6), X(10.0), Y(4.6)),         # a horizontal one 1.1 m above the parapet
                     (X(-1.5), Y(0.0), X(-1.5), Y(3.5)),        # one beside the left wall
                     (X(0.0), Y(-0.6), X(10.0), Y(-0.6))])      # a line under the ground
    root2, folder2 = setup(tmp_path / "b", built, cam, np.vstack([drawn_segments(), dims]))
    got = run(root2)["views"]["ext_a"]
    assert got["drawn"] == base["drawn"]
    assert got["sheets"]["e1"]["dropped"]["off_building"] > base["sheets"]["e1"]["dropped"]["off_building"]
    assert got["sheets"]["e1"]["dropped"]["below_ground"] > base["sheets"]["e1"]["dropped"]["below_ground"]
    assert np.array_equal(np.asarray(Image.open(folder / "drawn.png")), np.asarray(Image.open(folder2 / "drawn.png")))
    # where the vertical dimension line would land the picture is white
    px, py, _ = cameras.project(cam, (6.0, -3.0, 1.5))
    assert not dark(Image.open(folder2 / "drawn.png"), (px + 1) / 2 * W, (1 - py) / 2 * H, 6)


def test_a_side_that_faces_away_adds_nothing(tmp_path, built):
    cam = camera((11.0, 26.0, 1.7))                              # north of the box: the front (south) wall faces away
    root, folder = setup(tmp_path, built, cam)
    info = run(root)["views"]["ext_a"]
    s = info["sheets"]["e1"]
    assert not s["faces_camera"] and s["dot"] < 0 and "drawn" not in s and info["drawn"] == 0
    assert (np.asarray(Image.open(folder / "drawn.png")) == 255).all()
    assert (folder / "lines_drawn.png").is_file()
    # a camera at the side (the wall seen edge on, dot about 0) draws nothing either
    cam2 = camera((40.0, -1.0, 1.7))
    root2, folder2 = setup(tmp_path / "b", built, cam2)
    assert not run(root2)["views"]["ext_a"]["sheets"]["e1"]["faces_camera"]


def test_a_part_in_front_hides_the_window(tmp_path, built):
    cam = camera(SOUTH_EAST)
    base_root, base_folder = setup(tmp_path, built, cam)
    base = run(base_root)["views"]["ext_a"]
    # a screen 8 m in front of the front wall, over the window's place in the picture (it is not in the prisms, only in the depth)
    screen = (-6.0, -12.0, 0.0, 3.0, -11.0, 5.0)
    root, folder = setup(tmp_path / "b", built, cam, boxes=[box_of(built[2]), screen])
    got = run(root)["views"]["ext_a"]
    assert got["sheets"]["e1"]["dropped"]["hidden"] > base["sheets"]["e1"]["dropped"]["hidden"] + 20
    assert got["drawn"] < base["drawn"]
    px, py, _ = cameras.project(cam, (-2.4, -3.0, 0.9))
    img = Image.open(folder / "drawn.png")
    assert not dark(img, (px + 1) / 2 * W, (1 - py) / 2 * H, 3)
    assert dark(Image.open(base_folder / "drawn.png"), (px + 1) / 2 * W, (1 - py) / 2 * H, 3)


def test_cli_prints_and_writes_drawn_json(tmp_path, built, capsys):
    root, folder = setup(tmp_path, built, camera(SOUTH_EAST))
    assert cli.main(["drawn", str(root / "build"), str(root / "check"), str(root / "ingest")]) == 0
    out = capsys.readouterr().out
    assert "ext_a: sheets e1 down; drawn" in out and "occlusion depth.png" in out
    j = json.loads((root / "build" / "drawn.json").read_text())
    assert set(j["views"]["ext_a"]["sheets"]["e1"]["dropped"]) == set(dr.REASONS)
    assert (folder / "drawn.png").is_file() and (folder / "lines_drawn.png").is_file()


def test_an_interior_camera_is_left_alone(tmp_path, built):
    cam = camera(SOUTH_EAST)
    root, folder = setup(tmp_path, built, cam)
    cams = json.loads((root / "build" / "cameras.json").read_text())
    cams[0]["kind"] = "interior"
    (root / "build" / "cameras.json").write_text(json.dumps(cams))
    assert run(root)["views"] == {} and not (folder / "drawn.png").exists()


# ---------------------------------------------------------------- roof hatching, dense fill, doubles

X = lambda m: (C + m) / U                                   # noqa: E731
Y = lambda h: ZERO_Y + h / U                                # noqa: E731


def hatch(x0, x1, h0, h1, step):
    """Horizontal hatch lines of a tiled roof, 0.1 m apart."""
    return np.array([(X(x0), Y(h), X(x1), Y(h)) for h in np.arange(h0, h1, step)])


def tiled_roof(prisms):
    """A roof block over the box: 3.5 .. 4.5 m high, over the whole footprint."""
    box = box_of(prisms)
    roof = {"cls": "roof", "z0": 3.5, "z1": 4.5, "storey": "K", "id": "roof:test", "inferred": False, "holes": [],
            "ext": [[box[0], box[1]], [box[3], box[1]], [box[3], box[4]], [box[0], box[4]]]}
    return prisms + [roof]


def test_a_hatched_roof_adds_nothing(tmp_path, built):
    cam = camera(SOUTH_EAST)
    prisms = tiled_roof(built[2])
    built2 = (built[0], built[1], prisms)
    boxes = [box_of(built[2])[:5] + (4.5,)]
    root, folder = setup(tmp_path, built2, cam, boxes=boxes)
    base = run(root)["views"]["ext_a"]
    roof_segs = np.vstack([drawn_segments(), hatch(0.5, 9.5, 3.6, 4.45, 0.1),            # tiles on the roof face
                           hatch(0.5, 9.5, 4.6, 4.9, 0.1)])                              # and above the eaves line, beside the roof
    root2, folder2 = setup(tmp_path / "b", built2, cam, roof_segs, boxes=boxes)
    got = run(root2)["views"]["ext_a"]
    assert got["sheets"]["e1"]["dropped"]["roof"] > base["sheets"]["e1"]["dropped"]["roof"] + 50
    assert got["drawn"] == base["drawn"]
    assert np.array_equal(np.asarray(Image.open(folder / "drawn.png")), np.asarray(Image.open(folder2 / "drawn.png")))
    # the same hatch on the wall below the roof is kept
    wall_hatch = np.vstack([drawn_segments(), hatch(4.0, 9.0, 0.3, 0.8, 0.1)])
    root3, _ = setup(tmp_path / "c", built2, cam, wall_hatch, boxes=boxes)
    assert run(root3)["views"]["ext_a"]["drawn"] > base["drawn"] + 20


def test_a_cell_full_of_hatch_ends_under_the_ink_share():
    size = (320, 320)
    # 60 vertical lines 2 px apart in the cell 64..96 (100 % ink), one lonely line in the cell 160..192
    dense = [[(65 + 0.5 * i, 66), (65 + 0.5 * i, 94)] for i in range(60)]
    lone = [[(170, 162), (170, 190)]]
    pts = np.array(dense + lone, float)
    seg = np.arange(len(pts))
    keep, n = dr.thin(pts, seg, size)
    ink = dr.draw_pieces(pts[keep], size) < 128
    cells = ink.reshape(10, 32, 10, 32).mean((1, 3))
    assert cells.max() <= dr.INK_MAX and n > 30 and keep[-1] and keep.sum() >= 3
    # a layer that is already thin is left alone, and thinning is stable
    keep2, n2 = dr.thin(pts[-1:], seg[-1:], size)
    assert keep2.all() and n2 == 0
    assert np.array_equal(keep, dr.thin(pts, seg, size)[0])


def test_thinning_keeps_whole_segments():
    size = (320, 320)
    # 40 horizontal segments of 8 pieces (4 px each) in one cell: a segment is kept whole or dropped whole
    pts = np.array([[(66 + 4 * j, 66 + 0.7 * i), (70 + 4 * j, 66 + 0.7 * i)] for i in range(40) for j in range(7)], float)
    seg = np.repeat(np.arange(40), 7)
    keep, n = dr.thin(pts, seg, size)
    per = keep.reshape(40, 7)
    assert n > 0 and (per.all(1) | ~per.any(1)).all()


def with_lines(root, folder, lines):
    Image.fromarray(lines).save(folder / "lines.png")


def test_a_drawn_line_on_a_model_line_is_not_doubled(tmp_path, built):
    cam = camera(SOUTH_EAST)
    root, folder = setup(tmp_path, built, cam)
    base = run(root)["views"]["ext_a"]
    first = np.asarray(Image.open(folder / "drawn.png")).copy()
    # the model's lines picture holds exactly these lines: nothing is drawn again
    with_lines(root, folder, first)
    got = run(root)["views"]["ext_a"]
    assert got["drawn"] == 0 and got["sheets"]["e1"]["dropped"]["double"] >= base["drawn"]
    assert (np.asarray(Image.open(folder / "drawn.png")) == 255).all()
    # the lines picture in the other polarity (white lines on black) counts as well
    with_lines(root, folder, 255 - first)
    assert run(root)["views"]["ext_a"]["drawn"] == 0
    # model lines 12 px off are not the same lines: everything stays
    shifted = np.roll(first, (12, 12), axis=(0, 1))
    with_lines(root, folder, shifted)
    assert run(root)["views"]["ext_a"]["drawn"] > 0.9 * base["drawn"]


def test_a_window_surround_beside_the_model_window_stays(tmp_path, built):
    cam = camera(SOUTH_EAST)
    surround = np.array([(X(x0), Y(h0), X(x1), Y(h0)) for x0, x1, h0 in ((1.85, 3.35, 0.75), (1.85, 3.35, 2.45))]
                        + [(X(x), Y(0.75), X(x), Y(2.45)) for x in (1.85, 3.35)])        # 0.15 m outside the window of the wall
    root, folder = setup(tmp_path, built, cam, np.vstack([drawn_segments(), surround]))
    # the model's lines: the window's four edges, as the camera sees them
    c = [cameras.project(cam, (x, -3.0, z)) for x, z in ((-3.0, 0.9), (-1.8, 0.9), (-1.8, 2.3), (-3.0, 2.3))]
    px = np.array([[(x + 1) / 2 * W, (1 - y) / 2 * H] for x, y, _ in c])
    lines = dr.draw_pieces(np.stack([px, np.roll(px, -1, axis=0)], axis=1), (W, H))
    with_lines(root, folder, lines)
    run(root)
    img = Image.open(folder / "drawn.png")
    # the surround's left edge (world x -3.15) is drawn, the window's own left edge (world x -3.0) is the model's line alone
    sx, sy, _ = cameras.project(cam, (-3.15, -3.0, 1.6))
    wx, wy, _ = cameras.project(cam, (-3.0, -3.0, 1.6))
    assert dark(img, (sx + 1) / 2 * W, (1 - sy) / 2 * H, 1)
    assert not dark(img, (wx + 1) / 2 * W, (1 - wy) / 2 * H, 1)


def test_drawn_on_clay_is_written_with_the_layer_in_red(tmp_path, built):
    cam = camera(SOUTH_EAST)
    root, folder = setup(tmp_path, built, cam)
    clay = np.full((H, W, 3), 200, np.uint8)
    Image.fromarray(clay).save(folder / "clay.png")
    run(root)
    out = np.asarray(Image.open(folder / "drawn_on_clay.png"))
    layer = np.asarray(Image.open(folder / "drawn.png")) < 128
    assert layer.any() and (out[layer] == (255, 0, 0)).all() and (out[~layer] == 200).all()


def test_gaps_between_railing_bars_take_the_railings_depth():
    from wenart2.inspect import drawn
    classes = ["railing", "wall"]
    cls = np.full((40, 60), 1)                               # a wall at depth 0 ...
    z = np.zeros((40, 60), np.float32)
    for x in range(10, 50, 6):                               # ... behind bars every 6 px (0.12 m) at depth 2
        cls[10:30, x], z[10:30, x] = 0, 2.0
    out, kind = drawn.close_railings(z, cls, classes)
    assert (out[12:28, 10:47] == 2.0).all() and (kind[12:28, 10:47] == 0).all()   # between the bars: the railing's depth and class
    assert out[5, 30] == 0.0 and out[20, 58] == 0.0 and kind[5, 30] == 1          # away from the railing: the wall stays
    assert drawn.close_railings(z, cls, ["wall"])[0] is z                         # no railing class: unchanged


def test_where_the_drawing_is_in_detail_the_models_lines_go():
    from wenart2.inspect import drawn
    size = (128, 64)
    bars = np.array([[[x, 2.0], [x, 30.0]] for x in range(2, 30, 3)], float)       # a dense block in the first cell
    one = np.array([[[70.0, 40.0], [100.0, 40.0]]])                                 # one line elsewhere
    rich = drawn.rich_cells(np.concatenate([bars, one]), size)
    assert rich[0, 0] and rich.sum() == 1
    lines = np.full((64, 128), 255, np.uint8)
    lines[10, :] = 0                                                                # a model line across the whole picture
    out = drawn.without_cells(lines, rich)
    assert (out[10, :32] == 255).all() and (out[10, 32:] == 0).all()


def test_on_glass_only_straight_bars_stay(tmp_path):
    """The symbols a drawing puts on glass (diagonals, short strokes) are dropped; an upright bar and lines on the wall stay."""
    from wenart2.inspect import drawn
    side = object.__new__(drawn.Side)
    H = W = 200
    side.fr = SimpleNamespace(w=W, h=H, ppm=50.0, uv=lambda X, Hh: (np.asarray(X) * 50.0, H - np.asarray(Hh) * 50.0))
    side.m = SimpleNamespace(ground=0.0, s=1.0, c=0.0, side_to_world_xy=lambda along, dep: (along, dep))
    side.zbuf = np.zeros((H, W), np.float32)
    side.cls = np.zeros((H, W), int)                         # class 0 wall ...
    side.cls[50:150, 50:150] = 1                             # ... with a pane (class 1) in the middle: x and height 1 to 3 m
    side.roof, side.panes = -1, [1]
    side.eaves_row = np.full(W, -1e9)
    mask = np.ones((H, W), bool)
    side.dist, side.lab = np.zeros((H, W), np.float32), np.arange(1, H * W + 1).reshape(H, W)
    side.coords = np.argwhere(mask)
    side.dropped = {k: 0 for k in drawn.REASONS}
    segs = np.array([[2.0, 1.2, 2.0, 2.8],                   # an upright glazing bar on the pane: stays
                     [1.2, 1.2, 2.8, 2.8],                   # a diagonal across the pane: a symbol
                     [1.5, 2.0, 1.6, 2.0],                   # a 10 cm stroke on the pane: a symbol
                     [0.2, 0.2, 0.9, 0.9]])                  # a diagonal on the wall: stays
    A, B = side._pieces(segs)
    kept = set(side.seg.tolist())
    assert kept == {0, 3} and side.dropped["mark"] > 0


def test_lines_on_a_roof_like_extra_stay(tmp_path, built):
    """The same lines on the roof block: dropped as hatch on the plain roof, kept when that block is an extra the inspector added."""
    cam = camera(SOUTH_EAST)
    boxes = [box_of(built[2])[:5] + (4.5,)]
    lines = np.vstack([drawn_segments(), hatch(2.0, 8.0, 3.7, 4.4, 0.35)])          # two long lines on the block's front face
    plain = tiled_roof(built[2])
    root, _ = setup(tmp_path, (built[0], built[1], plain), cam, lines, boxes=boxes)
    a = run(root)["views"]["ext_a"]
    added = plain[:-1] + [dict(plain[-1], id="extra:x1")]
    root2, _ = setup(tmp_path / "b", (built[0], built[1], added), cam, lines, boxes=boxes)
    b = run(root2)["views"]["ext_a"]
    assert b["drawn"] > a["drawn"] + 10 and b["sheets"]["e1"]["dropped"]["roof"] < a["sheets"]["e1"]["dropped"]["roof"]


def test_hatch_on_the_slope_of_an_extra_goes_like_hatch_on_the_roof(tmp_path, built):
    """A wing's own roof is an extra with slopes: the tiles drawn on a slope are hatch there too, only upright faces keep their lines."""
    cam = camera(SOUTH_EAST)
    x0, y0, _, x1, y1, _ = box_of(built[2])
    boxes = [(x0, y0, 0.0, x1, y1, 5.5)]
    lines = np.vstack([drawn_segments(), hatch(2.0, 8.0, 3.7, 4.4, 0.35)])
    verts = [[x0, y0, 3.5], [x1, y0, 3.5], [x1, y1, 3.5], [x0, y1, 3.5], [(x0 + x1) / 2, (y0 + y1) / 2, 5.5]]   # a pyramid: slopes to all sides
    hip = {"cls": "roof", "z0": 3.5, "z1": 5.5, "storey": "K", "id": "roof:test", "inferred": False,
           "mesh": {"verts": verts, "faces": [[0, 1, 4], [1, 2, 4], [2, 3, 4], [3, 0, 4], [3, 2, 1, 0]]}}
    root, _ = setup(tmp_path, (built[0], built[1], built[2] + [hip]), cam, lines, boxes=boxes)
    a = run(root)["views"]["ext_a"]
    root2, _ = setup(tmp_path / "b", (built[0], built[1], built[2] + [dict(hip, id="extra:x1")]), cam, lines, boxes=boxes)
    b = run(root2)["views"]["ext_a"]
    assert a["sheets"]["e1"]["dropped"]["roof"] > 0
    assert b["sheets"]["e1"]["dropped"]["roof"] == a["sheets"]["e1"]["dropped"]["roof"] and b["drawn"] == a["drawn"]
