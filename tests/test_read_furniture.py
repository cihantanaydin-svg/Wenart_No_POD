"""read.furniture on a small synthetic plan sheet: drawing units of 1 cm, one room 6 x 4 m at the origin."""
import json

import numpy as np
from PIL import Image

from wenart2.read import furniture as fu

U = 0.01


def rect(x0, y0, x1, y1, n=1):
    """the four sides of a rectangle, each cut into n pieces"""
    out = []
    for a, b in (((x0, y0), (x1, y0)), ((x1, y0), (x1, y1)), ((x1, y1), (x0, y1)), ((x0, y1), (x0, y0))):
        for k in range(n):
            p = [a[i] + (b[i] - a[i]) * k / n for i in (0, 1)]
            q = [a[i] + (b[i] - a[i]) * (k + 1) / n for i in (0, 1)]
            out.append((*p, *q))
    return out


def make(tmp_path):
    """entities: wall (one long line), sofa (an insert), table block with two chairs, a stool of four loose lines,
    a pillar outside the room, a bed too large for a piece (5 m)"""
    ents = [("W", rect(0, 0, 600, 400)[:1]),
            ("S1", rect(50, 300, 250, 390, 2)),
            ("T1", rect(300, 100, 420, 180, 2) + rect(240, 120, 285, 165, 2) + rect(435, 120, 480, 165, 2)),
            ("OUT", rect(700, 100, 760, 160, 2)),
            ("BIG", rect(10, 10, 560, 60, 2))]
    for i, s in enumerate(rect(100, 200, 140, 240)):
        ents.append((f"L{i}", [s]))
    seg, ent, handles = [], [], []
    for i, (h, ss) in enumerate(ents):
        handles.append(h)
        seg += ss
        ent += [i] * len(ss)
    d = tmp_path / "ingest"
    d.mkdir()
    np.savez(d / "p.segments.npz", seg=np.array(seg, float), seg_ent=np.array(ent, np.int32), ent_handle=np.array(handles))
    (d / "p.json").write_text(json.dumps({"id": "p", "inserts": [{"handle": "S1", "block": "koltuk", "bbox": [50, 300, 250, 390]},
                                                               {"handle": "T1", "block": "masa", "bbox": None}]}))
    brief = {"unit_m": U, "sheets": [{"id": "p", "role": "plan", "region": [-100, -100, 900, 600]}],
             "storeys": [{"name": "GROUND FLOOR", "level": 0.0, "sheet": "p",
                          "rooms": [{"id": "r1", "name": "SALON", "type": "living", "outline": [[0, 0], [600, 0], [600, 400], [0, 400]]}]},
                         {"name": "FIRST FLOOR", "level": 3.0, "like": "GROUND FLOOR"}]}
    return brief, d


def test_candidates_are_the_pieces_in_the_room(tmp_path):
    brief, ingest = make(tmp_path)
    c = fu.candidates(brief, ingest, "GROUND FLOOR", "r1")
    # rows from the top: the sofa (y 300..390), the stool (200..240), then the table's row left to right: chair, table, chair
    assert [(x["block"], x["size_m"]) for x in c] == [
        ("koltuk", [2.0, 0.9]), (None, [0.4, 0.4]), ("masa", [0.45, 0.45]), ("masa", [1.2, 0.8]), ("masa", [0.45, 0.45])]
    assert [x["n"] for x in c] == [1, 2, 3, 4, 5]
    assert [x["handle"] for x in c] == ["S1", None, "T1", "T1", "T1"]
    assert all(len(x["outline"]) == 4 and len(x["segs"]) >= 4 for x in c)
    xs = [np.mean([p[0] for p in x["outline"]]) for x in c[2:]]
    assert xs == sorted(xs)                                    # one row, left to right


def test_a_copied_storey_has_the_same_candidates(tmp_path):
    brief, ingest = make(tmp_path)
    assert len(fu.candidates(brief, ingest, "FIRST FLOOR", "r1")) == 5


def test_a_room_without_a_piece_has_none(tmp_path):
    brief, ingest = make(tmp_path)
    brief["storeys"][0]["rooms"][0]["outline"] = [[500, 200], [590, 200], [590, 290], [500, 290]]
    assert fu.candidates(brief, ingest, "GROUND FLOOR", "r1") == []


def test_card_is_the_room_plus_a_margin_with_up_as_up(tmp_path):
    brief, ingest = make(tmp_path)
    c = fu.candidates(brief, ingest, "GROUND FLOOR", "r1")
    png = fu.card(brief, ingest, "GROUND FLOOR", "r1", c, tmp_path / "c.png", px_per_m=50)
    im = Image.open(png)
    assert im.size == (int(7.2 * 50) + 1, int(5.2 * 50) + 1)
    a = np.array(im)
    # the sofa is at the top of the plan: its colour (first colour) is in the upper half only, the last chair's (fifth) in the lower
    assert (a[: a.shape[0] // 2] == fu.COLORS[0]).all(axis=2).any() and not (a[a.shape[0] // 2:] == fu.COLORS[0]).all(axis=2).any()
    assert (a[a.shape[0] // 2:] == fu.COLORS[4]).all(axis=2).any()


def test_write_job_files(tmp_path):
    brief, ingest = make(tmp_path)
    bp = tmp_path / "brief.json"
    bp.write_text(json.dumps(brief))
    job = fu.write_job(bp, ingest, tmp_path / "read", tmp_path / "rooms", ["GROUND FLOOR/r1"])
    assert job == tmp_path / "read" / "jobs" / "furniture.md"
    text = job.read_text()
    assert str(fu.HERE / "prompt_common.md") in text and str(fu.HERE / "prompt_furniture.md") in text
    assert "GROUND FLOOR/r1" in text and "SALON" in text and "candidates: 5" in text
    assert str((tmp_path / "read" / "furniture.json").resolve()) in text
    card = tmp_path / "rooms" / "furniture_GROUND_FLOOR_r1.png"
    assert card.is_file() and str(card.resolve()) in text
    saved = json.loads((tmp_path / "read" / "furniture_candidates.json").read_text())["rooms"]["GROUND FLOOR/r1"]
    assert saved["sheet"] == "p" and len(saved["candidates"]) == 5 and saved["card"] == str(card)


def test_write_job_without_candidates_is_none(tmp_path):
    brief, ingest = make(tmp_path)
    brief["storeys"][0]["rooms"][0]["outline"] = [[500, 200], [590, 200], [590, 290], [500, 290]]
    bp = tmp_path / "brief.json"
    bp.write_text(json.dumps(brief))
    assert fu.write_job(bp, ingest, tmp_path / "read", tmp_path / "rooms", ["GROUND FLOOR/r1"]) is None
    assert not (tmp_path / "read" / "jobs").exists()


def test_safe_names():
    assert fu.safe("ZEMİN KAT_r/1") == "ZEMIN_KAT_r_1"


def test_a_long_line_drawn_in_short_pieces_does_not_join_the_pieces_it_crosses(tmp_path):
    """Two stools of loose lines, 3 m apart, with a 5.6 m grid line through both, drawn as 1 m pieces (real06's wall sofa was
    lost this way: it hung on an 8.7 m strip)."""
    brief, ingest = make(tmp_path)
    z = np.load(ingest / "p.segments.npz")
    seg, ent, handles = list(map(tuple, z["seg"])), list(z["seg_ent"]), list(z["ent_handle"])
    second = rect(400, 200, 440, 240)                                         # the first stool is at 100..140, 200..240
    line = [(20 + 100 * k, 220, 20 + 100 * (k + 1), 220) for k in range(5)] + [(520, 220, 580, 220)]
    for s in second + line:
        handles.append(f"X{len(handles)}")
        seg.append(s)
        ent.append(len(handles) - 1)
    np.savez(ingest / "p.segments.npz", seg=np.array(seg, float), seg_ent=np.array(ent, np.int32), ent_handle=np.array(handles))
    stools = [x for x in fu.candidates(brief, ingest, "GROUND FLOOR", "r1") if x["handle"] is None]
    assert sorted(x["size_m"] for x in stools) == [[0.4, 0.4], [0.4, 0.4]]
    assert fu._long_runs(np.array(line, float), U).all() and not fu._long_runs(np.array(second, float), U).any()
