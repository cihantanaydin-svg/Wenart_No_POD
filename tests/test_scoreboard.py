import json

from wenart2 import scoreboard as sb
from wenart2.check import compare


def sq(x0, y0, x1, y1):
    return [[x0, y0], [x1, y0], [x1, y1], [x0, y1]]


def op(i, kind, x, y):
    return {"id": i, "kind": kind, "at": [[x - 0.4, y], [x + 0.4, y]], "width": 0.8}


def sheet(i, role, x0):
    return {"id": i, "role": role, "title": i, "scale": 50, "region": [x0, 0, x0 + 20, 20]}


def brief(levels=(0.0, 3.0, 6.0)):
    """unit 1 m. p1 (plan, x 0-20): storey 0; p2 (plan, x 30-50): storey 1 and the like-storey 2; two sections, one elevation."""
    st = [{"name": "S0", "level": levels[0], "height": 3, "sheet": "p1",
           "rooms": [{"id": "R1", "name": "salon", "type": "living", "outline": sq(2, 2, 8, 8)},
                     {"id": "R2", "name": "wc", "type": "wc", "outline": sq(10, 2, 12, 4)}],
           "openings": [op("D1", "door", 5, 8), op("W1", "window", 15, 2), op("G1", "glazed_door", 15, 10)],
           "stairs": [{"outline": sq(14, 14, 16, 18)}]},
          {"name": "S1", "level": levels[1], "height": 3, "sheet": "p2", "rooms": [], "openings": [], "stairs": []},
          {"name": "S2", "level": levels[2], "height": 3, "like": "S1"}]
    if len(levels) > 3:
        st.append({"name": "S3", "level": levels[3], "height": 3, "like": "S1"})
    return {"unit_m": 1.0, "sheets": [sheet("p1", "plan", 0), sheet("p2", "plan", 30), sheet("sec1", "section", 100),
                                      sheet("sec2", "section", 130), sheet("el1", "elevation", 160)], "storeys": st}


def texts(*items):
    return [{"handle": f"H{i}", "layer": "T", "text": t, "x": x, "y": 1.0 + 1.5 * i} for i, (t, x) in enumerate(items)]


def make_project(tmp, name="p1", with_marks=True, levels=(0.0, 3.0, 6.0)):
    d = tmp / "out" / name
    (d / "check").mkdir(parents=True)
    (d / "ingest").mkdir()
    b = brief(levels)
    (d / "check" / "brief.json").write_text(json.dumps(b))
    rooms = [{"id": "R1", "area_text": 36.0, "area_read": 36.5, "area": 36.0, "ok": True},      # read within 5 %, snap within 5 %
             {"id": "R2", "area_text": 10.0, "area_read": 4.0, "area": 10.2, "ok": True},       # only after the snap
             {"id": "R3", "area_text": 20.0, "area_read": 20.0, "area": 30.0, "ok": False},     # snap made it worse
             {"id": "R4", "area_text": None, "area_read": 5.0, "area": 5.0, "ok": None}]
    (d / "check" / "check.json").write_text(json.dumps({"rooms": rooms, "totals": {"facade_matched": 7, "facade_elevation": 9}}))
    if with_marks:
        (d / "ingest" / "s01.json").write_text(json.dumps({"id": "s01", "texts": texts(
            ("+0.00", 101), ("+ 3.00", 101), ("+6,00", 101), ("+3.80", 102), ("300", 103), ("12.5", 104),          # section 1
            ("0,00", 131), ("+3.05", 131), ("+6.00", 132), ("+4.50", 132),                                        # section 2
            ("\u22121.25", 165), ("+9.00", 166), ("+3.80", 99))}))                                                 # elevation; outside every region
    return d


# ---- column 2

def test_level_marks_and_count(tmp_path):
    d = make_project(tmp_path)
    marks, roles = sb.level_marks(d / "ingest", brief())
    assert marks["sec1"] == [0.0, 3.0, 3.8, 6.0]            # "300" and "12.5" are not marks; the text at x 99 is in no region
    assert marks["sec2"] == [0.0, 3.05, 4.5, 6.0]
    assert marks["el1"] == [-1.25, 9.0] and roles["el1"] == "elevation"
    c = sb.storeys_column(brief(), d / "ingest")
    assert (c["with_mark"], c["storeys"]) == (3, 3)
    assert c["floors"] == [0.0, 3.0, 6.0] and c["count_right"] is True      # 3.80 and 4.50 are marked in one section only


def test_storey_without_a_mark_and_wrong_count(tmp_path):
    d = make_project(tmp_path)
    c = sb.storeys_column(brief((0.0, 3.0, 6.0, 7.5)), d / "ingest")           # a storey at 7.5 m no section marks
    assert (c["with_mark"], c["storeys"]) == (3, 4)
    assert c["floors_marked"] == 3 and c["count_right"] is False
    c = sb.storeys_column(brief((0.0, 3.3, 6.0)), d / "ingest")                # 3.3 is 0.3 m off the marks 3.00 / 3.05
    assert c["with_mark"] == 2


def test_no_marks_leaves_count_blank(tmp_path):
    d = make_project(tmp_path, with_marks=False)
    c = sb.storeys_column(brief(), d / "ingest")
    assert c["with_mark"] == 0 and c["count_right"] is None


# ---- column 1 and 3, and the check's area_read

def test_rooms_and_facade_columns(tmp_path):
    make_project(tmp_path)
    (tmp_path / "golden").mkdir()
    r = sb.project_row("p1", tmp_path / "out", tmp_path / "golden", tmp_path / "none.json", tmp_path / "none.md")
    assert r["rooms"] == {"with_text": 3, "after_snap": 2, "as_read": 2, "drawing_disagrees": 0}
    assert r["facade"] == {"matched": 7, "elevation": 9}
    assert r["judges"] is None and r["cost"] is None


def test_check_records_area_read_before_the_snap():
    b = {"unit_m": 1.0, "storeys": [{"name": "S", "level": 0, "height": 3, "sheet": "x",
                                     "rooms": [{"id": "R", "name": "a", "type": "living", "area_text": 25.0, "outline": sq(0, 0, 5, 5)}]}]}
    read = compare.areas_as_read(b)
    assert read == {"storeys[0].rooms[0]": 25.0}
    b["storeys"][0]["rooms"][0]["outline"] = sq(0, 0, 5, 6)              # what the snap would do
    rooms, _ = compare.compare(b, "no-such-dir", read)
    assert rooms[0]["area_read"] == 25.0 and rooms[0]["area"] == 30.0 and rooms[0]["ok"] is False


# ---- column 4

def write_truth(tmp, per_level, corrections=(), project="p1"):
    g = tmp / "golden"
    (g / "truth" / "reading_truth").mkdir(parents=True, exist_ok=True)
    (g / "GOLDEN.txt").write_text(f"{project}\np2\n")
    if per_level is not None:
        (g / "truth" / "reading_truth" / f"{project}.json").write_text(json.dumps({"per_level": per_level}))
    (g / "truth" / "reading_corrections.jsonl").write_text("\n".join(json.dumps(c) for c in corrections))
    return g


def fr(**k):
    return {"file": "x.dwg", **k}


def test_corrections_from_the_truth_file(tmp_path):
    tl = {"L0": {
        "rooms": [{"id": "a", "correction": "C1", "room_type": "living", "frame": fr(polygon=sq(3, 3, 7, 7))},        # holds
                  {"id": "b", "correction": "C2", "room_type": "kitchen", "frame": fr(polygon=sq(3, 3, 7, 7))},       # wrong type
                  {"id": "c", "correction": "C3", "room_type": "stair", "frame": fr(polygon=sq(10.5, 2.5, 11.5, 3.5))},  # wc, not stair_hall
                  {"id": "d", "correction": "C4", "absent": True, "frame": fr(polygon=sq(17, 3, 19, 5))},              # nothing there: holds
                  {"id": "e", "correction": "C5", "absent": True, "frame": fr(polygon=sq(3, 3, 7, 7))},                # a room there: fails
                  {"id": "f", "correction": "C6", "room_type": "hall"}],                                              # no frame
        "doors": [{"id": "g", "correction": "C7", "frame": fr(center=[5.3, 8])},                                      # D1 0.3 m: holds
                  {"id": "h", "correction": "C8", "frame": fr(center=[5, 9])},                                         # 1 m: fails
                  {"id": "i", "correction": "C9", "frame": fr(center=[15, 10.2])},                                     # a glazed door counts
                  {"id": "j", "correction": "C10", "absent": True, "frame": fr(center=[5, 8])}],                       # D1 is there: fails
        "windows": [{"id": "k", "correction": "C11", "frame": fr(center=[15, 2])},
                    {"id": "l", "correction": "C12", "absent": True, "frame": fr(center=[1, 1])}],                    # holds
        "openings": [{"id": "m", "correction": "C13", "frame": fr(center=[5, 8])},
                     {"id": "n", "correction": "C14", "absent": True, "frame": fr(center=[5, 8])}],                   # untestable
        "stairs": [{"id": "o", "correction": "C15", "frame": fr(center=[15, 16])},                                    # inside the outline
                   {"id": "p", "correction": "C16", "frame": fr(center=[15, 20.5])},                                  # 2.5 m
                   {"id": "q", "correction": "C17", "frame": fr(center=[15, 19.2])}],                                 # 1.2 m: fails
        "walls": [{"id": "r", "correction": "C18", "frame": fr(start=[0, 0], end=[5, 0])}]}}
    g = write_truth(tmp_path, tl, [{"id": "C99", "project": "p1", "element_kind": "site", "status": "accepted", "truth_action": {}}])
    c = sb.corrections_column("p1", brief(), g)
    failed = {f["id"] for f in c["failed"]}
    assert failed == {"C2", "C3", "C5", "C8", "C10", "C16", "C17"}
    assert (c["held"], c["testable"]) == (8, 15)
    assert {u["id"] for u in c["untestable"]} == {"C6", "C14", "C18", "C99"}
    assert next(f for f in c["failed"] if f["id"] == "C8")["brief_has"].startswith("door D1")
    assert next(f for f in c["failed"] if f["id"] == "C3")["brief_has"].startswith("room R2")


def test_a_frame_off_every_plan_sheet_fails(tmp_path):
    tl = {"L0": {"doors": [{"id": "g", "correction": "C7", "frame": fr(center=[500, 500])}]}}
    g = write_truth(tmp_path, tl)
    c = sb.corrections_column("p1", brief(), g)
    assert (c["held"], c["testable"]) == (0, 1) and c["failed"][0]["brief_has"] == "no plan sheet holds the frame"


def test_corrections_without_a_truth_file(tmp_path):
    cor = [{"id": "C1", "project": "p1", "element_kind": "door", "status": "accepted",
            "truth_action": {"op": "add", "kind": "door", "elements": [{"op": "add", "kind": "door", "frame": fr(center=[5, 8])},
                                                                       {"op": "remove", "kind": "window", "frame": fr(center=[1, 1])},
                                                                       {"op": "add", "kind": "door"}]}},
           {"id": "C2", "project": "p1", "element_kind": "door", "status": "proposed",
            "truth_action": {"op": "add", "kind": "door", "elements": [{"op": "add", "kind": "door", "frame": fr(center=[5, 8])}]}},
           {"id": "C3", "project": "p1", "element_kind": "level", "status": "accepted", "truth_action": {}},
           {"id": "C4", "project": "other", "element_kind": "door", "status": "accepted",
            "truth_action": {"elements": [{"op": "add", "kind": "door", "frame": fr(center=[5, 8])}]}}]
    g = write_truth(tmp_path, None, cor)
    c = sb.corrections_column("p1", brief(), g)
    assert (c["held"], c["testable"]) == (2, 2)
    assert sorted(u["id"] for u in c["untestable"]) == ["C1", "C2", "C3"]
    assert "not accepted" in next(u for u in c["untestable"] if u["id"] == "C2")["why"]


# ---- column 5 and the whole run

def test_judges_and_costs(tmp_path):
    j = tmp_path / "judges.json"
    j.write_text(json.dumps([{"project": "p1", "view": "a", "accepted": True}, {"project": "p1", "view": "b", "accepted": False},
                             {"project": "p2", "view": "a", "accepted": True}]))
    assert sb.judges_column("p1", j) == {"accepted": 1, "views": 2}
    assert sb.judges_column("p3", j) is None and sb.judges_column("p1", tmp_path / "no.json") is None
    c = tmp_path / "COSTS.md"
    c.write_text("| date | what | pod | minutes | $ | total |\n|---|---|---|---|---|---|\n"
                 "| d | Step 1 renders for p1 and p2 | x | 52 | 0.63 | 0.63 |\n| d | p1 only | x | 22 | 0.27 | 0.90 |\n"
                 "| d | Step 0 | none | 0 | 0 | 0 |\n| d | p10 views | x | 5 | 1.00 | 1.9 |\n")
    assert sb.costs_column("p1", c) == {"minutes": 74.0, "usd": 0.9}
    assert sb.costs_column("p2", c) == {"minutes": 52.0, "usd": 0.63} and sb.costs_column("p3", c) is None


def test_main_writes_the_scoreboard(tmp_path):
    make_project(tmp_path)
    g = write_truth(tmp_path, {"L0": {"doors": [{"id": "g", "correction": "C7", "frame": fr(center=[5.3, 8])}]}})
    (tmp_path / "judges.json").write_text(json.dumps([{"project": "p1", "view": "a", "accepted": True}]))
    (tmp_path / "COSTS.md").write_text("| d | w | pod | 3 | 0.50 | 0.50 |\n| d | p1 | pod | 4 | 0.25 | 0.75 |\n")
    md, js = tmp_path / "SCOREBOARD.md", tmp_path / "results" / "scoreboard.json"
    assert sb.main(["--out-root", str(tmp_path / "out"), "--golden", str(g), "--judges", str(tmp_path / "judges.json"),
                    "--costs", str(tmp_path / "COSTS.md"), "--md", str(md), "--json", str(js)]) == 0
    rows = {r["project"]: r for r in json.loads(js.read_text())["rows"]}
    assert rows["p2"]["read"] is False                                    # no check folder
    assert rows["p1"]["corrections"]["held"] == 1 and rows["p1"]["judges"] == {"accepted": 1, "views": 1}
    assert rows["p1"]["cost"] == {"minutes": 4.0, "usd": 0.25}
    text = md.read_text()
    assert "| p1 | 2 of 3 | 2 of 3 | 3 of 3 | 7 of 9 | 1 of 1 (0 untestable) |  |  |  | 1 of 1 | 0.25 | 4 |" in text
    assert "| p2 | not read yet |" in text


def test_geometry_column_reads_the_usable_sides(tmp_path):
    from wenart2 import scoreboard as sb
    assert sb.geometry_column(tmp_path) is None
    sil = lambda cov, out, mt, dt, ok=True: {"silhouette": {"model_covers_drawing": cov, "model_outside_drawing": out, "model_top_m": mt, "drawing_top_m": dt, "measure_usable": ok}}
    (tmp_path / "elevations.json").write_text(json.dumps({"sheets": {"s1": sil(1.0, 0.1, 9.0, 8.0), "s2": sil(0.9, 0.3, 8.0, 8.5), "s3": sil(0.5, 0.9, 1, 1, ok=False)}}))
    assert sb.geometry_column(tmp_path) == {"sides": 3, "usable": 2, "covers": 0.95, "outside": 0.2, "top_diff_m": 1.0}
    with_iou = {"sheets": {"s1": sil(1.0, 0.1, 9.0, 8.0), "s2": sil(0.9, 0.3, 8.0, 8.5)}}
    with_iou["sheets"]["s1"]["silhouette"]["model_iou"], with_iou["sheets"]["s2"]["silhouette"]["model_iou"] = 0.9, 0.8
    (tmp_path / "elevations.json").write_text(json.dumps(with_iou))
    assert sb.geometry_column(tmp_path)["match"] == 0.85                     # the outline match: the mean IoU of the usable sides


def test_sections_column_reads_the_usable_sections_and_the_floors(tmp_path):
    assert sb.sections_column(tmp_path) is None
    secs = {"s1": {"silhouette": {"measure_usable": True, "model_iou": 0.9}, "levels": [{"diff_m": 0.0}, {"diff_m": 0.3}, {"diff_m": None}]},
            "s2": {"silhouette": {"measure_usable": True, "model_iou": 0.8}, "levels": [{"diff_m": -0.05}]},
            "s3": {"silhouette": {"measure_usable": False, "model_iou": 0.1}}}
    (tmp_path / "sections.json").write_text(json.dumps({"sections": secs}), encoding="utf-8")
    assert sb.sections_column(tmp_path) == {"sections": 3, "usable": 2, "floors": 3, "floors_on_mark": 2, "match": 0.85}


def test_plans_column_reads_the_mean_and_the_lowest_sheet(tmp_path):
    assert sb.plans_column(tmp_path) is None
    sheets = {"s1": {"cut_wall_on_line": 0.9}, "s2": {"cut_wall_on_line": 0.6}, "s3": {"cut_wall_on_line": None}}
    (tmp_path / "plans.json").write_text(json.dumps({"sheets": sheets}), encoding="utf-8")
    assert sb.plans_column(tmp_path) == {"plans": 2, "on_line": 0.75, "lowest": 0.6, "lowest_sheet": "s2"}


def test_plans_column_shows_the_faces_share_and_falls_back_to_the_area_share(tmp_path):
    sheets = {"s1": {"cut_wall_on_line": 0.5, "cut_face_on_line": 0.9}, "s2": {"cut_wall_on_line": 0.7},   # s2: written before faces
              "s3": {"cut_wall_on_line": 0.4, "cut_face_on_line": None}}
    (tmp_path / "plans.json").write_text(json.dumps({"sheets": sheets}), encoding="utf-8")
    assert sb.plans_column(tmp_path) == {"plans": 2, "on_line": 0.8, "lowest": 0.7, "lowest_sheet": "s2"}
    assert "the faces of the cut walls within 0.10 m of a drawn line" in sb.markdown([])


def test_voids_a_plan_keeps_and_a_section_or_elevation_draws_closed_get_a_note(tmp_path):
    d = tmp_path / "p1"
    assert sb.denied_column(d) is None
    (d / "read").mkdir(parents=True)
    (d / "check").mkdir()
    (d / "check" / "brief.json").write_text(json.dumps({"sheets": [{"id": "s25", "role": "section"}, {"id": "e1", "role": "elevation"}],
                                                        "extras": [{"id": i} for i in ("v1", "v2", "v3", "b1")]}))
    rows = {"v1": {"verdict": "kept", "denied_by": ["s25"]}, "v2": {"verdict": "unmeasured", "denied_by": ["s25", "e1"]},
            "v3": {"verdict": "dropped", "denied_by": ["s25"]}, "v4": {"verdict": "kept", "denied_by": ["s25"]},   # dropped; not in the brief
            "b1": {"verdict": "kept"}}
    (d / "read" / "extras_gate.json").write_text(json.dumps({"extras": rows}))
    assert sb.denied_column(d) == {"sections": 2, "sides": 1}
    r = {"read": True, "rooms": {"as_read": 1, "with_text": 1, "after_snap": 1}, "storeys": {"marks_found": False},
         "facade": {"matched": 0, "elevation": 0}, "corrections": {"testable": 0, "untestable": []}, "judges": None, "cost": None,
         "geometry": {"sides": 1, "usable": 1, "covers": 1.0, "outside": 0.0, "top_diff_m": 0.0, "match": 0.95},
         "sections": {"sections": 1, "usable": 1, "floors": 0, "floors_on_mark": 0, "match": 0.95}, "plans": None,
         "denied": sb.denied_column(d)}
    c = sb.cells(r)
    assert c[6] == "95% (1 of 1 sections) (2 parts where a plan and a section disagree)"
    assert c[5].endswith("(1 of 1 sides) (1 part where a plan and an elevation disagree)")
    (d / "read" / "extras_gate.json").write_text(json.dumps({"extras": {"b1": {"verdict": "kept"}}}))
    assert sb.denied_column(d) is None
