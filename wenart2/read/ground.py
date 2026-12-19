"""Reader pass 10: the job file for the ground round the building (prompt_ground.md). The answer is read/ground.json; the
check puts it into the brief (wenart2/check/ground.py) and the build lays a sloped ground through its points.

    python -m wenart2.read.ground <brief.json> <ingest dir> <read dir>      writes <read dir>/jobs/ground.md
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from wenart2.read.roof import DOCS, HERE, _files

ROLES = ("site", "section", "elevation")


def ground_sheets(brief) -> list[dict]:
    """The sheets that can show the ground: the site plans, then the sections, then the elevations."""
    return sorted((s for s in brief.get("sheets", []) if s.get("role") in ROLES), key=lambda s: ROLES.index(s["role"]))


def _plan_sheet(brief, s):
    """The plan sheet a storey is drawn on (its own, or the one it is `like`)."""
    by, seen = {x["name"]: x for x in brief.get("storeys", [])}, set()
    while s.get("like") in by and s["name"] not in seen:
        seen.add(s["name"])
        s = by[s["like"]]
    return s.get("sheet")


def points_storey(brief) -> dict | None:
    """The storey the points are given on: the lowest at or above 0.00 that has a plan sheet (else the highest below it)."""
    storeys = [s for s in sorted(brief.get("storeys", []), key=lambda s: s.get("level", 0.0)) if _plan_sheet(brief, s)]
    if not storeys:
        return None
    return next((s for s in storeys if s.get("level", 0.0) >= -0.05), storeys[-1])


def job_text(brief, ingest_dir, answer) -> str | None:
    sheets = ground_sheets(brief)
    on = points_storey(brief)
    if not sheets or on is None:
        return None
    on_sheet = _plan_sheet(brief, on)
    titles = {s["id"]: s.get("title") or s.get("role") for s in brief.get("sheets", [])}
    storeys = sorted(brief.get("storeys", []), key=lambda s: s.get("level", 0.0))
    lines = [f"# Job ground: the ground's levels round the building, project {Path(ingest_dir).resolve().parent.name}", "",
             "Do this one job, then stop. Do not read other files than the ones named here and write nothing else.", "",
             "## Read first, in this order", f"1. {HERE / 'prompt_common.md'}", f"2. {HERE / 'prompt_ground.md'}", f"3. {DOCS}",
             "(this job is the pass in file 2)", "",
             "## Sheets that can show the ground (site plans first, then sections, then elevations)", ""]
    for s in sheets:
        lines += [f"### {s['id']}  ({s['role']}: {s.get('title') or 'no title'})"] + _files(ingest_dir, brief, s["id"])
        if s.get("zero_y") is not None:
            lines.append(f"- zero_y (the sheet y of level 0.00): {s['zero_y']}")
        lines.append("")
    k = storeys.index(on)                               # the plan the points are given on, and the storey below it
    lines += ["## Plan sheets at the ground: the storey the points are given on and the one below it", ""]
    done = set()
    for st in [on] + storeys[max(k - 1, 0):k]:
        sid = _plan_sheet(brief, st)
        if not sid or sid in done:
            continue
        done.add(sid)
        a = st.get("anchor")
        lines += [f"### {sid}  ({titles.get(sid)}): storey {st['name']}, level {st.get('level')}"] + _files(ingest_dir, brief, sid)
        lines += [f"- its anchor: {a['name']} at {a['at']}" if a else "- it has no anchor", ""]
    lines += ["## Storeys (name, level, height, in metres)", ""]
    lines += [f"- {s['name']}: level {s.get('level')}, height {s.get('height')}" for s in storeys]
    gl = (brief.get("site") or {}).get("ground_level")
    lines += ["", f"The brief's one ground level now: {gl}", "",
              f"## Give every point on sheet {on_sheet} (the plan of storey {on['name']}), in its drawing units", "",
              f"unit_m: {brief.get('unit_m')}", "", "## Answer", f"Write one JSON file, as the prompt says: {Path(answer).resolve()}", ""]
    return "\n".join(lines)


def write_job(brief_path, ingest_dir, read_dir) -> Path | None:
    """jobs/ground.md into `read_dir`; None when the set has no site, section or elevation sheet (or no plan to put points on)."""
    brief = json.loads(Path(brief_path).read_text(encoding="utf-8"))
    read_dir = Path(read_dir)
    text = job_text(brief, ingest_dir, read_dir / "ground.json")
    if text is None:
        return None
    job = read_dir / "jobs" / "ground.md"
    job.parent.mkdir(parents=True, exist_ok=True)
    job.write_text(text, encoding="utf-8")
    return job


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="wenart2.read.ground", description=__doc__.split("\n")[0])
    ap.add_argument("brief")
    ap.add_argument("ingest")
    ap.add_argument("read")
    a = ap.parse_args(argv)
    job = write_job(a.brief, a.ingest, a.read)
    print(f"wrote {job}" if job else "no site, section or elevation sheet: no ground job")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
