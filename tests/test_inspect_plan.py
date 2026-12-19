"""The model cut level through a storey, seen from above and laid over the plan sheet (inspect/plan.py), on the fixture house:
10 x 8 m, drawing units of 1 cm, one storey (ZEMİN KAT, level 0) with a door D1 and windows W1, W3."""
import copy
import json
from pathlib import Path

import numpy as np
import pytest
from PIL import Image
from shapely.geometry import box

from wenart2.build import recipe
from wenart2.inspect import __main__ as cli
from wenart2.inspect import elevation as el
from wenart2.inspect import plan as pl
from wenart2.inspect import section as sc

FIX = Path(__file__).parent / "fixtures"


@pytest.fixture(scope="module")
def house():
    brief = json.loads((FIX / "house.json").read_text(encoding="utf-8"))
    model = recipe.build(brief)
    return brief, model, recipe.to_json(model.prisms)


def wall_lines(prisms, pm, cut=1.2, keep=None):
    """Plan-unit segments along the rings of the wall prisms the cut plane goes through: what a sheet draws where the model has walls."""
    segs = []
    for p in prisms:
        if p["cls"] != "wall" or not p["z0"] < cut < p["z1"] or "ext" not in p:
            continue
        for ring in [p["ext"]] + (p.get("holes") or []):
            q = pm.world_to_plan(ring)
            segs += [[*a, *b] for a, b in zip(q, np.roll(q, -1, axis=0))]
    return np.array(segs, float)


def write_ingest(root, segs):
    d = root / "ingest"
    d.mkdir(parents=True, exist_ok=True)
    np.savez(d / "S1.segments.npz", seg=np.asarray(segs, float))
    return d


def test_the_map_goes_back_and_forth_and_follows_the_anchor_shift(house):
    brief, model, _ = house
    b = copy.deepcopy(brief)
    s0 = b["storeys"][0]
    s0["anchor"] = {"name": "A", "at": [0.0, 0.0], "ev": {"sheet": "S1"}, "conf": 0.9, "by": "model"}
    b["storeys"][1]["anchor"] = {**s0["anchor"], "at": [50.0, 30.0]}
    pm0, pm1 = pl.PlanMap(b, b["storeys"][0], model.origin), pl.PlanMap(b, b["storeys"][1], model.origin)
    q = np.array([[0.0, 0.0], [123.4, 567.8], [1000.0, 800.0]])
    for pm in (pm0, pm1):
        assert np.allclose(pm.world_to_plan(pm.plan_to_world(q)), q)
    assert np.allclose(pm0.plan_to_world([[0, 0]]), [[-5.0, -4.0]])                    # origin: the centre of the building
    assert np.allclose(pm1.plan_to_world([[50, 30]]), pm0.plan_to_world([[0, 0]]))     # the anchors meet in the world


def test_the_cut_shows_walls_dark_and_an_opening_as_a_gap_with_glass(house):
    _, model, prisms = house
    fr = el.Frame(-7.0, 7.0, -6.0, 6.0)
    v = pl.top_view(prisms, 1.2, fr)
    px = lambda x, y: (int(fr.uv(x, y)[0]), int(fr.uv(x, y)[1]))          # noqa: E731
    cls = lambda x, y: pl.CLASSES[v["cls"][px(x, y)[1], px(x, y)[0]]]    # noqa: E731
    assert tuple(v["rgb"][px(0.0, 3.9)[1], px(0.0, 3.9)[0]]) == pl.CUT_DARK and v["cut"][px(0.0, 3.9)[1], px(0.0, 3.9)[0]]   # north wall
    assert cls(-2.4, -3.87) == "glass" and v["cut"][px(-2.4, -3.87)[1], px(-2.4, -3.87)[0]]   # window W1: glass where the wall is cut away
    assert tuple(v["rgb"][px(-2.4, -3.87)[1], px(-2.4, -3.87)[0]]) == pl.BELOW["glass"]
    assert cls(1.12, -0.5) == "door"                                      # door D1: its leaf
    assert cls(0.0, 0.0) == "floor" and not v["cut"][px(0.0, 0.0)[1], px(0.0, 0.0)[0]]   # the room: its floor, seen from above
    assert cls(0.0, 5.0) == "ground"                                      # outside the walls


def test_nothing_above_the_cut_is_seen(house):
    _, _, prisms = house
    fr = el.Frame(-7.0, 7.0, -6.0, 6.0)
    low = pl.top_view(prisms, 0.5, fr)                                    # below the window sills: no glass in the cut
    assert (low["cls"] == pl.CLASSES.index("glass")).sum() == 0
    u, v = (int(a) for a in fr.uv(-2.4, -3.87))
    assert pl.CLASSES[low["cls"][v, u]] == "wall"                          # the sill wall stands there, cut
    assert not (low["cls"] == pl.CLASSES.index("ceiling")).any()           # the storey's ceiling is above the cut
    box_ = {"cls": "furniture", "z0": 0.0, "z1": 0.8, "storey": "ZEMİN KAT", "id": "bed", "ext": [[-1, -1], [1, -1], [1, 1], [-1, 1]], "holes": []}
    with_bed = pl.top_view(prisms + [box_], 1.2, fr)
    assert (with_bed["rgb"] == pl.top_view(prisms, 1.2, fr)["rgb"]).all()  # furniture is left out


def test_a_wall_drawn_where_the_model_has_one_gives_high_shares(house, tmp_path):
    brief, model, prisms = house
    pm = pl.PlanMap(brief, brief["storeys"][0], model.origin)
    out = tmp_path / "out"
    r = pl.process_storey(brief, prisms, write_ingest(tmp_path, wall_lines(prisms, pm)), brief["storeys"][0], "S1", [], out, model.origin)
    assert r["cut_wall_on_line"] > 0.8 and r["outline_on_line"] > 0.95      # a 25 cm wall: its middle is 12 cm from either drawn face
    assert r["cut_level_m"] == 1.2 and r["frame"]["px_per_m"] == 100.0
    for n in ("drawing", "model", "overlay"):
        assert Image.open(out / f"S1_plan_{n}.png").size == tuple(r["frame"]["size_px"])


def test_a_model_without_a_wall_the_sheet_draws_gives_a_lower_outline_share(house, tmp_path):
    brief, model, prisms = house
    pm = pl.PlanMap(brief, brief["storeys"][0], model.origin)
    ingest = write_ingest(tmp_path, wall_lines(prisms, pm))
    west, east = box(-6.0, -6.0, 3.0, 6.0), box(3.0, -6.0, 6.0, 6.0)      # the east wall stands 1 m inside, not where the sheet draws it
    moved = []
    for p in prisms:
        if p["cls"] != "wall" or "ext" not in p:
            moved.append(p)
            continue
        moved += sc.clip_flat(p, west)
        for q in sc.clip_flat(p, east):
            q["ext"] = [[x - 1.0, y] for x, y in q["ext"]]
            q["holes"] = [[[x - 1.0, y] for x, y in h] for h in q["holes"]]
            moved.append(q)
    full = pl.process_storey(brief, prisms, ingest, brief["storeys"][0], "S1", [], tmp_path / "a", model.origin)
    part = pl.process_storey(brief, moved, ingest, brief["storeys"][0], "S1", [], tmp_path / "b", model.origin)
    assert part["outline_on_line"] < full["outline_on_line"] - 0.2
    assert part["cut_wall_on_line"] < full["cut_wall_on_line"] - 0.05


def test_run_writes_plans_json_and_the_cli_prints_a_line_per_sheet(house, tmp_path, capsys):
    brief, model, prisms = house
    pm = pl.PlanMap(brief, brief["storeys"][0], model.origin)
    ingest = write_ingest(tmp_path, wall_lines(prisms, pm))
    (tmp_path / "check").mkdir()
    (tmp_path / "build").mkdir()
    (tmp_path / "check" / "brief.json").write_text(json.dumps(brief), encoding="utf-8")
    (tmp_path / "build" / "prisms.json").write_text(json.dumps(prisms), encoding="utf-8")
    assert cli.main(["plans", str(tmp_path / "build"), str(tmp_path / "check"), str(ingest), "--out", str(tmp_path / "ins")]) == 0
    res = json.loads((tmp_path / "ins" / "plans.json").read_text(encoding="utf-8"))
    assert list(res["sheets"]) == ["S1"] and res["sheets"]["S1"]["storey"] == "ZEMİN KAT" and res["sheets"]["S1"]["also_for"] == ["1. KAT"]
    assert "S1 ZEMİN KAT" in capsys.readouterr().out and not res["skipped"]


def test_a_storey_that_is_like_another_shares_its_picture(house, tmp_path):
    brief, _, _ = house
    b = copy.deepcopy(brief)
    b["storeys"][1].pop("sheet", None)
    b["storeys"][1]["like"] = b["storeys"][0]["name"]
    got = pl.plan_storeys(b, write_ingest(tmp_path, np.zeros((0, 4))))
    assert [(s["name"], sid, same) for s, sid, same in got] == [("ZEMİN KAT", "S1", ["1. KAT"])]
    assert pl.plan_storeys(b, tmp_path / "nowhere") == []                  # no files: no picture


def test_an_opening_the_cut_plane_misses_is_marked_where_it_stands(house):
    brief, model, prisms = house
    st = brief["storeys"][0]
    fr = pl.frame_of(brief, st, prisms, pl.PlanMap(brief, st, model.origin))
    ids = {p["id"] for p in prisms if p["storey"] == st["name"] and p["cls"] == "glass"}
    assert ids
    low = pl.top_view(prisms, 1.2, fr, st["name"])                         # the usual cut: through the windows and the door
    high = pl.top_view(prisms, 2.6, fr, st["name"])                        # above every head: all of them are marked
    assert high["off"].sum() > low["off"].sum() and high["off"].any()
    assert (high["rgb"][high["off"]] == pl.OFF_CUT).all()
    assert (low["cut"] == pl.top_view(prisms, 1.2, fr)["cut"]).all()       # the numbers' masks do not change
    assert not pl.top_view(prisms, 1.2, fr)["off"].any()


def test_the_job_names_every_plan_sheet_with_its_pictures_and_shares(house, tmp_path):
    brief, model, prisms = house
    pm = pl.PlanMap(brief, brief["storeys"][0], model.origin)
    ingest = write_ingest(tmp_path, wall_lines(prisms, pm))
    Image.new("RGB", (8, 8)).save(ingest / "S1.png")
    (ingest / "S1_tiles").mkdir()
    (ingest / "S1.json").write_text("{}", encoding="utf-8")
    for d in ("check", "build", "read/jobs"):
        (tmp_path / d).mkdir(parents=True)
    (tmp_path / "check" / "brief.json").write_text(json.dumps(brief), encoding="utf-8")
    (tmp_path / "build" / "prisms.json").write_text(json.dumps(prisms), encoding="utf-8")
    assert cli.main(["plans", str(tmp_path / "build"), str(tmp_path / "check"), str(ingest), "--out", str(tmp_path / "ins")]) == 0
    job = tmp_path / "read" / "jobs" / "plans.md"
    assert cli.main(["plans-job", str(tmp_path / "check"), str(ingest), str(tmp_path / "ins"), "--out", str(job)]) == 0
    text = job.read_text(encoding="utf-8")
    assert "### S1  (storey ZEMİN KAT, cut at level 1.2; the storeys 1. KAT share this plan)" in text
    assert "S1_plan_overlay.png" in text and "prompt_plans.md" in text and str(tmp_path / "read" / "plan_look.json") in text
    assert "share of the model's cut wall area on a drawn line: 0." in text
    assert "## Storeys (name, level, height in metres)\n\n- ZEMİN KAT: level 0.0, height 3.0, plan sheet S1\n- 1. KAT: level 3.0, height 3.0" in text
    assert "`differences`, `parts` and `agrees`" in text


def test_the_prompt_asks_for_typed_parts_beside_the_differences():
    text = pl.PROMPT.read_text(encoding="utf-8")
    for key in ('"differences"', '"parts"', '"agrees"', '"outline"', '"z0"', '"z1"', '"cls"', '"kind": "box"', '"sheet"', '"what"', '"conf"'):
        assert key in text, key
    for words in ('"wall"', '"roof"', '"balcony"', '"stair"', "8 points", "0.15 thick", "except columns", "furniture", 'cause "build"'):
        assert words in text, words
    assert "A strong blue mark in a wall" in text                          # the present text stays


def test_plans_merge_puts_the_parts_into_extras_once_and_keeps_the_other_items(tmp_path, capsys):
    read = tmp_path / "read"
    read.mkdir()
    assert cli.main(["plans-merge", str(read)]) == 0 and "no plan_look.json" in capsys.readouterr().out
    look = {"differences": [], "agrees": [], "parts": [{"id": "p1", "kind": "box", "cls": "wall", "sheet": "S1", "outline": [[0, 0], [1, 0], [1, 1]],
                                                       "z0": 0.0, "z1": 3.0, "what": "post", "conf": 0.7},
                                                      {"id": "p2", "kind": "box", "cls": "roof", "sheet": "S1", "outline": [[0, 0], [2, 0], [2, 2]],
                                                       "z0": 2.85, "z1": 3.0, "what": "canopy", "conf": 0.6}]}
    (read / "plan_look.json").write_text(json.dumps(look), encoding="utf-8")
    assert cli.main(["plans-merge", str(read)]) == 0                       # no extras.json yet
    got = json.loads((read / "extras.json").read_text(encoding="utf-8"))
    assert [(i["id"], i["plan"], i["what"]) for i in got["extras"]] == [("p1", True, "post"), ("p2", True, "canopy")]
    others = [{"id": "x1", "kind": "box", "sheet": "e1", "x": [0, 1], "levels": [0, 1], "dropped": True, "dropped_why": "w"},
              {"id": "p2", "kind": "gable", "sheet": "e1", "x": [0, 1], "levels": [0, 1], "judged": "kept"}]
    old_plan = {"id": "p9", "plan": True, "kind": "box", "sheet": "S1", "outline": [[0, 0], [1, 0], [1, 1]], "z0": 0, "z1": 1, "dropped": True}
    (read / "extras.json").write_text(json.dumps({"extras": others + [old_plan], "unread": ["u"]}), encoding="utf-8")
    capsys.readouterr()
    assert cli.main(["plans-merge", str(read)]) == 0
    out = capsys.readouterr().out.strip().splitlines()
    assert len(out) == 1 and "2 parts added" in out[0] and "0 already there" in out[0] and "3 other items kept" in out[0]
    once = (read / "extras.json").read_text(encoding="utf-8")
    got = json.loads(once)
    assert got["extras"][:3] == others + [old_plan] and got["unread"] == ["u"]   # every earlier item keeps its flags
    assert [(i["id"], i.get("plan")) for i in got["extras"][3:]] == [("p1", True), ("p10", True)]   # p2 taken: the next free p<n>
    capsys.readouterr()
    assert cli.main(["plans-merge", str(read)]) == 0
    assert (read / "extras.json").read_text(encoding="utf-8") == once            # idempotent
    assert "0 parts added" in capsys.readouterr().out
    (read / "plan_look.json").write_text(json.dumps({"differences": [], "parts": [], "agrees": []}), encoding="utf-8")
    assert cli.main(["plans-merge", str(read)]) == 0
    assert (read / "extras.json").read_text(encoding="utf-8") == once            # a look with no parts takes nothing away


def test_a_second_plan_look_adds_to_the_earlier_parts(tmp_path):
    read = tmp_path / "read"
    read.mkdir()
    col = lambda i, x: {"id": i, "kind": "box", "cls": "wall", "sheet": "S1", "outline": [[x, 0], [x + 30, 0], [x + 30, 30], [x, 30]],   # noqa: E731
                        "z0": 0.0, "z1": 3.0, "what": "column"}
    earlier = [dict(col("p1", 0), plan=True, judged="kept"), dict(col("p2", 100), plan=True, dropped=True, dropped_why="w"),
               dict(col("plan_p4", 200), plan=True), {"id": "e1", "kind": "gable", "sheet": "E1", "x": [0, 1], "levels": [0, 1]}]
    (read / "extras.json").write_text(json.dumps({"extras": earlier}), encoding="utf-8")
    void = {"id": "p3", "kind": "void", "sheet": "S1", "outline": [[0, 500], [300, 500], [300, 800], [0, 800]], "what": "terrace"}
    look = {"parts": [dict(col("p7", 100), what="the same column again"), void, dict(col("e1", 400)), dict(col("e1", 500))]}
    (read / "plan_look.json").write_text(json.dumps(look), encoding="utf-8")
    line = pl.merge_parts(read)
    assert "3 parts added" in line and "1 already there" in line and "3 other items kept" in line
    got = json.loads((read / "extras.json").read_text(encoding="utf-8"))["extras"]
    assert got[:4] == earlier                                                    # the earlier parts stay with their flags
    assert [(i["id"], i["kind"], i["plan"]) for i in got[4:]] == [("p3", "void", True), ("plan_e1", "box", True), ("plan_e1_2", "box", True)]
    assert sum(i.get("outline") == col("p", 100)["outline"] for i in got) == 1   # the same column is not doubled
    assert "0 parts added" in pl.merge_parts(read)                               # merged again: nothing changes
    assert json.loads((read / "extras.json").read_text(encoding="utf-8"))["extras"] == got


def _posts():
    col = lambda i, x: {"id": i, "kind": "box", "cls": "wall", "sheet": "S1", "outline": [[x, 0], [x + 30, 0], [x + 30, 30], [x, 30]],   # noqa: E731
                        "z0": 0.0, "z1": 3.0, "what": "a square post at the entrance"}
    return col, [dict(col("p1", 0), plan=True, judged="kept"), dict(col("p2", 100), plan=True, dropped=True, dropped_why="w"),
                 dict(col("p3", 200), plan=True), {"id": "e1", "kind": "gable", "sheet": "E1", "x": [0, 1], "levels": [0, 1]}]


def test_a_later_look_replaces_a_plan_part_by_its_id_and_clears_its_flags(tmp_path):
    read = tmp_path / "read"
    read.mkdir()
    col, earlier = _posts()
    (read / "extras.json").write_text(json.dumps({"extras": earlier}), encoding="utf-8")
    moved = dict(col("p1", 15), z1=2.8, what="the post, 15 units east")
    look = {"parts": [moved, dict(col("p2", 120)), dict(col("e1", 400))]}         # e1 is no plan item: a new part with a free id
    (read / "plan_look.json").write_text(json.dumps(look), encoding="utf-8")
    line = pl.merge_parts(read)
    assert "1 parts added" in line and "2 replaced" in line and "0 dropped" in line and "0 already there" in line and "2 other items kept" in line
    got = json.loads((read / "extras.json").read_text(encoding="utf-8"))["extras"]
    assert got[0] == {**moved, "plan": True}                                         # its place and id kept, judged gone
    assert got[1]["id"] == "p2" and got[1]["outline"][0] == [120, 0] and "dropped" not in got[1] and "dropped_why" not in got[1]
    assert got[2:4] == earlier[2:4] and [(i["id"], i["plan"]) for i in got[4:]] == [("plan_e1", True)]
    once = (read / "extras.json").read_text(encoding="utf-8")
    line = pl.merge_parts(read)                                                       # merged again: nothing changes
    assert (read / "extras.json").read_text(encoding="utf-8") == once
    assert "0 parts added" in line and "0 replaced" in line and "3 already there" in line


def test_a_later_look_drops_a_plan_part_by_its_id_and_only_a_plan_part(tmp_path):
    read = tmp_path / "read"
    read.mkdir()
    _, earlier = _posts()
    (read / "extras.json").write_text(json.dumps({"extras": earlier}), encoding="utf-8")
    look = {"parts": [{"id": "p3", "drop": True, "why": "the plan draws no post here"}, {"id": "e1", "drop": True, "why": "x"},
                      {"id": "p8", "drop": True}]}
    (read / "plan_look.json").write_text(json.dumps(look), encoding="utf-8")
    line = pl.merge_parts(read)
    assert "0 parts added" in line and "1 dropped" in line and "3 other items kept" in line and "e1, p8: ignored" in line
    got = json.loads((read / "extras.json").read_text(encoding="utf-8"))["extras"]
    assert got[2] == {**earlier[2], "dropped": True, "dropped_why": "the plan look: the plan draws no post here"}
    assert got[:2] == earlier[:2] and got[3] == earlier[3]                           # the elevation's item is not dropped this way
    once = (read / "extras.json").read_text(encoding="utf-8")
    assert "0 dropped" in pl.merge_parts(read) and (read / "extras.json").read_text(encoding="utf-8") == once


def test_the_job_lists_the_parts_the_model_has_from_plans(house, tmp_path):
    brief, model, prisms = house
    pm = pl.PlanMap(brief, brief["storeys"][0], model.origin)
    ingest = write_ingest(tmp_path, wall_lines(prisms, pm))
    Image.new("RGB", (8, 8)).save(ingest / "S1.png")
    (ingest / "S1_tiles").mkdir()
    (ingest / "S1.json").write_text("{}", encoding="utf-8")
    for d in ("check", "build", "read"):
        (tmp_path / d).mkdir(parents=True)
    (tmp_path / "check" / "brief.json").write_text(json.dumps(brief), encoding="utf-8")
    (tmp_path / "build" / "prisms.json").write_text(json.dumps(prisms), encoding="utf-8")
    pl.run(tmp_path / "build", tmp_path / "check", ingest, tmp_path / "ins")
    answer = tmp_path / "read" / "plan_look.json"
    text = pl.job_text(tmp_path / "check", ingest, tmp_path / "ins", answer)
    assert "already has from earlier plan looks" not in text                         # no parts yet: no list
    _, earlier = _posts()
    void = {"id": "p4", "kind": "void", "sheet": "S1", "outline": [[0, 500], [300, 500], [300, 800]], "what": "TERAS open", "plan": True}
    (tmp_path / "read" / "extras.json").write_text(json.dumps({"extras": earlier + [void]}), encoding="utf-8")
    text = pl.job_text(tmp_path / "check", ingest, tmp_path / "ins", answer)
    assert "## Parts the model already has from earlier plan looks (sheet units)" in text
    assert "- p1: box wall, sheet S1, z0 0.0, z1 3.0, outline within x 0 - 30, y 0 - 30: a square post at the entrance" in text
    assert "- p4: void, sheet S1, outline within x 0 - 300, y 500 - 800: TERAS open" in text
    assert "- p3: box wall" in text and "- p2:" not in text and "- e1:" not in text   # dropped and non-plan items are not listed


def test_the_prompt_tells_how_to_correct_or_drop_a_listed_part():
    text = pl.PROMPT.read_text(encoding="utf-8")
    for words in ("under its own id", "replaces the old one", '"drop": true', "an id that is not in the list"):
        assert words in text, words


def test_the_plan_cut_counts_the_faces_of_a_thick_column_on_its_drawn_outline():
    fr = el.Frame(-1.0, 3.0, -1.0, 3.0)
    col = {"cls": "wall", "storey": "K", "id": "c", "z0": 0.0, "z1": 3.0, "ext": [[0, 0], [1, 0], [1, 1], [0, 1]], "holes": []}
    segs = np.array([[0, 0, 1, 0], [1, 0, 1, 1], [1, 1, 0, 1], [0, 1, 0, 0]], float)   # the column drawn as its outline
    view = pl.top_view([col], 1.2, fr)
    r = pl.cut_numbers(view, pl.drawn_distance(segs, fr), fr)
    assert r["cut_face_on_line"] > 0.95 and r["cut_wall_on_line"] < 0.5                 # its core is far from every line, its faces are not


def test_the_plan_cut_counts_a_sloped_roof_only_when_asked():
    fr = el.Frame(-1.0, 5.0, -1.0, 5.0)
    roof = {"cls": "roof", "storey": "roof", "id": "r", "z0": 0.2, "z1": 2.4, "ext": [[0, 0], [4, 0], [4, 4], [0, 4]], "holes": [],
            "z0_plane": [0.2, 0.5, 0.0], "z1_plane": [0.4, 0.5, 0.0]}               # a slab 0.2 m thick rising 0.5 m a metre along x
    assert not pl.wall_cut([roof], 1.2, fr).any()
    m = pl.wall_cut([roof], 1.2, fr, ("wall", "roof"))
    xs = fr.x0 + (np.nonzero(m.any(axis=0))[0] + 0.5) / fr.ppm
    assert m.any() and xs.min() > 1.55 and xs.max() < 2.05                       # the slab crosses 1.2 m between x 1.6 and 2.0
    dist = np.where(m, 0.0, np.inf).astype(np.float32)
    frames = {"S1": ("K", fr, dist)}
    assert pl.wall_shares(frames, [roof], {"K": 0.0})["S1"]["usable"] is False
    assert pl.wall_shares(frames, [roof], {"K": 0.0}, ("wall", "roof"))["S1"] == {"iou": 1.0, "usable": True}


def test_the_gates_measure_counts_the_plan_sheets(house, tmp_path):
    from wenart2.inspect import extras
    brief, model, prisms = house
    pm = pl.PlanMap(brief, brief["storeys"][0], model.origin)
    ingest = write_ingest(tmp_path, wall_lines(prisms, pm))
    sides = extras.Sides(brief, {}, ingest)
    base = sides.scores(model)
    assert base["plan S1"]["kind"] == "plan" and base["plan S1"]["usable"] and base["plan S1"]["iou"] > 0.8
    fast = pl.wall_shares(pl.gate_frames(brief, ingest, prisms, model.origin), prisms, {s["name"]: s["level"] for s in model.storeys})
    st = brief["storeys"][0]
    fr = pl.frame_of(brief, st, prisms, pm)
    slow = pl.cut_numbers(pl.top_view(prisms, st["level"] + pl.CUT_M, fr), pl.drawn_distance(pl.sheet_lines(ingest, brief, "S1", pm), fr), fr)
    assert fast["S1"]["iou"] > slow["cut_wall_on_line"] - 0.01                            # the gate counts wall faces: never under the picture's area share
    b = copy.deepcopy(brief)                                                              # a block of wall where the plan draws nothing
    b["extras"] = [{"id": "x1", "kind": "box", "cls": "wall", "outline": [[1100, 300], [1400, 300], [1400, 600], [1100, 600]],
                    "z0": 0.0, "z1": 3.0, "sheet": "S1", "conf": 0.5, "by": "model"}]
    worse = sides.scores(recipe.build(b))
    assert worse["plan S1"]["iou"] < base["plan S1"]["iou"] - 0.05
    row = extras.compare(worse, base)
    assert row["verdict"] == "dropped" and row["plans"] == 1 and extras.measured(row).endswith("1 plans)")


# ---------------------------------------------------------------- client notes and the planfix jobs

def look_setup(house, tmp_path):
    """The house cut over its sheet S1 (and a second plan sheet S2 without files), the look's pictures in ins/."""
    brief, model, prisms = house
    pm = pl.PlanMap(brief, brief["storeys"][0], model.origin)
    ingest = write_ingest(tmp_path, wall_lines(prisms, pm))
    Image.new("RGB", (8, 8)).save(ingest / "S1.png")
    (ingest / "S1_tiles").mkdir()
    (ingest / "S1.json").write_text("{}", encoding="utf-8")
    for d in ("check", "build", "read/jobs"):
        (tmp_path / d).mkdir(parents=True)
    (tmp_path / "check" / "brief.json").write_text(json.dumps(brief), encoding="utf-8")
    (tmp_path / "build" / "prisms.json").write_text(json.dumps(prisms), encoding="utf-8")
    assert cli.main(["plans", str(tmp_path / "build"), str(tmp_path / "check"), str(ingest), "--out", str(tmp_path / "ins")]) == 0
    notes = tmp_path / "client_notes.md"
    notes.write_text("The upper plan is the first floor.", encoding="utf-8")
    return ingest, notes


def diff(sheet, side, cause, words):
    return {"sheet": sheet, "storey": "ZEMİN KAT", "where": "x 0-100, y 0-10", "drawing": words, "model": "a plain wall", "side": side, "cause": cause}


def test_the_look_job_carries_the_client_notes_as_settled(house, tmp_path):
    ingest, notes = look_setup(house, tmp_path)
    job = tmp_path / "read" / "jobs" / "plans.md"
    args = ["plans-job", str(tmp_path / "check"), str(ingest), str(tmp_path / "ins"), "--out", str(job)]
    assert cli.main(args) == 0
    plain = job.read_text(encoding="utf-8")
    assert "client" not in plain and "1. " + str(pl.PROMPT) + "\n\n## Storeys" in plain          # no notes: the job as before
    assert cli.main(args + ["--notes", str(notes)]) == 0
    text = job.read_text(encoding="utf-8")
    assert f"2. {notes.resolve()}  (the client's own notes)" in text
    assert "what the client states is settled: do not report it as a difference" in text.lower()
    assert text.index("client_notes.md") < text.index("## Storeys")


def test_planfix_jobs_only_for_sheets_with_a_reading_fault_outside(house, tmp_path, capsys):
    ingest, notes = look_setup(house, tmp_path)
    read = tmp_path / "read"
    faults = [diff("S1", "outside", "reading", "a recessed porch 1.2 m deep, ÇATI KAT"), diff("S1", "inside", "reading", "a wall between rooms"),
              diff("S1", "outside", "build", "a terrace guard"), diff("S1", "outside", "unsure", "a window 1.6 m wide"),
              diff("S2", "outside", "build", "a canopy"), diff("S3", "outside", "reading", "a door; no reading file")]
    (read / "plan_look.json").write_text(json.dumps({"differences": faults, "parts": [], "agrees": []}, ensure_ascii=False), encoding="utf-8")
    for s in ("S1", "S2"):
        (read / f"plan_{s}.json").write_text("{}", encoding="utf-8")
    assert list(pl.reading_faults(read)) == ["S1", "S3"] and len(pl.reading_faults(read)["S1"]) == 2
    jobs = pl.planfix_jobs(tmp_path / "check", ingest, tmp_path / "ins", read, notes)
    assert jobs == [(read.resolve() / "jobs" / "planfix_S1.md", read.resolve() / "planfix_S1.json")]   # S2: no reading fault; S3: no reading file
    text = jobs[0][0].read_text(encoding="utf-8")
    for p in pl.READ_PROMPTS:
        assert str(p) in text
    assert [p.name for p in pl.READ_PROMPTS] == ["prompt_common.md", "prompt_plan.md", "prompt_planfix.md"]
    assert str((ingest / "S1.png").resolve()) in text and "S1_plan_overlay.png" in text and "S1_plan_model.png" in text
    assert str(read.resolve() / "plan_S1.json") in text and str(read.resolve() / "planfix_S1.json") in text
    assert json.dumps(faults[0], ensure_ascii=False) in text and json.dumps(faults[3], ensure_ascii=False) in text   # word for word
    assert "a wall between rooms" not in text and "a terrace guard" not in text
    assert f"4. {notes.resolve()}  (the client's own notes)" in text and "settled: do not report it as a difference" in text
    assert '"changed": [{"what", "id", "why"}], "kept": [{"difference", "why"}]' in text
    assert cli.main(["planfix-jobs", str(tmp_path / "check"), str(ingest), str(tmp_path / "ins"), str(read)]) == 0
    assert "1 planfix jobs" in capsys.readouterr().out
    (read / "plan_look.json").write_text(json.dumps({"differences": faults[1:3], "parts": [], "agrees": []}), encoding="utf-8")
    assert pl.planfix_jobs(tmp_path / "check", ingest, tmp_path / "ins", read) == []                    # no reading fault outside: no job


def test_the_planfix_prompt_keeps_its_may_and_must_not_lists():
    text = pl.READ_PROMPTS[2].read_text(encoding="utf-8")
    for words in ("What you may change", "What you must not change", "a step in the", "levels and heights", "above the cut plane",
                  "copy every item you do not change exactly as it stands", '"changed"', '"kept"', "railing"):
        assert words in text, words


def test_what_is_open_to_the_sky_is_tinted(house):
    brief, model, prisms = house
    st = brief["storeys"][-1]                                              # the top storey: rooms under the roof, a balcony outside
    fr = pl.frame_of(brief, st, prisms, pl.PlanMap(brief, st, model.origin))
    v = pl.top_view(prisms, st["level"] + pl.CUT_M, fr)
    cls = np.array(pl.CLASSES)
    inside = v["sky"] & (cls[np.clip(v["cls"], 0, None)] == "floor")
    assert not inside.any()                                                # the roof lies over every room's floor
    assert v["sky"].any()                                                  # the balcony (or the lower roof) outside is open


def test_the_prompt_names_the_void_part():
    text = pl.PROMPT.read_text(encoding="utf-8")
    for words in ('"kind": "void"', "open to the sky", "no yellow tint", "TERAS", "AYDINLIK", "courtyard", "under the storey above",
                  "drain", "no `cls`, `z0` or `z1`"):
        assert words in text, words


def test_a_void_the_look_writes_goes_into_the_brief_and_the_cut_shows_it_open(house, tmp_path):
    from wenart2.check import extras as ex
    brief, model, prisms = house
    read = tmp_path / "read"
    read.mkdir()
    void = {"id": "p1", "kind": "void", "sheet": "S1", "outline": [[650, 500], [950, 500], [950, 775], [650, 775]],
            "what": "AYDINLIK, open", "conf": 0.7}
    (read / "plan_look.json").write_text(json.dumps({"differences": [], "parts": [void], "agrees": []}), encoding="utf-8")
    assert "1 parts" in pl.merge_parts(read)
    found, notes = ex.convert(brief, {"sides": {}}, read)
    assert notes == [] and [(x["kind"], x["outline"], x["plan"]) for x in found] == [("void", void["outline"], True)]
    b = {**brief, "extras": found}
    st = b["storeys"][-1]
    m = recipe.build(b)
    after = recipe.to_json(m.prisms)
    fr = pl.frame_of(b, st, after, pl.PlanMap(b, st, m.origin))
    u, v = fr.uv(np.array([3.0]), np.array([2.4]))                       # the void's middle in the model's metres
    at = int(v[0]), int(u[0])
    assert not pl.top_view(prisms, st["level"] + pl.CUT_M, fr)["sky"][at]   # roofed over before
    assert pl.top_view(after, st["level"] + pl.CUT_M, fr)["sky"][at]        # open to the sky now


def test_a_stair_has_a_line_at_every_step_and_its_flight_above_the_cut_is_light(house):
    brief, _, prisms = house
    b = copy.deepcopy(brief)
    b["storeys"][0]["stairs"] = [{"outline": [[100, 100], [340, 100], [340, 600], [100, 600]], "up": [0, 1], "form": "u",
                                  "ev": {"sheet": "S1"}, "conf": 0.9, "by": "model"}]   # x -4.0..-1.6, y -3.0..2.0 m; first flight on x > -2.8
    sp = recipe.to_json(recipe.build(b).prisms)
    fr = el.Frame(-7.0, 7.0, -6.0, 6.0)
    v = pl.top_view(sp, 1.2, fr, "ZEMİN KAT")
    col = lambda x: int(fr.uv(x, 0.0)[0])                                  # noqa: E731
    rows = slice(int(fr.uv(0.0, 1.9)[1]), int(fr.uv(0.0, -2.9)[1]))        # along the stair, from its far end to its foot
    first, second = col(-2.2), col(-3.4)
    low = v["cls"][rows, first] == pl.CLASSES.index("stair")
    assert low.sum() > 100 and (v["edges"][rows, first] & low).sum() >= 5            # the first flight's steps below the cut
    assert v["up"][rows, second].all() and (v["rgb"][rows, second] == pl.STAIR_UP).all()   # the second flight is all above the cut: light
    assert v["up_edges"][rows, second].sum() >= 6                                     # with its own step lines
    assert not pl.top_view(sp, 1.2, fr)["up"].any()                                   # without a storey: nothing above the cut is shown
    plain = pl.top_view(prisms, 1.2, fr, "ZEMİN KAT")
    assert not plain["up"].any() and not plain["up_edges"].any()                      # a storey without a stair: no change
    same = pl.top_view(sp, 1.2, fr)
    assert (v["cut"] == same["cut"]).all() and (v["cls"] == same["cls"]).all()       # the numbers' masks do not change
