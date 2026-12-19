"""The gate for the roof plan's planes (read/roof_planes.json, put into the brief by check/roof.py).

    python -m wenart2.inspect roof-gate <check dir> <ingest dir> <read dir>

The model built from the brief with the planes against the model built from the same brief without them (and with the
extras they replaced back). Better: kept. Worse: `"dropped": true` and `"dropped_why"` at the top of read/roof_planes.json, so
the next check leaves them out. No measurable change: kept, verdict `unmeasured`. `"judged": "kept"` there pins them.
Writes read/roof_gate.json.
"""
from __future__ import annotations

import copy
import json
from pathlib import Path

from wenart2.inspect.extras import GATE_MIN, Sides, compare


def _load(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def without(brief, check) -> dict:
    """The brief as it was before the planes: no planes, flats or planes_storey, and the extras they replaced back."""
    b = copy.deepcopy(brief)
    for k in ("planes", "flats", "planes_storey"):
        (b.get("roof") or {}).pop(k, None)
    back = copy.deepcopy((check.get("roof") or {}).get("replaced_extras") or [])
    if back:
        b["extras"] = (b.get("extras") or []) + back
    return b


def gate(check_dir, ingest_dir, read_dir) -> dict:
    from wenart2.build import recipe          # looked up per call
    brief, check = _load(Path(check_dir) / "brief.json"), _load(Path(check_dir) / "check.json")
    read = Path(read_dir)
    f = read / "roof_planes.json"
    data = _load(f) if f.is_file() else {}
    roof = brief.get("roof") or {}
    n = {"planes": len(roof.get("planes") or []), "flats": len(roof.get("flats") or []),
         "replaced": (check.get("roof") or {}).get("replaced") or []}
    if not roof.get("planes"):
        out = {"verdict": "none", "why": "the brief has no roof planes"}
    elif data.get("judged") == "kept":           # two blind judges took the model with the planes: their word stands
        out = {"verdict": "kept", "why": "by the judges"}
    else:
        sides = Sides(brief, check, ingest_dir)
        out = compare(sides.scores(recipe.build(brief)), sides.scores(recipe.build(without(brief, check))))
        if out["verdict"] == "dropped" and f.is_file():
            data["dropped"], data["dropped_why"] = True, out["why"]
            f.write_text(json.dumps(data, indent=1, ensure_ascii=False), encoding="utf-8")
    out = {**out, **n, "gate_min": GATE_MIN}
    read.mkdir(parents=True, exist_ok=True)
    (read / "roof_gate.json").write_text(json.dumps(out, indent=1, ensure_ascii=False), encoding="utf-8")
    print(f"roof planes ({n['planes']} planes, {n['flats']} flats, {len(n['replaced'])} extras replaced): {out['verdict']}"
          + (f", iou {out['iou_with']} with, {out['iou_without']} without" if "iou_with" in out else "")
          + (f" ({out['why']})" if out.get("why") else ""))
    return out
