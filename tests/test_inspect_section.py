"""The model cut along a section line and laid over the section sheet (inspect/section.py), on a synthetic box: 10 x 6 m, one
storey of 3 m, drawing units of 1 cm, cut through its middle along x, looking up the plan (+y). The section sheet K draws
the box's west face at x 2000 and its east face at x 3000, level 0.00 at y 500."""
import json

import numpy as np
import pytest
from PIL import Image

from wenart2.build import recipe
from wenart2.inspect import __main__ as cli
from wenart2.inspect import elevation as el
from wenart2.inspect import section as sc

U = 0.01
OX, OY = 5000.0, 7000.0
ZERO_Y = 500.0
ITEM = {"ev": {"sheet": "p"}, "conf": 0.9, "by": "model"}


def make_brief():
    return {"project": "box", "unit_m": U,
            "sheets": [{"id": "p", "role": "plan", "region": [OX - 100, OY - 100, OX + 1100, OY + 700], **ITEM},
                       {"id": "K", "role": "section", "region": [1700, 300, 3300, 1200], "zero_y": ZERO_Y, **ITEM},
                       {"id": "K2", "role": "section", "region": [4000, 300, 5600, 1200], **ITEM}],
            "storeys": [{"name": "K", "level": 0.0, "height": 3.0, "sheet": "p", "anchor": {"name": "A", "at": [OX, OY], **ITEM},
                         "outline": [[OX, OY], [OX + 1000, OY], [OX + 1000, OY + 600], [OX, OY + 600]], **ITEM}],
            "roof": {"form": "flat", "pitch": None, "overhang": None, "parapet": None, "ridge": None, **ITEM},
            "site": {"north": None, "street_side": "down", "ground_level": 0.0, **ITEM}}


def section(**k):
    s = {"sheet": "K", "name": "A-A", "line": [[OX - 100, OY + 300], [OX + 1100, OY + 300]], "plan_storey": "K",
         "looks": [OX + 500, OY + 500], "ties": [{"x": 2000.0, "plan": [OX, OY + 300], "what": "west face"},
                                                 {"x": 3000.0, "plan": [OX + 1000, OY + 300], "what": "east face"}],
         "zero_y": ZERO_Y, "unit_m": U, **ITEM}
    s.update(k)
    return s


@pytest.fixture(scope="module")
def built():
    brief = make_brief()
    model = recipe.build(brief)
    return brief, model, recipe.to_json(model.prisms)


def extent(prisms):
    solid = [p for p in prisms if p["cls"] != "ground"]
    return min(p["z0"] for p in solid), max(p["z1"] for p in solid)


def test_the_map_puts_the_ties_on_the_sheet(built):
    brief, model, _ = built
    m = sc.SectionMap(brief, section(), model.origin)
    assert tuple(m.n) == (0.0, -1.0) and tuple(m.t) == (1.0, 0.0) and m.s == 1.0 == m.s_looks
    assert [t["residual_m"] for t in m.ties] == [0.0, 0.0] and [t["along_m"] for t in m.ties] == [1.0, 11.0]
    along, h = m.sheet_to_side(np.array([2000.0, 3000.0]), np.array([ZERO_Y, ZERO_Y + 300]))
    assert np.allclose(along, [1.0, 11.0]) and np.allclose(h, [0.0, 3.0])
    X, _ = m.world_to_elev(*m.plan_to_world([[OX + 1000, OY]])[0], 0.0)
    assert float(X) == pytest.approx(30.0)


def test_a_box_cut_through_its_middle_shows_its_cross_section_with_the_cut_faces_in_the_plane(built):
    brief, model, prisms = built
    m = sc.SectionMap(brief, section(), model.origin)
    cut = sc.cut_prisms(prisms, m)
    solid = [p for p in cut if p["cls"] != "ground"]
    pts = np.vstack([np.array(p["ext"]) for p in solid])
    d = (pts - m.anchor) @ m.n
    assert (d <= 1e-6).all() and (np.abs(d) < 1e-6).sum() >= 4          # all on the `looks` side; some edges in the plane
    foot, top = extent(solid)
    m.ground = foot
    fr = el.Frame(18.0, 32.0, foot - 1.0, top + 1.0)
    r = el.render_model(cut, m, fr)
    ys, xs = np.nonzero(r["mask"])
    assert abs(xs.min() - 200) <= 1 and abs(xs.max() + 1 - 1200) <= 1
    assert abs(ys.min() - fr.row(top)) <= 1 and abs(ys.max() + 1 - fr.row(foot)) <= 1
    assert r["mask"][ys.min(): ys.max() + 1, xs.min(): xs.max() + 1].mean() > 0.999          # the box's cross-section, filled
    oncut = r["mask"] & (np.abs(r["depth"] - m.cut_depth) < sc.CUT_TOL_M)
    u = lambda X: int((X - fr.x0) * fr.ppm)                               # noqa: E731
    assert oncut[fr.row(1.5), u(20.05)] and oncut[fr.row(1.5), u(29.95)]  # the end walls are cut
    assert oncut[fr.row(-0.1), u(25.0)]                                   # the floor slab is cut
    assert not oncut[fr.row(1.5), u(25.0)]                                # the room: the back wall behind the cut


def test_looking_the_other_way_mirrors_the_picture_and_the_ties_run_backwards():
    """Plain prisms in world metres (unit 1, origin 0): a 10 x 6 m box and a 2 x 2 m tower at its west end, cut along y = 0."""
    brief = {"unit_m": 1.0, "sheets": [{"id": "K", "role": "section", "region": None, "zero_y": 0.0}],
             "storeys": [{"name": "K", "level": 0.0, "height": 3.0, "sheet": "p"}], "site": {}}
    box = lambda x0, y0, x1, y1, z1: {"cls": "wall", "z0": 0.0, "z1": z1, "storey": "K", "id": "b",       # noqa: E731
                                       "ext": [[x0, y0], [x1, y0], [x1, y1], [x0, y1]], "holes": []}
    prisms = [box(0, -3, 10, 3, 3.0), box(0, -1, 2, 1, 6.0)]
    line = [[-6.0, 0.0], [16.0, 0.0]]
    a = sc.SectionMap(brief, {"sheet": "K", "line": line, "plan_storey": "K", "looks": [5.0, 5.0],
                              "ties": [{"x": 100.0, "plan": [0, 0]}, {"x": 110.0, "plan": [10, 0]}]}, (0.0, 0.0))
    b = sc.SectionMap(brief, {"sheet": "K", "line": line, "plan_storey": "K", "looks": [5.0, -5.0],
                              "ties": [{"x": 110.0, "plan": [0, 0]}, {"x": 100.0, "plan": [10, 0]}]}, (0.0, 0.0))
    assert (a.s, b.s) == (1.0, -1.0) and b.s_looks == -1.0 and b.notes == [] and [t["residual_m"] for t in b.ties] == [0.0, 0.0]
    fr = el.Frame(98.0, 112.0, -1.0, 7.0)
    ma = el.render_model(sc.cut_prisms(prisms, a), a, fr)["mask"]
    mb = el.render_model(sc.cut_prisms(prisms, b), b, fr)["mask"]
    assert ma.any() and (ma != mb[:, ::-1]).sum() <= ma.shape[0]          # mirrored, but for one column of edge pixels
    tower = fr.row(5.0)
    cols = np.nonzero(ma[tower])[0]
    assert cols.min() == pytest.approx(200, abs=1) and cols.max() < 400   # the tower stands at the left looking +y ...
    assert np.nonzero(mb[tower])[0].min() >= 999                         # ... and at the right looking -y


def test_a_mesh_prism_is_clipped_and_closed_with_a_cap():
    v = [[0, -1, 0], [2, -1, 0], [2, 1, 0], [0, 1, 0], [0, -1, 2], [2, -1, 2], [2, 1, 2], [0, 1, 2]]
    f = [[0, 3, 2, 1], [4, 5, 6, 7], [0, 1, 5, 4], [1, 2, 6, 5], [2, 3, 7, 6], [3, 0, 4, 7]]     # a 2 m cube, faces outward

    def volume(verts, faces):
        V = np.asarray(verts, float)
        return sum(float(np.dot(V[q[0]], np.cross(V[q[i]], V[q[i + 1]]))) for q in faces for i in range(1, len(q) - 1)) / 6

    assert volume(v, f) == pytest.approx(8.0)
    p0, t, n = np.array([-5.0, 0.0]), np.array([1.0, 0.0]), np.array([0.0, -1.0])
    verts, faces = sc.clip_mesh(v, f, p0, t, n)
    assert volume(verts, faces) == pytest.approx(4.0)                     # half the cube, closed
    assert min(q[1] for q in verts) >= -1e-9
    cap = [q for q in faces if all(abs(verts[i][1]) < 1e-9 for i in q)]
    area = sum(0.5 * np.linalg.norm(np.cross(np.subtract(verts[q[1]], verts[q[0]]), np.subtract(verts[q[2]], verts[q[0]]))) for q in cap)
    assert area == pytest.approx(4.0)
    # a mesh prism through cut_prisms keeps its class and draws its cap in the plane
    brief = {"unit_m": 1.0, "sheets": [{"id": "K", "role": "section", "region": None, "zero_y": 0.0}],
             "storeys": [{"name": "K", "level": 0.0, "height": 3.0, "sheet": "p"}], "site": {}}
    m = sc.SectionMap(brief, {"sheet": "K", "line": [[-5, 0], [5, 0]], "plan_storey": "K", "looks": [0, 4],
                              "ties": [{"x": 0.0, "plan": [-5, 0]}, {"x": 10.0, "plan": [5, 0]}]}, (0.0, 0.0))
    [p] = sc.cut_prisms([{"cls": "roof", "z0": 0.0, "z1": 2.0, "storey": "K", "id": "r", "mesh": {"verts": v, "faces": f}}], m)
    assert p["cls"] == "roof" and volume(p["mesh"]["verts"], p["mesh"]["faces"]) == pytest.approx(4.0)
    r = el.render_model([p], m, el.Frame(3.0, 9.0, -1.0, 3.0))
    assert (r["mask"] & (np.abs(r["depth"] - m.cut_depth) < sc.CUT_TOL_M)).sum() == pytest.approx(r["mask"].sum(), rel=0.02)


def test_a_sloped_prism_keeps_its_planes():
    keep = sc._half_plane(np.array([-5.0, 0.0]), np.array([1.0, 0.0]), np.array([0.0, -1.0]))
    p = {"cls": "roof", "z0": 3.0, "z1": 5.0, "z1_plane": [4.0, 0.0, 0.5], "storey": "K", "id": "r",
         "ext": [[0, -2], [4, -2], [4, 2], [0, 2]], "holes": []}
    [q] = sc.clip_flat(p, keep)
    assert q["z1_plane"] == [4.0, 0.0, 0.5] and q["z1"] == pytest.approx(5.0) and min(y for _, y in q["ext"]) == pytest.approx(0.0)


def test_a_section_read_on_a_shifted_plan_cuts_the_same_place(built):
    """The storey of another plan sheet, drawn 4000 units to the right: its points are shifted onto the anchor as the build does."""
    brief, model, _ = built
    b2 = json.loads(json.dumps(brief))
    b2["storeys"].append({"name": "K1", "level": 3.0, "height": 3.0, "sheet": "p1", "anchor": {"name": "A", "at": [OX + 4000, OY], **ITEM},
                          "outline": [[OX + 4000, OY], [OX + 5000, OY], [OX + 5000, OY + 600], [OX + 4000, OY + 600]], **ITEM})
    origin = recipe.build(b2).origin
    m0 = sc.SectionMap(b2, section(), origin)
    s1 = section(plan_storey="K1", line=[[OX + 3900, OY + 300], [OX + 5100, OY + 300]], looks=[OX + 4500, OY + 500],
                 ties=[{"x": 2000.0, "plan": [OX + 4000, OY + 300]}, {"x": 3000.0, "plan": [OX + 5000, OY + 300]}])
    m1 = sc.SectionMap(b2, s1, origin)
    assert np.allclose(m0.anchor, m1.anchor) and m0.c == pytest.approx(m1.c)


def test_a_quarter_size_sheet_scales_heights_too(built):
    brief, model, _ = built
    m = sc.SectionMap(brief, section(unit_m=None, ties=[{"x": 2000.0, "plan": [OX, OY + 300]}, {"x": 2250.0, "plan": [OX + 1000, OY + 300]}]),
                      model.origin)
    assert m.unit_m == pytest.approx(0.04) and m.height_unit_m == pytest.approx(0.04)
    assert float(m.sheet_to_side(2250.0, ZERO_Y + 75.0)[1]) == pytest.approx(3.0)
    with pytest.raises(sc.SectionError):            # ties that disagree by 0.5 m: no map
        sc.SectionMap(brief, section(ties=[{"x": 2000.0, "plan": [OX, OY + 300]}, {"x": 2550.0, "plan": [OX + 500, OY + 300]},
                                           {"x": 3000.0, "plan": [OX + 1000, OY + 300]}]), model.origin)


def write_project(tmp_path, built):
    brief, model, prisms = built
    brief = dict(brief, sections=[section(), section(sheet="K2", name="B-B", zero_y=None)])
    for d in ("build", "check", "ingest"):
        (tmp_path / d).mkdir(exist_ok=True)
    (tmp_path / "build" / "prisms.json").write_text(json.dumps(prisms))
    (tmp_path / "check" / "brief.json").write_text(json.dumps(brief))
    foot, top = extent(prisms)
    y = lambda h: ZERO_Y + h / U                                          # noqa: E731
    segs = [(2000, y(foot), 3000, y(foot)), (3000, y(foot), 3000, y(top)), (3000, y(top), 2000, y(top)), (2000, y(top), 2000, y(foot)),
            (1800, y(0.0), 3200, y(0.0))]
    np.savez(tmp_path / "ingest" / "K.segments.npz", seg=np.array(segs, float))
    (tmp_path / "ingest" / "K.json").write_text(json.dumps({"id": "K", "texts": [
        {"text": "±0.00(78.00)", "x": 1900.0, "y": ZERO_Y + 5}, {"text": "+3.04", "x": 1900.0, "y": y(3.0)},
        {"text": "12", "x": 2500.0, "y": 600.0}, {"text": "-0.70", "x": 9000.0, "y": 600.0}]}))
    return tmp_path


def test_cli_pictures_scores_and_levels(tmp_path, built, capsys):
    root = write_project(tmp_path, built)
    out = tmp_path / "out"
    assert cli.main(["sections", str(root / "build"), str(root / "check"), str(root / "ingest"), "--out", str(out)]) == 0
    res = json.loads((out / "sections.json").read_text())
    assert res["skipped"] == [{"sheet": "K2", "name": "B-B", "why": "no zero_y"}]
    k = res["sections"]["K"]
    assert k["direction"] == 1.0 and [t["residual_m"] for t in k["ties"]] == [0.0, 0.0] and k["cut_area_m2"] > 1.0
    s = k["silhouette"]
    assert s["measure_usable"] and s["model_covers_drawing"] > 0.97 and s["model_outside_drawing"] < 0.03 and s["model_iou"] > 0.95
    assert k["levels"] == [{"storey": "K", "model_floor_m": 0.0, "mark_m": 0.0, "diff_m": 0.0}]
    assert sc.levels(json.loads((root / "check" / "brief.json").read_text()) | {"storeys": [{"name": "X", "level": 3.0}]}, [],
                     [0.0, 3.04]) == [{"storey": "X", "model_floor_m": 3.0, "mark_m": 3.04, "diff_m": -0.04}]
    assert len({Image.open(out / f"K_{n}.png").size for n in ("drawing", "model", "overlay", "diff")}) == 1
    model = np.array(Image.open(out / "K_model.png"))
    assert np.all(model == sc.CUT, axis=-1).sum() > 1000                  # the cut faces are drawn dark
    printed = capsys.readouterr().out
    assert "K A-A: ties worst 0.0 m" in printed and "K2 B-B: skipped, no zero_y" in printed
