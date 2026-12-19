"""python -m wenart2.scoreboard [--out-root out] [--golden golden]
Writes SCOREBOARD.md and results/scoreboard.json: one row per project in <golden>/GOLDEN.txt, and a second table for <golden>/UNSEEN.txt. Everything is counted by code
from the check's outputs (<out-root>/<p>/check/brief.json, check.json), the drawing's own texts (<out-root>/<p>/ingest) and
the user's truth (<golden>/truth). No thresholds of its own beyond the ones named here."""
import argparse
import json
import re
from pathlib import Path

import numpy as np
from shapely.geometry import Point, Polygon

AREA_TOL = 0.05        # a room's area against its area text
LEVEL_TOL_M = 0.10     # a storey level against a level mark
NEAR_OPENING_M = 0.6   # a door, window or opening against the truth's frame centre
NEAR_STAIR_M = 1.0
ROOM_TYPE = {"stair": "stair_hall"}            # the truth's name for a room type, where the brief's differs
KINDS = {"door": ("door", "glazed_door"), "window": ("window", "glazed_door"), "opening": ("door", "window", "glazed_door")}
MARK = re.compile(r"^\s*[(\[]?\s*([+\-\u2212\u2013\u00b1])?\s*(\d{1,3})[.,](\d{1,3})\s*(?:m|M)?\s*[)\]]?\s*$")
TRUTH_KINDS = {"rooms": "room", "doors": "door", "windows": "window", "openings": "opening", "stairs": "stair", "walls": "wall"}


# ---- level marks: storeys read, count right ----------------------------------------------------------------------------

def level_marks(ingest, brief):
    """{sheet id: sorted level values (m)} of the signed decimals (or plain 0.00) inside each section and elevation sheet's region."""
    regs = [(s["id"], s["role"], s["region"]) for s in brief.get("sheets", []) if s["role"] in ("section", "elevation")]
    out, seen = {sid: {} for sid, _, _ in regs}, set()
    for f in sorted(Path(ingest).glob("s*.json")):
        for t in json.loads(f.read_text(encoding="utf-8")).get("texts", []):
            m = MARK.match(t.get("text") or "")
            if not m:
                continue
            v = float(f"{m.group(2)}.{m.group(3)}")
            if not m.group(1) and v != 0:
                continue                                   # an unsigned number is a dimension, only 0.00 is a mark
            v = -v if m.group(1) in ("-", "\u2212", "\u2013") else v
            for sid, _, r in regs:
                if r[0] <= t["x"] <= r[2] and r[1] <= t["y"] <= r[3]:
                    out[sid][(t.get("handle"), round(t["x"], 3), round(t["y"], 3))] = v
    return {sid: sorted(d.values()) for sid, d in out.items()}, {sid: role for sid, role, _ in regs}


def _distinct(values, tol=LEVEL_TOL_M):
    out = []
    for v in sorted(values):
        if not out or v - out[-1] > tol:
            out.append(v)
    return out


def storeys_column(brief, ingest):
    marks, roles = level_marks(ingest, brief)
    levels = [s["level"] for s in brief.get("storeys", [])]
    every = [v for vs in marks.values() for v in vs]
    got = sum(any(abs(v - lv) <= LEVEL_TOL_M for v in every) for lv in levels)
    sections = [vs for sid, vs in marks.items() if roles[sid] == "section" and vs]
    floors = None
    if sections and levels:                                # a floor is marked in every section
        lo, hi = min(levels) - LEVEL_TOL_M, max(levels) + LEVEL_TOL_M
        common = [v for v in sections[0] if lo <= v <= hi and all(any(abs(v - w) <= LEVEL_TOL_M for w in o) for o in sections[1:])]
        floors = _distinct(common)
    return {"with_mark": got, "storeys": len(levels), "floors_marked": None if floors is None else len(floors),
            "count_right": None if floors is None else len(floors) == len(levels), "floors": floors, "marks_found": len(every)}


# ---- v1 corrections that hold --------------------------------------------------------------------------------------------

def _elements(project, golden):
    """(asserted elements, untestable [{id, kind, why}]) for one project: truth file first, else the corrections."""
    g = Path(golden) / "truth"
    corr = [json.loads(line) for line in (g / "reading_corrections.jsonl").read_text(encoding="utf-8").splitlines() if line.strip()] \
        if (g / "reading_corrections.jsonl").exists() else []
    corr = [c for c in corr if c["project"] == project]
    els, bad, seen = [], [], set()
    tf = g / "reading_truth" / f"{project}.json"
    if tf.exists():
        for lv, d in json.loads(tf.read_text(encoding="utf-8"))["per_level"].items():
            for key, kind in TRUTH_KINDS.items():
                for it in d.get(key, []):
                    cid = it.get("correction") or it.get("id")
                    seen.add(cid)
                    els.append({"id": cid, "kind": kind, "level": lv, "present": not it.get("absent"), "frame": it.get("frame"),
                                "room_type": it.get("room_type")})
            for key in d:
                if key not in TRUTH_KINDS:
                    bad += [{"id": it.get("correction") or it.get("id"), "kind": key, "why": "not an element the brief has"} for it in d[key]]
        why_missing = "no element in the truth file"
    else:
        for c in corr:
            if c["status"] != "accepted":
                bad.append({"id": c["id"], "kind": c["element_kind"], "why": f"status {c['status']}, not accepted"})
                seen.add(c["id"])
                continue
            ta = c.get("truth_action") or {}
            for e in ta.get("elements") or ([ta] if ta.get("frame") else []):
                seen.add(c["id"])
                els.append({"id": c["id"], "kind": e["kind"], "level": e.get("level"), "present": e.get("op") != "remove",
                            "frame": e.get("frame"), "room_type": e.get("room_type")})
        why_missing = "no element with a place"
    bad += [{"id": c["id"], "kind": c["element_kind"], "why": why_missing} for c in corr if c["id"] not in seen]
    return els, bad


def _point(frame):
    if frame.get("center"):
        return Point(frame["center"])
    if frame.get("polygon"):
        poly = Polygon(frame["polygon"])
        c = poly.centroid
        return c if poly.contains(c) else poly.representative_point()
    return None


def _test(e, brief, plan):
    """True / False (held, with what the brief has there) or None (cannot be tested, with why)."""
    frame, kind, unit = e["frame"], e["kind"], brief["unit_m"]
    if not frame:
        return None, "no frame"
    if kind not in KINDS and kind not in ("room", "stair"):
        return None, f"{kind}: the brief has none"
    if kind == "opening" and not e["present"]:
        return None, "absent opening: the brief has no doorless opening"
    pt = _point(frame)
    if pt is None:
        return None, "frame has no centre or polygon"
    sheets = {s["id"] for s in plan if s["region"][0] <= pt.x <= s["region"][2] and s["region"][1] <= pt.y <= s["region"][3]}
    stor = [s for s in brief["storeys"] if s.get("sheet") in sheets]
    if not stor:
        return False, "no plan sheet holds the frame"
    if kind == "room":
        hit = [r for s in stor for r in s.get("rooms", []) if Polygon(r["outline"]).contains(pt)]
        have = f"room {hit[0]['id']} '{hit[0]['name']}' type {hit[0]['type']}" if hit else "no room there"
        if not e["present"]:
            return not hit, have
        want = ROOM_TYPE.get(e["room_type"], e["room_type"])
        return bool(hit) and (not want or any(r["type"] == want for r in hit)), have
    if kind == "stair":
        d = [(Polygon(st["outline"]).distance(pt) * unit, i) for s in stor for i, st in enumerate(s.get("stairs", []))]
        near = min(d)[0] if d else None
        have = f"nearest stair {near:.1f} m away" if d else "no stair on the sheet"
        return (near is not None and near <= NEAR_STAIR_M) == e["present"], have
    ops = [(float(np.hypot(*(np.mean(o["at"], 0) - [pt.x, pt.y]))) * unit, o) for s in stor for o in s.get("openings", [])]
    ok = [(d, o) for d, o in ops if o["kind"] in KINDS[kind] and d <= NEAR_OPENING_M]
    near = min(ops, key=lambda x: x[0]) if ops else None
    have = f"{near[1]['kind']} {near[1]['id']} {near[0]:.1f} m away" if near else "no opening on the sheet"
    return bool(ok) == e["present"], (f"{ok[0][1]['kind']} {ok[0][1]['id']}" if ok else have)


def corrections_column(project, brief, golden):
    els, untestable = _elements(project, golden)
    plan = [s for s in brief.get("sheets", []) if s["role"] == "plan"]
    held, failed = 0, []
    for e in els:
        r, have = _test(e, brief, plan)
        if r is None:
            untestable.append({"id": e["id"], "kind": e["kind"], "why": have})
        elif r:
            held += 1
        else:
            failed.append({"id": e["id"], "kind": e["kind"], "level": e["level"], "asserted": "present" if e["present"] else "absent", "brief_has": have})
    return {"held": held, "testable": held + len(failed), "failed": failed, "untestable": untestable}


# ---- judges, costs -------------------------------------------------------------------------------------------------------

def judges_column(project, path):
    f = Path(path)
    if not f.exists():
        return None
    rows = [r for r in json.loads(f.read_text(encoding="utf-8")) if r["project"] == project]
    return {"accepted": sum(bool(r["accepted"]) for r in rows), "views": len(rows)} if rows else None


def costs_column(project, path):
    f = Path(path)
    if not f.exists():
        return None
    minutes = usd = 0.0
    hit = False
    for line in f.read_text(encoding="utf-8").splitlines():
        c = [x.strip() for x in line.strip().strip("|").split("|")]
        if len(c) >= 6 and re.search(rf"\b{re.escape(project)}\b", c[1]):
            try:
                minutes, usd, hit = minutes + float(c[3]), usd + float(c[4]), True
            except ValueError:
                pass
    return {"minutes": minutes, "usd": round(usd, 2)} if hit else None


# ---- the rows ------------------------------------------------------------------------------------------------------------

def geometry_column(inspect_dir):
    """The built model against the elevation sheets (`python -m wenart2.inspect elevations`): over the sides whose drawing
    silhouette could be filled, the mean share of the drawing the model covers, the mean share of the model outside the
    drawing, and the worst difference of the top height."""
    f = Path(inspect_dir) / "elevations.json"
    if not f.exists():
        return None
    sides = [s["silhouette"] for s in json.loads(f.read_text(encoding="utf-8"))["sheets"].values()]
    ok = [s for s in sides if s.get("measure_usable")]
    if not ok:
        return {"sides": len(sides), "usable": 0}
    g = {"sides": len(sides), "usable": len(ok), "covers": round(sum(s["model_covers_drawing"] for s in ok) / len(ok), 3),
         "outside": round(sum(s["model_outside_drawing"] for s in ok) / len(ok), 3),
         "top_diff_m": round(max(abs(s["model_top_m"] - s["drawing_top_m"]) for s in ok), 2)}
    if all("model_iou" in s for s in ok):          # one number for the outline: what both have over what either has
        g["match"] = round(sum(s["model_iou"] for s in ok) / len(ok), 3)
    return g


def sections_column(inspect_dir):
    """The built model cut along the drawn section lines (`python -m wenart2.inspect sections`): the mean outline match over
    the section sheets whose silhouette could be filled, and how many storey floors sit within LEVEL_TOL_M of the sheet's
    own level mark (over all sections and the floors that have a mark)."""
    f = Path(inspect_dir) / "sections.json"
    if not f.exists():
        return None
    secs = list(json.loads(f.read_text(encoding="utf-8"))["sections"].values())
    ok = [s["silhouette"] for s in secs if (s.get("silhouette") or {}).get("measure_usable")]
    floors = [lv for s in secs for lv in s.get("levels") or [] if lv.get("diff_m") is not None]
    g = {"sections": len(secs), "usable": len(ok), "floors": len(floors),
         "floors_on_mark": sum(abs(lv["diff_m"]) <= LEVEL_TOL_M for lv in floors)}
    if ok:
        g["match"] = round(sum(s["model_iou"] for s in ok) / len(ok), 3)
    return g


def plans_column(inspect_dir):
    """The built model cut level 1.2 m above each storey's floor and laid over that storey's plan sheet (`python -m
    wenart2.inspect plans`): the share of the faces of the cut walls that lie on a drawn line (the gates' measure; the cut wall
    area's share for a plans.json written before the face share), the mean over the plan sheets and the lowest."""
    f = Path(inspect_dir) / "plans.json"
    if not f.exists():
        return None
    rows = json.loads(f.read_text(encoding="utf-8"))["sheets"].items()
    got = {sid: v for sid, r in rows if (v := r.get("cut_face_on_line", r.get("cut_wall_on_line"))) is not None}
    if not got:
        return {"plans": 0}
    low = min(got, key=got.get)
    return {"plans": len(got), "on_line": round(sum(got.values()) / len(got), 3), "lowest": got[low], "lowest_sheet": low}


def denied_column(d):
    """The voids a plan keeps and a side or section draws closed (read/extras_gate.json `denied_by`; only voids still in the
    brief): {"sections": parts a section denies, "sides": parts an elevation denies}; None when there is none."""
    f, b = Path(d) / "read" / "extras_gate.json", Path(d) / "check" / "brief.json"
    if not f.exists():
        return None
    brief = json.loads(b.read_text(encoding="utf-8")) if b.exists() else {}
    roles = {s["id"]: s.get("role") for s in brief.get("sheets", [])}
    ids = {x.get("id") for x in brief.get("extras") or []} if b.exists() else None
    rows = [r["denied_by"] for k, r in (json.loads(f.read_text(encoding="utf-8")).get("extras") or {}).items()
            if r.get("denied_by") and r.get("verdict") != "dropped" and (ids is None or k in ids)]
    g = {"sections": sum(any(roles.get(k) != "elevation" for k in by) for by in rows),
         "sides": sum(any(roles.get(k) == "elevation" for k in by) for by in rows)}
    return g if g["sections"] or g["sides"] else None


def _denied(n, what):
    return f" ({n} part{'s' if n != 1 else ''} where a plan and {what} disagree)" if n else ""


def project_row(p, out_root, golden, judges, costs):
    d = Path(out_root) / p
    row = {"project": p, "read": (d / "check" / "check.json").exists() and (d / "check" / "brief.json").exists()}
    row["judges"], row["cost"] = judges_column(p, judges), costs_column(p, costs)
    row["geometry"] = geometry_column(d / "inspect")
    row["sections"] = sections_column(d / "inspect")
    row["plans"] = plans_column(d / "inspect")
    row["denied"] = denied_column(d)
    if not row["read"]:
        return row
    brief = json.loads((d / "check" / "brief.json").read_text(encoding="utf-8"))
    chk = json.loads((d / "check" / "check.json").read_text(encoding="utf-8"))
    rooms = [r for r in chk["rooms"] if r.get("area_text")]
    row["rooms"] = {"with_text": len(rooms), "after_snap": sum(bool(r["ok"]) for r in rooms),
                    "as_read": sum(abs(r["area_read"] / r["area_text"] - 1) <= AREA_TOL for r in rooms if r.get("area_read"))
                    if rooms and all(r.get("area_read") for r in rooms) else None}
    said = {x["path"] for x in chk.get("settled", []) if x.get("kind") == "area" and x.get("verdict") == "drawing_disagrees"}
    row["rooms"]["drawing_disagrees"] = sum(1 for r in rooms if not r["ok"] and r.get("path") in said)   # the reader looked again: the text is wrong
    row["storeys"] = storeys_column(brief, d / "ingest")
    t = chk["totals"]
    row["facade"] = {"matched": t["facade_matched"], "elevation": t["facade_elevation"]}
    row["corrections"] = corrections_column(p, brief, golden)
    return row


def _n(a, b):
    return "" if a is None else f"{a} of {b}"


def cells(r):
    if not r["read"]:
        return ["not read yet"] + [""] * 10
    rm, st, c = r["rooms"], r["storeys"], r["corrections"]
    corr = f"{c['held']} of {c['testable']} ({len(c['untestable'])} untestable)" if c["testable"] or c["untestable"] else ""
    j, k = r["judges"], r["cost"]
    g = r.get("geometry")
    geo = "" if not g else "no usable side" if not g["usable"] else (f"{g['match']:.0%}; " if "match" in g else "") + \
        f"{g['covers']:.0%}, {g['outside']:.0%}, {g['top_diff_m']:g} m ({g['usable']} of {g['sides']} sides)"
    x = r.get("sections")
    sec = "" if not x else (f"{x['match']:.0%} ({x['usable']} of {x['sections']} sections)" if "match" in x else "no usable section") + \
        (f"; floors {x['floors_on_mark']} of {x['floors']}" if x["floors"] else "")
    dn = r.get("denied") or {}
    geo += _denied(dn.get("sides", 0), "an elevation")
    sec += _denied(dn.get("sections", 0), "a section")
    y = r.get("plans")
    pln = "" if not y else "no plan cut" if not y["plans"] else f"{y['on_line']:.0%} ({y['plans']} plans; lowest {y['lowest']:.0%} on {y['lowest_sheet']})"
    dd = f" (+{rm['drawing_disagrees']} where the text disagrees with the drawing's dimensions)" if rm.get("drawing_disagrees") else ""
    return [_n(rm["as_read"], rm["with_text"]), _n(rm["after_snap"], rm["with_text"]) + dd, _n(st["with_mark"], st["storeys"]) if st["marks_found"] else "no level marks",
            _n(r["facade"]["matched"], r["facade"]["elevation"]), corr, geo, sec, pln, _n(j["accepted"], j["views"]) if j else "",
            f"{k['usd']:.2f}" if k else "", f"{k['minutes']:g}" if k else ""]


HEAD = ["project", "rooms within 5 % of area text: as read", "after the snap", "storey levels on a level mark", "facade openings matched",
        "v1 corrections that hold", "3D model against elevations: outline match; covers, outside, top",
        "3D model cut along the sections: outline match; floors on their marks",
        "3D model cut level through each storey: cut walls on a drawn plan line", "views accepted by judges", "$", "min"]


def markdown(rows, unseen=()):
    L = ["# Scoreboard", "", "Written by `python -m wenart2.scoreboard`. Every number is counted by code from the check's outputs, the drawing's own",
         "texts and the user's truth files. A blank cell means there is nothing to count yet.", "",
         "| " + " | ".join(HEAD) + " |", "|" + "---|" * len(HEAD)]
    L += ["| " + " | ".join([r["project"]] + cells(r)) + " |" for r in rows]
    if unseen:
        L += ["", "Unseen drawing sets (`golden/UNSEEN.txt`): never used while the system was built; each ran through the runner with every reader",
              "given only the job file the runner wrote. A name with `+2` is a second building of the same DWG.", "",
              "| " + " | ".join(HEAD) + " |", "|" + "---|" * len(HEAD)]
        L += ["| " + " | ".join([r["project"]] + cells(r)) + " |" for r in unseen]
    for r in rows:
        c = r.get("corrections")
        if c and (c["failed"] or c["untestable"]):
            n = {}
            for f in c["failed"]:
                n[(f["id"], f["kind"])] = n.get((f["id"], f["kind"]), 0) + 1
            L += ["", f"{r['project']}: v1 corrections failed " + (", ".join(f"{i} {k} x{m}" for (i, k), m in sorted(n.items())) or "none") +
                  "; untestable " + (", ".join(sorted({u['id'] for u in c['untestable']})) or "none") + "."]
    L += ["", "How the columns are counted:", "",
          "- Rooms: rooms with an area text whose area is within 5 % of it, as the reader drew them (`area_read`, before the snap) and after the snap.",
          "  (+n): rooms outside 5 % where the reader looked again and showed that the area text disagrees with the drawing's own dimensions.",
          "- Storeys: brief storey levels with a level mark within 0.10 m in the section and elevation sheets. The storey count is not measured yet:",
          "  sections also mark sills, ceilings and the ground, so the marks alone do not count floors.",
          "- Facade: elevation openings matched to a plan opening (`check.json` facade).",
          "- Model against elevations: the built model drawn square-on over each elevation sheet. Covers: share of the drawing's building silhouette",
          "  the model covers; outside: share of the model's silhouette that lies outside the drawing's; top: the worst difference of the highest point.",
          "  Outline match: the area both silhouettes share over the area either covers (intersection over union), the mean over the usable sides.",
          "  It is the one number for how well the 3D model's shape is the drawn building's.",
          "- Model cut along the sections: the model cut by the upright plane through each drawn section line and laid over that section sheet. Outline",
          "  match as above, the mean over the usable section sheets. Floors: the model's storey floors within 0.10 m of the sheet's own level mark.",
          "  (n parts where a plan and a section disagree), the same for an elevation: voids a plan draws open to the sky and the sheet draws",
          "  roofed (`read/extras_gate.json` denied_by). The model follows the plan and the client is asked (needs.md).",
          "- Model cut level through each storey: the model cut 1.2 m above each storey's floor and laid over that storey's plan sheet. The share of",
          "  the faces of the cut walls within 0.10 m of a drawn line (the gates' measure: a drawn column's core is far from every line, its faces",
          "  are not), the mean over the plan sheets; then the lowest sheet. A wall the plan does not draw lowers it; a drawn wall the model",
          "  lacks does not (the plan look, an inspector, finds those). Plans measured before the face share show the cut wall area's share.",
          "- v1 corrections: each asserted element of the user's truth, tested at its DWG frame against the brief: a room holds when a brief room of the",
          "  plan sheet holding the frame contains its centroid (and has its type); a door, window or opening when a brief opening of that kind is within",
          "  0.6 m of the frame centre; a stair within 1.0 m; an absent element holds when nothing of that kind is there.",
          "- Views: from `results/judges.json`: views that at least 3 of 4 blind votes accept. Since the change round after Checkpoint 2 the judges are asked "
          "about geometry against the drawing first (the first round's verdicts, asked more loosely, are in `results/judges_round1.json`; the second round's in "
          "`results/judges_round2.json`). The file now holds the Step 4 round: the front and the corner view of every project with elevations and every painted interior view. "
          "An accept vote is not an absolute mark: the same picture drew 8 of 8 in one round and 2 of 4 in the next, and a picture is refused more often beside a better one. "
          "The pair verdicts in `REPORT.md` are steadier. $ and min: the `COSTS.md` rows that name the project (a shared row counts in full for each project it names).", ""]
    return "\n".join(L)


def main(argv=None):
    ap = argparse.ArgumentParser(prog="wenart2.scoreboard", description=__doc__.split("\n")[0])
    ap.add_argument("--out-root", default="out")
    ap.add_argument("--golden", default="golden")
    ap.add_argument("--judges", default="results/judges.json")
    ap.add_argument("--costs", default="COSTS.md")
    ap.add_argument("--md", default="SCOREBOARD.md")
    ap.add_argument("--json", default="results/scoreboard.json")
    a = ap.parse_args(argv)
    names = [x.strip() for x in (Path(a.golden) / "GOLDEN.txt").read_text(encoding="utf-8").splitlines() if x.strip() and not x.startswith("#")]
    rows = [project_row(p, a.out_root, a.golden, a.judges, a.costs) for p in names]
    f = Path(a.golden) / "UNSEEN.txt"       # drawing sets no stage was built on: run through the runner with no hints
    unseen = [x.strip() for x in f.read_text(encoding="utf-8").splitlines() if x.strip() and not x.startswith("#")] if f.is_file() else []
    more = [dict(project_row(p, a.out_root, a.golden, a.judges, a.costs), unseen=True) for p in unseen]
    Path(a.md).write_text(markdown(rows, more), encoding="utf-8")
    rows = rows + more
    Path(a.json).parent.mkdir(parents=True, exist_ok=True)
    Path(a.json).write_text(json.dumps({"rows": rows}, ensure_ascii=False, indent=1), encoding="utf-8")
    for r in rows:
        print(" | ".join([r["project"]] + cells(r)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
