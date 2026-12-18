"""check.extras: the inspector's extras (elevation coordinates) become plan solids, on the synthetic box of test_inspect_elevation:
10 x 6 m, plan anchor (OX, OY) = bottom left corner, drawing units of 1 cm, the elevation e1 seen from the south wall."""
import json


from test_check import run as run_check
from test_inspect_elevation import C, OX, OY, make_brief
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
