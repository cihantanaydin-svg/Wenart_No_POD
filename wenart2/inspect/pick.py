"""The inspector picks one painted seed per view; code applies the pick.

write_job(build, check_dir, ingest_dir, rooms_dir, kind, out_job, answer, tag)   the job file (prompt_pick.md)
apply(build, answer_file, tag)                                                  copy each pick over render_<tag>.png

The painter (``paint.views --keep-seeds``) writes every seed as views/<id>/render_<tag>_s<seed>.png and lists them in
render_<tag>.json (``candidates``). The answer: {"views": {"<view id>": {"pick": <seed>, "faults": {"<seed>": "..."},
"why": "...", "repaint": false, "avoid": "..."}}}.
"""
from __future__ import annotations

import json
import shutil
from pathlib import Path

from wenart2.check.sheetfiles import sheet_files
from wenart2.paint.fronts import front_pictures, fronts_facing
from wenart2.paint.prompts import make_model

PROMPT = Path(__file__).resolve().parent / "prompt_pick.md"
GIVEN = ("why", "faults", "repaint", "avoid")        # what an answer may add to render_<tag>.json


def _load(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def _name(tag: str) -> str:
    return f"render_{tag}" if tag else "render"


def _candidates(view_dir: Path, tag: str) -> list[dict]:
    """The candidates of a view whose picture file exists."""
    f = view_dir / f"{_name(tag)}.json"
    if not f.is_file():
        return []
    return [c for c in _load(f).get("candidates") or [] if (view_dir / c["file"]).is_file()]


def _plan_picture(brief: dict, ingest_dir):
    """The plan picture of the lowest storey that has a sheet of its own, or None."""
    storeys = [s for s in brief.get("storeys", []) if s.get("sheet") and not s.get("like")]
    if not storeys:
        return None
    files = sheet_files(ingest_dir, min(storeys, key=lambda s: s.get("level", 0))["sheet"])
    return files.png if files and files.png.is_file() else None


def _drawings(brief, check, cam, centre, ingest_dir, rooms_dir, kind) -> list[tuple[str, Path]]:
    if kind == "interior":
        card = Path(rooms_dir) / f"{cam['id']}.png"
        return [("the room card (plan around the room, the camera marked)", card)] if card.is_file() else []
    shown = front_pictures(ingest_dir, brief, fronts_facing(brief, check, cam, centre))
    if shown:
        return [(f"elevation, sheet {f['sheet']}", path) for f, path in shown]
    plan = _plan_picture(brief, ingest_dir)
    return [("plan of the lowest storey", plan)] if plan else []


def write_job(build, check_dir, ingest_dir, rooms_dir, kind: str, out_job, answer, tag: str) -> Path | None:
    """Write the job file for the views of ``kind`` ("exterior" or "interior") that have two or more candidates; None when none has."""
    build, brief, check = Path(build).resolve(), _load(Path(check_dir) / "brief.json"), _load(Path(check_dir) / "check.json")
    model = make_model(brief)
    centre = model.footprint.centroid.coords[0] if model.footprint is not None else None
    blocks = []
    for cam in _load(build / "cameras.json"):
        if cam.get("kind") != kind:
            continue
        vdir = build / "views" / cam["id"]
        cands = _candidates(vdir, tag)
        if len(cands) < 2:
            continue
        lines = [f"### {cam['id']}"]
        lines += [f"- {what}: {path.resolve()}" for what, path in _drawings(brief, check, cam, centre, ingest_dir, rooms_dir, kind)]
        guide = [vdir / n for n in (("lines_drawn.png", "lines.png") if kind == "exterior" else ("clay.png",)) if (vdir / n).is_file()]
        if guide:
            lines.append(f"- the guide picture: {guide[0].resolve()}")
        lines += [f"- candidate, seed {c['seed']}: {(vdir / c['file']).resolve()}" for c in cands]
        blocks.append("\n".join(lines))
    if not blocks:
        return None
    out = Path(out_job)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(f"# Job pick: which painted picture to keep, {kind} views, project {Path(ingest_dir).resolve().parent.name}\n\n"
                   "Do this one job, then stop. Do not read other files than the ones named here.\n\n"
                   f"## Read first\n1. {PROMPT}\n\n## Views\n\n" + "\n\n".join(blocks) + "\n\n"
                   f"## Answer\nYour whole answer is one JSON object and nothing else, as the prompt says. The caller saves it as {Path(answer).resolve()}.\n",
                   encoding="utf-8")
    return out


def apply(build, answer_file, tag: str) -> list[str]:
    """Copy each picked candidate over render_<tag>.png and note the pick in render_<tag>.json. Returns notes about bad picks."""
    build, notes = Path(build), []
    for vid, a in (_load(answer_file).get("views") or {}).items():
        vdir = build / "views" / vid
        found = {c["seed"]: c for c in _candidates(vdir, tag)}
        pick = a.get("pick") if isinstance(a, dict) else None
        if isinstance(pick, bool) or pick not in found:      # a bool is not a seed number (True == 1); also a missing view or pick
            notes.append(f"{vid}: pick {pick!r} is not one of the candidates {sorted(found)}; left as it was")
            continue
        shutil.copyfile(vdir / found[pick]["file"], vdir / f"{_name(tag)}.png")
        jf = vdir / f"{_name(tag)}.json"
        data = _load(jf)
        data.update(chosen_seed=pick, picked_by="inspector", **{k: a[k] for k in GIVEN if k in a})
        jf.write_text(json.dumps(data, indent=1, ensure_ascii=False), encoding="utf-8")
    return notes
