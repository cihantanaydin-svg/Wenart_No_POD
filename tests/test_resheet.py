"""resheet: the reader's sheets made from model space, on a synthetic DXF. Two plans side by side, a title under them that
belongs to no ingest sheet (a stray), a 3 x 3 line grid in each plan."""
import json

import ezdxf
import numpy as np
import pytest
from PIL import Image

from wenart2.check import snap
from wenart2.ingest import run
from wenart2.ingest.__main__ import main
from wenart2.ingest.resheet import resheet, same_region


def _cluster(msp, x, y, size, label):
    step = size / 10
    for i in range(11):
        msp.add_line((x, y + i * step), (x + size, y + i * step))
        msp.add_line((x + i * step, y), (x + i * step, y + size))
    msp.add_text(label, height=size * 0.05, dxfattribs={"insert": (x + size * 0.1, y + size * 0.55)})


@pytest.fixture(scope="module")
def ingest(tmp_path_factory):
    d = tmp_path_factory.mktemp("resheet")
    doc = ezdxf.new("R2018")
    msp = doc.modelspace()
    _cluster(msp, 0, 0, 100, "SALON")
    _cluster(msp, 400, 0, 100, "BANYO")
    msp.add_text("ZEMIN KAT PLANI", height=8, dxfattribs={"insert": (180, -120)})      # the title, far under both plans
    doc.saveas(d / "in.dxf")
    out = d / "ingest"
    idx = run.ingest(d / "in.dxf", out, log=lambda *_: None)
    assert [s["id"] for s in idx["sheets"]] == ["s01", "s02"]
    return out


def _set(tmp_path, rows):
    f = tmp_path / "set.json"
    f.write_text(json.dumps({"sheets": [{"id": i, "region": r} for i, r in rows]}))
    return f


def _copy(ingest, tmp_path):
    import shutil
    out = tmp_path / "ingest"
    shutil.copytree(ingest, out)
    return out


def test_ingest_keeps_the_strays(ingest):
    idx = json.loads((ingest / "index.json").read_text())
    st = idx["stray_items"]
    assert st["texts"] == 1 and st["json"] == "strays.json"
    meta = json.loads((ingest / "strays.json").read_text(encoding="utf-8"))
    assert [t["text"] for t in meta["texts"]] == ["ZEMIN KAT PLANI"]
    assert (ingest / "strays.segments.npz").is_file()


def test_joined_sheet_holds_both_plans_and_the_stray_title(ingest, tmp_path):
    out = _copy(ingest, tmp_path)
    d = resheet(out, _set(tmp_path, [("p1", [0, -130, 500, 100])]), log=lambda *_: None)
    assert [e["id"] for e in d] == ["p1"] and d[0]["from"] == ["s01", "s02"] and d[0]["from_strays"]
    meta = json.loads((out / "p1.json").read_text(encoding="utf-8"))
    assert sorted(t["text"] for t in meta["texts"]) == ["BANYO", "SALON", "ZEMIN KAT PLANI"]
    z = np.load(out / "p1.segments.npz")
    assert len(z["seg"]) == 44 and meta["n_segments"] == 44                     # 22 lines in each plan, none twice
    assert z["seg"][:, [0, 2]].min() == 0 and z["seg"][:, [0, 2]].max() == 500
    assert len(z["text_rgb"]) == 3 and len(z["ent_handle"]) == 44
    img = Image.open(out / "p1.png")
    assert max(img.size) <= 1568
    arr = np.asarray(img.convert("L"))[26:-26, 64:-64]
    h, w = arr.shape                                                            # both plans are drawn: dark pixels left and right
    assert (arr[:, : w // 3] < 128).any() and (arr[:, 2 * w // 3:] < 128).any()
    assert list((out / "p1_tiles").glob("r*c*.png"))
    idx = json.loads((out / "index.json").read_text())
    e = idx["derived"][0]
    assert e["entities"] == {"segments": 44, "texts": 3, "dimensions": 0, "inserts": 0, "hatches": 0}
    assert e["files"] == {"png": "p1.png", "json": "p1.json", "segments": "p1.segments.npz", "tiles": "p1_tiles"}
    assert [s["id"] for s in idx["sheets"]] == ["s01", "s02"]                   # ingest sheets untouched


def test_a_part_holds_only_its_part(ingest, tmp_path):
    out = _copy(ingest, tmp_path)
    before = (out / "s02.json").read_bytes()
    resheet(out, _set(tmp_path, [("s02a", [400, 0, 450, 100]), ("s01", [0, 0, 100, 100]), ("s02", [400, 0, 500, 55])]),
            log=lambda *_: None)
    meta = json.loads((out / "s02a.json").read_text(encoding="utf-8"))
    assert [t["text"] for t in meta["texts"]] == ["BANYO"] and meta["n_segments"] == 17
    z = np.load(out / "s02a.segments.npz")                                      # 11 lines across it, 6 of the 11 upright ones
    assert len(z["seg"]) == 17 and z["seg"][:, [0, 2]].min(axis=1).max() <= 450  # (an across line keeps its whole length)
    assert not (out / "s01_r.png").exists()                                     # an ingest sheet with its own region: no copy
    # s02 asked with another region: derived files beside the ingest ones, which stay
    assert (out / "s02_r.png").is_file() and (out / "s02.json").read_bytes() == before
    meta = json.loads((out / "s02_r.json").read_text(encoding="utf-8"))
    assert meta["region"] == [400.0, 0.0, 500.0, 55.0]
    assert [e["id"] for e in json.loads((out / "index.json").read_text())["derived"]] == ["s02a", "s02"]


def test_same_region_and_idempotent(ingest, tmp_path):
    assert same_region([0, 0, 100, 100.9], [0, 0, 100, 100]) and not same_region([0, 0, 100, 102], [0, 0, 100, 100])
    out = _copy(ingest, tmp_path)
    f = _set(tmp_path, [("p1", [0, -130, 500, 100])])
    resheet(out, f, log=lambda *_: None)
    t = (out / "p1.png").stat().st_mtime_ns
    resheet(out, f, log=lambda *_: None)
    assert (out / "p1.png").stat().st_mtime_ns == t                             # listed and present: not made again
    f.write_text(json.dumps({"sheets": []}))
    assert resheet(out, f) == [] and not (out / "p1.png").exists() and not (out / "p1_tiles").exists()


def test_command(ingest, tmp_path):
    out = _copy(ingest, tmp_path)
    assert main(["resheet", str(out), str(_set(tmp_path, [("p1", [0, -130, 500, 100])]))]) == 0
    assert (out / "p1.segments.npz").is_file()


def test_snap_finds_a_derived_sheet_by_its_id(ingest, tmp_path):
    out = _copy(ingest, tmp_path)
    resheet(out, _set(tmp_path, [("s02", [400, 0, 500, 55]), ("p1", [0, -130, 500, 100])]), log=lambda *_: None)
    assert len(snap._sheet_of(out, "p1").seg) == 44
    assert len(snap._sheet_of(out, "s02").seg) < 44 and len(snap._sheet_of(out, "s02").seg) != 22   # the derived one, not the ingest sheet
    assert len(snap._sheet_of(_copy(ingest, tmp_path / "x"), "s01").seg) == 22      # an old folder: the ingest file
    assert snap._sheet_of(out, "zzz") is None


def _snapshot(folder):
    return {p.relative_to(folder).as_posix(): p.read_bytes() for p in sorted(folder.rglob("*")) if p.is_file()}


def test_a_row_id_never_takes_an_ingest_file_name_or_leaves_the_folder(ingest, tmp_path):
    out = _copy(ingest, tmp_path / "w")
    (tmp_path / "w" / "x").mkdir()
    (tmp_path / "w" / "x" / "plan.png").write_bytes(b"outside")
    before_ingest = {k: v for k, v in _snapshot(out).items() if k != "index.json"}
    outside = _snapshot(tmp_path / "w" / "x")
    ids = ["strays", "index", "overview", "drawing", "../x/plan", "s01_tiles/../s01", "a b", "ö", "s02", "Strays", "s01/../../x"]
    rows = [(i, [0, -130, 500, 100]) for i in ids]
    d = resheet(out, _set(tmp_path, rows), log=lambda *_: None)
    assert [e["id"] for e in d] == ids
    after = _snapshot(out)
    for k, v in before_ingest.items():
        assert after[k] == v, k                                                 # no ingest file changed or lost
    assert _snapshot(tmp_path / "w" / "x") == outside                           # nothing written outside the ingest folder
    assert sorted(p.name for p in (tmp_path / "w").iterdir()) == ["ingest", "x"]  # nothing beside the ingest folder
    bases = [e["files"]["json"] for e in d]
    assert len(set(b.lower() for b in bases)) == len(bases)                     # every sheet its own files
    for e in d:
        assert all("/" not in v and ".." not in v for v in e["files"].values())
    by_id = {e["id"]: e["files"]["json"] for e in d}
    assert by_id["strays"] == "strays_r.json" and by_id["../x/plan"] == "x_plan_r.json" and by_id["a b"] == "a_b_r.json"


def test_an_old_derived_set_goes_when_its_region_holds_nothing_now(ingest, tmp_path):
    out = _copy(ingest, tmp_path)
    resheet(out, _set(tmp_path, [("p1", [0, -130, 500, 100])]), log=lambda *_: None)
    assert (out / "p1.json").is_file()
    d = resheet(out, _set(tmp_path, [("p1", [5000, 5000, 5100, 5100])]), log=lambda *_: None)     # asked for, but empty
    assert d == [] and json.loads((out / "index.json").read_text())["derived"] == []
    assert not (out / "p1.json").exists() and not (out / "p1.png").exists() and not (out / "p1_tiles").exists()
    assert not (out / "p1.segments.npz").exists()
    assert (out / "s01.json").is_file() and (out / "strays.json").is_file()


def test_deleting_derived_files_never_reaches_ingest_files_or_outside(ingest, tmp_path):
    out = _copy(ingest, tmp_path / "w")
    (tmp_path / "w" / "keep.txt").write_text("outside")
    idx = json.loads((out / "index.json").read_text())
    idx["derived"] = [{"id": "s01", "region": [0, 0, 1, 1], "files": {"png": "s01.png", "json": "s01.json", "segments": "s01.segments.npz", "tiles": "s01_tiles"}},
                      {"id": "bad", "region": [0, 0, 1, 1], "files": {"png": "../keep.txt", "json": "../keep.json", "segments": "../keep.txt", "tiles": "../x"}}]
    (out / "index.json").write_text(json.dumps(idx))
    before = {k: v for k, v in _snapshot(out).items() if k != "index.json"}
    resheet(out, _set(tmp_path, []), log=lambda *_: None)
    assert {k: v for k, v in _snapshot(out).items() if k != "index.json"} == before and (tmp_path / "w" / "keep.txt").is_file()


def test_every_check_reads_the_sheet_the_reader_read(ingest, tmp_path):
    """A derived sheet with an ingest id (s02, a smaller region) is stored as s02_r.*: align, compare, second and snap all
    take that one, through the same helper."""
    from wenart2.check import compare, second
    from wenart2.check.sheetfiles import sheet_files
    out = _copy(ingest, tmp_path)
    resheet(out, _set(tmp_path, [("s02", [400, 0, 500, 40]), ("p1", [0, -130, 500, 100])]), log=lambda *_: None)
    f = sheet_files(out, "s02")
    assert f.base == "s02_r" and f.derived and f.json.name == "s02_r.json" and f.segments.name == "s02_r.segments.npz"
    assert sheet_files(out, "p1").base == "p1" and sheet_files(out, "s01").base == "s01" and not sheet_files(out, "s01").derived
    assert sheet_files(out, "zzz") is None and sheet_files(out, "../s01") is None
    derived_texts = json.loads((out / "s02_r.json").read_text(encoding="utf-8"))["texts"]
    ingest_texts = json.loads((out / "s02.json").read_text(encoding="utf-8"))["texts"]
    assert derived_texts == [] and len(ingest_texts) == 1                       # the two sheets differ in what they hold
    assert compare._sheet_json(out, "s02", {})["texts"] == derived_texts
    assert second._sheet_data(out, "s02", {})["texts"] == derived_texts
    assert second._data_sheet(out, "s02", [400, 0, 500, 40]) == "s02_r"
    assert len(snap._sheet_of(out, "s02").seg) == len(np.load(out / "s02_r.segments.npz")["seg"])
    old = _copy(ingest, tmp_path / "old")                                       # an old folder: the ingest sheet, or its parent
    (old / "index.json").write_text(json.dumps({"sheets": json.loads((old / "index.json").read_text())["sheets"]}))
    assert sheet_files(old, "s02").base == "s02" and sheet_files(old, "s02c").base == "s02"
    assert sheet_files(old, "q", [410, 10, 420, 20]).id == "s02"
