"""What the drawing does not say: the readers' `needs` of set.json and of every plan_<sheet>.json, one list for the brief and
for the client (check/needs.json). A need is a fact the 3D model depends on and no sheet gives; each has a question for the
client and what the model assumed until the client's notes answer it."""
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


def collect(read_dir) -> list[dict]:
    """[{from, what, ask, assumed, why}]: the set's first, then the plans' by sheet; needs with the same `what` are one, their
    `from` joined ("set, s03")."""
    rd = Path(read_dir)
    rows = _rows(rd / "set.json", "set")
    for f in sorted(rd.glob("plan_*.json")):
        try:
            sheet = json.loads(f.read_text(encoding="utf-8")).get("sheet") or f.stem[len("plan_"):]
        except (OSError, ValueError, AttributeError):
            continue
        rows += _rows(f, str(sheet))
    out: dict[str, dict] = {}
    for r in rows:
        key = " ".join(r["what"].lower().split())
        if key not in out:
            out[key] = r
        elif r["from"] not in out[key]["from"].split(", "):
            out[key]["from"] += ", " + r["from"]
    return list(out.values())
