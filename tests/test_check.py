import copy
import json
import sys
from pathlib import Path

import jsonschema
import numpy as np
import pytest

from wenart2.check import __main__ as check_main
from wenart2.check import merge

SCHEMA = json.loads((Path(__file__).parents[1] / "wenart2" / "brief.schema.json").read_text())
REAL10 = Path("/home/user/Wenart_No_POD/out/real10")
UNIT = 50.0                    # metres per drawing unit, like real10
OX, OY = 2017.0, 13722.0


def U(x, y):
    """metres in the test room frame -> drawing units"""
    return [OX + x / UNIT, OY + y / UNIT]


def lines_of_house_base():
    """Two rooms, double-line walls 0.20 m thick, plaster lines 2 cm inside the room faces, a door in the partition."""
    L = []

    def rect(x0, y0, x1, y1):
        L.extend([(x0, y0, x1, y0), (x1, y0, x1, y1), (x1, y1, x0, y1), (x0, y1, x0, y0)])

    rect(0, 0, 9, 5)                                  # outer faces
    rect(0.2, 0.2, 4.9, 4.8)                          # room A faces
    rect(5.1, 0.2, 8.8, 4.8)                          # room B faces
    rect(0.22, 0.22, 4.88, 4.78)                      # plaster lines
    rect(5.12, 0.22, 8.78, 4.78)
    # the door in the partition: cut the four vertical lines x = 4.88, 4.9, 5.1, 5.12 between y 2.0 and 2.9
    out = []
    for x0, y0, x1, y1 in L:
        if x0 == x1 and x0 in (4.88, 4.9, 5.1, 5.12):
            lo, hi = sorted((y0, y1))
            out += [(x0, lo, x1, 2.0), (x0, 2.9, x1, hi)]
        else:
            out.append((x0, y0, x1, y1))
    return out


def lines_of_house():
    return lines_of_house_base()


def write_ingest(d, dimensions=()):
    d.mkdir(exist_ok=True)
    segs = np.array([U(a, b) + U(c, e) for a, b, c, e in lines_of_house()])
    np.savez(d / "s01.segments.npz", seg=segs, seg_ent=np.arange(len(segs), dtype=np.int32),
             ent_handle=np.array([f"{i + 1:X}" for i in range(len(segs))]), ent_layer=np.array(["WALL"] * len(segs)))
    texts = [{"handle": "T1", "layer": "TEXT", "text": "470", "x": U(2.5, -0.4)[0], "y": U(2.5, -0.4)[1], "height": 0.001, "rotation": 0.0}]
    (d / "s01.json").write_text(json.dumps({"id": "s01", "texts": texts, "dimensions": list(dimensions), "inserts": []}))


def ev(**k):
    return {"sheet": "s01", **k}


def item(**k):
    return {"ev": ev(), "conf": 0.9, "by": "model", **k}


def reader_files(d, area_b=17.0, extra=False):
    d.mkdir(exist_ok=True)
    s = {"project": "synthetic", "unit_m": UNIT,
         "sheets": [item(id="s01", role="plan", region=[OX - 1, OY - 1, OX + 1, OY + 1], title="ZEMİN KAT PLANI")],
         "storeys": [item(name="ZEMİN KAT", level=0.0, height=3.0, sheet="s01"),
                     item(name="1. KAT", level=3.0, height=3.0, like="ZEMİN KAT")],
         "unread": ["no site plan"]}
    # reader corners, each off by up to 0.12 m
    a = [(0.1, 0.3), (4.95, 0.1), (4.8, 4.9), (0.3, 4.7)]
    b = [(5.2, 0.3), (8.7, 0.1), (8.9, 4.9), (5.0, 4.7)]
    plan = {"storey": "ZEMİN KAT", "sheet": "s01", "outline": [U(*p) for p in [(0, 0), (9, 0), (9, 5), (0, 5)]],
            "rooms": [item(id="r1", name="SALON", type="living", flat="A", area_text=21.6, outline=[U(*p) for p in a]),
                      item(id="r2", name="ODA", type="bedroom", flat="A", area_text=area_b, outline=[U(*p) for p in b])],
            "openings": [item(id="o1", kind="door", at=[U(5.0, 1.9), U(5.0, 2.95)], rooms=["r1", "r2"], width=0.9, tag="90/210")],
            "unread": ["balcony not clear"], "note": "free text"}
    (d / "set.json").write_text(json.dumps(s))
    (d / "plan_s01.json").write_text(json.dumps(plan))
    return plan


def run(tmp, area_b=17.0, dim_text="470"):
    dim = {"handle": "D1", "layer": "DIM", "kind": "linear", "p1": U(0.2, 0.2), "p2": U(4.9, 0.2), "measured": 4.7 / UNIT, "text": dim_text}
    write_ingest(tmp / "ingest", [dim])
    reader_files(tmp / "read", area_b)
    totals, errors = check_main.run(tmp / "ingest", tmp / "read", tmp / "out")
    load = lambda n: json.loads((tmp / "out" / n).read_text())  # noqa: E731
    return totals, errors, load


def test_synthetic_snaps_to_wall_faces(tmp_path):
    totals, errors, load = run(tmp_path)
    assert errors == []
    brief = load("brief.json")
    jsonschema.Draft202012Validator(SCHEMA).validate(brief)
    check = load("check.json")
    assert [r["ratio"] for r in check["rooms"]] == pytest.approx([1.0, 1.0], abs=0.01)
    assert totals["edges_snapped"] == totals["edges"] == 8 and check["unsnapped"] == []
    r1 = brief["storeys"][0]["rooms"][0]
    xs = sorted({round((p[0] - OX) * UNIT, 3) for p in r1["outline"]})
    ys = sorted({round((p[1] - OY) * UNIT, 3) for p in r1["outline"]})
    assert xs == [0.2, 4.9] and ys == [0.2, 4.8]                      # the wall faces, not the plaster lines
    assert r1["ev"]["handles"] and r1["ev"]["sheet"] == "s01"
    at = brief["storeys"][0]["openings"][0]["at"]
    assert [(p[1] - OY) * UNIT for p in at] == pytest.approx([2.0, 2.9], abs=1e-6)
    assert totals["opening_ends_snapped"] == 2
    assert load("mismatches.json") == []
    assert load("notes.json")["unread"]["plan_s01"] == ["balcony not clear"]


def test_wrong_area_text_gives_one_mismatch(tmp_path):
    totals, errors, load = run(tmp_path, area_b=30.0)
    m = load("mismatches.json")
    assert [(x["kind"], x["path"]) for x in m] == [("area", "storeys[0].rooms[1]")]
    assert m[0]["drawn"] == 30.0 and m[0]["sheet"] == "s01" and len(m[0]["crop"]) == 4


def test_wrong_dimension_gives_one_mismatch(tmp_path):
    totals, errors, load = run(tmp_path, dim_text="520")
    m = load("mismatches.json")
    assert [x["kind"] for x in m] == ["dimension"]
    assert m[0]["drawn"] == pytest.approx(5.2) and m[0]["measured"] == pytest.approx(4.7, abs=0.01)
    assert m[0]["path"].startswith("storeys[0].rooms[0].outline[")


def test_tag_and_storey_height_mismatches(tmp_path):
    write_ingest(tmp_path / "ingest")
    plan = reader_files(tmp_path / "read")
    plan["openings"][0]["tag"] = "120/210"
    (tmp_path / "read" / "plan_s01.json").write_text(json.dumps(plan))
    (tmp_path / "read" / "vertical.json").write_text(json.dumps({"storeys": [{"name": "zemin kat", "level": 0.0, "height": 3.4}], "roof": item(form="flat")}))
    check_main.run(tmp_path / "ingest", tmp_path / "read", tmp_path / "out")
    load = lambda n: json.loads((tmp_path / "out" / n).read_text())  # noqa: E731
    assert sorted(m["kind"] for m in load("mismatches.json")) == ["opening_width", "storey_height"]
    assert load("brief.json")["roof"]["form"] == "flat"


def test_merge_rules(tmp_path):
    reader_files(tmp_path)
    s = json.loads((tmp_path / "set.json").read_text())
    del s["unit_m"]
    (tmp_path / "set.json").write_text(json.dumps(s))
    p = json.loads((tmp_path / "plan_s01.json").read_text())
    p["unit_m"] = 50.0
    p["storey"] = "something else"            # no name match: the sheet id finds the storey
    (tmp_path / "plan_s01.json").write_text(json.dumps(p))
    (tmp_path / "plan_s09.json").write_text(json.dumps({"storey": "1. KAT", "sheet": "s09", "rooms": []}))
    brief, notes = merge.merge(tmp_path)
    assert brief["unit_m"] == 50.0
    assert len(brief["storeys"][0]["rooms"]) == 2 and "rooms" not in brief["storeys"][1]
    assert brief["storeys"][1]["like"] == "ZEMİN KAT"
    assert any("like" in m for m in notes["merge"])
    assert notes["unread"]["set"] == ["no site plan"] and "storeys[0].note" not in brief["storeys"][0]
    assert notes["unread"]["plan_s01"] == ["balcony not clear"] and notes["extra"]["plan_s01"] == {"note": "free text"}
    jsonschema.Draft202012Validator(SCHEMA).validate(brief)


@pytest.mark.skipif(not (REAL10 / "read" / "set.json").exists(), reason="real10 outputs are private and not present")
def test_real10_set_alone(tmp_path):
    only_set = tmp_path / "read"
    only_set.mkdir()
    (only_set / "set.json").write_bytes((REAL10 / "read" / "set.json").read_bytes())
    totals, errors = check_main.run(REAL10 / "ingest", only_set, tmp_path / "out")
    assert errors == [] and totals["storeys"] == 10


def run_with_lines(tmp_path, monkeypatch, extra, outline, area_text=None, second_look=None):
    monkeypatch.setattr(sys.modules[__name__], "lines_of_house", lambda: lines_of_house_base() + extra)
    write_ingest(tmp_path / "ingest")
    plan = reader_files(tmp_path / "read")
    plan["rooms"][0].update(outline=[U(*p) for p in outline], area_text=area_text)
    (tmp_path / "read" / "plan_s01.json").write_text(json.dumps(plan))
    if second_look:
        (tmp_path / "read" / "second_look.json").write_text(json.dumps(second_look))
    check_main.run(tmp_path / "ingest", tmp_path / "read", tmp_path / "out")
    return json.loads((tmp_path / "out" / "brief.json").read_text())["storeys"][0]


def metres(room):
    return [[round((p[0] - OX) * UNIT, 3), round((p[1] - OY) * UNIT, 3)] for p in room["outline"]]


def test_without_area_text_an_edge_on_the_wall_face_stays_there(tmp_path, monkeypatch):
    """Another drawn line (a curtain) lies 0.30 m inside the south wall face; the nearest line is the face itself."""
    a = [(0.2, 0.2), (4.9, 0.2), (4.9, 4.8), (0.2, 4.8)]
    st = run_with_lines(tmp_path, monkeypatch, [(0.2, 0.5, 4.9, 0.5)], a)
    ys = sorted({p[1] for p in metres(st["rooms"][0])})
    assert ys[0] == pytest.approx(0.2, abs=0.025) and ys[-1] == pytest.approx(4.8, abs=0.025)   # 4.45-style depth kept, no 0.5


def test_without_area_text_an_edge_further_than_15cm_from_every_line_stays_as_read(tmp_path, monkeypatch):
    a = [(0.47, 0.2), (4.9, 0.2), (4.9, 4.8), (0.47, 4.8)]        # the west edge is 0.25 m from the nearest line (0.22)
    st = run_with_lines(tmp_path, monkeypatch, [], a)
    xs = sorted({p[0] for p in metres(st["rooms"][0])})
    assert xs[0] == pytest.approx(0.47, abs=1e-6) and xs[-1] == pytest.approx(4.9, abs=0.025)


def test_with_area_text_an_edge_moves_at_most_15cm(tmp_path, monkeypatch):
    """The area text asks for the line 0.25 m away; only lines within 0.15 m are candidates."""
    a = [(0.4, 0.2), (4.9, 0.2), (4.9, 4.8), (0.4, 4.8)]
    st = run_with_lines(tmp_path, monkeypatch, [], a, area_text=4.7 * 4.6)    # the room on the wall face at 0.2
    assert min(p[0] for p in metres(st["rooms"][0])) == pytest.approx(0.4, abs=1e-6)


def test_a_snap_that_changes_the_area_by_over_30_percent_is_thrown_away(tmp_path, monkeypatch):
    a = [(5.36, 0.5), (5.64, 0.5), (5.64, 4.5), (5.36, 4.5)]      # a sliver; both long edges are 0.14 m from the same line
    st = run_with_lines(tmp_path, monkeypatch, [(5.5, 0.4, 5.5, 4.6)], a)
    assert sorted({p[0] for p in metres(st["rooms"][0])}) == pytest.approx([5.36, 5.64], abs=1e-6)


def test_a_room_the_reader_settled_in_the_second_look_is_not_snapped(tmp_path, monkeypatch):
    a = [(0.1, 0.3), (4.95, 0.1), (4.8, 4.9), (0.3, 4.7)]
    log = [{"id": "x", "key": ["room", "ZEM\u0130N KAT", "r1"], "verdict": "kept", "reason": ""}]
    st = run_with_lines(tmp_path, monkeypatch, [], a, second_look=log)
    assert metres(st["rooms"][0]) == [[0.1, 0.3], [4.95, 0.1], [4.8, 4.9], [0.3, 4.7]]
    assert min(p[0] for p in metres(st["rooms"][1])) in (5.1, 5.12)                     # the other room is snapped


def test_an_opening_the_reader_corrected_keeps_its_ends(tmp_path, monkeypatch):
    log = [{"id": "x", "key": ["opening", "ZEM\u0130N KAT", "o1"], "verdict": "corrected", "reason": ""}]
    st = run_with_lines(tmp_path, monkeypatch, [], [(0.2, 0.2), (4.9, 0.2), (4.9, 4.8), (0.2, 4.8)], second_look=log)
    assert [round((p[1] - OY) * UNIT, 3) for p in st["openings"][0]["at"]] == [1.9, 2.95]


def test_room_edge_never_snaps_onto_the_outer_face(tmp_path):
    """The reader's left edge sits 0.05 m from the outer face (0.0) and the area text is the outer-face room's (4.9 x 4.6)."""
    write_ingest(tmp_path / "ingest")
    plan = reader_files(tmp_path / "read")
    a = [(0.05, 0.2), (4.9, 0.2), (4.9, 4.8), (0.05, 4.8)]
    plan["rooms"][0].update(outline=[U(*p) for p in a], area_text=22.5)
    (tmp_path / "read" / "plan_s01.json").write_text(json.dumps(plan))
    check_main.run(tmp_path / "ingest", tmp_path / "read", tmp_path / "out")
    r1 = json.loads((tmp_path / "out" / "brief.json").read_text())["storeys"][0]["rooms"][0]
    xs = sorted({round((p[0] - OX) * UNIT, 3) for p in r1["outline"]})
    assert xs[0] != 0.0 and xs[0] in (0.05, 0.2, 0.22) and xs[-1] in (4.88, 4.9)     # the outer face was never a candidate


def test_snap_keeps_the_read_room_when_every_line_is_further_from_the_area_text(tmp_path):
    write_ingest(tmp_path / "ingest")
    plan = reader_files(tmp_path / "read")
    plan["rooms"][0].update(area_text=22.1)    # the read outline (22.17) is nearer to it than the wall faces (21.62)
    a = [(0.08, 0.2), (4.9, 0.2), (4.9, 4.8), (0.08, 4.8)]
    plan["rooms"][0]["outline"] = [U(*p) for p in a]
    (tmp_path / "read" / "plan_s01.json").write_text(json.dumps(plan))
    check_main.run(tmp_path / "ingest", tmp_path / "read", tmp_path / "out")
    r1 = json.loads((tmp_path / "out" / "brief.json").read_text())["storeys"][0]["rooms"][0]
    assert min((p[0] - OX) * UNIT for p in r1["outline"]) == pytest.approx(0.08, abs=1e-6)


def test_a_split_sheet_uses_its_parents_segments(tmp_path):
    from wenart2.check import snap
    write_ingest(tmp_path)
    assert snap._sheet_of(tmp_path, "s01c") is not None and snap._sheet_of(tmp_path, "s01") is not None
    assert snap._sheet_of(tmp_path, "s02c") is None


def two_rooms(tmp_path, a, b, area_a=None, area_b=None):
    write_ingest(tmp_path / "ingest")
    plan = reader_files(tmp_path / "read")
    plan["rooms"][0].update(outline=[U(*p) for p in a], area_text=area_a)
    plan["rooms"][1].update(outline=[U(*p) for p in b], area_text=area_b)
    (tmp_path / "read" / "plan_s01.json").write_text(json.dumps(plan))
    totals, errors = check_main.run(tmp_path / "ingest", tmp_path / "read", tmp_path / "out")
    assert errors == []
    return totals, json.loads((tmp_path / "out" / "brief.json").read_text())["storeys"][0]["rooms"]


def test_the_area_text_does_not_pull_an_edge_through_a_wall(tmp_path):
    """Room A's area text fits its east edge on room B's side of the partition (x 5.12), where room B's west edge now lies
    too; A goes back to its nearest line, the partition's near face (4.9)."""
    a = [(0.2, 0.2), (4.97, 0.2), (4.97, 4.8), (0.2, 4.8)]
    b = [(5.13, 0.2), (8.8, 0.2), (8.8, 4.8), (5.13, 4.8)]
    from wenart2.check import snap
    write_ingest(tmp_path / "i")
    unguarded, _ = snap.snap_ring(snap.Sheet(tmp_path / "i", "s01"), [U(*p) for p in a], 22.54, UNIT)
    assert max((p[0] - OX) * UNIT for p in unguarded) == pytest.approx(5.12, abs=1e-6)         # the area text alone would choose it
    totals, rooms = two_rooms(tmp_path, a, b, area_a=22.54)
    assert max(metres(rooms[0])[i][0] for i in range(4)) == pytest.approx(4.9, abs=1e-6)
    assert min(metres(rooms[1])[i][0] for i in range(4)) in (5.1, 5.12)
    assert totals["room_overlaps"] == 0


def test_guard_sends_a_room_whose_overlap_grew_back_to_as_read():
    from wenart2.check import snap
    sq = lambda x0, x1: [[x0, 0.0], [x1, 0.0], [x1, 4.0], [x0, 4.0]]   # noqa: E731
    read = [sq(0, 4), sq(5, 9)]
    chosen = [sq(0, 6), sq(5, 9)]                                        # A pulled 1 m into B
    assert snap.guard_rooms(read, chosen, lambda i: chosen[i], 1.0) == [2, 2]
    assert snap.guard_rooms(read, chosen, lambda i: read[i], 1.0) == [1, 1]            # its nearest-line snap is enough when it does not overlap
    assert snap.guard_rooms(read, read, lambda i: read[i], 1.0) == [0, 0]
    assert snap.guard_rooms(read, chosen, lambda i: chosen[i], 1.0, fixed={0, 1}) == [2, 2]


def test_room_overlaps_are_counted_in_the_totals(tmp_path):
    a = [(0.2, 0.2), (5.0, 0.2), (5.0, 4.8), (0.2, 4.8)]
    b = [(4.0, 0.2), (8.8, 0.2), (8.8, 4.8), (4.0, 4.8)]               # read 1 m into A, nothing to snap onto
    totals, _ = two_rooms(tmp_path, a, b)
    assert totals["room_overlaps"] == 1


def test_the_needs_of_the_set_and_the_plans_go_into_the_brief_and_needs_json(tmp_path):
    write_ingest(tmp_path / "ingest")
    reader_files(tmp_path / "read")
    s = json.loads((tmp_path / "read" / "set.json").read_text())
    s["needs"] = [{"what": "Storey count", "ask": "How many floors?", "assumed": "two storeys sharing the plan", "why": "one typical plan"},
                  {"what": "roof", "ask": "What roof does it have?", "assumed": "a flat roof"},
                  {"what": "", "ask": "?", "assumed": "x"}]                           # not a need: left out
    (tmp_path / "read" / "set.json").write_text(json.dumps(s))
    p = json.loads((tmp_path / "read" / "plan_s01.json").read_text())
    p["needs"] = [{"what": "windows", "ask": "Where are the windows?", "assumed": "one per room, inferred"},
                  {"what": "storey  count", "ask": "How many floors stand on this plan?", "assumed": "two"}]
    (tmp_path / "read" / "plan_s01.json").write_text(json.dumps(p))
    totals, errors = check_main.run(tmp_path / "ingest", tmp_path / "read", tmp_path / "out")
    assert not errors and totals["needs"] == 3
    needs = json.loads((tmp_path / "out" / "needs.json").read_text())
    assert [(n["from"], n["what"]) for n in needs] == [("set, s01", "Storey count"), ("set", "roof"), ("s01", "windows")]
    assert needs[0]["ask"] == "How many floors?" and needs[0]["why"] == "one typical plan"
    brief = json.loads((tmp_path / "out" / "brief.json").read_text())
    assert brief["needs"] == needs
    notes = json.loads((tmp_path / "out" / "notes.json").read_text())
    assert "needs" not in json.dumps(notes.get("dropped", {})) and "needs" not in json.dumps(notes.get("extra", {}))
    s.pop("needs")
    p.pop("needs")
    (tmp_path / "read" / "set.json").write_text(json.dumps(s))
    (tmp_path / "read" / "plan_s01.json").write_text(json.dumps(p))
    check_main.run(tmp_path / "ingest", tmp_path / "read", tmp_path / "out")
    assert json.loads((tmp_path / "out" / "needs.json").read_text()) == []
    assert "needs" not in json.loads((tmp_path / "out" / "brief.json").read_text())
