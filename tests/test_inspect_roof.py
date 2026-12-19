"""The gate for the roof plan's planes, on the synthetic box of test_inspect_elevation (10 x 6 m, one storey of 3 m with a
flat roof and its 0.5 m parapet, drawing units of 1 cm, the elevation e1 seen from the south wall)."""
import json

from test_inspect_elevation import CHECK, OX, OY, make_brief, write_project
from test_inspect_extras import drawn_box
from wenart2.build import recipe
from wenart2.inspect import __main__ as cli
from wenart2.inspect import roof

EV = {"sheet": "r"}


def planes_brief(ridge=5.0):
    """The box with a gable of two planes: eaves at 3.0 on the long walls, the ridge along x at `ridge`."""
    b = make_brief()
    pl = lambda pid, y0, y1, fall: {"id": pid, "outline": [[OX, y0], [OX + 1000, y0], [OX + 1000, y1], [OX, y1]],   # noqa: E731
                                    "fall": fall, "pitch": None, "low": 3.0, "high": ridge, "ev": EV, "conf": 0.8, "by": "model"}
    b["roof"] = {**b["roof"], "planes": [pl("r1", OY, OY + 300, [0.0, -1.0]), pl("r2", OY + 300, OY + 600, [0.0, 1.0])],
                 "flats": [], "planes_storey": "K"}
    return b


def project(tmp_path, brief, drawn_h, check=None, **top):
    model = recipe.build(brief)
    root = write_project(tmp_path, (brief, model, recipe.to_json(model.prisms)), drawn_box(0.0, 10.0, h1=drawn_h))
    (root / "check" / "check.json").write_text(json.dumps({**CHECK, **(check or {})}))
    read = tmp_path / "read"
    read.mkdir()
    (read / "roof_planes.json").write_text(json.dumps({"sheet": "r", "planes": [], "flat": [], "unread": [], **top}))
    return root, read


def test_the_gate_keeps_planes_that_bring_the_top_onto_the_drawing(tmp_path, capsys):
    root, read = project(tmp_path, planes_brief(5.0), 5.0)
    assert cli.main(["roof-gate", str(root / "check"), str(root / "ingest"), str(read)]) == 0
    g = json.loads((read / "roof_gate.json").read_text())
    assert g["verdict"] == "kept" and g["iou_with"] > g["iou_without"] and g["planes"] == 2
    assert "dropped" not in json.loads((read / "roof_planes.json").read_text())
    out = capsys.readouterr().out.splitlines()
    assert len(out) == 1 and out[0].startswith("roof planes (2 planes, 0 flats, 0 extras replaced): kept")


def test_the_gate_drops_planes_that_take_the_model_away_from_the_drawing(tmp_path):
    root, read = project(tmp_path, planes_brief(5.0), 3.5)          # the drawing is the flat roof and its parapet
    g = roof.gate(root / "check", root / "ingest", read)
    assert g["verdict"] == "dropped" and g["iou_with"] < g["iou_without"]
    a = json.loads((read / "roof_planes.json").read_text())
    assert a["dropped"] is True and "against" in a["dropped_why"]


def test_the_judges_pin_the_planes(tmp_path):
    root, read = project(tmp_path, planes_brief(5.0), 3.5, judged="kept")
    assert roof.gate(root / "check", root / "ingest", read)["verdict"] == "kept"
    assert "dropped" not in json.loads((read / "roof_planes.json").read_text())


def test_no_planes_no_verdict(tmp_path):
    root, read = project(tmp_path, make_brief(), 3.5)
    assert roof.gate(root / "check", root / "ingest", read)["verdict"] == "none"


def test_the_model_without_the_planes_has_the_replaced_extras_back():
    b = planes_brief()
    porch = {"id": "x1", "kind": "box", "cls": "roof", "outline": [[OX, OY - 100], [OX + 200, OY - 100], [OX + 200, OY], [OX, OY]],
             "z0": 2.8, "z1": 3.0, "ev": EV, "conf": 0.7, "by": "model"}
    w = roof.without(b, {"roof": {"replaced": ["x1"], "replaced_extras": [porch]}})
    assert not {"planes", "flats", "planes_storey"} & set(w["roof"]) and w["extras"] == [porch]
    assert "planes" in b["roof"] and "extras" not in b                     # the brief itself is left as it was
    m = recipe.build(w)
    assert any(p["id"] == "extra:x1" for p in m.prisms) and not any(p["id"].startswith("roof:plane:") for p in m.prisms)
    assert any(p["id"] == "roof:deck" for p in m.prisms)
