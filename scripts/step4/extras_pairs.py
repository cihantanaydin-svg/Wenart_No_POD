"""Pairs for the blind judges of the inspector's extra parts: one model variant against another, square-on, beside the elevation.

    python3 scripts/step4/extras_pairs.py <pairs.json> "<project>:<variant a>:<variant b>[:<sheets>]" ...

A variant is a folder name under out/<p>/xv/ (see extras_variant.py) or `final` (out/<p>/inspect, the model as it is).
For each comparison the sheets where the two model pictures differ most are taken (1, or the number given).
The output is the list `scripts/step3/judge_pack2.py` packs.
"""
import json
import sys
from pathlib import Path

import numpy as np
from PIL import Image

ROOT = Path("out")
MIN_DIFF = 0.0005              # share of the picture that must differ for a sheet to be worth a judge's look


def folder(p, v):
    return ROOT / p / "inspect" if v == "final" else ROOT / p / "xv" / v / "inspect"


def main(argv):
    pairs = []
    for spec in argv[1:]:
        p, va, vb, *rest = spec.split(":")
        n = int(rest[0]) if rest else 1
        fa, fb = folder(p, va), folder(p, vb)
        diffs = []
        for f in sorted(fa.glob("*_model.png")):
            g = fb / f.name
            if not g.is_file():
                continue
            a, b = np.asarray(Image.open(f).convert("RGB"), int), np.asarray(Image.open(g).convert("RGB"), int)
            if a.shape != b.shape:
                continue
            diffs.append((float((np.abs(a - b).sum(axis=2) > 60).mean()), f.name.split("_")[0]))
        diffs.sort(reverse=True)
        took = [(d, s) for d, s in diffs[:n] if d >= MIN_DIFF]
        print(spec, "->", [(s, round(d, 4)) for d, s in took] or f"no sheet differs ({diffs[:2]})")
        for d, s in took:
            pairs.append({"project": p, "view": f"{s}:{va}|{vb}", "kind": f"{va}|{vb}",
                          "a": {"tag": va, "file": str(fa / f"{s}_model.png")}, "b": {"tag": vb, "file": str(fb / f"{s}_model.png")},
                          "drawings": [str(fb / f"{s}_drawing.png")], "what": s})
    Path(argv[0]).write_text(json.dumps(pairs, indent=1))
    print(len(pairs), "pairs ->", argv[0])


if __name__ == "__main__":
    main(sys.argv[1:])
