"""The model seen from the side of an elevation sheet, on a synthetic box: 10 x 6 m, one storey of 3 m, drawing units of 1 cm,
a window on the plan's bottom wall (south, seen from outside left to right = plan x) and another on the top wall."""
import json

import numpy as np
import pytest
from PIL import Image

from wenart2.build import recipe
from wenart2.inspect import __main__ as cli
from wenart2.inspect import elevation as el
from wenart2.inspect.mapping import SideMap

U = 0.01
OX, OY = 5000.0, 7000.0          # the plan's anchor (bottom left corner of the box), drawing units
C = 3000.0                       # elevation x (m) = along + C
ZERO_Y = 900.0                   # sheet y of level 0.00


def item(**k):
    return {"ev": {"sheet": "p"}, "conf": 0.9, "by": "model", **k}


def window(oid, x0_m, w, y_m):
    return item(id=oid, kind="window", at=[[OX + x0_m * 100, OY + y_m * 100], [OX + (x0_m + w) * 100, OY + y_m * 100]],
                rooms=["r", "out"], width=w, height=1.4, sill=0.9)


def make_brief(direction=1):
    return {"project": "box", "unit_m": U,
            "sheets": [item(id="p", role="plan", region=[OX - 100, OY - 100, OX + 1100, OY + 700]),
                       item(id="e1", role="elevation", side="south", region=[(C - 2) / U, ZERO_Y - 100, (C + 12) / U, ZERO_Y + 600],
                            zero_y=ZERO_Y)],
            "storeys": [item(name="K", level=0.0, height=3.0, sheet="p", anchor={"name": "A", "at": [OX, OY]},
                             outline=[[OX, OY], [OX + 1000, OY], [OX + 1000, OY + 600], [OX, OY + 600]],
                             openings=[window("W1", 2.0, 1.2, 0.0), window("W2", 6.0, 1.2, 6.0)])],
            "roof": item(form="flat", pitch=None, overhang=None, parapet=None, ridge=None),
            "site": item(north=None, street_side="down", ground_level=0.0),
            "facade": {"sides": [{"side": "front", "sheet": "e1", "openings": [
                {"storey": "K", "kind": "window", "x": (C + 2.6) / U, "width": 1.2, "height": 1.4, "sill": 0.9, "shape": "rect"}]}]}}


CHECK = {"facade": {"sides": {"e1": {"plan_side": "down", "direction": 1, "offset_m": C}}}}


def drawn_segments():
    """The elevation as an architect draws it: the box 0..10 m, 0..3.5 m (parapet), the window 2..3.2 m, 0.9..2.3 m, the ground line."""
    def r(x0, h0, x1, h1):
        X = lambda a: (C + a) / U
        Y = lambda h: ZERO_Y + h / U
        return [(X(x0), Y(h0), X(x1), Y(h0)), (X(x1), Y(h0), X(x1), Y(h1)), (X(x1), Y(h1), X(x0), Y(h1)), (X(x0), Y(h1), X(x0), Y(h0))]
    segs = r(0, 0, 10, 3.5) + r(2, 0.9, 3.2, 2.3) + [((C - 2) / U, ZERO_Y, (C + 12) / U, ZERO_Y)]
    return np.array(segs)


@pytest.fixture(scope="module")
def built():
    brief = make_brief()
    model = recipe.build(brief)
    return brief, model, recipe.to_json(model.prisms)


def test_mapping_round_trip(built):
    brief, model, _ = built
    for s in (1, -1):
        m = SideMap(brief, {"facade": {"sides": {"e1": {"plan_side": "down", "direction": s, "offset_m": C}}}}, "e1", model.origin)
        x, y = np.array([C / U + 123.0, C / U + 800.0]), np.array([ZERO_Y + 10.0, ZERO_Y + 250.0])
        along, h = m.sheet_to_side(x, y)
        x2, y2 = m.side_to_sheet(along, h)
        assert np.allclose(x2, x) and np.allclose(y2, y)
        assert np.allclose(h, [0.1, 2.5])
    m = SideMap(brief, CHECK, "e1", model.origin)
    assert tuple(m.n) == (0.0, -1.0) and tuple(m.t) == (1.0, 0.0)
    # the window of plan W1 stands 2.0 .. 3.2 m from the anchor; its centre is where the elevation draws it
    w = next(o for o in model.openings if o["id"] == "W1")
    along, h = m.world_to_side(w["mid"][0], w["mid"][1], 1.6)
    assert float(along) == pytest.approx(2.6, abs=1e-6) and float(h) == pytest.approx(1.6)
    assert float(m.sheet_to_side((C + 2.6) / U, ZERO_Y + 160)[0]) == pytest.approx(2.6)
    X, _ = m.world_to_elev(w["mid"][0], w["mid"][1], 1.6)
    assert float(X) == pytest.approx(C + 2.6)


def frame_of(m):
    return el.Frame(C - 2.0, C + 12.0, -1.0, 5.5)


def test_model_window_sits_at_the_drawn_place(built):
    brief, model, prisms = built
    m = SideMap(brief, CHECK, "e1", model.origin)
    fr = frame_of(m)
    r = el.render_model(prisms, m, fr)
    glass = r["cls"] == r["classes"].index("glass")
    ys, xs = np.nonzero(glass)
    # the glass is inside the frame bars: 2.05 .. 3.15 m, 0.95 .. 2.25 m
    for got, want in ((xs.min(), (C + 2.05 - fr.x0) * fr.ppm), (xs.max() + 1, (C + 3.15 - fr.x0) * fr.ppm),
                      (ys.min(), (fr.h1 - 2.25) * fr.ppm), (ys.max() + 1, (fr.h1 - 0.95) * fr.ppm)):
        assert abs(got - want) <= 2
    # only the front window shows: the glass of the back wall (6.0 .. 7.2 m from the left, mirrored it would be 2.8 .. 4.0) is hidden
    assert xs.max() < (C + 3.3 - fr.x0) * fr.ppm and xs.min() > (C + 1.9 - fr.x0) * fr.ppm


def test_hidden_prisms_do_not_show(built):
    brief, model, prisms = built
    m = SideMap(brief, CHECK, "e1", model.origin)
    fr = frame_of(m)
    hidden = {"cls": "roof", "z0": 0.5, "z1": 2.5, "storey": "K", "id": "inside", "inferred": False,
              "ext": [[-1.0, -1.0], [1.0, -1.0], [1.0, 1.0], [-1.0, 1.0]], "holes": []}     # inside the box, behind the front wall
    ids = el.render_model(prisms + [hidden], m, fr)["ids"]
    assert not (ids == len(prisms)).any()
    # taken in front of the wall it shows
    near = dict(hidden, ext=[[-1.0, -8.0], [1.0, -8.0], [1.0, -7.0], [-1.0, -7.0]])
    assert (el.render_model(prisms + [near], m, fr)["ids"] == len(prisms)).any()


def test_below_ground_is_not_drawn(built):
    brief, model, prisms = built
    m = SideMap(brief, CHECK, "e1", model.origin)
    fr = frame_of(m)
    r = el.render_model(prisms, m, fr)
    assert not r["mask"][r["row_ground"] + 1:].any() and r["mask"][: r["row_ground"]].any()


def write_project(tmp_path, built, segs):
    brief, model, prisms = built
    for d in ("build", "check", "ingest"):
        (tmp_path / d).mkdir(exist_ok=True)
    (tmp_path / "build" / "prisms.json").write_text(json.dumps(prisms))
    (tmp_path / "check" / "brief.json").write_text(json.dumps(brief))
    (tmp_path / "check" / "check.json").write_text(json.dumps(CHECK))
    np.savez(tmp_path / "ingest" / "e1.segments.npz", seg=segs)
    return tmp_path


def test_a_tag_is_a_small_ring_round_a_short_text_and_can_be_left_out(tmp_path, built):
    """A flat-number circle is the sheet's own mark: the paint guide leaves it out, the same ring without a text stays."""
    import math
    brief, model, _ = built
    m = el.SideMap(brief, CHECK, "e1", model.origin)

    def ring(cx, cy, r=20.0, n=16):                                # drawing units of 1 cm: a circle of 0.4 m
        p = [(cx + r * math.cos(2 * math.pi * k / n), cy + r * math.sin(2 * math.pi * k / n)) for k in range(n + 1)]
        return [[*p[k], *p[k + 1]] for k in range(n)]

    box = drawn_segments()
    segs = np.array(list(box) + ring(300300, ZERO_Y + 150) + ring(300700, ZERO_Y + 150))
    ent = np.array([0] * len(box) + [1] * 16 + [2] * 16, np.int32)
    root = write_project(tmp_path, built, segs)
    np.savez(root / "ingest" / "e1.segments.npz", seg=segs, seg_ent=ent)
    (root / "ingest" / "e1.json").write_text(json.dumps({"id": "e1", "texts": [
        {"text": "3", "x": 300295.0, "y": ZERO_Y + 145.0}, {"text": "ÖN GÖRÜNÜŞ", "x": 300700.0, "y": ZERO_Y + 150.0}]}))
    assert len(el.sheet_segments(root / "ingest", brief, m)) == len(segs)
    assert len(el.sheet_segments(root / "ingest", brief, m, tags=False)) == len(segs) - 16      # only the ring round "3" goes


def test_cli_pictures_offsets_and_silhouettes(tmp_path, built, capsys):
    root = write_project(tmp_path, built, drawn_segments())
    out = tmp_path / "out"
    assert cli.main(["elevations", str(root / "build"), str(root / "check"), str(root / "ingest"), "--out", str(out)]) == 0
    res = json.loads((out / "elevations.json").read_text())["sheets"]["e1"]
    o = res["openings"]
    assert o["n"] == 1 and o["missing_in_model"] == 0 and o["worst_abs_m"] <= 0.02
    s = res["silhouette"]
    assert s["measure_usable"] and s["model_covers_drawing"] > 0.97 and s["model_outside_drawing"] < 0.03
    sizes = {Image.open(out / f"e1_{k}.png").size for k in ("drawing", "model", "overlay")}
    assert len(sizes) == 1
    assert "e1 front/down" in capsys.readouterr().out
    # the overlay holds the drawing's blue and the model's orange
    ov = np.array(Image.open(out / "e1_overlay.png"))
    assert (np.all(ov == el.ORANGE, axis=-1)).any() and (ov[..., 2] > 200).any()


def test_a_drawing_with_a_hole_in_its_outline_is_flagged(tmp_path, built):
    segs = drawn_segments()
    keep = [i for i, s in enumerate(segs) if not (abs(s[0] - s[2]) < 1e-9 and abs(s[0] - (C + 10) / U) < 1e-6)]   # no right wall
    root = write_project(tmp_path, built, segs[keep])
    res = el.run(root / "build", root / "check", root / "ingest", tmp_path / "out")["sheets"]["e1"]["silhouette"]
    assert not res["measure_usable"] and "not usable" in res["note"]


def test_a_sheet_border_is_not_the_buildings_outline():
    from types import SimpleNamespace
    from wenart2.inspect import elevation as el
    m = SimpleNamespace(ground=0.0)
    house = np.array([[0, 0, 0, 6], [0, 6, 10, 6], [10, 6, 10, 0], [0, 0, 10, 0]], float)             # the drawn building: 10 m wide, 6 m high
    border = np.array([[-3, -1, -3, 12], [13, -1, 13, 12], [-3, 12, 13, 12],                          # a border 3 m round it ...
                       [-3.3, -1, -3.3, 12.3], [13.3, -1, 13.3, 12.3], [-3.3, 12.3, 13.3, 12.3]], float)   # ... drawn twice
    porch = np.array([[-2.5, 0, -2.5, 3], [-2.5, 3, 0, 3.6]], float)                                  # a real porch 2.5 m beside the wall stays
    got = el.without_frame(np.vstack([house, border, porch]), m, 0.0, 10.0, 6.0)
    assert len(got) == len(house) + len(porch)
    assert el.without_frame(np.vstack([house, porch]), m, 0.0, 10.0, 6.0).shape == (6, 4)             # nothing to drop: unchanged


def test_a_sides_outward_direction_is_square_to_its_wall_whatever_the_north_arrow_says():
    """real13's north arrow leans 30 degrees off the plan's axes: the side elevation then counted as facing the street
    camera, and its words went into that view's prompt."""
    from wenart2.inspect.mapping import wall_directions
    brief = make_brief()
    side = next(s for s in brief["facade"]["sides"] if s["sheet"] == "e1")
    brief["site"] = {**(brief.get("site") or {}), "north": 30.0}
    n, t = wall_directions(brief, {**side, "side": "south"}, "down")
    assert abs(float(n @ t)) < 1e-9 and abs(float(np.hypot(*n)) - 1) < 1e-9
    assert np.allclose(n, (0.0, -1.0), atol=1e-6)               # the south wall of the box runs along x: its view is along y
