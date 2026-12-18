"""prompts: what the paint prompt says for the fixture house and for two small hand-made briefs."""
import copy
import json
from pathlib import Path

import pytest

from wenart2.build import recipe
from wenart2.paint import prompts
from wenart2.render import cameras

FIX = Path(__file__).parent / "fixtures"
EV = {"ev": {"sheet": "S"}, "conf": 0.9, "by": "model"}


@pytest.fixture(scope="module")
def house():
    return json.loads((FIX / "house.json").read_text())


def storey(name, level, openings=(), rooms=(), balconies=(), **kw):
    return {**EV, "name": name, "level": level, "height": 3.0, "outline": [[0, 0], [600, 0], [600, 500], [0, 500]],
            "rooms": list(rooms), "openings": list(openings), "balconies": list(balconies), **kw}


def opening(id_, kind, x0, y0, x1, y1, width, rooms, **kw):
    return {**EV, "id": id_, "kind": kind, "at": [[x0, y0], [x1, y1]], "width": width, "rooms": rooms, **kw}


def living_room():
    return {**EV, "id": "salon", "name": "SALON", "type": "living", "flat": "A", "area_text": None,
            "outline": [[0, 0], [600, 0], [600, 500], [0, 500]]}


def test_interior_prompt_of_the_fixture_house(house):
    model = recipe.build(house)
    cam = cameras.interior_cameras(model, "salon")[0]
    text = prompts.view_prompt(house, cam, "bright Scandinavian style", model)
    low = text.lower()
    assert "living room" in low and "sofa" in low
    assert "window" in low and "daylight" in low
    assert "bright scandinavian style" in low
    assert "photograph" in low
    assert prompts.words(text) <= prompts.MAX_WORDS
    kitchen = prompts.view_prompt(house, cameras.interior_cameras(model, "mutfak")[0], "", model).lower()
    assert "kitchen" in kitchen and "sofa" not in kitchen


def test_exterior_prompt_of_the_fixture_house(house):
    model = recipe.build(house)
    cam = cameras.exterior_cameras(model)[0]
    text = prompts.view_prompt(house, cam, "warm look", model)
    low = text.lower()
    assert "two-storey" in low and "gable roof" in low and "on a street" in low
    assert "balconies" not in low or "railings" in low or "parapets" in low
    assert "only the windows, doors and balconies that are drawn; plain walls stay plain" in low
    assert prompts.words(text) <= prompts.MAX_WORDS


def test_arched_shopfront_building():
    shop = [opening(f"s{i}", "window", 50 + 250 * i, 0, 250 + 250 * i, 0, 2.0, ["shop", "out"], height=2.4, sill=0, shape="arch")
            for i in range(2)]
    rails = [{**EV, "kind": "balcony", "outline": [[100, 500], [400, 500], [400, 600], [100, 600]], "railing": "glass"}]
    brief = {"project": "p", "unit_m": 0.01, "sheets": [], "site": {**EV, "street_side": "down", "ground_level": 0.0},
             "roof": {**EV, "form": "barrel", "rise": 0.6},
             "facade": {"bands": [{**EV, "storeys": ["GROUND", "UPPER"], "material": "render: plaster on brick", "colour": "cream: note"},
                                  {**EV, "storeys": ["GROUND"], "material": "glazed shopfront"}]},
             "storeys": [storey("GROUND", 0.0, shop, rooms=[{**living_room(), "id": "shop", "name": "DÜKKAN", "type": "shop", "flat": None}]),
                         storey("UPPER", 3.0, [opening("r1", "window", 100, 0, 220, 0, 1.2, ["x", "out"], shape="round")],
                                balconies=rails)]}
    cam = {"id": "ext", "kind": "exterior", "position": [0, -30, 1.6], "target": [0, 0, 1.6]}
    text = prompts.view_prompt(brief, cam, "realistic")
    low = text.lower()
    for want in ("two-storey", "shop storey at street level", "cream render", "arched windows", "round windows",
                 "balconies with glass railings", "barrel-vaulted roof", "on a street", "realistic"):
        assert want in low, want
    assert "corner" not in low
    assert prompts.words(text) <= prompts.MAX_WORDS
    brief["site"]["streets"] = ["Main", "Side"]
    assert "street corner" in prompts.view_prompt(brief, cam, "").lower()
    brief["facade"]["bands"][0]["material"] = "stone cladding"
    assert "stone cladding" in prompts.view_prompt(brief, cam, "").lower()


def test_no_shop_storey_when_the_street_storey_has_ordinary_windows(house):
    assert "shop" not in prompts.view_prompt(house, {"kind": "exterior", "position": [0, -30, 1.6]}, "").lower()


def living_brief(door_at):
    return {"project": "p", "unit_m": 0.01, "sheets": [], "site": {**EV, "street_side": "down", "ground_level": 0.0},
            "storeys": [storey("GROUND", 0.0, [opening("G1", "glazed_door", *door_at, 1.2, ["salon", "out"], height=2.2, sill=0),
                                               opening("D1", "door", 600, 50, 600, 140, 0.9, ["salon", "out"], height=2.1)],
                                rooms=[living_room()], balconies=[{**EV, "kind": "balcony", "outline": [[-100, 200], [0, 200], [0, 330], [-100, 330]]}])]}


def view_cam(seen):
    # the room is 6 x 5 m, centred; the camera stands at the south side and looks north, so west is on its left
    return {"id": "salon_a", "kind": "interior", "room": "salon", "storey": "GROUND", "position": [-1.0, -2.0, 1.5],
            "target": [-1.0, 2.0, 1.5], "lens": 18.0, "sensor": 36.0, "shift_x": 0.0, "shift_y": 0.0, "aspect": 1.5,
            "score": {"seen": seen}}


def test_living_room_that_sees_a_glazed_door_on_the_left():
    brief = living_brief((0, 200, 0, 320))
    text = prompts.view_prompt(brief, view_cam(["G1"]), "calm style")
    assert "living room" in text and "sofa" in text
    assert "glazed balcony door on the left wall" in text
    assert "real glazed windows" in text.lower() and "daylight" in text
    assert "D1" not in text and "entrance door" not in text      # a door that is not in view is not named
    assert prompts.words(text) <= prompts.MAX_WORDS


def test_the_same_door_on_the_right_and_far_ahead_is_named_there():
    right = prompts.view_prompt(living_brief((600, 200, 600, 320)), view_cam(["G1"]), "")
    assert "glazed balcony door on the right wall" in right
    ahead = living_brief((140, 500, 260, 500))
    assert "straight ahead" in prompts.view_prompt(ahead, view_cam(["G1"]), "")


def test_unseen_glazing_is_left_out_and_windows_get_counted_and_sized():
    brief = living_brief((0, 200, 0, 320))
    s = brief["storeys"][0]
    s["openings"] += [opening("W1", "window", 100, 500, 330, 500, 2.3, ["salon", "out"], height=1.4, sill=0.9),
                      opening("W2", "window", 400, 500, 450, 500, 0.5, ["salon", "out"], height=0.5, sill=1.5)]
    text = prompts.view_prompt(brief, view_cam(["W1", "W2"]), "")
    assert "wide window" in text and "small window" in text and "glazed" not in text.replace("Real glazed windows", "")
    assert "G1" not in text


def test_a_long_prompt_is_cut_to_the_word_limit():
    parts = [f"part {i} with some words in it" for i in range(40)]
    text = prompts.fit(parts, ["the style", "the light", "the photo words"])
    assert prompts.words(text) <= prompts.MAX_WORDS
    assert text.endswith("The style. The light. The photo words.") and text.startswith("Part 0")


def test_unknown_room_type_reads_as_other(house):
    brief = copy.deepcopy(house)
    brief["storeys"][0]["rooms"][0]["type"] = "lift"
    model = recipe.build(brief)
    cam = cameras.interior_cameras(model, "salon")[0]
    assert "entrance hall" in prompts.view_prompt(brief, cam, "", model)


def test_wide_glass_at_street_level_alone_is_not_a_shop():
    glass = [opening(f"g{i}", "glazed_door", 50 + 250 * i, 0, 250 + 250 * i, 0, 2.0, ["salon", "out"], height=2.4, sill=0) for i in range(2)]
    brief = {"project": "p", "unit_m": 0.01, "sheets": [], "site": {**EV, "street_side": "down", "ground_level": 0.0},
             "roof": {**EV, "form": "hip"}, "facade": {"bands": []}, "storeys": [storey("GROUND", 0.0, glass, rooms=[living_room()])]}
    assert "shop" not in prompts.view_prompt(brief, {"id": "ext", "kind": "exterior", "position": [0, -30, 1.6], "target": [0, 0, 1.6]}, "").lower()
