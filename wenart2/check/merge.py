"""The reader's pass files -> one brief (set.json + plan_<sheet>.json + vertical.json).

Keys the schema does not know (`unread`, notes, anything extra) are taken out and returned as notes.
"""
import copy
import json
from pathlib import Path

SCHEMA = json.loads((Path(__file__).parents[1] / "brief.schema.json").read_text())
PLAN_KEYS = ("anchor", "outline", "rooms", "openings", "stairs", "balconies")


def norm(name):
    """Storey names compare without case, spaces and dots (Turkish I and i folded)."""
    s = str(name).replace("İ", "I").replace("ı", "I").upper()
    return "".join(ch for ch in s if ch.isalnum())


def _load(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def _resolve(node):
    while "$ref" in node:
        ref = node["$ref"]
        node = SCHEMA
        for part in ref.lstrip("#/").split("/"):
            node = node[part]
    return node


def _props(node):
    node = _resolve(node)
    out = dict(node.get("properties", {}))
    for sub in node.get("allOf", []):
        out.update(_props(sub))
    return out


def prune(value, node, path, dropped):
    """Remove, in place, every key the schema does not list; the removed values go to `dropped[path]`."""
    node = _resolve(node)
    if isinstance(value, dict):
        props = _props(node)
        if props:
            for k in list(value):
                if k in props:
                    prune(value[k], props[k], f"{path}.{k}" if path else k, dropped)
                else:
                    dropped[f"{path}.{k}" if path else k] = value.pop(k)
    elif isinstance(value, list) and "items" in node:
        for i, v in enumerate(value):
            prune(v, node["items"], f"{path}[{i}]", dropped)
    return value


def merge(read_dir):
    """Returns (brief, notes). Raises FileNotFoundError when set.json is missing."""
    rd = Path(read_dir)
    s = copy.deepcopy(_load(rd / "set.json"))
    notes = {"unread": {}, "merge": []}
    if s.get("unread"):
        notes["unread"]["set"] = s.pop("unread")
    s.pop("needs", None)                        # the readers' needs reach the brief through needs.py, with where each came from
    brief = s
    plans = {}
    for f in sorted(rd.glob("plan_*.json")):
        p = _load(f)
        plans[p.get("sheet") or f.stem[len("plan_"):]] = p
    vertical = _load(rd / "vertical.json") if (rd / "vertical.json").exists() else None
    storeys = brief.setdefault("storeys", [])

    if vertical:
        if vertical.get("unread"):
            notes["unread"]["vertical"] = vertical["unread"]
        by_name = {norm(st.get("name", "")): st for st in storeys}
        for v in vertical.get("storeys", []):
            st = by_name.get(norm(v.get("name", "")))
            if st is None:
                notes["merge"].append(f"vertical.json storey {v.get('name')!r} is not in set.json; ignored")
                continue
            for k in ("level", "height"):
                if v.get(k) is not None:
                    st[k] = v[k]
        for k in ("roof", "facade"):
            if vertical.get(k):
                brief[k] = vertical[k]
        if vertical.get("site"):
            brief["site"] = {**brief.get("site", {}), **vertical["site"]}

    used = set()
    for sheet, p in plans.items():
        if p.get("unread"):
            notes["unread"][f"plan_{sheet}"] = p["unread"]
        if brief.get("unit_m") is None and p.get("unit_m"):
            brief["unit_m"] = p["unit_m"]
        elif p.get("unit_m") and p["unit_m"] != brief.get("unit_m"):
            notes["merge"].append(f"plan_{sheet}.json unit_m {p['unit_m']} differs from set.json {brief.get('unit_m')}; set.json kept")
        cands = [i for i, st in enumerate(storeys) if i not in used and p.get("storey") and norm(st.get("name", "")) == norm(p["storey"])]
        if not cands:
            cands = [i for i, st in enumerate(storeys) if i not in used and st.get("sheet") == sheet and not st.get("like")]
        if not cands:
            notes["merge"].append(f"plan_{sheet}.json (storey {p.get('storey')!r}) matches no storey; ignored")
            continue
        st = storeys[cands[0]]
        if st.get("like"):
            notes["merge"].append(f"plan_{sheet}.json matches storey {st['name']!r}, which is `like` {st['like']!r}; ignored")
            continue
        used.add(cands[0])
        extra = {k: v for k, v in p.items() if k not in PLAN_KEYS + ("storey", "sheet", "unit_m", "unread", "needs")}
        if extra:
            notes.setdefault("extra", {})[f"plan_{sheet}"] = extra
        st.setdefault("sheet", sheet)
        for k in PLAN_KEYS:
            if p.get(k) is not None:
                st[k] = p[k]
    for i, st in enumerate(storeys):
        if st.get("like"):
            for k in PLAN_KEYS:
                st.pop(k, None)

    dropped = {}
    prune(brief, SCHEMA, "", dropped)
    if dropped:
        notes["dropped"] = dropped
    return brief, notes
