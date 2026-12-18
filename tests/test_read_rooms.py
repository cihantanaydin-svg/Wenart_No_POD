"""choose_rooms on small briefs; a room card for an interior camera of the fixture house; the room_words job file."""
import json
from pathlib import Path

import numpy as np
import pytest
from PIL import Image
from shapely.geometry import Point, Polygon

from wenart2.build import recipe
from wenart2.read import rooms
from wenart2.render import cameras

FIX = Path(__file__).parent / "fixtures"


def room(rid, side, type="living", flat=None):
    return {"id": rid, "type": type, "flat": flat, "outline": [[0, 0], [side, 0], [side, side], [0, side]]}


def brief(*storeys):
    return {"unit_m": 1.0, "storeys": [{"name": n, **({"like": like} if like else {"rooms": rs})} for n, like, rs in storeys]}


def test_choose_rooms_one_living_room_per_flat_largest_first():
    b = brief(("G", None, [room("a1", 5, flat="A"), room("a2", 6, flat="A"), room("b1", 4, flat="B"), room("k", 9, "kitchen", "A")]))
    assert rooms.choose_rooms(b) == ["G/a2", "G/b1"]


def test_choose_rooms_skips_copies_and_keeps_at_most_four():
    b = brief(("G", None, [room(f"r{i}", 3 + i, flat=str(i)) for i in range(6)]), ("1", "G", None))
    assert rooms.choose_rooms(b) == ["G/r5", "G/r4", "G/r3", "G/r2"]


def test_choose_rooms_without_living_room_gives_the_largest_room():
    b = brief(("G", None, [room("k", 3, "kitchen"), room("w", 5, "bedroom"), room("h", 2, "hall")]))
    assert rooms.choose_rooms(b) == ["G/w"]


def test_choose_rooms_rooms_without_flat_are_each_their_own_flat():
    b = brief(("G", None, [room("a", 3), room("b", 4)]))
    assert rooms.choose_rooms(b) == ["G/b", "G/a"]


@pytest.fixture(scope="module")
def house(tmp_path_factory):
    d = tmp_path_factory.mktemp("rooms")
    b = json.loads((FIX / "house.json").read_text())
    ingest = d / "ingest"
    ingest.mkdir()
    (ingest / "S1.json").write_text("{}")
    walls = np.array([[25, 25, 600, 25], [600, 25, 600, 775], [600, 775, 25, 775], [25, 775, 25, 25]], float)
    np.savez(ingest / "S1.segments.npz", seg=walls)
    cams = cameras.interior_cameras(recipe.build(b), "ZEMİN KAT/salon")
    build = d / "build"
    (build / "views" / cams[0]["id"]).mkdir(parents=True)
    (build / "cameras.json").write_text(json.dumps(cams))
    (d / "brief.json").write_text(json.dumps(b))
    return d, b, cams


def test_room_card_has_the_camera_mark_inside_the_room(house):
    d, b, cams = house
    cards = rooms.write_cards(b, d / "build", d / "ingest", d / "rooms")
    assert [c["view"] for c in cards] == [c["id"] for c in cams]
    c = cards[0]
    salon = next(r for r in b["storeys"][0]["rooms"] if r["id"] == "salon")
    assert Polygon(salon["outline"]).contains(Point(c["camera_at"]))        # the camera, in drawing units
    img = Image.open(c["card"]).convert("RGB")
    x, y = c["camera_px"]
    assert img.getpixel((x, y)) == rooms.RED                                # the mark is drawn there
    assert 0 <= x < img.width and 0 <= y < img.height
    assert json.loads((d / "rooms" / "rooms.json").read_text())[0]["room"] == "salon"


def test_write_job_names_card_clay_openings_and_output(house):
    d, b, cams = house
    job = rooms.write_job(d / "brief.json", d / "build", d / "ingest", d / "read", d / "rooms")
    assert job == d / "read" / "jobs" / "room_words.md"
    text = job.read_text()
    assert f"view `{cams[0]['id']}`" in text and "D1 door 0.9 m wide" in text
    assert str(d / "rooms" / f"{cams[0]['id']}.png") in text and "clay.png" in text
    assert str((d / "read" / "room_words.json").resolve()) in text and "prompt_room.md" in text


def test_write_job_is_none_without_an_interior_camera(tmp_path):
    (tmp_path / "build").mkdir()
    (tmp_path / "build" / "cameras.json").write_text(json.dumps([{"id": "ext_front", "kind": "exterior"}]))
    (tmp_path / "brief.json").write_text((FIX / "house.json").read_text())
    assert rooms.write_job(tmp_path / "brief.json", tmp_path / "build", tmp_path / "ingest", tmp_path / "read", tmp_path / "rooms") is None


def test_the_same_flat_on_two_storeys_and_its_mirror_twin_are_one_type():
    def room(i, w, flat):
        return {"id": i, "type": "living", "flat": flat, "outline": [[0, 0], [w, 0], [w, 400], [0, 400]]}
    brief = {"unit_m": 0.01, "storeys": [
        {"name": "1", "rooms": [room("a", 600, "A1"), room("b", 600, "B1"), room("c", 450, "C1")]},      # a and b: mirror twins
        {"name": "2", "rooms": [room("a2", 601, "A2"), room("c2", 450, "C2")]}]}                          # the same flats one storey up
    brief["storeys"][0]["level"], brief["storeys"][1]["level"] = 0.0, 3.0
    assert rooms.choose_rooms(brief) == ["1/a", "1/c"]                                                  # the lowest storey's, the first id
