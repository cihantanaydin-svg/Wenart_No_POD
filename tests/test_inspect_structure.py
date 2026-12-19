"""The job file and the gate for the inspector's roof and storey fixes, on the synthetic box of test_inspect_elevation
(10 x 6 m, one storey, drawing units of 1 cm, the elevation e1 seen from the south wall)."""
import json

from PIL import Image

from test_inspect_elevation import CHECK, make_brief, write_project
from test_inspect_extras import drawn_box
from wenart2.build import recipe
from wenart2.inspect import __main__ as cli
from wenart2.inspect import elevation as el
from wenart2.inspect import extras, structure

EV = {"sheet": "e1"}


def brief_with(height=3.0, roof=None):
    b = make_brief()
    b["storeys"][0]["height"] = height
    if roof:
        b["roof"] = {**b["roof"], **roof}
    return b


def project(tmp_path, brief, before, fixes, drawn_h, x1=10.0):
    """A project whose brief already holds the fixes (as check.run leaves it), `before` what was there, and a drawing of the box."""
    model = recipe.build(brief)
    root = write_project(tmp_path, (brief, model, recipe.to_json(model.prisms)), drawn_box(0.0, x1, h1=drawn_h))
    (root / "check" / "brief.json").write_text(json.dumps(brief))
    (root / "check" / "check.json").write_text(json.dumps({**CHECK, "structure": before}))
    read = tmp_path / "read"
    read.mkdir()
    (read / "structure.json").write_text(json.dumps({"fixes": fixes, "unread": []}))
    return root, read


def storey_fix(fid, height):
    return {"id": fid, "what": "storey", "name": "K", "set": {"height": height}, "ev": EV, "conf": 0.7}


def roof_fix(fid, **s):
    return {"id": fid, "what": "roof", "set": s, "ev": EV, "conf": 0.7}


def test_gate_keeps_a_fix_that_brings_the_top_onto_the_drawing_and_drops_one_that_takes_it_away(tmp_path, capsys):
    # the box is drawn 4.0 m high (a storey and the 0.5 m parapet of the flat roof). f1 raised the storey from 3.0 to 3.5 (good, also without f2);
    # f2 is a roof fix that made a gable to a ridge of 5.0 (bad)
    b = brief_with(3.5, {"form": "gable", "ridge": "x", "top": 5.0, "eaves": None})
    before = {"f1": {"storey": "K", "height": 3.0}, "f2": {"roof": {"form": "flat", "ridge": None, "top": None}}}
    root, read = project(tmp_path, b, before, [storey_fix("f1", 3.5), roof_fix("f2", form="gable", ridge="x", top=5.0)], 4.0)
    assert cli.main(["structure-gate", str(root / "check"), str(root / "ingest"), str(read)]) == 0
    g = json.loads((read / "structure_gate.json").read_text())["fixes"]
    assert g["f1"]["verdict"] == "kept" and g["f1"]["iou_with"] > g["f1"]["iou_without"] + extras.GATE_MIN
    assert g["f2"]["verdict"] == "dropped" and g["f2"]["iou_with"] < g["f2"]["iou_without"]
    fixes = {i["id"]: i for i in json.loads((read / "structure.json").read_text())["fixes"]}
    assert "dropped" not in fixes["f1"] and fixes["f2"]["dropped"] is True and "against" in fixes["f2"]["dropped_why"]
    out = capsys.readouterr().out.splitlines()
    assert len(out) == 2 and out[0].startswith("f1") and "kept" in out[0] and "dropped" in out[1]


def test_gate_honours_judged_and_skips_dropped_and_unapplied_fixes(tmp_path):
    b = brief_with(2.0)
    before = {"f1": {"storey": "K", "height": 3.0}, "f3": {"storey": "K", "height": 3.0}}
    fixes = [dict(storey_fix("f1", 2.0), judged="kept"), storey_fix("f2", 2.0), dict(storey_fix("f3", 2.0), dropped=True)]   # f2 was not applied
    root, read = project(tmp_path, b, before, fixes, 3.0)
    g = structure.gate(root / "check", root / "ingest", read)["fixes"]
    assert g == {"f1": {"verdict": "kept", "why": "by the judges"}}
    assert "dropped_why" not in json.loads((read / "structure.json").read_text())["fixes"][0]


def test_a_field_two_fixes_set_is_not_taken_back_for_one_of_them(tmp_path):
    b = brief_with(3.5, {"form": "gable", "ridge": "x", "top": 5.0})
    before = {"f1": {"roof": {"top": 5.0}}, "f2": {"roof": {"top": 4.0}}}
    assert structure._without(b, "f1", before["f1"], {"roof": [before["f2"]["roof"]], "storey": []})["roof"]["top"] == 5.0
    assert structure._without(b, "f1", before["f1"], {"roof": [], "storey": []})["roof"]["top"] == 5.0   # no other: back to its own before
    assert structure._without(b, "f2", before["f2"], {"roof": [], "storey": []})["roof"]["top"] == 4.0


def test_a_roof_the_fix_made_is_gone_without_it():
    b = brief_with(3.0, {"form": "gable", "top": 5.0})
    got = structure._without(b, "f1", {"roof": {"form": None, "top": None}}, {"roof": [], "storey": []})
    assert "roof" not in got and b["roof"]["form"] == "gable"          # the brief itself is not touched


def test_job_file_names_the_prompt_the_roof_and_the_storeys(tmp_path):
    b = brief_with(3.0, {"form": "gable", "ridge": "x", "top": 5.0, "pitch": 30})
    root, read = project(tmp_path, b, {}, [], 3.5)
    ingest = root / "ingest"
    (ingest / "e1.json").write_text("{}")
    Image.new("RGB", (4, 4)).save(ingest / "e1.png")
    (ingest / "e1_tiles").mkdir()
    insp = tmp_path / "inspect"
    el.run(root / "build", root / "check", ingest, insp)
    job, answer = tmp_path / "read" / "jobs" / "structure.md", read / "structure.json"
    assert cli.main(["structure-job", str(root / "check"), str(ingest), str(insp), "--out", str(job), "--answer", str(answer)]) == 0
    text = job.read_text()
    sil = json.loads((insp / "elevations.json").read_text())["sheets"]["e1"]
    for want in ("prompt_structure.md", "Roof: form gable, pitch 30, top 5.0, eaves None, ridge x", "- K: level 0.0, height 3.0", "plan side: down",
                 f"the model {sil['silhouette']['model_top_m']} m, the drawing {sil['silhouette']['drawing_top_m']} m", "e1_overlay.png",
                 f"saves it as {answer.resolve()}.", "JSON object and nothing else"):
        assert want in text, want
    assert text.index("prompt_structure.md") < text.index("Roof:") < text.index("### e1")


# ---------------------------------------------------------------- the fix to an extra

def extra_fix(fid, name, **s):
    return {"id": fid, "what": "extra", "name": name, "set": s, "ev": EV, "conf": 0.7}


def test_without_puts_an_extras_old_values_back_except_a_field_another_fix_sets():
    b = brief_with(3.0)
    b["extras"] = [{"id": "x1", "kind": "hip", "z0": 2.0, "z1": 3.5}, {"id": "x2", "kind": "hip", "z0": 2.0, "z1": 3.5}]
    f1 = {"extra": "x1", "values": {"kind": "gable", "z1": 3.0}}
    got = structure._without(b, "f1", f1, {"roof": [], "storey": [], "extra": []})
    assert (got["extras"][0]["kind"], got["extras"][0]["z1"], got["extras"][0]["z0"]) == ("gable", 3.0, 2.0)   # `values` are the old ones
    assert b["extras"][0]["kind"] == "hip"                                                                       # the brief itself is not touched
    other = {"extra": "x1", "values": {"z1": 1.0}}
    got = structure._without(b, "f1", f1, {"roof": [], "storey": [], "extra": [other]})
    assert (got["extras"][0]["kind"], got["extras"][0]["z1"]) == ("gable", 3.5)                                  # z1 is also set by another fix
    got = structure._without(b, "f1", f1, {"roof": [], "storey": [], "extra": [{"extra": "x2", "values": {"z1": 1.0}}]})
    assert got["extras"][0]["z1"] == 3.0 and got["extras"][1]["z1"] == 3.5                                       # a fix to another extra does not count


def test_gate_keeps_an_extra_fix_that_helps_and_drops_one_that_does_not(tmp_path, monkeypatch, capsys):
    from test_inspect_extras import extra, fake_build
    monkeypatch.setattr(recipe, "build", fake_build)
    b = brief_with(3.5, {"form": "flat"})
    b["extras"] = [extra("good", 10.0, 10.5, z1=3.5), extra("bad", 12.0, 13.0, z1=6.0)]        # as the fixes left them
    before = {"f1": {"extra": "good", "values": {"z1": 2.0}}, "f2": {"extra": "bad", "values": {"z1": 0.5}}}
    root, read = project(tmp_path, b, before, [extra_fix("f1", "good", z1=3.5), extra_fix("f2", "bad", z1=6.0)], 4.0, x1=10.5)   # drawn: box and the part to 10.5 m
    g = structure.gate(root / "check", root / "ingest", read)["fixes"]
    assert g["f1"]["verdict"] == "kept" and g["f1"]["iou_with"] > g["f1"]["iou_without"]
    assert g["f2"]["verdict"] == "dropped"
    fixes = {i["id"]: i for i in json.loads((read / "structure.json").read_text())["fixes"]}
    assert "dropped" not in fixes["f1"] and fixes["f2"]["dropped"] is True
    assert "(extra)" in capsys.readouterr().out


def test_gate_drops_a_fix_that_only_helped_while_another_was_in(tmp_path, capsys):
    # drawn 3.5 m. Before: storey 3.0 and a 0.5 m parapet, which is right. f1 raises the storey to 4.0 (top 4.5, bad); f2 cuts the parapet
    # to 0.25 m: with f1 in (top 4.25) it looks like a help, alone (3.25) it is worse than the 3.5 there was. f1 goes first, f2 follows.
    b = brief_with(4.0, {"form": "flat", "parapet": 0.25})
    before = {"f1": {"storey": "K", "height": 3.0}, "f2": {"roof": {"parapet": 0.5}}}
    root, read = project(tmp_path, b, before, [storey_fix("f1", 4.0), roof_fix("f2", parapet=0.25)], 3.5)
    g = structure.gate(root / "check", root / "ingest", read)["fixes"]
    assert (g["f1"]["verdict"], g["f2"]["verdict"]) == ("dropped", "dropped")
    assert g["f1"]["iou_with"] < g["f1"]["iou_without"] and g["f2"]["iou_with"] < g["f2"]["iou_without"]
    assert g["f2"]["iou_without"] > 0.99 and g["f2"]["iou_with"] > 0.9                    # measured in round 2: against the model with neither
    fixes = {i["id"]: i for i in json.loads((read / "structure.json").read_text())["fixes"]}
    assert fixes["f1"]["dropped"] is True and fixes["f2"]["dropped"] is True
    out = capsys.readouterr().out.splitlines()
    assert [o.split(":")[0].split(" ")[0] for o in out] == ["f1", "f2"] and all("dropped" in o for o in out)
