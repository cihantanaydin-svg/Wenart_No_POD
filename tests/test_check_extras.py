"""check.extras: the inspector's extras (elevation coordinates) become plan solids, on the synthetic box of test_inspect_elevation:
10 x 6 m, plan anchor (OX, OY) = bottom left corner, drawing units of 1 cm, the elevation e1 seen from the south wall."""
import json


from test_check import run as run_check
from test_inspect_elevation import C, OX, OY, ZERO_Y, make_brief
from wenart2.check import extras as ex

U = 0.01
REPORT = {"sides": {"e1": {"plan_side": "down", "direction": 1, "offset_m": C}}}


def sx(along, c=C, s=1):
    """sheet x of a position `along` the wall"""
    return s * along / U + c / U


def read_dir(tmp_path, *items):
    (tmp_path / "extras.json").write_text(json.dumps({"extras": list(items)}))
    return tmp_path


def it(**k):
    return {"id": "x1", "kind": "box", "sheet": "e1", "x": [sx(4), sx(5)], "levels": [3.0, 4.5], "out": 0, "back": None,
            "cls": None, "posts": 0, "what": "thing", "ev": {"sheet": "e1"}, "conf": 0.8, "by": "model", **k}


def one(tmp_path, report=REPORT, **k):
    out, notes = ex.convert(make_brief(), report, read_dir(tmp_path, it(**k)))
    return out, notes


def test_no_file_gives_nothing(tmp_path):
    assert ex.convert(make_brief(), REPORT, tmp_path) == ([], [])


def test_chimney_stands_on_the_wall_line_and_is_06_deep(tmp_path):
    (e,), notes = one(tmp_path)
    assert notes == [] and e["kind"] == "box" and e["cls"] == "wall" and (e["z0"], e["z1"]) == (3.0, 4.5)
    xs = sorted({round(p[0]) for p in e["outline"]})
    ys = sorted({round(p[1]) for p in e["outline"]})
    assert xs == [OX + 400, OX + 500] and ys == [OY, OY + 60]    # south wall is plan y = OY; the chimney runs inward
    assert "axis" not in e and e["by"] == "model" and e["sheet"] == "e1" and e["what"] == "thing"


def test_porch_lean_to_stands_out_with_posts_at_the_front(tmp_path):
    (e,), _ = one(tmp_path, kind="lean_to", out=2.0, posts=2, levels=[2.4, 3.0])
    ys = sorted({round(p[1]) for p in e["outline"]})
    assert ys == [OY - 200, OY] and e["cls"] == "roof" and e["axis"] == [0.0, -1.0]
    assert [round(p[1]) for p in e["posts"]] == [OY - 190, OY - 190]
    assert sorted(round(p[0]) for p in e["posts"]) == [OX + 410, OX + 490]


def test_a_hip_is_placed_like_a_lean_to_and_the_schema_takes_it(tmp_path):
    import jsonschema
    from wenart2.check.merge import SCHEMA
    (h,), notes = one(tmp_path, kind="hip", out=2.0, posts=2, levels=[2.4, 3.0])
    (l,), _ = one(tmp_path, kind="lean_to", out=2.0, posts=2, levels=[2.4, 3.0])
    assert notes == [] and {k: v for k, v in h.items() if k != "kind"} == {k: v for k, v in l.items() if k != "kind"}
    assert h["kind"] == "hip" and h["cls"] == "roof" and h["axis"] == [0.0, -1.0]
    assert one(tmp_path, kind="hip")[0][0]["outline"] == one(tmp_path, kind="lean_to")[0][0]["outline"]   # the same default `back`
    sub = {"$defs": SCHEMA["$defs"], "$ref": "#/$defs/extra"}
    assert list(jsonschema.Draft202012Validator(sub).iter_errors(h)) == []
    assert list(jsonschema.Draft202012Validator(sub).iter_errors({**h, "kind": "dome"}))


def test_one_post_is_the_corner_far_from_the_middle(tmp_path):
    (e,), _ = one(tmp_path, kind="lean_to", out=2.0, posts=1, x=[sx(1), sx(3)])    # building middle is at along 5 m
    assert [round(p[0]) for p in e["posts"]] == [OX + 110]


def test_gable_reaches_from_the_wall_to_the_middle(tmp_path):
    (e,), _ = one(tmp_path, kind="gable", levels=[3.0, 4.5], x=[sx(2), sx(6)])
    ys = sorted({round(p[1]) for p in e["outline"]})
    assert ys == [OY, OY + 300] and e["cls"] == "roof" and e["axis"] == [0.0, -1.0]


def test_mirrored_elevation_lands_on_the_same_place(tmp_path):
    report = {"sides": {"e1": {"plan_side": "down", "direction": -1, "offset_m": 12.0}}}
    (e,), _ = one(tmp_path, report, x=[sx(4, 12.0, -1), sx(5, 12.0, -1)])
    assert sorted({round(p[0]) for p in e["outline"]}) == [OX + 400, OX + 500]


def test_unknown_sheet_gives_a_note_and_dropped_is_skipped(tmp_path):
    d = read_dir(tmp_path, it(sheet="nope"), it(id="x2", dropped=True), it(id="x3"))
    out, notes = ex.convert(make_brief(), REPORT, d)
    assert [e["id"] for e in out] == ["x3"] and len(notes) == 1 and "nope" in notes[0]


def test_check_without_extras_json_has_no_extras_and_with_it_writes_notes(tmp_path):
    totals, errors, load = run_check(tmp_path)
    assert errors == [] and "extras" not in load("brief.json") and "extras" not in load("notes.json")
    (tmp_path / "read" / "extras.json").write_text(json.dumps({"extras": [it(sheet="nope")]}))
    totals, errors, load = run_check(tmp_path)
    assert errors == [] and "extras" not in load("brief.json") and "nope" in load("notes.json")["extras"][0]


# ---- `depth`: the part's x range on a neighbouring elevation (e2: the east wall, along = plan y from the anchor)
E2 = {"plan_side": "right", "direction": 1, "offset_m": 3.0}


def brief2(side="east"):
    """the box with a second elevation e2 (east by default, north for the opposite side), fitted: x = s * along + c"""
    b = make_brief()
    b["sheets"].append({"id": "e2", "role": "elevation", "side": side, "zero_y": ZERO_Y, "region": [0, ZERO_Y - 100, 2000, ZERO_Y + 600],
                        "ev": {"sheet": "e2"}, "conf": 0.9, "by": "model"})
    b["facade"]["sides"].append({"side": side, "sheet": "e2", "openings": []})
    return b


def deep(tmp_path, brief=None, e2=E2, **k):
    report = {"sides": {**REPORT["sides"], "e2": e2}}
    return ex.convert(brief or brief2(), report, read_dir(tmp_path, it(**k)))


def ex2(a0, a1, e2=E2):
    """sheet x of the along range a0..a1 (m, plan y from the anchor) on e2"""
    return [(e2["direction"] * a + e2["offset_m"]) / U for a in (a0, a1)]


def test_depth_places_the_part_by_two_elevations(tmp_path):
    (e,), notes = deep(tmp_path, depth={"sheet": "e2", "x": ex2(-2.0, 1.0)}, out=9.0, back=9.0)    # out and back are not used
    assert notes == []
    assert sorted({round(p[0]) for p in e["outline"]}) == [OX + 400, OX + 500]
    assert sorted({round(p[1]) for p in e["outline"]}) == [OY - 200, OY + 100]


def test_depth_with_mirrored_sheet_and_x_right_to_left(tmp_path):
    e2 = {"plan_side": "right", "direction": -1, "offset_m": 12.0}
    (e,), notes = deep(tmp_path, e2=e2, depth={"sheet": "e2", "x": ex2(-2.0, 1.0, e2)})
    assert notes == [] and sorted({round(p[1]) for p in e["outline"]}) == [OY - 200, OY + 100]
    (f,), _ = deep(tmp_path, depth={"sheet": "e2", "x": ex2(-2.0, 1.0)[::-1]})
    assert f["outline"] == deep(tmp_path, depth={"sheet": "e2", "x": ex2(-2.0, 1.0)})[0][0]["outline"]


def test_depth_lean_to_keeps_the_axis_and_posts_at_the_outer_face(tmp_path):
    (e,), _ = deep(tmp_path, kind="lean_to", posts=2, levels=[2.4, 3.0], depth={"sheet": "e2", "x": ex2(-2.0, 0.0)})
    assert e["axis"] == [0.0, -1.0] and sorted({round(p[1]) for p in e["outline"]}) == [OY - 200, OY]
    assert [round(p[1]) for p in e["posts"]] == [OY - 190, OY - 190]


def test_a_normal_that_leans_with_the_north_arrow_still_gives_a_square_part(tmp_path, monkeypatch):
    """SideMap.n may follow the north arrow (30 degrees off the wall on real13): the part stays a rectangle on the walls."""
    import numpy as np
    from wenart2.inspect import mapping
    straight = [deep(tmp_path, depth={"sheet": "e2", "x": ex2(-2.0, 1.0)})[0][0], deep(tmp_path, kind="gable", out=1.5, back=1.0)[0][0]]
    real = mapping.wall_directions

    def leaning(brief, sheet_side, plan_side):
        n, t = real(brief, sheet_side, plan_side)
        c, s_ = np.cos(np.radians(30)), np.sin(np.radians(30))
        return np.array([c * n[0] - s_ * n[1], s_ * n[0] + c * n[1]]), t

    monkeypatch.setattr(mapping, "wall_directions", leaning)
    lean = [deep(tmp_path, depth={"sheet": "e2", "x": ex2(-2.0, 1.0)})[0][0], deep(tmp_path, kind="gable", out=1.5, back=1.0)[0][0]]
    for a, b in zip(straight, lean):
        assert np.allclose(a["outline"], b["outline"], atol=0.01)
    assert lean[1]["axis"] == straight[1]["axis"]


def test_unusable_depth_falls_back_to_out_and_back_with_a_note(tmp_path):
    plain, _ = one(tmp_path, kind="lean_to", out=2.0)
    for b, e2, sheet in ((brief2(), E2, "nope"), (brief2("north"), {"plan_side": "up", "direction": 1, "offset_m": 3.0}, "e2")):
        out, notes = deep(tmp_path, b, e2, kind="lean_to", out=2.0, depth={"sheet": sheet, "x": ex2(-2.0, 1.0)})
        assert out == plain and len(notes) == 1 and sheet in notes[0]


# ---- `"plan": true`: a part the plan look found, placed by its outline on a plan sheet (the fixture house, 10 x 8 m, 1 cm units)
def house():
    from pathlib import Path
    return json.loads((Path(__file__).parent / "fixtures" / "house.json").read_text(encoding="utf-8"))


def plan_item(**k):
    return {"id": "p1", "kind": "box", "cls": "wall", "sheet": "S1", "outline": [[-40, -40], [-10, -40], [-10, -10], [-40, -10]],
            "z0": 0.0, "z1": 3.0, "what": "a column at the corner", "conf": 0.8, "plan": True, **k}


def world_box(brief, x):
    """(x0, y0, x1, y1) in world metres of the extra's prism as the build makes it"""
    import numpy as np

    from wenart2.build import recipe
    (p,) = [p for p in recipe.to_json(recipe.build({**brief, "extras": [x]}).prisms) if p["id"] == f"extra:{x['id']}"]
    v = np.array(p["ext"], float)
    return [round(float(a), 3) for a in (*v.min(axis=0), *v.max(axis=0))]


def test_a_plan_part_lands_where_its_plan_draws_it(tmp_path):
    import numpy as np

    from wenart2.inspect.plan import PlanMap
    b = house()
    (e,), notes = ex.convert(b, {"sides": {}}, read_dir(tmp_path, plan_item()))
    assert notes == [] and e["outline"] == plan_item()["outline"] and (e["z0"], e["z1"], e["cls"], e["kind"]) == (0.0, 3.0, "wall", "box")
    assert e["plan"] is True and e["sheet"] == "S1" and e["what"] == "a column at the corner" and e["by"] == "model"
    q = PlanMap(b, b["storeys"][0]).plan_to_world(plan_item()["outline"])
    assert world_box(b, e) == [round(float(a), 3) for a in (*q.min(axis=0), *q.max(axis=0))]
    assert np.allclose(world_box(b, e), [-5.4, -4.4, -5.1, -4.1])          # the house's middle is the world's origin


def test_a_plan_part_on_a_storey_whose_plan_is_shifted_against_the_base(tmp_path):
    import copy

    from wenart2.inspect.plan import PlanMap
    b = house()
    b["sheets"].append({**copy.deepcopy(b["sheets"][0]), "id": "S2", "title": "1. KAT PLANI"})
    s0, s1 = b["storeys"]
    s0["anchor"] = {"name": "A", "at": [0.0, 0.0], "ev": {"sheet": "S1"}, "conf": 0.9, "by": "model"}
    s1.update(sheet="S2", anchor={**s0["anchor"], "at": [50.0, 30.0]})
    drawn = [[q[0] + 50, q[1] + 30] for q in plan_item()["outline"]]           # the same corner, drawn on S2
    (e,), notes = ex.convert(b, {"sides": {}}, read_dir(tmp_path, plan_item(sheet="S2", outline=drawn, z0=3.0, z1=6.0)))
    assert notes == [] and e["outline"] == plan_item()["outline"]              # into the frame the set is stacked on
    q = PlanMap(b, s1).plan_to_world(drawn)
    assert world_box(b, e) == [round(float(a), 3) for a in (*q.min(axis=0), *q.max(axis=0))]


def test_bad_plan_parts_are_left_out_with_a_note_and_elevation_items_stay(tmp_path):
    bad = [plan_item(id="a", sheet="S9"), plan_item(id="b", outline=[[0, 0], [10, 0]]), plan_item(id="c", z0=3.0, z1=3.0),
           plan_item(id="d", kind="gable"), plan_item(id="e", cls="car"), plan_item(id="f", dropped=True)]
    out, notes = ex.convert(house(), {"sides": {}}, read_dir(tmp_path, *bad, plan_item(id="ok", cls="stair", z1=0.5)))
    assert [e["id"] for e in out] == ["ok"] and out[0]["cls"] == "stair" and len(notes) == 5
    assert all(n.startswith(i + ":") for n, i in zip(notes, "abcde")) and "S9" in notes[0]
    b = make_brief()                                                           # beside an elevation item, both are placed
    out, notes = ex.convert(b, REPORT, read_dir(tmp_path, it(), plan_item(sheet="p", outline=[[OX, OY], [OX + 30, OY], [OX + 30, OY + 30]])))
    assert notes == [] and [e["id"] for e in out] == ["x1", "p1"] and out[0] == one(tmp_path)[0][0]


def test_the_check_puts_a_plan_part_into_the_brief_and_the_schema_takes_it(tmp_path):
    from test_check import OX as X
    from test_check import OY as Y
    run_check(tmp_path)
    ring = [[X - 2, Y - 2], [X, Y - 2], [X, Y], [X - 2, Y]]
    (tmp_path / "read" / "extras.json").write_text(json.dumps({"extras": [plan_item(sheet="s01", outline=ring, cls="balcony", z1=0.3)]}))
    _, errors, load = run_check(tmp_path)
    assert errors == [] and load("brief.json")["extras"][0]["outline"] == ring and load("brief.json")["extras"][0]["cls"] == "balcony"


def void_item(**k):
    return {"id": "v1", "kind": "void", "sheet": "S1", "outline": [[650, 500], [950, 500], [950, 775], [650, 775]],
            "what": "TERAS, open to the sky", "conf": 0.7, "plan": True, **k}


def test_a_void_from_a_plan_lands_in_the_stacked_frame_without_levels(tmp_path):
    import copy
    b = house()
    b["sheets"].append({**copy.deepcopy(b["sheets"][0]), "id": "S2", "title": "1. KAT PLANI"})
    s0, s1 = b["storeys"]
    s0["anchor"] = {"name": "A", "at": [0.0, 0.0], "ev": {"sheet": "S1"}, "conf": 0.9, "by": "model"}
    s1.update(sheet="S2", anchor={**s0["anchor"], "at": [50.0, 30.0]})
    drawn = [[q[0] + 50, q[1] + 30] for q in void_item()["outline"]]           # the same place, drawn on S2
    (e,), notes = ex.convert(b, {"sides": {}}, read_dir(tmp_path, void_item(sheet="S2", outline=drawn)))
    assert notes == [] and e == {"id": "v1", "kind": "void", "outline": void_item()["outline"], "plan": True,
                                 "what": "TERAS, open to the sky", "sheet": "S2", "conf": 0.7, "by": "model"}


def test_a_bad_void_is_left_out_with_a_note(tmp_path):
    bad = [void_item(id="a", sheet="S9"), void_item(id="b", outline=[[0, 0], [10, 0]]), void_item(id="c", outline=[[0, 0], [10, 0], [20, 0]])]
    out, notes = ex.convert(house(), {"sides": {}}, read_dir(tmp_path, *bad, void_item(id="ok")))
    assert [e["id"] for e in out] == ["ok"] and len(notes) == 3 and all(n.startswith(i + ":") for n, i in zip(notes, "abc"))
    assert "S9" in notes[0] and "fewer than 3" in notes[1] and "without area" in notes[2]


def test_the_check_puts_a_void_into_the_brief_and_the_schema_takes_it(tmp_path):
    from test_check import OX as X
    from test_check import OY as Y
    run_check(tmp_path)
    ring = [[X, Y], [X + 200, Y], [X + 200, Y + 200], [X, Y + 200]]
    (tmp_path / "read" / "extras.json").write_text(json.dumps({"extras": [void_item(sheet="s01", outline=ring)]}))
    _, errors, load = run_check(tmp_path)
    (e,) = load("brief.json")["extras"]
    assert errors == [] and e["kind"] == "void" and e["outline"] == ring and not {"z0", "z1", "cls"} & set(e)


def test_a_void_a_section_draws_closed_becomes_a_need_until_it_is_dropped_or_gone(tmp_path):
    from test_check import OX as X
    from test_check import OY as Y
    run_check(tmp_path)
    ring = [[X, Y], [X + 200, Y], [X + 200, Y + 200], [X, Y + 200]]
    read = tmp_path / "read"
    (read / "extras.json").write_text(json.dumps({"extras": [void_item(sheet="s01", outline=ring)]}))
    gate = {"gate_min": 0.0005, "extras": {"v1": {"sheet": "s01", "verdict": "kept", "denied_by": ["s25"]}}}
    (read / "extras_gate.json").write_text(json.dumps(gate))
    _, errors, load = run_check(tmp_path)
    (n,) = load("needs.json")
    assert errors == [] and load("brief.json")["needs"] == [n]
    assert n == {"from": "s01", "what": "open or roofed: TERAS, open to the sky",
                 "ask": "Is this place (TERAS, open to the sky) open to the sky, as plan s01 draws it, or roofed, as section s25 draws it?",
                 "assumed": "open to the sky, as the plan draws it",
                 "why": "plan s01 draws it open and section s25 draws the roof closed over it; the floor plans win until you say"}
    gate["extras"]["v1"]["verdict"] = "dropped"                                   # the gate dropped it: no question
    (read / "extras_gate.json").write_text(json.dumps(gate))
    assert run_check(tmp_path)[2]("needs.json") == []
    gate["extras"]["v1"]["verdict"] = "kept"
    (read / "extras_gate.json").write_text(json.dumps(gate))
    (read / "extras.json").write_text(json.dumps({"extras": []}))                # the void is gone: no question
    _, errors, load = run_check(tmp_path)
    assert errors == [] and load("needs.json") == [] and "needs" not in load("brief.json")
