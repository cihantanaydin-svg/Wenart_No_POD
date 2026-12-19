"""The inspector's difference picture, the silhouette score, the job file and the gate, on the synthetic box of
test_inspect_elevation (10 x 6 x 3.5 m, the drawing's units 1 cm)."""
import json
import re
from types import SimpleNamespace

import numpy as np
import pytest
from PIL import Image
from shapely.geometry import Point, Polygon

from test_inspect_elevation import C, CHECK, OX, OY, U, ZERO_Y, built, make_brief, write_project   # noqa: F401 (built is a fixture)
from wenart2.build import recipe
from wenart2.inspect import __main__ as cli
from wenart2.inspect import elevation as el
from wenart2.inspect import extras
from wenart2.inspect.mapping import SideMap


def drawn_box(x0, x1, h1=3.5):
    """The drawing's outline from x0 to x1 (metres along the wall) and the ground line, as sheet segments."""
    X = lambda a: (C + a) / U
    Y = lambda h: ZERO_Y + h / U
    return np.array([(X(x0), Y(0), X(x1), Y(0)), (X(x1), Y(0), X(x1), Y(h1)), (X(x1), Y(h1), X(x0), Y(h1)), (X(x0), Y(h1), X(x0), Y(0)),
                     (X(-2), Y(0), X(x1 + 2), Y(0))])


def to_elev(segs):
    return np.column_stack([segs[:, 0] * U, (segs[:, 1] - ZERO_Y) * U, segs[:, 2] * U, (segs[:, 3] - ZERO_Y) * U])


def extra_prism(m, a0, a1, h0, h1, depth=(4.0, 5.0)):
    """A box in front of the wall, from a0 to a1 along the wall, seen square-on from this side."""
    (xa, ya), (xb, yb) = m.side_to_world_xy(np.array([a0, a1]), np.full(2, depth[0])), m.side_to_world_xy(np.array([a0, a1]), np.full(2, depth[1]))
    ext = [[xa[0], ya[0]], [xa[1], ya[1]], [xb[1], yb[1]], [xb[0], yb[0]]]
    return {"cls": "wall", "z0": h0, "z1": h1, "storey": "K", "id": "x", "inferred": True, "ext": ext, "holes": []}


# ---------------------------------------------------------------- the difference picture

def test_diff_picture_colours(tmp_path, built):
    root = write_project(tmp_path, built, drawn_box(0.5, 10.5))        # the drawing is 0.5 m to the right of the model
    out = tmp_path / "out"
    assert cli.main(["elevations", str(root / "build"), str(root / "check"), str(root / "ingest"), "--out", str(out)]) == 0
    res = json.loads((out / "elevations.json").read_text())["sheets"]["e1"]
    assert res["diff"] == "e1_diff.png"
    img = np.array(Image.open(out / "e1_diff.png"))
    assert img.shape[:2][::-1] == tuple(res["frame"]["size_px"])
    fr = res["frame"]

    def px(along, h):
        return img[int((fr["h1_m"] - h) * fr["px_per_m"]), int((C + along - fr["x0_m"]) * fr["px_per_m"])]
    assert tuple(px(10.25, 1.7)) == el.DIFF_MISSING          # drawn, the model stops at 10 m
    assert tuple(px(0.25, 1.7)) == el.DIFF_EXTRA             # modelled, the drawing starts at 0.5 m
    assert tuple(px(5.0, 1.7)) == el.DIFF_BOTH
    assert tuple(px(5.0, 6.0)) == (255, 255, 255)
    dark = img.max(axis=-1) < 120
    assert dark.any() and dark.sum() < 0.05 * dark.size       # lines are thin


def test_diff_picture_is_written_when_the_measure_is_not_usable(tmp_path, built):
    segs = drawn_box(0, 10)
    segs = segs[[i for i in range(len(segs)) if i != 1]]        # no right wall: the fill leaks
    root = write_project(tmp_path, built, segs)
    res = el.run(root / "build", root / "check", root / "ingest", tmp_path / "out")["sheets"]["e1"]
    assert (tmp_path / "out" / "e1_diff.png").is_file()
    assert res["diff"].startswith("not usable: ")


# ---------------------------------------------------------------- the score

def test_score_rises_when_a_prism_fills_red_and_falls_for_a_prism_where_the_drawing_has_nothing(built):
    brief, model, prisms = built
    m = SideMap(brief, CHECK, "e1", model.origin)
    segs = to_elev(drawn_box(0.0, 10.5))                        # 0.5 m of the drawing are missing in the model
    base = el.score(prisms, m, segs)
    assert base["usable"] and 0.9 < base["iou"] < 1.0
    fill = el.score(prisms + [extra_prism(m, 10.0, 10.5, 0.0, 3.5)], m, segs)
    assert fill["usable"] and fill["iou"] > base["iou"] + 0.01
    wrong = el.score(prisms + [extra_prism(m, 12.0, 13.0, 0.0, 3.0)], m, segs)
    assert wrong["usable"] and wrong["iou"] < base["iou"] - 0.01


def test_score_not_usable_for_a_leaking_drawing(built):
    brief, model, prisms = built
    m = SideMap(brief, CHECK, "e1", model.origin)
    segs = drawn_box(0, 10)
    assert not el.score(prisms, m, to_elev(segs[[0, 2, 3, 4]]))["usable"]


# ---------------------------------------------------------------- the gate

REAL_BUILD = recipe.build


def fake_build(brief):
    """The real build, and a box prism for every extra (their outlines are in plan drawing units)."""
    model = REAL_BUILD(brief)
    ox, oy = model.origin
    for x in brief.get("extras") or []:
        poly = Polygon([(px * U - ox, py * U - oy) for px, py in x["outline"]])
        model.prisms.append({"cls": "wall", "polygon": poly, "z0": x["z0"], "z1": x["z1"], "storey": "K", "id": x["id"], "inferred": True})
    return model


def extra(eid, a0, a1, sheet="e1", z1=3.5):
    y0, y1 = OY - 500, OY - 400                                 # 4 to 5 m in front of the south wall
    return {"id": eid, "kind": "box", "sheet": sheet, "z0": 0.0, "z1": z1, "cls": "wall",
            "outline": [[OX + a0 * 100, y0], [OX + a1 * 100, y0], [OX + a1 * 100, y1], [OX + a0 * 100, y1]],
            "ev": {"sheet": sheet}, "conf": 0.8, "by": "model"}


def project(tmp_path, built, segs, extra_list):
    root = write_project(tmp_path, built, segs)
    brief = dict(built[0], extras=extra_list)
    (root / "check" / "brief.json").write_text(json.dumps(brief))
    read = tmp_path / "read"
    read.mkdir()
    (read / "extras.json").write_text(json.dumps({"extras": [{"id": e["id"], "what": "w"} for e in extra_list], "unread": []}))
    return root, read


def test_gate_keeps_a_helpful_extra_drops_a_harmful_one(tmp_path, built, monkeypatch, capsys):
    monkeypatch.setattr(recipe, "build", fake_build)
    root, read = project(tmp_path, built, drawn_box(0.0, 10.5), [extra("good", 10.0, 10.5), extra("bad", 12.0, 13.0, z1=3.0)])
    assert cli.main(["gate", str(root / "check"), str(root / "ingest"), str(read)]) == 0
    g = json.loads((read / "extras_gate.json").read_text())
    assert g["extras"]["good"]["verdict"] == "kept" and g["extras"]["good"]["iou_with"] > g["extras"]["good"]["iou_without"] + extras.GATE_MIN
    assert g["extras"]["bad"]["verdict"] == "dropped"
    items = {i["id"]: i for i in json.loads((read / "extras.json").read_text())["extras"]}
    assert "dropped" not in items["good"]
    assert items["bad"]["dropped"] is True and "against" in items["bad"]["dropped_why"]
    out = capsys.readouterr().out.splitlines()
    assert len(out) == 2 and out[0].startswith("good") and "kept" in out[0] and "dropped" in out[1]


def test_gate_marks_an_unmeasurable_extra_and_keeps_it(tmp_path, built, monkeypatch):
    monkeypatch.setattr(recipe, "build", fake_build)
    segs = drawn_box(0.0, 10.5)
    root, read = project(tmp_path, built, segs[[0, 2, 3, 4]], [extra("x1", 10.0, 10.5)])      # the drawing's right wall is missing
    extras.gate(root / "check", root / "ingest", read)
    g = json.loads((read / "extras_gate.json").read_text())["extras"]["x1"]
    assert g["verdict"] == "unmeasured"
    assert "dropped" not in json.loads((read / "extras.json").read_text())["extras"][0]


def test_gate_leaves_a_part_the_judges_kept(tmp_path, built, monkeypatch, capsys):
    monkeypatch.setattr(recipe, "build", fake_build)
    root, read = project(tmp_path, built, drawn_box(0.0, 10.5), [extra("bad", 12.0, 13.0, z1=3.0)])
    data = json.loads((read / "extras.json").read_text())
    data["extras"][0]["judged"] = "kept"
    (read / "extras.json").write_text(json.dumps(data))
    g = extras.gate(root / "check", root / "ingest", read)["extras"]["bad"]
    assert g["verdict"] == "kept" and g["why"] == "by the judges"
    assert "dropped" not in json.loads((read / "extras.json").read_text())["extras"][0]
    assert "by the judges" in capsys.readouterr().out


# ---------------------------------------------------------------- the job file

def test_job_file_names_existing_absolute_paths(tmp_path, built):
    root = write_project(tmp_path, built, drawn_box(0.0, 10.0))
    ingest = root / "ingest"
    (ingest / "e1.json").write_text("{}")
    Image.new("RGB", (4, 4)).save(ingest / "e1.png")
    (ingest / "e1_tiles").mkdir()
    insp = tmp_path / "inspect"
    el.run(root / "build", root / "check", ingest, insp)
    job = tmp_path / "jobs" / "extras_job.md"
    assert cli.main(["job", str(root / "check"), str(ingest), str(insp), "--out", str(job)]) == 0
    text = job.read_text()
    paths = [m.group(1).rstrip("/") for line in text.splitlines() if line.startswith(("- ", "1. "))
             for m in re.finditer(r"(/[^\s,]+)", line)]
    assert len(paths) >= 6
    for p in paths:
        assert p.startswith("/") and (tmp_path.resolve() in __import__("pathlib").Path(p).parents or p.endswith("prompt_extras.md")), p
        assert __import__("pathlib").Path(p).exists(), p
    for name in ("prompt_extras.md", "e1_overlay.png", "e1_diff.png", "e1.png", "e1_tiles", "e1.json"):
        assert name in text
    sil = json.loads((insp / "elevations.json").read_text())["sheets"]["e1"]
    assert f"zero_y: {sil['zero_y']}" in text and f"unit_m: {sil['unit_m']}" in text
    assert str(sil["silhouette"]["model_covers_drawing"]) in text and "JSON object and nothing else" in text


def test_job_command_writes_the_given_answer_path(tmp_path, built):
    root = write_project(tmp_path, built, drawn_box(0.0, 10.0))
    ingest = root / "ingest"
    (ingest / "e1.json").write_text("{}")
    Image.new("RGB", (4, 4)).save(ingest / "e1.png")
    (ingest / "e1_tiles").mkdir()
    insp = tmp_path / "inspect"
    el.run(root / "build", root / "check", ingest, insp)
    job, answer = tmp_path / "read" / "jobs" / "extras.md", tmp_path / "read" / "extras.json"
    assert cli.main(["job", str(root / "check"), str(ingest), str(insp), "--out", str(job), "--answer", str(answer)]) == 0
    assert f"saves it as {answer.resolve()}." in job.read_text()
    assert cli.main(["job", str(root / "check"), str(ingest), str(insp), "--out", str(job)]) == 0       # default: beside the job file
    assert f"saves it as {(job.parent / 'extras.json').resolve()}." in job.read_text()


def test_gate_leaves_an_extra_inside_the_outline_to_the_judges(tmp_path, built, monkeypatch):
    monkeypatch.setattr(recipe, "build", fake_build)
    root, read = project(tmp_path, built, drawn_box(0.0, 10.5), [extra("inside", 3.0, 5.0, z1=2.0)])   # in front of the wall, within its outline
    extras.gate(root / "check", root / "ingest", read)
    g = json.loads((read / "extras_gate.json").read_text())["extras"]["inside"]
    assert g["verdict"] == "unmeasured" and "judges" in g["why"] and abs(g["iou_with"] - g["iou_without"]) <= extras.GATE_MIN
    assert "dropped" not in json.loads((read / "extras.json").read_text())["extras"][0]


def test_the_gate_measures_a_void_with_and_without(tmp_path, built):
    void = {"id": "v1", "kind": "void", "plan": True, "sheet": "p", "what": "an open courtyard", "conf": 0.7, "by": "model",
            "outline": [[OX + 600, OY + 200], [OX + 900, OY + 200], [OX + 900, OY + 500], [OX + 600, OY + 500]]}
    root, read = project(tmp_path, built, drawn_box(0.0, 10.0), [void])
    m = recipe.build(dict(built[0], extras=[void]))
    over = lambda model: [p["cls"] for p in model.prisms if p["cls"] in ("roof", "ceiling") and p["polygon"].contains(Point(2.5, 0.5))]   # noqa: E731
    assert over(built[1]) and not over(m) and not any(p["storey"] == "extras" for p in m.prisms)   # the deck and the ceiling are open
    g = extras.gate(root / "check", root / "ingest", read)["extras"]["v1"]
    assert g["verdict"] == "unmeasured" and "iou_with" not in g             # a void is measured on the plans alone: this set has no plan lines


def test_the_gate_measures_a_void_on_the_plans_with_the_roof_and_a_box_everywhere(tmp_path, built, monkeypatch, capsys):
    """A void over a terrace: the side's and the section's outline fall with it (the roof seen beyond the terrace), the plan's cut
    with the roof counted rises (the slab no longer crosses the cut where the plan draws no line). A box is gated as before."""
    void = {"id": "v1", "kind": "void", "plan": True, "sheet": "p", "outline": [[0, 0], [1, 0], [1, 1]]}
    box = dict(extra("b1", 10.0, 10.5))
    root, read = project(tmp_path, built, drawn_box(0.0, 10.5), [void, box])
    monkeypatch.setattr(recipe, "build", lambda b: SimpleNamespace(ids={x["id"] for x in b.get("extras") or []}))
    asked = []

    def scores(self, model, sky=False):
        asked.append(sky)
        v, b = "v1" in model.ids, "b1" in model.ids
        if sky:
            return {"plan p": {"iou": 0.7 if v else 0.2, "usable": True, "kind": "plan"}}
        return {"e1": {"iou": 0.8 - 0.1 * v + 0.1 * b, "usable": True, "kind": "side"},
                "s1": {"iou": 0.6 - 0.1 * v, "usable": True, "kind": "section"},
                "plan p": {"iou": 0.5 + 0.05 * b, "usable": True, "kind": "plan"}}
    monkeypatch.setattr(extras.Sides, "scores", scores)
    g = extras.gate(root / "check", root / "ingest", read)["extras"]
    assert g["v1"]["verdict"] == "kept" and (g["v1"]["sides"], g["v1"]["sections"], g["v1"]["plans"]) == (0, 0, 1)
    assert g["v1"]["iou_with"] == 0.7 and g["v1"]["iou_without"] == 0.2
    assert g["b1"]["verdict"] == "kept" and (g["b1"]["sides"], g["b1"]["sections"], g["b1"]["plans"]) == (1, 1, 1)
    assert sorted(asked) == [False, False, False, True, True]              # the sky scores of the whole model once, for the void
    assert not any(i.get("dropped") for i in json.loads((read / "extras.json").read_text())["extras"])
    out = capsys.readouterr().out
    assert "(0 sides, 0 sections, 1 plans)" in out
    # the plans keep the void, the side and the section fall with it: they deny it, the verdict stays
    assert g["v1"]["denied_by"] == ["e1", "s1"] and "denied_by" not in g["b1"]
    assert "kept on the plans; elevation e1, section s1 draw it closed" in out


def test_a_void_only_the_plans_see_or_one_they_drop_is_denied_by_no_sheet(tmp_path, built, monkeypatch, capsys):
    voids = [{"id": v, "kind": "void", "plan": True, "sheet": "p", "outline": [[0, 0], [1, 0], [1, 1]]} for v in ("v1", "v2")]
    root, read = project(tmp_path, built, drawn_box(0.0, 10.5), voids)
    monkeypatch.setattr(recipe, "build", lambda b: SimpleNamespace(ids={x["id"] for x in b.get("extras") or []}))

    def scores(self, model, sky=False):
        v1, v2 = "v1" in model.ids, "v2" in model.ids
        if sky:
            return {"plan p": {"iou": 0.5 + 0.2 * v1 - 0.2 * v2, "usable": True, "kind": "plan"}}
        return {"s1": {"iou": 0.6 - 0.1 * v2, "usable": True, "kind": "section"}}   # the section does not see v1, it denies v2
    monkeypatch.setattr(extras.Sides, "scores", scores)
    g = extras.gate(root / "check", root / "ingest", read)["extras"]
    assert g["v1"]["verdict"] == "kept" and "denied_by" not in g["v1"]
    assert g["v2"]["verdict"] == "dropped" and "denied_by" not in g["v2"]
    assert "closed" not in capsys.readouterr().out
