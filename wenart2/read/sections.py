"""Reader pass 9: the job file for where each section cuts the plans (prompt_section.md). The answer is read/sections.json;
the check puts it into the brief (wenart2/check/sections.py) and `python -m wenart2.inspect sections` cuts the model along
each line and lays the cut over the section sheet.

    python -m wenart2.read.sections <brief.json> <ingest dir> <read dir>      writes <read dir>/jobs/sections.md
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from wenart2.read.roof import DOCS, HERE, _files


def section_sheets(brief) -> list[dict]:
    return [s for s in brief.get("sheets", []) if s.get("role") == "section"]


def plan_storeys(brief) -> list[dict]:
    """The storeys that are read from a plan sheet of their own, by level."""
    sheets = {s["id"] for s in brief.get("sheets", []) if s.get("role") == "plan"}
    return [s for s in sorted(brief.get("storeys", []), key=lambda s: s.get("level", 0.0)) if s.get("sheet") in sheets]


def job_text(brief, ingest_dir, answer) -> str | None:
    secs = section_sheets(brief)
    if not secs:
        return None
    titles = {s["id"]: s.get("title") or "plan" for s in brief.get("sheets", [])}
    lines = [f"# Job sections: where each section cuts the plans, project {Path(ingest_dir).resolve().parent.name}", "",
             "Do this one job, then stop. Do not read other files than the ones named here and write nothing else.", "",
             "## Read first, in this order", f"1. {HERE / 'prompt_common.md'}", f"2. {HERE / 'prompt_section.md'}", f"3. {DOCS}",
             "(this job is the pass in file 2)", "", "## Section sheets", ""]
    for s in secs:
        lines += [f"### {s['id']}  ({s.get('title') or 'section'})"] + _files(ingest_dir, brief, s["id"])
        lines += [f"- zero_y (the sheet y of level 0.00, as the brief has it): {s['zero_y']}" if s.get("zero_y") is not None
                  else "- zero_y: not in the brief; read it off the level marks", ""]
    lines += ["## Plan sheets with their storeys (a point is always read on the sheet it is given for: every plan sheet has "
              "its own place in the drawing)", ""]
    for st in plan_storeys(brief):
        a = st.get("anchor")
        lines += [f"### {st['sheet']}  ({titles.get(st['sheet'])}): storey {st['name']}, level {st.get('level')}"]
        lines += _files(ingest_dir, brief, st["sheet"])
        lines += [f"- its anchor: {a['name']} at {a['at']}" if a else "- it has no anchor", ""]
    lines += [f"unit_m: {brief.get('unit_m')}", "", "## Answer", f"Write one JSON file, as the prompt says: {Path(answer).resolve()}", ""]
    return "\n".join(lines)


def write_job(brief_path, ingest_dir, read_dir) -> Path | None:
    """jobs/sections.md into `read_dir`; None when the brief has no section sheet."""
    brief = json.loads(Path(brief_path).read_text(encoding="utf-8"))
    read_dir = Path(read_dir)
    text = job_text(brief, ingest_dir, read_dir / "sections.json")
    if text is None:
        return None
    job = read_dir / "jobs" / "sections.md"
    job.parent.mkdir(parents=True, exist_ok=True)
    job.write_text(text, encoding="utf-8")
    return job


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="wenart2.read.sections", description=__doc__.split("\n")[0])
    ap.add_argument("brief")
    ap.add_argument("ingest")
    ap.add_argument("read")
    a = ap.parse_args(argv)
    job = write_job(a.brief, a.ingest, a.read)
    print(f"wrote {job}" if job else "no section sheet: no sections job")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
