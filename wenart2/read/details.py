"""Reader pass 11: the job file for the detail sheets (prompt_details.md): the sheets the set reader called "other" (wall
sections, eaves, ridge, parapet, guard, window, stair, garden wall, pool and chimney details). The answer is
read/details.json; the check puts it into the brief (wenart2/check/details.py) and fills the build's sizes it has no value for.

    python -m wenart2.read.details <brief.json> <ingest dir> <read dir>      writes <read dir>/jobs/details.md
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from wenart2.read.roof import DOCS, HERE, _files

ROLE = "other"


def detail_sheets(brief, read_dir) -> list[dict]:
    """The sheets of read/set.json whose role is "other" (the brief's own sheets when there is no set.json)."""
    f = Path(read_dir) / "set.json"
    sheets = brief.get("sheets", [])
    if f.is_file():
        try:
            sheets = json.loads(f.read_text(encoding="utf-8")).get("sheets") or []
        except ValueError:
            pass
    return [s for s in sheets if isinstance(s, dict) and s.get("role") == ROLE and s.get("id")]


def sizes_now(brief) -> list[str]:
    """The sizes the build uses now: the brief's own, else the build's defaults."""
    from wenart2.build import recipe
    b, roof = brief.get("build") or {}, brief.get("roof") or {}
    window_sill, window_h = recipe.DEFAULTS["window"]
    rows = [("slab", "floor slab thickness", recipe.SLAB), ("sill", "window sill above the floor", window_sill),
            ("head", "window head above the floor", window_sill + window_h), ("door_head", "door head above the floor", recipe.DEFAULTS["door"][1]),
            ("guard", "balcony and terrace guard height", recipe.GUARD), ("roof_slab", "sloping roof thickness", recipe.ROOF_SLAB)]
    out = [f"- {k} ({what}): {b[k]} (read before)" if b.get(k) is not None else f"- {k} ({what}): {round(d, 2)} (the build's default)"
           for k, what, d in rows]
    ov = roof.get("overhang")
    out.append(f"- roof overhang beyond the wall: {ov} (read before)" if ov is not None else "- roof overhang beyond the wall: 0.5 (the build's default)")
    out.append("- window surround (SÖVE): none")
    return out


def job_text(brief, ingest_dir, answer, read_dir) -> str | None:
    sheets = detail_sheets(brief, read_dir)
    if not sheets:
        return None
    lines = [f"# Job details: the detail sheets, project {Path(ingest_dir).resolve().parent.name}", "",
             "Do this one job, then stop. Do not read other files than the ones named here and write nothing else.", "",
             "## Read first, in this order", f"1. {HERE / 'prompt_common.md'}", f"2. {HERE / 'prompt_details.md'}", f"3. {DOCS}",
             "(this job is the pass in file 2)", "",
             "## The sheets the set reader called \"other\" (look at every one)", ""]
    for s in sheets:
        lines += [f"### {s['id']}  ({s.get('title') or 'no title'})"] + _files(ingest_dir, {"sheets": sheets}, s["id"])
        if s.get("scale"):
            lines.append(f"- scale 1:{s['scale']}")
        lines.append("")
    lines += ["## Storeys (name, level, height, in metres)", ""]
    lines += [f"- {s['name']}: level {s.get('level')}, height {s.get('height')}"
              for s in sorted(brief.get("storeys", []), key=lambda s: s.get("level", 0.0))]
    lines += ["", "## The sizes the build uses now (in metres)", ""] + sizes_now(brief)
    lines += ["", f"unit_m: {brief.get('unit_m')}", "",
              "## Answer", f"Write one JSON file, as the prompt says: {Path(answer).resolve()}", ""]
    return "\n".join(lines)


def write_job(brief_path, ingest_dir, read_dir) -> Path | None:
    """jobs/details.md into `read_dir`; None when the set has no sheet of the role "other"."""
    brief = json.loads(Path(brief_path).read_text(encoding="utf-8"))
    read_dir = Path(read_dir)
    text = job_text(brief, ingest_dir, read_dir / "details.json", read_dir)
    if text is None:
        return None
    job = read_dir / "jobs" / "details.md"
    job.parent.mkdir(parents=True, exist_ok=True)
    job.write_text(text, encoding="utf-8")
    return job


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="wenart2.read.details", description=__doc__.split("\n")[0])
    ap.add_argument("brief")
    ap.add_argument("ingest")
    ap.add_argument("read")
    a = ap.parse_args(argv)
    job = write_job(a.brief, a.ingest, a.read)
    print(f"wrote {job}" if job else "no sheet of the role \"other\": no details job")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
