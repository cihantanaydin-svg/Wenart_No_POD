"""check.furniture: the reader's numbered answer becomes brief["furniture"]; and the check run keeps the brief valid with it."""
import json

import jsonschema
import pytest

from test_check import run as run_check
from wenart2.check import furniture as fu
from wenart2.check.merge import SCHEMA

OUT = [[100.0, 100.0], [300.0, 100.0], [300.0, 190.0], [100.0, 190.0]]          # 200 x 90, the long side along x


def cand(n, outline=OUT, block=None):
    return {"n": n, "outline": outline, "handle": "H", "block": block, "size_m": [2.0, 0.9]}


def files(tmp_path, items, cands=None, **extra):
    (tmp_path / "furniture_candidates.json").write_text(json.dumps({"rooms": {"G/r1": {"sheet": "p", "card": "c.png", "candidates": cands or [cand(1, block="koltuk"), cand(2)]}}}))
    (tmp_path / "furniture.json").write_text(json.dumps({"rooms": {"G/r1": {"items": items, "not_furniture": [], "unread": [], **extra}}}))
    return tmp_path


def test_an_item_becomes_a_furniture_entry(tmp_path):
    items, notes = fu.convert({}, files(tmp_path, [{"n": 1, "kind": "sofa", "back": "up", "round": False, "seats": 3,
                                                    "what": "three-seat sofa", "conf": 0.8}]))
    assert notes == [] and len(items) == 1
    f = items[0]
    assert f == {"id": "r1_f1", "storey": "G", "room": "r1", "kind": "sofa", "outline": OUT, "back": [0, 1.0], "round": False,
                 "seats": 3, "what": "three-seat sofa", "conf": 0.8, "by": "model", "ev": {"sheet": "p", "text": "candidate 1 block koltuk"}}


def test_back_is_snapped_to_a_side_normal_of_the_rectangle(tmp_path):
    for word, want in (("up", [[0, 1]]), ("down", [[0, -1]]), ("left", [[-1, 0]]), ("right", [[1, 0]]),
                       ("up-left", [[0, 1], [-1, 0]]), ("down-right", [[0, -1], [1, 0]])):   # a diagonal is a tie: either side
        items, _ = fu.convert({}, files(tmp_path, [{"n": 2, "kind": "chair", "back": word}]))
        assert items[0]["back"] in want, word
        assert "block" not in items[0]["ev"]["text"]


def test_back_of_a_turned_rectangle_is_a_unit_normal(tmp_path):
    turned = [[0.0, 0.0], [100.0, 100.0], [70.0, 130.0], [-30.0, 30.0]]
    items, _ = fu.convert({}, files(tmp_path, [{"n": 1, "kind": "sofa", "back": "up"}], [cand(1, turned)]))
    assert items[0]["back"] == pytest.approx([-0.7071068, 0.7071068], abs=1e-6)


def test_unknown_things_give_notes_and_no_item(tmp_path):
    d = files(tmp_path, [{"n": 9, "kind": "sofa"}, {"n": 1, "kind": "spaceship"}, {"n": 2, "kind": "bed"}, {"n": 2, "kind": "bed"}])
    items, notes = fu.convert({}, d)
    assert [i["id"] for i in items] == ["r1_f2"] and len(notes) == 3
    f = json.loads((d / "furniture.json").read_text())
    f["rooms"]["G/other"] = {"items": [{"n": 1, "kind": "sofa"}]}
    (d / "furniture.json").write_text(json.dumps(f))
    items, notes = fu.convert({}, d)
    assert len(items) == 1 and any("G/other" in n for n in notes)


def test_without_an_answer_file_nothing(tmp_path):
    assert fu.convert({}, tmp_path) == ([], [])


def test_the_check_run_puts_furniture_into_a_valid_brief(tmp_path):
    # the synthetic house of test_check; its room r1 is the reader's first room
    (tmp_path / "read").mkdir()
    run_check(tmp_path)                                                       # a run without an answer: no furniture
    assert "furniture" not in json.loads((tmp_path / "out" / "brief.json").read_text())
    brief = json.loads((tmp_path / "out" / "brief.json").read_text())
    st = brief["storeys"][0]
    rid = st["rooms"][0]["id"]
    ring = [[0.0, 0.0], [100.0, 0.0], [100.0, 50.0], [0.0, 50.0]]
    (tmp_path / "read" / "furniture_candidates.json").write_text(json.dumps({"rooms": {f"{st['name']}/{rid}": {
        "sheet": st["sheet"], "card": "c.png", "candidates": [{"n": 1, "outline": ring, "handle": "H", "block": None, "size_m": [1.0, 0.5]}]}}}))
    (tmp_path / "read" / "furniture.json").write_text(json.dumps({"rooms": {f"{st['name']}/{rid}": {"items": [{"n": 1, "kind": "table", "round": False}]}}}))
    totals, errors, load = run_check(tmp_path)
    assert errors == [] and totals["valid"]
    brief = load("brief.json")
    assert [f["id"] for f in brief["furniture"]] == [f"{rid}_f1"]
    jsonschema.Draft202012Validator(SCHEMA).validate(brief)
