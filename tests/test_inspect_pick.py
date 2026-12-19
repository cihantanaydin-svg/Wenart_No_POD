"""The pick job lists the right pictures; apply copies the inspector's pick over render_<tag>.png and notes a bad one."""
import json
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest
from PIL import Image

from wenart2.inspect import __main__ as cli
from wenart2.inspect import pick

FIX = Path(__file__).parent / "fixtures"


def png(path, level):
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.fromarray(np.full((8, 8, 3), level, np.uint8)).save(path)
    return path


def level(path):
    return int(np.asarray(Image.open(path))[0, 0, 0])


def view(build, vid, seeds=3, tag="t", guide=("lines.png",)):
    d = build / "views" / vid
    for n in guide:
        png(d / n, 1)
    cands = [{"seed": s, "kept": 0.5, "refined": False, "file": f"render_{tag}_s{s}.png"} for s in range(seeds)]
    for c in cands:
        png(d / c["file"], 10 + c["seed"] * 10)
    png(d / f"render_{tag}.png", 10)
    (d / f"render_{tag}.json").write_text(json.dumps({"chosen_seed": 0, "kept": 0.5, "candidates": cands}))
    return d


@pytest.fixture
def proj(tmp_path, monkeypatch):
    brief = json.loads((FIX / "house.json").read_text())
    (tmp_path / "check").mkdir()
    (tmp_path / "check" / "brief.json").write_text(json.dumps(brief))
    (tmp_path / "check" / "check.json").write_text("{}")
    (tmp_path / "ingest").mkdir()
    build = tmp_path / "build"
    cams = [{"id": "ext_front", "kind": "exterior", "target": [0, 0, 0]}, {"id": "ext_one", "kind": "exterior", "target": [0, 0, 0]},
            {"id": "int_salon", "kind": "interior", "room": "salon"}, {"id": "int_solo", "kind": "interior", "room": "x"}]
    (build).mkdir()
    (build / "cameras.json").write_text(json.dumps(cams))
    view(build, "ext_front", guide=("lines.png", "lines_drawn.png"))
    view(build, "ext_one", seeds=1)
    view(build, "int_salon", guide=("lines.png", "clay.png"))
    view(build, "int_solo", seeds=2)
    (build / "views" / "int_solo" / "render_t_s1.png").unlink()                      # one file is gone: one candidate left
    elev = png(tmp_path / "ingest" / "e1.png", 5)
    monkeypatch.setattr(pick, "fronts_facing", lambda b, c, cam, centre=None: [{"sheet": "E1", "details": None}])
    monkeypatch.setattr(pick, "front_pictures", lambda ingest, b, fronts: [(fronts[0], elev)])
    monkeypatch.setattr(pick, "sheet_files", lambda ingest, sid, region=None: SimpleNamespace(png=elev) if sid == "S1" else None)
    return SimpleNamespace(root=tmp_path, build=build, elev=elev, cards=png(tmp_path / "rooms" / "int_salon.png", 3))


def job(p, kind, **kw):
    return pick.write_job(p.build, p.root / "check", p.root / "ingest", p.root / "rooms", kind, p.root / "job.md", p.root / "pick.json", "t")


def test_exterior_job_lists_elevation_guide_and_candidates_of_views_with_two_or_more(proj):
    text = job(proj, "exterior").read_text()
    assert "### ext_front" in text and "ext_one" not in text and "int_salon" not in text
    assert str(pick.PROMPT) in text and f"{proj.elev.resolve()}" in text
    assert str((proj.build / "views" / "ext_front" / "lines_drawn.png").resolve()) in text      # lines_drawn wins over lines
    for s in range(3):
        assert f"candidate, seed {s}: {(proj.build / 'views' / 'ext_front' / f'render_t_s{s}.png').resolve()}" in text
    assert text.rstrip().endswith(f"{(proj.root / 'pick.json').resolve()}.")


def test_exterior_job_without_a_front_uses_the_plan_of_the_lowest_storey(proj, monkeypatch):
    monkeypatch.setattr(pick, "front_pictures", lambda ingest, b, fronts: [])
    text = job(proj, "exterior").read_text()
    assert "plan of the lowest storey" in text and str(proj.elev.resolve()) in text


def test_interior_job_has_the_room_card_clay_and_needs_two_files(proj):
    text = job(proj, "interior").read_text()
    assert "### int_salon" in text and "int_solo" not in text
    assert str(proj.cards.resolve()) in text and str((proj.build / "views" / "int_salon" / "clay.png").resolve()) in text
    assert "lines.png" not in text


def test_no_job_when_no_view_has_two_candidates(proj):
    (proj.build / "cameras.json").write_text(json.dumps([{"id": "ext_one", "kind": "exterior", "target": [0, 0, 0]}]))
    assert job(proj, "exterior") is None and not (proj.root / "job.md").exists()


def answer(p, views):
    f = p.root / "pick.json"
    f.write_text(json.dumps({"views": views}))
    return f


def test_apply_copies_the_pick_and_notes_it(proj):
    faults = {"0": "porthole", "1": "", "2": "extra window"}
    notes = pick.apply(proj.build, answer(proj, {"ext_front": {"pick": 1, "faults": faults, "why": "clean", "repaint": False, "avoid": "portholes"}}), "t")
    d = proj.build / "views" / "ext_front"
    assert notes == [] and level(d / "render_t.png") == 20
    j = json.loads((d / "render_t.json").read_text())
    assert (j["chosen_seed"], j["picked_by"], j["why"], j["faults"], j["repaint"], j["avoid"]) == (1, "inspector", "clean", faults, False, "portholes")
    assert j["kept"] == 0.5 and len(j["candidates"]) == 3                       # the rest stays


def test_apply_leaves_a_bad_pick_alone_and_says_so(proj):
    ans = answer(proj, {"ext_front": {"pick": 7}, "int_solo": {"pick": 1}, "int_salon": {"pick": True}, "gone": {"pick": 0}, "int_x": {}})
    before = (proj.build / "views" / "ext_front" / "render_t.json").read_text()
    notes = pick.apply(proj.build, ans, "t")
    assert len(notes) == 5 and notes[0].startswith("ext_front: pick 7")
    assert level(proj.build / "views" / "ext_front" / "render_t.png") == 10
    assert (proj.build / "views" / "ext_front" / "render_t.json").read_text() == before
    assert level(proj.build / "views" / "int_salon" / "render_t.png") == 10          # True is not seed 1


def test_apply_gives_only_what_the_answer_has(proj):
    pick.apply(proj.build, answer(proj, {"int_salon": {"pick": 2}}), "t")
    j = json.loads((proj.build / "views" / "int_salon" / "render_t.json").read_text())
    assert j["chosen_seed"] == 2 and j["picked_by"] == "inspector" and "why" not in j and "avoid" not in j


def test_commands(proj, capsys):
    argv = ["pick-job", str(proj.build), str(proj.root / "check"), str(proj.root / "ingest"), "--rooms", str(proj.root / "rooms"),
            "--kind", "interior", "--tag", "t", "--out", str(proj.root / "j" / "job.md"), "--answer", str(proj.root / "pick.json")]
    assert cli.main(argv) == 0 and (proj.root / "j" / "job.md").is_file() and "wrote" in capsys.readouterr().out
    ans = answer(proj, {"int_salon": {"pick": 1}})
    assert cli.main(["pick-apply", str(proj.build), str(ans), "--tag", "t"]) == 0
    assert level(proj.build / "views" / "int_salon" / "render_t.png") == 20
