"""The elevation's lines in perspective, on the synthetic box of test_inspect_elevation (10 x 6 x 3.5 m, a window on the south wall)."""
import json
import math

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
