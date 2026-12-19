"""status: one line per job (output missing, or its item counts). lint: each output parses, has only the keys its pass
allows, every item follows the brief schema (ev, conf, by, ring coordinates are numbers). Readers cannot run a
validator themselves, so the orchestrator runs this after them."""
from __future__ import annotations

import json
from pathlib import Path

import jsonschema

from wenart2.check.merge import SCHEMA, norm

MAX_PER_FILE = 8
ITEM_KEYS = ("ev", "conf", "by")
# per pass: top-level key -> schema def of its items (list) or of itself (dict); None: not checked deeper
PASSES = {
    "set": {"project": None, "unit_m": None, "sheets": ["sheet"], "storeys": ["storey"], "anchor_axes": None,
            "site": "site", "buildings": ["building"], "needs": ["need"], "unread": None},
    "plan": {"storey": None, "sheet": None, "anchor": "anchor", "outline": "ring", "rooms": ["room"], "openings": ["opening"],
             "stairs": ["stair"], "balconies": ["balcony"], "needs": ["need"], "unread": None},
    "vertical": {"storeys": ["storey"], "roof": "roof", "facade": "facade", "site": "site", "unread": None},
}
STOREY_KEYS = {"set": {"name", "level", "height", "sheet", "like", "anchor", *ITEM_KEYS}, "vertical": {"name", "level", "height", *ITEM_KEYS}}
COMPLETE_KEYS = {"sheet", "storey", "add", "delete", "unread"}
ADD_DEFS = {"rooms": "room", "openings": "opening", "stairs": "stair", "balconies": "balcony"}
DELETE_KINDS = ("opening", "room", "stair", "balcony")
ANSWER_KEYS = {"id", "verdict", "item", "reason"}
VERDICTS = ("corrected", "kept", "drawing_disagrees")


def _validator(name: str):
    return jsonschema.Draft202012Validator({"$ref": f"#/$defs/{name}", "$defs": SCHEMA["$defs"]})


def _where(err) -> str:
    return "".join(f"[{p}]" if isinstance(p, int) else f".{p}" for p in err.absolute_path)


def lint_file(path: Path, kind: str, setj: dict | None = None) -> list[str]:
    """Problems of one output file, as plain lines."""
    try:
        d = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        return [f"does not parse as JSON: {e}"]
    if not isinstance(d, dict):
        return ["top level is not an object"]
    if kind == "answer":
        return _lint_answer(d, Path(path))
    if kind == "complete":
        return _lint_complete(d, Path(path), setj)
    probs = [f"key `{k}` is not allowed in this pass" for k in d if k not in PASSES[kind]]
    for key, spec in PASSES[kind].items():
        if key not in d or spec is None:
            continue
        v = d[key]
        if isinstance(spec, list):
            if not isinstance(v, list):
                probs.append(f".{key} is not a list")
                continue
            val = _validator(spec[0])
            for i, it in enumerate(v):
                if not isinstance(it, dict):
                    probs.append(f".{key}[{i}] is not an object")
                    continue
                probs += [f".{key}[{i}]{_where(e)}: {e.message[:140]}" for e in val.iter_errors(it)]
                if key == "storeys" and kind in STOREY_KEYS:
                    probs += [f".{key}[{i}].{k} is not allowed in this pass" for k in it if k not in STOREY_KEYS[kind]]
        else:
            probs += [f".{key}{_where(e)}: {e.message[:140]}" for e in _validator(spec).iter_errors(v)]
    for key in ("sheets", "storeys", "rooms", "openings", "stairs", "balconies"):
        for i, it in enumerate(d.get(key) or []):
            if isinstance(it, dict) and isinstance(it.get("ev"), dict) and not it["ev"]:
                probs.append(f".{key}[{i}].ev is empty")
    if kind == "set" and isinstance(d.get("anchor_axes"), dict):
        a = d["anchor_axes"]
        probs += [f".anchor_axes has no `{k}`" for k in ("up", "across", "ev") if k not in a]
    if kind == "plan":
        m = Path(path).name
        if m.startswith("plan_") and d.get("sheet") != m[5:-5]:
            probs.append(f".sheet is {d.get('sheet')!r}, the file is for {m[5:-5]!r}")
        names = [s.get("name") for s in (setj or {}).get("storeys", [])]
        if names and norm(d.get("storey", "")) not in {norm(n) for n in names}:
            probs.append(f".storey {d.get('storey')!r} is not a storey of set.json")
        ids = [it.get("id") for k in ("rooms", "openings") for it in d.get(k) or [] if isinstance(it, dict)]
        probs += [f"id {i!r} is used twice" for i in sorted({x for x in ids if ids.count(x) > 1}, key=str)]
    return probs


def _lint_answer(d: dict, path: Path) -> list[str]:
    probs = [f"key `{k}` is not allowed in an answer" for k in d if k not in ANSWER_KEYS]
    if d.get("id") != path.name[:-len(".answer.json")]:
        probs.append(f".id is {d.get('id')!r}, the file is {path.name}")
    if d.get("verdict") not in VERDICTS:
        probs.append(f".verdict is {d.get('verdict')!r}, not one of {', '.join(VERDICTS)}")
    if d.get("verdict") == "corrected" and not isinstance(d.get("item"), dict):
        probs.append("verdict corrected but no `item`")
    if not isinstance(d.get("reason"), str) or not d.get("reason"):
        probs.append("no `reason`")
    return probs


def _lint_complete(d: dict, path: Path, setj: dict | None) -> list[str]:
    probs = [f"key `{k}` is not allowed in this pass" for k in d if k not in COMPLETE_KEYS]
    m = path.name
    if m.startswith("complete_") and d.get("sheet") != m[9:-5]:
        probs.append(f".sheet is {d.get('sheet')!r}, the file is for {m[9:-5]!r}")
    names = [s.get("name") for s in (setj or {}).get("storeys", [])]
    if names and norm(d.get("storey", "")) not in {norm(n) for n in names}:
        probs.append(f".storey {d.get('storey')!r} is not a storey of set.json")
    add = d.get("add") or {}
    if not isinstance(add, dict):
        return probs + [".add is not an object"]
    probs += [f".add has key `{k}`, not one of {', '.join(ADD_DEFS)}" for k in add if k not in ADD_DEFS]
    ids = []
    for key, name in ADD_DEFS.items():
        rows = add.get(key) or []
        if not isinstance(rows, list):
            probs.append(f".add.{key} is not a list")
            continue
        val = _validator(name)
        for i, it in enumerate(rows):
            if not isinstance(it, dict):
                probs.append(f".add.{key}[{i}] is not an object")
                continue
            probs += [f".add.{key}[{i}]{_where(e)}: {e.message[:140]}" for e in val.iter_errors(it)]
            if isinstance(it.get("ev"), dict) and not it["ev"]:
                probs.append(f".add.{key}[{i}].ev is empty")
            if key in ("rooms", "openings"):
                ids.append(it.get("id"))
    probs += [f"id {i!r} is added twice" for i in sorted({x for x in ids if ids.count(x) > 1}, key=str)]
    dels = d.get("delete") or []
    if not isinstance(dels, list):
        return probs + [".delete is not a list"]
    for i, x in enumerate(dels):
        if not isinstance(x, dict) or set(x) - {"kind", "id", "reason"}:
            probs.append(f".delete[{i}] is not {{kind, id, reason}}")
            continue
        if x.get("kind") not in DELETE_KINDS:
            probs.append(f".delete[{i}].kind is {x.get('kind')!r}, not one of {', '.join(DELETE_KINDS)}")
        if x.get("id") in (None, "") or not x.get("reason"):
            probs.append(f".delete[{i}] needs an id and a reason")
    return probs


# ---------------------------------------------------------------- which files

def outputs(read: Path, packets: Path | None = None) -> list[dict]:
    """[{job, pass, outputs}] from jobs/jobs.json; without it the files that exist by their usual names."""
    man = read / "jobs" / "jobs.json"
    if man.is_file():
        return json.loads(man.read_text(encoding="utf-8"))["jobs"]
    kinds = lambda n: "set" if n == "set.json" else "vertical" if n == "vertical.json" else "complete" if n.startswith("complete_") else "plan"  # noqa: E731
    jobs = [{"job": n[:-5], "pass": kinds(n), "outputs": [str(read / n)]}
            for n in ["set.json", *sorted(p.name for p in read.glob("plan_*.json")), "vertical.json",
                      *sorted(p.name for p in read.glob("complete_*.json") if p.name != "complete_applied.json")] if (read / n).is_file()]
    if packets and Path(packets).is_dir():
        ans = sorted(Path(packets).glob("*.answer.json"))
        if ans:
            jobs.append({"job": "second", "pass": "second", "outputs": [str(a) for a in ans]})
    return jobs


def _count(kind: str, d: dict) -> str:
    n = lambda v: len(v) if isinstance(v, list) else 0
    if kind in ("set", "plan") and n(d.get("needs")):
        return _count(kind, {k: v for k, v in d.items() if k != "needs"}) + f", needs {n(d['needs'])}"
    if kind == "set":
        return f"sheets {n(d.get('sheets'))}, storeys {n(d.get('storeys'))}, anchor_axes {'yes' if d.get('anchor_axes') else 'no'}"
    if kind == "complete":
        a = d.get("add") if isinstance(d.get("add"), dict) else {}
        return (f"add rooms {n(a.get('rooms'))}, openings {n(a.get('openings'))}, stairs {n(a.get('stairs'))}, balconies {n(a.get('balconies'))}; "
                f"delete {n(d.get('delete'))}")
    if kind == "plan":
        return f"rooms {n(d.get('rooms'))}, openings {n(d.get('openings'))}, stairs {n(d.get('stairs'))}, balconies {n(d.get('balconies'))}"
    sides = (d.get("facade") or {}).get("sides") or []
    return (f"storeys {n(d.get('storeys'))}, facade sides {n(sides)} with {sum(n(s.get('openings')) for s in sides if isinstance(s, dict))} openings, "
            f"bands {n((d.get('facade') or {}).get('bands'))}, roof {'yes' if d.get('roof') else 'no'}")


def status(read, packets=None) -> list[str]:
    read = Path(read)
    lines = []
    for j in outputs(read, packets):
        outs = [Path(o) for o in j["outputs"]]
        if j["pass"] == "second":
            got = [o for o in outs if o.is_file()]
            verdicts: dict = {}
            for o in got:
                try:
                    v = json.loads(o.read_text(encoding="utf-8")).get("verdict", "?")
                except (OSError, ValueError, AttributeError):
                    v = "unreadable"
                verdicts[v] = verdicts.get(v, 0) + 1
            lines.append(f"{j['job']}: " + (f"answers {len(got)} of {len(outs)} ({', '.join(f'{k} {v}' for k, v in sorted(verdicts.items()))})"
                                         if got else f"output missing (0 of {len(outs)} answers)"))
            continue
        o = outs[0]
        if not o.is_file():
            lines.append(f"{j['job']}: output missing ({o})")
            continue
        try:
            lines.append(f"{j['job']}: {_count(j['pass'], json.loads(o.read_text(encoding='utf-8')))}")
        except (ValueError, AttributeError):
            lines.append(f"{j['job']}: output does not parse as JSON ({o})")
    return lines


def lint(read, packets=None) -> list[str]:
    """Problem lines `<file>: <problem>`; an empty list when every existing output is clean. Missing outputs are
    status's business."""
    read = Path(read)
    setj = None
    if (read / "set.json").is_file():
        try:
            setj = json.loads((read / "set.json").read_text(encoding="utf-8"))
        except ValueError:
            pass
    out = []
    for j in outputs(read, packets):
        for o in map(Path, j["outputs"]):
            if not o.is_file():
                continue
            kind = "answer" if j["pass"] == "second" else j["pass"]
            probs = lint_file(o, kind, setj if isinstance(setj, dict) else None)
            shown = probs[:MAX_PER_FILE] + ([f"... and {len(probs) - MAX_PER_FILE} more"] if len(probs) > MAX_PER_FILE else [])
            out += [f"{o.name}: {p}" for p in shown]
    return out
