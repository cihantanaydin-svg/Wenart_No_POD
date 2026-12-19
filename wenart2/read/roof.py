"""Reader pass 8: the job file for the roof's planes (prompt_roof.md). The answer is read/roof_planes.json; the check puts
it into the brief (wenart2/check/roof.py) and a gate keeps it only when the model then matches the elevations better.

    python -m wenart2.read.roof <brief.json> <ingest dir> <read dir>      writes <read dir>/jobs/roof.md
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from wenart2.check.sheetfiles import sheet_files

HERE = Path(__file__).resolve().parent
DOCS = HERE.parents[1] / "docs" / "drawing_conventions.md"
ROOF_SHOWN = ("form", "pitch", "top", "eaves", "ridge", "overhang")


def roof_sheets(brief) -> list[dict]:
    """The plan sheets that no storey is read from: the roof plan is one of them."""
    used = {s.get("sheet") for s in brief.get("storeys", [])}
    return [s for s in brief.get("sheets", []) if s.get("role") == "plan" and s["id"] not in used]


def top_storey(brief) -> dict | None:
    """The highest storey, with the plan it is drawn on (its own, or the one it is `like`)."""
    storeys = sorted(brief.get("storeys", []), key=lambda s: s.get("level", 0.0))
    if not storeys:
        return None
    byname = {s["name"]: s for s in storeys}
    s, seen = storeys[-1], set()
    while s.get("like") in byname and s["name"] not in seen:
        seen.add(s["name"])
        s = byname[s["like"]]
    return {"name": storeys[-1]["name"], "sheet": s.get("sheet"), "anchor": s.get("anchor")}


def _files(ingest_dir, brief, sid) -> list[str]:
    sh = next((s for s in brief.get("sheets", []) if s["id"] == sid), {})
    f = sheet_files(ingest_dir, sid, sh.get("region"))
    if f is None:
        return ["- no picture, tiles or texts of this sheet in the ingest folder"]
    return [f"- picture: {f.png.resolve()}", f"- zoom tiles in {f.tiles.resolve()}/ (the ticks on their margins are drawing units)",
            f"- texts, lines, inserts: {f.json.resolve()}"]


def job_text(brief, ingest_dir, answer) -> str | None:
    sheets = roof_sheets(brief)
    top = top_storey(brief) if sheets else None
    if top is None:
        return None
    roof = brief.get("roof")
    lines = [f"# Job roof: the roof's planes, project {Path(ingest_dir).resolve().parent.name}", "",
             "Do this one job, then stop. Do not read other files than the ones named here and write nothing else.", "",
             "## Read first, in this order", f"1. {HERE / 'prompt_common.md'}", f"2. {HERE / 'prompt_roof.md'}", f"3. {DOCS}",
             "(this job is the pass in file 2)", "",
             "## Plan sheets that no storey is read from (the roof plan is among them; take the one that draws the roof's slopes)", ""]
    for s in sheets:
        lines += [f"### {s['id']}  ({s.get('title') or 'plan'})"] + _files(ingest_dir, brief, s["id"]) + [""]
    lines += [f"## The top storey: {top['name']}, drawn on sheet {top['sheet']}"] + (_files(ingest_dir, brief, top["sheet"]) if top["sheet"] else [])
    a = top.get("anchor")
    lines += [f"- its anchor: {a['name']} at {a['at']} (the crossing of the set's anchor axes on that sheet)" if a else
              "- it has no anchor: use a corner of the outer wall that both sheets draw", ""]
    lines += ["## The brief now", "",
              "Roof: " + (", ".join(f"{k} {roof.get(k)}" for k in ROOF_SHOWN) if roof else "none"), "",
              "Storeys (name, level, height, in metres):"]
    lines += [f"- {s['name']}: level {s['level']}, height {s['height']}" for s in sorted(brief.get("storeys", []), key=lambda s: s.get("level", 0.0))]
    lines += ["", f"unit_m: {brief.get('unit_m')}", "",
              "## Answer", f"Write one JSON file, as the prompt says: {Path(answer).resolve()}", ""]
    return "\n".join(lines)


def write_job(brief_path, ingest_dir, read_dir) -> Path | None:
    """jobs/roof.md into `read_dir`; None when the set has no plan sheet beyond the storeys' own (no roof plan)."""
    brief = json.loads(Path(brief_path).read_text(encoding="utf-8"))
    read_dir = Path(read_dir)
    text = job_text(brief, ingest_dir, read_dir / "roof_planes.json")
    if text is None:
        return None
    job = read_dir / "jobs" / "roof.md"
    job.parent.mkdir(parents=True, exist_ok=True)
    job.write_text(text, encoding="utf-8")
    return job


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="wenart2.read.roof", description=__doc__.split("\n")[0])
    ap.add_argument("brief")
    ap.add_argument("ingest")
    ap.add_argument("read")
    a = ap.parse_args(argv)
    job = write_job(a.brief, a.ingest, a.read)
    print(f"wrote {job}" if job else "no plan sheet beyond the storeys' own: no roof job")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
