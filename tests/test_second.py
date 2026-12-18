"""The second look on the synthetic house of test_check: packets with pictures, corrected / kept / drawing_disagrees."""
import json

import numpy as np
import pytest
from PIL import Image

from tests.test_check import UNIT, U, item, lines_of_house, reader_files, OX, OY
from wenart2.check import __main__ as check_main
from wenart2.check import second


def write_ingest(d):
    """Like test_check's, but with what ingest's `crop` loads as well."""
    d.mkdir(exist_ok=True)
    segs = np.array([U(a, b) + U(c, e) for a, b, c, e in lines_of_house()])
    n = len(segs)
    dim = {"handle": "D1", "layer": "DIM", "kind": "linear", "p1": U(0.2, 0.2), "p2": U(4.9, 0.2), "measured": 4.7 / UNIT, "text": "520"}
    text = {"handle": "T1", "layer": "TEXT", "text": "SALON", "x": U(1, 1)[0], "y": U(1, 1)[1], "height": 0.001, "rotation": 0.0}
    np.savez(d / "s01.segments.npz", seg=segs, seg_ent=np.arange(n, dtype=np.int32), ent_handle=np.array([f"{i + 1:X}" for i in range(n)]),
             ent_layer=np.array(["WALL"] * n), ent_rgb=np.zeros((n, 3), np.uint8), text_rgb=np.zeros((1, 3), np.uint8),
             dimtext_rgb=np.zeros((1, 3), np.uint8), dimtext_at=np.full((1, 4), np.nan), dimtext_align=np.array(["bl"]),
             hatch_handle=np.array([], dtype=str), hatch_layer=np.array([], dtype=str), hatch_pts=np.zeros((0, 2)),
             hatch_path_off=np.array([0]), hatch_path_hatch=np.array([], dtype=np.int32), hatch_solid=np.array([], dtype=bool),
             hatch_rgb=np.zeros((0, 3), np.uint8))
    (d / "s01.json").write_text(json.dumps({"id": "s01", "region": [OX - 1, OY - 1, OX + 1, OY + 1], "segments_file": "s01.segments.npz",
                                            "texts": [text], "dimensions": [dim], "inserts": []}))


def setup(tmp, area_b=30.0, tag="120/210"):
    """Room r2 has a wrong area text (an area mismatch), the door a wrong tag (an opening_width mismatch), and a
    wrong dimension text sits on room r1 (a dimension mismatch)."""
    write_ingest(tmp / "ingest")
    plan = reader_files(tmp / "read", area_b)
    plan["openings"][0]["tag"] = tag
    plan["rooms"][0]["area_text"] = None                      # r1 has no area text, so its dimension mismatch is sent
    (tmp / "read" / "plan_s01.json").write_text(json.dumps(plan))


def check(tmp):
    totals, errors = check_main.run(tmp / "ingest", tmp / "read", tmp / "check")
    assert errors == []
    return totals, json.loads((tmp / "check" / "check.json").read_text())


def answer(d, pid, verdict, item=None, reason="because"):
    (d / f"{pid}.answer.json").write_text(json.dumps({"id": pid, "verdict": verdict, "item": item, "reason": reason}))


def test_packets_have_pictures_and_listing(tmp_path):
    setup(tmp_path)
    totals, _ = check(tmp_path)
    assert totals["open_mismatches"] == 3 and totals["mismatches"] == {"dimension": 1, "area": 1, "opening_width": 1}
    s = second.packets(tmp_path / "ingest", tmp_path / "check", tmp_path / "pk")
    assert s["n_packets"] == 3 and s["held_back"] == 0 and set(s["packets"]) == {"s01"}
    ids = {p["id"] for p in s["packets"]["s01"]}
    assert ids == {"s01_room_ZEMIN-KAT_r1", "s01_room_ZEMIN-KAT_r2", "s01_opening_ZEMIN-KAT_o1"}
    for pid in ids:
        pk = json.loads((tmp_path / "pk" / f"{pid}.json").read_text())
        assert pk["item"]["id"] == pk["targets"][0]["id"] and pk["storey"] == "ZEMİN KAT" and pk["mismatches"]
        w, h = Image.open(tmp_path / "pk" / f"{pid}.png").size
        assert w > 200 and h > 100
    r1 = json.loads((tmp_path / "pk" / "s01_room_ZEMIN-KAT_r1.json").read_text())
    dim = next(m for m in r1["mismatches"] if m["kind"] == "dimension")
    assert dim["text"] == "520" and dim["handle"] == "D1" and dim["drawn"] == pytest.approx(5.2)
    # the picture reaches at least 1.5 m beyond the room (50 units per metre; the region is in drawing units)
    x0, y0, x1, y1 = r1["images"][0]["region"]
    assert (x0 - (OX + 0.1 / UNIT)) <= -1.5 / UNIT + 1e-6 and (x1 - (OX + 4.95 / UNIT)) >= 1.5 / UNIT - 1e-6


def test_dimension_of_a_room_confirmed_by_its_area_is_held_back(tmp_path):
    setup(tmp_path)
    plan = json.loads((tmp_path / "read" / "plan_s01.json").read_text())
    plan["rooms"][0]["area_text"] = 21.6                      # r1 has an area text that confirms it now
    (tmp_path / "read" / "plan_s01.json").write_text(json.dumps(plan))
    totals, _ = check(tmp_path)
    s = second.packets(tmp_path / "ingest", tmp_path / "check", tmp_path / "pk")
    assert s["held_back"] == 1 and s["held_back_rooms"][0]["room"] == "r1"
    assert {p["id"] for p in s["packets"]["s01"]} == {"s01_room_ZEMIN-KAT_r2", "s01_opening_ZEMIN-KAT_o1"}


def test_dimension_is_held_back_only_when_the_area_as_read_is_within_5_percent(tmp_path):
    """r1 as read is 21.5 m2: 5.3 % under the area text 22.7, so the snap's 21.62 m2 (4.8 %) must not confirm it."""
    setup(tmp_path)
    plan = json.loads((tmp_path / "read" / "plan_s01.json").read_text())
    plan["rooms"][0]["area_text"] = 22.7
    (tmp_path / "read" / "plan_s01.json").write_text(json.dumps(plan))
    _, chk = check(tmp_path)
    r1 = next(r for r in chk["rooms"] if r["id"] == "r1")
    assert r1["ok"] is True and r1["area_read"] == pytest.approx(21.505) and abs(r1["area_read"] / 22.7 - 1) > 0.05
    s = second.packets(tmp_path / "ingest", tmp_path / "check", tmp_path / "pk")
    assert s["held_back"] == 0 and "s01_room_ZEMIN-KAT_r1" in {p["id"] for p in s["packets"]["s01"]}


def test_corrected_changes_the_plan_and_the_next_check_has_one_less(tmp_path):
    setup(tmp_path)
    t0, _ = check(tmp_path)
    second.packets(tmp_path / "ingest", tmp_path / "check", tmp_path / "pk")
    pk = json.loads((tmp_path / "pk" / "s01_opening_ZEMIN-KAT_o1.json").read_text())
    fixed = {**pk["item"], "tag": "90/210"}
    answer(tmp_path / "pk", pk["id"], "corrected", fixed)
    res = second.apply(tmp_path / "read", tmp_path / "pk")
    assert res == [{"id": pk["id"], "verdict": "corrected", "note": None}]
    plan = json.loads((tmp_path / "read" / "plan_s01.json").read_text())
    assert plan["openings"][0]["tag"] == "90/210" and len(plan["openings"]) == 1 and plan["rooms"][0]["id"] == "r1"
    t1, c = check(tmp_path)
    assert t1["open_mismatches"] == t0["open_mismatches"] - 1 and t1["mismatches"].get("opening_width", 0) == 0
    log = json.loads((tmp_path / "read" / "second_look.json").read_text())
    assert [(v["id"], v["verdict"], v["key"]) for v in log] == [(pk["id"], "corrected", ["opening", "ZEMİN KAT", "o1"])]


@pytest.mark.parametrize("verdict", ["kept", "drawing_disagrees"])
def test_kept_and_drawing_disagrees_are_settled(tmp_path, verdict):
    setup(tmp_path)
    t0, _ = check(tmp_path)
    second.packets(tmp_path / "ingest", tmp_path / "check", tmp_path / "pk")
    before = (tmp_path / "read" / "plan_s01.json").read_text()
    answer(tmp_path / "pk", "s01_room_ZEMIN-KAT_r1", verdict, reason="tag 355, chain 335")
    second.apply(tmp_path / "read", tmp_path / "pk")
    assert (tmp_path / "read" / "plan_s01.json").read_text() == before                # nothing rewritten
    t1, c = check(tmp_path)
    assert t1["open_mismatches"] == 2 and t1[{"kept": "kept_by_reader", "drawing_disagrees": "drawing_disagrees"}[verdict]] == 1
    assert [s["kind"] for s in c["settled"]] == ["dimension"] and all(s["verdict"] == verdict and s["reason"] == "tag 355, chain 335" for s in c["settled"])
    open_ = json.loads((tmp_path / "check" / "mismatches.json").read_text())
    assert sorted(m["kind"] for m in open_) == ["area", "opening_width"] and all(m["room"] != "r1" for m in open_ if "room" in m)
    # a later answer replaces the earlier one: corrected puts the item back to open
    answer(tmp_path / "pk", "s01_room_ZEMIN-KAT_r1", "corrected", json.loads((tmp_path / "pk" / "s01_room_ZEMIN-KAT_r1.json").read_text())["item"])
    second.apply(tmp_path / "read", tmp_path / "pk")
    t2, _ = check(tmp_path)
    assert t2["open_mismatches"] == t0["open_mismatches"] and t2["kept_by_reader"] == t2["drawing_disagrees"] == 0


def test_bad_answers_are_skipped(tmp_path):
    setup(tmp_path)
    check(tmp_path)
    second.packets(tmp_path / "ingest", tmp_path / "check", tmp_path / "pk")
    answer(tmp_path / "pk", "s01_room_ZEMIN-KAT_r1", "maybe")
    answer(tmp_path / "pk", "s01_room_ZEMIN-KAT_r2", "corrected", None)
    res = second.apply(tmp_path / "read", tmp_path / "pk")
    assert [r["verdict"] for r in res] == [None, "corrected"] and all(r["note"] for r in res)
    assert not (tmp_path / "read" / "second_look.json").exists() or json.loads((tmp_path / "read" / "second_look.json").read_text()) == []


def test_command_line(tmp_path, capsys):
    setup(tmp_path)
    check(tmp_path)
    assert check_main.main(["packets", str(tmp_path / "ingest"), str(tmp_path / "check"), "--out", str(tmp_path / "pk")]) == 0
    assert "3 packets" in capsys.readouterr().out
    answer(tmp_path / "pk", "s01_opening_ZEMIN-KAT_o1", "kept")
    assert check_main.main(["apply", str(tmp_path / "read"), str(tmp_path / "pk")]) == 0
