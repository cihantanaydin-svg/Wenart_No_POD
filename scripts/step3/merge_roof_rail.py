"""Put a reader's roof_rail.json (roof top and eaves levels, railing kinds per elevation side) and facade_details.json
(the reader's words about each front) into vertical.json.
usage: merge_roof_rail.py <read dir>   (mechanical: the reader's values, unchanged)"""
import json, sys
from pathlib import Path
read = Path(sys.argv[1])
rr = json.loads((read / "roof_rail.json").read_text(encoding="utf-8")) if (read / "roof_rail.json").is_file() else {}
fd = json.loads((read / "facade_details.json").read_text(encoding="utf-8")) if (read / "facade_details.json").is_file() else {}
v = json.loads((read / "vertical.json").read_text(encoding="utf-8"))
roof = rr.get("roof") or {}
for k in ("top", "eaves"):
    if roof.get(k) is not None:
        v.setdefault("roof", {})[k] = roof[k]
done = []
for s in rr.get("sides") or []:
    for side in (v.get("facade") or {}).get("sides") or []:
        if side.get("sheet") == s.get("sheet"):
            for k in ("railing", "ground_railing"):
                if k in s:
                    side[k] = s[k]
            done.append(s["sheet"])
worded = []
for s in fd.get("sides") or []:
    for side in (v.get("facade") or {}).get("sides") or []:
        if side.get("sheet") == s.get("sheet") and s.get("details"):
            side["details"] = s["details"]
            worded.append(s["sheet"])
v.setdefault("unread", []).extend(x for x in rr.get("unread") or [] if x not in v.get("unread", []))
(read / "vertical.json").write_text(json.dumps(v, ensure_ascii=False, indent=1), encoding="utf-8")
print(read.parent.name, "roof", {k: v["roof"].get(k) for k in ("form", "top", "eaves")}, "sides", done, "details", worded)
