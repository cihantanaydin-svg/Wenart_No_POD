"""The look at the whole plan on the synthetic house of test_check: overlay pictures with coloured strokes, the
complete job and its lint, and apply-complete (adds, deletes, idempotent, a `like` storey finds its source's plan file)."""
import json

import numpy as np
import pytest
from PIL import Image

from tests.test_check import OX, OY, U, item, reader_files
from tests.test_second import write_ingest
from wenart2.check import __main__ as check_main
from wenart2.check import overlay
from wenart2.ingest import render
from wenart2.ingest import run as ing
from wenart2.read import check as rcheck
from wenart2.read import jobs

REGION = [OX - 0.02, OY - 0.02, OX + 0.2, OY + 0.14]


def ingest_with_pictures(d):
    """test_second's ingest files plus what real ingest writes: the sheet picture, tiles and index.json."""
    write_ingest(d)
    meta = json.loads((d / "s01.json").read_text())
    meta["region"] = REGION
    (d / "s01.json").write_text(json.dumps(meta))
    data, _ = ing.load_sheet(d, "s01")
    view = render.fit_view(REGION)
    render.save_png(render.render(data, view), d / "s01.png")
    s_tile = view.s * 2.5
    tiles = ing._tiles(data, view, s_tile, d / "s01_tiles")
    entry = {"id": "s01", "region": REGION, "view": view.to_json(), "tile_px_per_unit": s_tile, "tiles": tiles,
             "files": {"png": "s01.png", "json": "s01.json", "segments": "s01.segments.npz", "tiles": "s01_tiles"}}
    (d / "index.json").write_text(json.dumps({"sheets": [entry], "derived": []}))
    return view, tiles


@pytest.fixture()
def house(tmp_path):
    view, tiles = ingest_with_pictures(tmp_path / "ingest")
    reader_files(tmp_path / "read")
    s = json.loads((tmp_path / "read" / "set.json").read_text())
    s["sheets"][0]["region"] = REGION
    (tmp_path / "read" / "set.json").write_text(json.dumps(s))
    plan = json.loads((tmp_path / "read" / "plan_s01.json").read_text())
    plan["openings"][0]["tag"] = "90/210"
    plan.pop("note")
    plan["stairs"] = [item(outline=[U(6.0, 3.0), U(7.0, 3.0), U(7.0, 4.0), U(6.0, 4.0)])]
    plan["openings"].append(item(id="w1", kind="window", at=[U(1.0, 0.1), U(2.2, 0.1)], rooms=["r1", "out"], width=1.2))
    (tmp_path / "read" / "plan_s01.json").write_text(json.dumps(plan))
    totals, errors = check_main.run(tmp_path / "ingest", tmp_path / "read", tmp_path / "check")
    assert errors == []
    return tmp_path, view, tiles


def near(im, view, pt, want, r=6):
    """How many pixels within r of the world point have a colour close to `want`."""
    u, v = (int(round(float(c))) for c in view.to_px(*pt))
    a = np.asarray(im.convert("RGB"), int)[v - r:v + r + 1, u - r:u + r + 1]
    return int((np.abs(a - np.array(want)).sum(axis=2) < 90).sum())


def test_overlay_files_and_strokes(house):
    tmp, view, tiles = house
    res = overlay.overlays(tmp / "ingest", tmp / "check", tmp / "ov")
    assert [r["sheet"] for r in res["overlays"]] == ["s01"]               # the `like` storey has no sheet of its own
    row = res["overlays"][0]
    assert row["storey"] == "ZEMİN KAT" and row["counts"] == {"rooms": 2, "doors": 1, "windows": 1, "glazed_doors": 0, "stairs": 1, "balconies": 0}
    assert json.loads((tmp / "ov" / "overlays.json").read_text()) == res
    im = Image.open(tmp / "ov" / "s01_overlay.png")
    base = Image.open(tmp / "ingest" / "s01.png")
    assert im.size == (base.size[0], base.size[1] + overlay.LEGEND_H)
    door = json.loads((tmp / "check" / "brief.json").read_text())["storeys"][0]["openings"][0]["at"]
    mid = [(door[0][0] + door[1][0]) / 2, (door[0][1] + door[1][1]) / 2]
    assert near(im, view, mid, (255, 133, 41), 3) >= 20                    # the door stroke, orange
    assert near(base, view, mid, (255, 133, 41), 3) == 0                   # not on the plain sheet picture
    assert near(im, view, [OX + 1.6 / 50, OY + 0.1 / 50], (51, 137, 255), 3) >= 20       # the window stroke, blue
    # the margin ticks are the sheet's own; the legend is below
    assert np.array_equal(np.asarray(im.convert("RGB"))[:view.my], np.asarray(base.convert("RGB"))[:view.my])
    assert not np.array_equal(np.asarray(im.convert("RGB"))[-overlay.LEGEND_H:], np.full((overlay.LEGEND_H, im.size[0], 3), 255))
    # tiles: same names, same pictures plus the legend, strokes drawn on them too
    assert [t["name"] for t in row["files"]["tiles"]] == [t["name"] for t in tiles] and tiles
    for t in tiles:
        a, b = Image.open(tmp / "ov" / "s01_overlay_tiles" / t["name"]), Image.open(tmp / "ingest" / "s01_tiles" / t["name"])
        assert a.size == (b.size[0], b.size[1] + overlay.LEGEND_H)
    hit = next(t for t in tiles if t["region"][0] <= mid[0] <= t["region"][2] and t["region"][1] <= mid[1] <= t["region"][3])
    tv = render.View(*hit["region"], view.s * 2.5)
    assert near(Image.open(tmp / "ov" / "s01_overlay_tiles" / hit["name"]), tv, mid, (255, 133, 41), 4) >= 20


def test_overlay_command(house, capsys):
    tmp, _, _ = house
    assert check_main.main(["overlay", str(tmp / "ingest"), str(tmp / "check"), "--out", str(tmp / "ov")]) == 0
    assert "s01 (ZEMİN KAT): s01_overlay.png" in capsys.readouterr().out and (tmp / "ov" / "s01_overlay.png").is_file()


def test_complete_job_and_lint(house):
    tmp, _, tiles = house
    overlay.overlays(tmp / "ingest", tmp / "check", tmp / "ov")
    assert not any(m["job"].startswith("complete_") for m in jobs.write_jobs(tmp / "ingest", tmp / "read"))
    made = jobs.write_jobs(tmp / "ingest", tmp / "read", overlays=tmp / "ov")
    job = next(m for m in made if m["job"] == "complete_s01")
    t = open(job["file"]).read()
    ov = (tmp / "ov").resolve()
    assert str(ov / "s01_overlay.png") in t and str(ov / "s01_overlay_tiles") in t and tiles[0]["name"] in t and str(ov / "overlays.json") in t
    assert str(jobs.PROMPT["complete"]) in t and jobs.PROMPT["complete"].is_file()
    assert str((tmp / "ingest").resolve() / "s01.png") in t and str((tmp / "read").resolve() / "complete_s01.json") in t
    assert "1. KAT" in t                                                    # the typical floor that repeats this plan
    assert job["outputs"] == [str((tmp / "read").resolve() / "complete_s01.json")]
    out = tmp / "read" / "complete_s01.json"
    assert rcheck.status(tmp / "read")[-1] == "complete_s01: output missing (%s)" % (tmp / "read").resolve().joinpath("complete_s01.json")
    good = {"sheet": "s01", "storey": "ZEMİN KAT",
            "add": {"openings": [item(id="o2", kind="door", at=[U(2.0, 0.2), U(2.9, 0.2)], rooms=["r1", "out"], width=0.9)]},
            "delete": [{"kind": "opening", "id": "w1", "reason": "the sheet draws no window there"}], "unread": ["x"]}
    out.write_text(json.dumps(good))
    assert rcheck.lint(tmp / "read") == []
    assert rcheck.status(tmp / "read")[-1] == "complete_s01: add rooms 0, openings 1, stairs 0, balconies 0; delete 1"
    bad = {**good, "extra": 1, "sheet": "s02", "add": {"openings": [{"id": "o2", "kind": "door"}], "doors": []},
           "delete": [{"kind": "wall", "id": "x", "reason": "y"}]}
    out.write_text(json.dumps(bad))
    assert len(rcheck.lint(tmp / "read")) == rcheck.MAX_PER_FILE + 1       # plan_s01 is clean; the rest is cut
    text = "\n".join(rcheck.lint_file(out, "complete", json.loads((tmp / "read" / "set.json").read_text())))
    for must in ("key `extra`", ".sheet is 's02'", "`doors`", ".add.openings[0]", ".delete[0].kind is 'wall'"):
        assert must in text


def write_complete(read, storey="1. KAT", **kw):
    c = {"sheet": "s01", "storey": storey,
         "add": {"rooms": [item(id="r3", name="WC", type="wc", flat="A", outline=[U(0.3, 0.3), U(1.0, 0.3), U(1.0, 1.0), U(0.3, 1.0)])],
                 "openings": [item(id="o2", kind="door", at=[U(2.0, 0.2), U(2.9, 0.2)], rooms=["r1", "out"], width=0.9)],
                 "stairs": [item(outline=[U(7.0, 0.3), U(8.0, 0.3), U(8.0, 1.0), U(7.0, 1.0)])],
                 "balconies": [item(kind="balcony", outline=[U(0, 5.0), U(3, 5.0), U(3, 6.0), U(0, 6.0)])]},
         "delete": [{"kind": "opening", "id": "w1", "reason": "no window"}, {"kind": "stair", "id": "stair 0", "reason": "no stair"}],
         **kw}
    (read / "complete_s01.json").write_text(json.dumps(c))


def test_apply_complete_adds_deletes_and_is_idempotent(house):
    tmp, _, _ = house
    read = tmp / "read"
    write_complete(read)                                   # "1. KAT" is `like` ZEMİN KAT: its plan file is plan_s01.json
    res = overlay.apply_complete(read)
    assert res == [{"file": "complete_s01.json", "added": 4, "deleted": 2, "notes": []}]
    p = json.loads((read / "plan_s01.json").read_text())
    assert [r["id"] for r in p["rooms"]] == ["r1", "r2", "r3"] and [o["id"] for o in p["openings"]] == ["o1", "o2"]
    assert len(p["stairs"]) == 1 and p["stairs"][0]["outline"][0] == U(7.0, 0.3) and len(p["balconies"]) == 1
    assert rcheck.lint_file(read / "plan_s01.json", "plan", json.loads((read / "set.json").read_text())) == []
    before = (read / "plan_s01.json").read_bytes()
    again = overlay.apply_complete(read)
    assert again[0]["already"] and (read / "plan_s01.json").read_bytes() == before
    # without the log the adds are refused (same ids, same outlines) and the deletes find nothing: still no change
    (read / overlay.APPLIED).unlink()
    write_complete(read, delete=[{"kind": "opening", "id": "w1", "reason": "no window"}])     # (a stair is deleted by its place in the list: only the log guards that)
    third = overlay.apply_complete(read)[0]
    assert third["added"] == 0 and third["deleted"] == 0 and len(third["notes"]) == 5 and (read / "plan_s01.json").read_bytes() == before
    assert any("id is already" in n for n in third["notes"]) and any("already gone" in n for n in third["notes"])
    # the changed plan checks again
    totals, errors = check_main.run(tmp / "ingest", read, tmp / "check2")
    assert errors == [] and totals["rooms"] == 3 and totals["openings"] == 2


def test_apply_complete_refuses_bad_items_and_missing_plan(house, capsys):
    tmp, _, _ = house
    read = tmp / "read"
    c = {"sheet": "s01", "storey": "ZEMİN KAT", "add": {"openings": [item(id="r1", kind="door", at=[U(1, 1), U(2, 1)], width=0.9), {"id": "o9"}]},
         "delete": [{"kind": "stair", "id": "stair 7", "reason": "x"}, {"kind": "wall", "id": "x", "reason": "y"}]}
    (read / "complete_s01.json").write_text(json.dumps(c))
    r = overlay.apply_complete(read)[0]
    assert r["added"] == 0 and r["deleted"] == 0 and len(r["notes"]) == 4
    assert any("'r1'" in n and "already in" in n for n in r["notes"]) and any("refused" in n and "o9" in n for n in r["notes"])
    (read / "complete_s01.json").write_text(json.dumps({**c, "storey": "NO SUCH", "sheet": "s99", "add": {}, "delete": []}))
    (read / "set.json").write_text(json.dumps({"project": "x", "unit_m": 1, "sheets": [], "storeys": []}))
    assert overlay.apply_complete(read)[0]["notes"] == ["no plan file for storey 'NO SUCH'"]
    assert check_main.main(["apply-complete", str(read)]) == 1
    assert "no plan file" in capsys.readouterr().out


def test_same_place_finds_an_opening_the_plan_already_has():
    have = [{"id": "o7", "at": [[100.0, 0.0], [200.0, 0.0]]}, {"id": "o8", "at": [[500.0, 0.0], [600.0, 0.0]]}]
    assert overlay._same_place({"id": "new", "at": [[105.0, 2.0], [205.0, 2.0]]}, have, near=25.0) == "o7"     # 5 units off
    assert overlay._same_place({"id": "new", "at": [[300.0, 0.0], [400.0, 0.0]]}, have, near=25.0) is None
    assert overlay._same_place({"id": "bad"}, have, near=25.0) is None
