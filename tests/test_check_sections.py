"""The reader's sections into the brief (check/sections.py), on the fixture house: 10 x 8 m (drawing units of 1 cm); the ground
floor on sheet S1, the first floor on its own sheet S2 at +5000 units; a section sheet K1 (zero_y 900) and an elevation E1."""
import copy
import json
from pathlib import Path

import jsonschema
import pytest

from wenart2.check import sections as sec

FIX = Path(__file__).parent / "fixtures"
SCHEMA = json.loads((Path(__file__).parents[1] / "wenart2" / "brief.schema.json").read_text())
ITEM = {"ev": {"sheet": "S1"}, "conf": 0.9, "by": "model"}


@pytest.fixture
def brief():
    b = json.loads((FIX / "house.json").read_text())
    b["sheets"] += [{"id": "S2", "role": "plan", "region": [5000, 0, 6000, 800], **ITEM},
                    {"id": "K1", "role": "section", "title": "A-A KESİTİ", "region": [0, 800, 1400, 1600], "zero_y": 900.0, **ITEM},
                    {"id": "E1", "role": "elevation", "region": [2000, 800, 3400, 1600], "zero_y": 900.0, **ITEM}]
    g, f = b["storeys"]
    g["anchor"] = {"name": "1/A", "at": [0.0, 0.0], **ITEM}
    f["sheet"], f["anchor"] = "S2", {"name": "1/A", "at": [5000.0, 0.0], **ITEM}
    f["outline"] = [[x + 5000, y] for x, y in f["outline"]]
    for r in f.get("rooms") or []:
        r["outline"] = [[x + 5000, y] for x, y in r["outline"]]
    for o in f.get("openings") or []:
        o["at"] = [[x + 5000, y] for x, y in o["at"]]
    return b


def section(**k):
    """A-A on S2: along y = 400 from x 4900 to 6100, looking up the sheet; the walls' outer faces at sheet x 200 and 1200."""
    s = {"sheet": "K1", "name": "A-A", "cut": {"plan_sheet": "S2", "line": [[4900, 400], [6100, 400]]}, "looks": [5500, 700],
         "ties": [{"x": 200, "plan": [5000, 400], "what": "west face"}, {"x": 1200, "plan": [6000, 400], "what": "east face"}],
         "zero_y": 900.0, "ev": {"sheet": "S2", "handles": ["A1"]}, "conf": 0.8}
    s.update(k)
    return s


def convert(tmp_path, brief, *items, unread=()):
    d = tmp_path / "read"
    d.mkdir(exist_ok=True)
    (d / "sections.json").write_text(json.dumps({"sections": list(items), "unread": list(unread)}))
    return sec.convert(brief, d)


def test_a_section_goes_into_the_brief_on_its_plans_storey(tmp_path, brief):
    notes = convert(tmp_path, brief, section(), unread=["B-B: no marks"])
    jsonschema.Draft202012Validator(SCHEMA).validate(brief)
    [s] = brief["sections"]
    assert (s["sheet"], s["name"], s["plan_storey"], s["by"]) == ("K1", "A-A", "1. KAT", "model")
    assert s["line"] == [[4900.0, 400.0], [6100.0, 400.0]] and s["looks"] == [5500.0, 700.0]       # S2's own coordinates
    assert s["zero_y"] == 900.0 and s["unit_m"] == pytest.approx(0.01) and [t["plan"] for t in s["ties"]] == [[5000, 400], [6000, 400]]
    assert notes == ["unread: B-B: no marks"]


def test_a_tie_off_the_line_is_moved_onto_it_and_zero_y_comes_from_the_sheet(tmp_path, brief):
    ties = [{"x": 200, "plan": [5000, 470], "what": "west face"}, {"x": 1200, "plan": [6000, 400]}]
    notes = convert(tmp_path, brief, section(ties=ties, zero_y=None))
    [s] = brief["sections"]
    assert s["ties"][0]["plan"] == [5000.0, 400.0] and s["zero_y"] == 900.0
    assert any("0.70 m off the cut line" in n for n in notes)


def test_a_quarter_size_sheet_keeps_its_own_scale(tmp_path, brief):
    ties = [{"x": 50, "plan": [5000, 400]}, {"x": 175, "plan": [5500, 400]}, {"x": 300, "plan": [6000, 400]}]
    notes = convert(tmp_path, brief, section(ties=ties))
    assert brief["sections"][0]["unit_m"] == pytest.approx(0.04) and notes == []
    b2 = copy.deepcopy(brief)
    notes = convert(tmp_path, b2, section(ties=[{"x": 200, "plan": [5000, 400]}, {"x": 1013, "plan": [6000, 400]}]))   # 1.23 cm a unit
    assert b2["sections"][0]["unit_m"] == pytest.approx(0.0123, abs=1e-4) and "odd scale" in notes[0]


@pytest.mark.parametrize("change, why", [
    ({"sheet": "E1"}, "is no section sheet"),
    ({"cut": {"plan_sheet": "S9", "line": [[4900, 400], [6100, 400]]}}, "is no storey's sheet"),
    ({"ties": [{"x": 200, "plan": [5000, 400]}]}, "fewer than two ties"),
    ({"ties": [{"x": 200, "plan": [5000, 400]}, {"x": 250, "plan": [5050, 400]}]}, "apart along the cut"),
    ({"ties": [{"x": 200, "plan": [5000, 400]}, {"x": 700, "plan": [5500, 400]}, {"x": 1300, "plan": [6000, 400]}]}, "disagree"),
    ({"looks": [5500, 400]}, "lies on the cut line"),
])
def test_refused(tmp_path, brief, change, why):
    notes = convert(tmp_path, brief, section(**change))
    assert "sections" not in brief and len(notes) == 1 and why in notes[0] and "left out" in notes[0]


def test_no_answer_no_sections(tmp_path, brief):
    assert sec.convert(brief, tmp_path) == [] and "sections" not in brief


def test_round_scales():
    assert sec.round_scale(0.0101, 0.01) == 0.01 and sec.round_scale(0.0399, 0.01) == 0.04
    assert sec.round_scale(0.0025, 0.01) == 0.0025 and sec.round_scale(0.0123, 0.01) is None
