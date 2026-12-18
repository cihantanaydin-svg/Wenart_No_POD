"""One project's model with a chosen set of the inspector's extra parts, over the elevations.

    python3 scripts/step4/extras_variant.py <project> <name> [--only ID ...] [--none] [--root out]

Copies out/<p>/read to out/<p>/xv/<name>/read with extras.json cut to the chosen ids (--none: no parts; no flag: every
part, also those the gate dropped), then runs check, the prisms and `inspect elevations` there. Nothing of the
project's own folders changes. Used for the "before" pictures the judges compare and to look at a dropped part.
"""
from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
from pathlib import Path


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("project")
    ap.add_argument("name")
    ap.add_argument("--only", nargs="*")
    ap.add_argument("--none", action="store_true")
    ap.add_argument("--root", default="out")
    a = ap.parse_args(argv)
    p = Path(a.root) / a.project
    v = p / "xv" / a.name
    if v.exists():
        shutil.rmtree(v)
    (v / "read").mkdir(parents=True)
    for f in (p / "read").glob("*.json"):
        shutil.copy(f, v / "read" / f.name)
    ex = v / "read" / "extras.json"
    if a.none:
        ex.unlink(missing_ok=True)
    elif ex.is_file():
        d = json.loads(ex.read_text(encoding="utf-8"))
        items = [i for i in d.get("extras", []) if a.only is None or i["id"] in a.only]
        for i in items:
            i.pop("dropped", None)
            i.pop("dropped_why", None)
        d["extras"] = items
        ex.write_text(json.dumps(d, indent=1, ensure_ascii=False), encoding="utf-8")
    run = lambda *c: subprocess.run([sys.executable, "-m", *map(str, c)], capture_output=True, text=True)
    r = run("wenart2.check", p / "ingest", v / "read", "--out", v / "check")
    if r.returncode not in (0, 1) or not (v / "check" / "brief.json").is_file():
        print(r.stdout[-400:], r.stderr[-800:])
        return 1
    r = run("wenart2.build", v / "check" / "brief.json", "--out", v / "build", "--prisms-only", "--exterior")
    if r.returncode:
        print(r.stderr[-800:])
        return 1
    r = run("wenart2.inspect", "elevations", v / "build", v / "check", p / "ingest", "--out", v / "inspect")
    print(r.stdout.strip()[-900:] or r.stderr[-800:])
    return r.returncode


if __name__ == "__main__":
    raise SystemExit(main())
