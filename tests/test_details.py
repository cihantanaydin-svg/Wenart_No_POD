"""The detail sheets (reader pass 11): the job file (read/details.py), the facts into the brief and the build sizes they fill
(check/details.py), and the window surrounds of the build (recipe._surround) on the fixture house."""
import copy
import json
from pathlib import Path

import jsonschema
import pytest

from test_check import run as run_check
from wenart2.build import recipe
from wenart2.check import __main__ as check_main
from wenart2.check import details as dc
from wenart2.read import details as dr

FIX = Path(__file__).parent / "fixtures"
SCHEMA = json.loads((Path(__file__).parents[1] / "wenart2" / "brief.schema.json").read_text())
EV = {"ev": {"sheet": "S1"}, "conf": 0.9, "by": "model"}
R = {"region": [0, 0, 100, 100]}


def house():
    return json.loads((FIX / "house.json").read_text())


def fact(what, conf=0.8, **k):
    return {"what": what, **k, "ev": {"sheet": "d1", "text": what}, "conf": conf}


def write(tmp_path, facts, **more):
    (tmp_path / "details.json").write_text(json.dumps({"sheets": [{"sheet": "d1", "what": "eaves and window details"}],
                                                       "facts": facts, "unread": ["a cornice"], **more}))
    return tmp_path


# ---------------------------------------------------------------- the job file

def test_the_job_lists_the_other_sheets_and_no_others(tmp_path):
    b = house()
    sheets = b["sheets"] + [{"id": "D1", "role": "other", "title": "SİSTEM DETAYI", "scale": 20, **R, **EV},
                            {"id": "D2", "role": "other", "title": "SAÇAK DETAYI", **R, **EV},
                            {"id": "K1", "role": "section", "title": "A-A", **R, **EV}]
    read = tmp_path / "read"
    read.mkdir()
    (read / "set.json").write_text(json.dumps({"sheets": sheets}))
    b["build"] = {"slab": 0.12}
    (tmp_path / "brief.json").write_text(json.dumps(b))
    job = dr.write_job(tmp_path / "brief.json", tmp_path / "ingest", read)
    text = job.read_text()
    assert job == read / "jobs" / "details.md" and "prompt_details.md" in text and "prompt_common.md" in text
    assert "### D1  (SİSTEM DETAYI)" in text and "scale 1:20" in text and "### D2  (SAÇAK DETAYI)" in text
    assert "### K1" not in text and "### S1" not in text
    assert "- 1. KAT: level 3.0, height 3.0" in text
    assert "- slab (floor slab thickness): 0.12 (read before)" in text and "- sill (window sill above the floor): 0.9 (the build's default)" in text
    assert "roof overhang beyond the wall: 0.5 (read before)" in text
    assert str((read / "details.json").resolve()) in text


def test_no_other_sheet_means_no_job(tmp_path):
    (tmp_path / "brief.json").write_text(json.dumps(house()))
    assert dr.write_job(tmp_path / "brief.json", tmp_path / "ingest", tmp_path / "read") is None
    assert dr.main([str(tmp_path / "brief.json"), str(tmp_path / "ingest"), str(tmp_path / "read")]) == 0
    assert not (tmp_path / "read" / "jobs").exists()


# ---------------------------------------------------------------- the check

def test_convert_keeps_the_best_fact_per_kind_and_fills_empty_sizes_inside_the_bounds(tmp_path):
    b = house()
    b["build"] = {"sill": 0.95}
    b["roof"]["overhang"] = None
    facts = [fact("slab", 0.6, thickness=0.12), fact("slab", 0.9, thickness=0.15), fact("slab", 0.7, thickness=0.18),
             fact("sill", height=0.8),                                    # the brief has a sill: left alone
             fact("head", height=4.0),                                    # outside the bounds: left alone
             fact("guard", height=1.1, kind="glass"), fact("eaves", overhang=0.6, boxed=True, fascia=0.25),
             fact("surround", width=0.15, out=0.03, colour="white"), fact("stair", risers=18, rise=0.17, tread=0.28, form="u"),
             fact("cornice", height=0.3), fact("pool"), "not a fact"]
    notes = dc.convert(b, write(tmp_path, facts))
    d = b["details"]
    assert d["slab"]["thickness"] == 0.15 and d["slab"]["conf"] == 0.9 and d["slab"]["by"] == "model"
    assert d["guard"] == {"height": 1.1, "kind": "glass", "ev": {"sheet": "d1", "text": "guard"}, "conf": 0.8, "by": "model"}
    assert d["eaves"]["boxed"] is True and d["surround"] == {"width": 0.15, "out": 0.03, **{k: d["surround"][k] for k in ("ev", "conf", "by")}}
    assert d["stair"]["form"] == "u" and "pool" not in d and "cornice" not in d
    assert b["build"] == {"sill": 0.95, "slab": 0.15, "guard": 1.1}
    assert b["roof"]["overhang"] == 0.6
    jsonschema.Draft202012Validator(SCHEMA).validate(b)
    text = "\n".join(notes)
    assert "unknown kind 'cornice'" in text and "(pool): no number" in text and "not an object" in text and "colour 'white' left out" in text
    assert "head height 4.0 is not a positive number below 3" in text and "sheet d1: eaves and window details" in text and "unread: a cornice" in text


def test_convert_leaves_a_read_overhang_to_a_measured_fact_and_no_file_changes_nothing(tmp_path):
    b = house()
    assert dc.convert(b, tmp_path) == [] and "details" not in b and "build" not in b
    dc.convert(b, write(tmp_path, [fact("eaves", overhang=0.9, conf=0.4)]))            # measured off the detail: the reader's stays
    assert b["roof"]["overhang"] == 0.5 and b["details"]["eaves"]["overhang"] == 0.9 and "build" not in b
    dc.convert(b, write(tmp_path, [fact("eaves", overhang=0.9, conf=0.8)]))            # written on the detail: it beats the reader's estimate
    assert b["roof"]["overhang"] == 0.9


def test_a_typed_fix_wins_over_the_details_in_the_check(tmp_path):
    run_check(tmp_path)                                         # makes the ingest and reader files
    read = tmp_path / "read"
    write(read, [fact("slab", thickness=0.15), fact("sill", height=0.85), fact("surround", width=0.12, out=0.04)])
    (read / "section_fixes.json").write_text(json.dumps({"fixes": [{"id": "f1", "what": "build", "set": {"slab": 0.2}, "ev": {"sheet": "s01"}, "conf": 0.7}]}))
    totals, errors = check_main.run(tmp_path / "ingest", read, tmp_path / "out")
    out = json.loads((tmp_path / "out" / "brief.json").read_text())
    assert errors == [] and totals["valid"]
    assert out["build"] == {"slab": 0.2, "sill": 0.85} and out["details"]["slab"]["thickness"] == 0.15 and out["details"]["surround"]["width"] == 0.12
    assert json.loads((tmp_path / "out" / "check.json").read_text())["structure"]["s:f1"] == {"build": {"slab": 0.15}}
    assert "build slab = 0.15 from the details (slab)" in json.loads((tmp_path / "out" / "notes.json").read_text())["details"]


# ---------------------------------------------------------------- the build: window surrounds

def surround_boxes(m, oid):
    return [p for p in m.prisms if p["cls"] == "wall" and p["id"] == oid]


def with_surround(b, width=0.15, out=0.05):
    b = copy.deepcopy(b)
    b["details"] = {"surround": {"width": width, "out": out, **EV}}
    return b


def test_a_surround_gives_four_boxes_round_a_window_on_its_outer_face():
    b = with_surround(house())
    m = recipe.build(b)
    w = next(o for o in m.openings if o["id"] == "W1")
    boxes = surround_boxes(m, "ZEMİN KAT:W1")
    assert len(boxes) == 4 and not surround_boxes(recipe.build(house()), "ZEMİN KAT:W1")
    y0 = m.footprint.bounds[1]                                  # W1 is in the south wall: the boxes stand out of it, 0.05 deep
    assert all(p["polygon"].bounds[1] == pytest.approx(y0 - 0.05) and p["polygon"].bounds[3] == pytest.approx(y0) for p in boxes)
    x0, x1 = w["mid"][0] - 0.6, w["mid"][0] + 0.6
    spans = sorted((round(p["polygon"].bounds[0], 3), round(p["polygon"].bounds[2], 3), round(p["z0"], 3), round(p["z1"], 3)) for p in boxes)
    assert spans == sorted([(round(x0 - 0.15, 3), round(x0, 3), 0.9, 2.3), (round(x1, 3), round(x1 + 0.15, 3), 0.9, 2.3),
                            (round(x0 - 0.15, 3), round(x1 + 0.15, 3), 0.75, 0.9), (round(x0 - 0.15, 3), round(x1 + 0.15, 3), 2.3, 2.45)])
    assert len(surround_boxes(m, "1. KAT:W2")) == 4
    assert not surround_boxes(m, "ZEMİN KAT:D1")                 # a door gets none


def test_an_arched_window_gets_the_uprights_and_the_sill_only():
    m = recipe.build(with_surround(house()))
    boxes = surround_boxes(m, "ZEMİN KAT:W3")
    assert len(boxes) == 3 and min(p["z0"] for p in boxes) == pytest.approx(0.75) and max(p["z1"] for p in boxes) == pytest.approx(2.5)


def test_a_door_in_an_outer_wall_gets_no_surround():
    b = house()
    g = b["storeys"][0]
    g["openings"].append({**copy.deepcopy(next(o for o in g["openings"] if o["id"] == "W1")), "id": "D9", "kind": "door",
                          "at": [[700, 12.5], [790, 12.5]], "width": 0.9, "sill": 0.0, "height": 2.1})
    m = recipe.build(with_surround(b))
    assert any(o["id"] == "D9" for o in m.openings) and not surround_boxes(m, "ZEMİN KAT:D9")


def test_no_fact_or_a_size_out_of_bounds_gives_no_surround():
    m0 = recipe.build(house())
    m = recipe.build(with_surround(house(), width=0.8))
    assert len(m.prisms) == len(m0.prisms) and any("window surround left out" in n for n in m.notes)
    m = recipe.build(with_surround(house(), out=0.01))
    assert len(m.prisms) == len(m0.prisms)
