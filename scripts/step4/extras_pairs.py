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


def frames(d):
    f = d / "elevations.json"
    return {k: v.get("frame") for k, v in json.loads(f.read_text()).get("sheets", {}).items()} if f.is_file() else {}


def on_frame(file, fr, u):
    """The picture of frame `fr` on the wider frame `u` (edge pixels repeated: sky to the sides and top, ground below)."""
    im = np.asarray(Image.open(file).convert("RGB"))
    px = fr["px_per_m"]
    left, right = round((fr["x0_m"] - u["x0_m"]) * px), round((u["x1_m"] - fr["x1_m"]) * px)
    top, bottom = round((u["h1_m"] - fr["h1_m"]) * px), round((fr["h0_m"] - u["h0_m"]) * px)
    return np.pad(im, ((max(top, 0), max(bottom, 0)), (max(left, 0), max(right, 0)), (0, 0)), mode="edge")


def main(argv):
    pairs = []
    src = Path(argv[0]).with_suffix("")
    src.mkdir(parents=True, exist_ok=True)
    for spec in argv[1:]:
        p, va, vb, *rest = spec.split(":")
        n = int(rest[0]) if rest else 1
        fa, fb = folder(p, va), folder(p, vb)
        fra, frb = frames(fa), frames(fb)
        diffs = []
        for s in sorted(set(fra) & set(frb)):
            if not (fra[s] and frb[s] and (fa / f"{s}_model.png").is_file() and (fb / f"{s}_model.png").is_file()):
                continue
            u = {"x0_m": min(fra[s]["x0_m"], frb[s]["x0_m"]), "x1_m": max(fra[s]["x1_m"], frb[s]["x1_m"]),
                 "h0_m": min(fra[s]["h0_m"], frb[s]["h0_m"]), "h1_m": max(fra[s]["h1_m"], frb[s]["h1_m"])}
            a, b = on_frame(fa / f"{s}_model.png", fra[s], u), on_frame(fb / f"{s}_model.png", frb[s], u)
            h, w = min(a.shape[0], b.shape[0]), min(a.shape[1], b.shape[1])           # a pixel of rounding
            a, b = a[:h, :w], b[:h, :w]
            d = on_frame(fb / f"{s}_drawing.png", frb[s], u)[:h, :w]
            diffs.append((float((np.abs(a.astype(int) - b.astype(int)).sum(axis=2) > 60).mean()), s, a, b, d))
        diffs.sort(key=lambda t: -t[0])
        took = [t for t in diffs[:n] if t[0] >= MIN_DIFF]
        print(spec, "->", [(t[1], round(t[0], 4)) for t in took] or f"no sheet differs ({[(t[1], round(t[0], 5)) for t in diffs[:2]]})")
        for _, s, a, b, d in took:
            files = {}
            for tag, im in ((va, a), (vb, b), ("drawing", d)):
                files[tag] = src / f"{p}_{s}_{va}-{vb}_{tag}.png"
                Image.fromarray(im).save(files[tag])
            pairs.append({"project": p, "view": f"{s}:{va}|{vb}", "kind": f"{va}|{vb}",
                          "a": {"tag": va, "file": str(files[va])}, "b": {"tag": vb, "file": str(files[vb])},
                          "drawings": [str(files["drawing"])], "what": s})
    Path(argv[0]).write_text(json.dumps(pairs, indent=1))
    print(len(pairs), "pairs ->", argv[0])


if __name__ == "__main__":
    main(sys.argv[1:])
