"""What the drawing does not say: the readers' `needs` of set.json and of every plan_<sheet>.json, one list for the brief and
for the client (check/needs.json). A need is a fact the 3D model depends on and no sheet gives; each has a question for the
client and what the model assumed until the client's notes answer it. A void the plans keep and a side or section draws
closed (read/extras_gate.json `denied_by`) is a need too: the model follows the plan until the client says."""
import json
from pathlib import Path

KEYS = ("what", "ask", "assumed", "why")


def _rows(path: Path, source: str) -> list[dict]:
    try:
        rows = json.loads(path.read_text(encoding="utf-8")).get("needs") or []
    except (OSError, ValueError, AttributeError):
        return []
    out = []
    for r in rows if isinstance(rows, list) else []:
        if isinstance(r, dict) and all(isinstance(r.get(k), str) and r[k].strip() for k in KEYS[:3]):
            out.append({"from": source, **{k: r[k].strip() for k in KEYS if isinstance(r.get(k), str) and r[k].strip()}})
    return out


def _short(text, n=60):
    t = " ".join(str(text or "").split()).rstrip(".")
    return t if len(t) <= n else t[:n].rsplit(" ", 1)[0] + "..."


def sheet_names(brief, sheets) -> str:
    """'section s25, elevation e1': each sheet with its role."""
    roles = {s["id"]: s.get("role") for s in brief.get("sheets", [])}
    return ", ".join(f"{'elevation' if roles.get(k) == 'elevation' else 'section'} {k}" for k in sheets)


def denied_voids(read_dir, brief) -> list[dict]:
    """A need for every void of the brief that the extras gate kept on the plans and a side or section draws closed. A void
    the gate dropped, or that is no longer in the brief, asks nothing."""
    try:
        rows = json.loads((Path(read_dir) / "extras_gate.json").read_text(encoding="utf-8")).get("extras") or {}
    except (OSError, ValueError, AttributeError):
        return []
    out = []
    for x in (brief or {}).get("extras") or []:
        r = rows.get(x.get("id")) if isinstance(rows, dict) else None
        if x.get("kind") != "void" or not isinstance(r, dict) or not r.get("denied_by") or r.get("verdict") == "dropped":
            continue
        what, plan = _short(x.get("what") or x["id"]), x.get("sheet") or r.get("sheet") or "?"
        by = sheet_names(brief, r["denied_by"]) + (" draws" if len(r["denied_by"]) == 1 else " draw")
        out.append({"from": str(plan), "what": f"open or roofed: {what}",
                    "ask": f"Is this place ({what}) open to the sky, as plan {plan} draws it, or roofed, as {by} it?",
                    "assumed": "open to the sky, as the plan draws it",
                    "why": f"plan {plan} draws it open and {by} the roof closed over it; the floor plans win until you say"})
    return out


def collect(read_dir, brief=None) -> list[dict]:
    """[{from, what, ask, assumed, why}]: the set's first, then the plans' by sheet, then the voids a side or section denies
    (`denied_voids`, with the brief's extras); needs with the same `what` are one, their `from` joined ("set, s03")."""
    rd = Path(read_dir)
    rows = _rows(rd / "set.json", "set")
    for f in sorted(rd.glob("plan_*.json")):
        try:
            sheet = json.loads(f.read_text(encoding="utf-8")).get("sheet") or f.stem[len("plan_"):]
        except (OSError, ValueError, AttributeError):
            continue
        rows += _rows(f, str(sheet))
    rows += denied_voids(rd, brief) if brief else []
    out: dict[str, dict] = {}
    for r in rows:
        key = " ".join(r["what"].lower().split())
        if key not in out:
            out[key] = r
        elif r["from"] not in out[key]["from"].split(", "):
            out[key]["from"] += ", " + r["from"]
    return list(out.values())
