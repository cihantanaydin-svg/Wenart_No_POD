"""The judges' material for the runner's renders (Step 4): pairs where the same view has a render of the round before
(out/<p>/build4), singles where it has none.

    python3 scripts/step4/final_pairs.py <out dir> [--before build4:round2] [--new step4] [project ...]
        -> <out dir>_pairs.json   (for scripts/step3/judge_pack2.py <pairs.json> <out dir>)
        -> <out dir>_singles/sNN/{A,drawing}.png and <out dir>_key/singles.json

Exteriors are judged against the elevations the camera faces, so a project without fitted elevations has no exterior
to judge. Interiors are judged against the room card (the plan with the camera drawn in).
"""
import json
import random
import sys
from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts" / "step3"))
from wenart2.paint.fronts import front_pictures, fronts_facing   # noqa: E402
from wenart2.paint.prompts import make_model                     # noqa: E402

GOLDEN = "real13 real19 real10 real02 real04 real06 real26 real17 real15 real07".split()
TAG = {"exterior": "zdrawn", "interior": "qwords"}
EXT_VIEWS = ("ext_front", "ext_street_l")


def side_by_side(files, height=1400):
    ims = [Image.open(f).convert("RGB") for f in files]
    ims = [im.resize((max(1, round(im.width * height / im.height)), height), Image.LANCZOS) for im in ims]
    sheet = Image.new("RGB", (sum(im.width for im in ims) + 20 * (len(ims) - 1), height), "white")
    x = 0
    for im in ims:
        sheet.paste(im, (x, 0))
        x += im.width + 20
    return sheet if sheet.width <= 3200 else sheet.resize((3200, round(height * 3200 / sheet.width)), Image.LANCZOS)


def same_camera(a, b, tol=0.05):
    return a is not None and b is not None and all(abs(x - y) <= tol for k in ("position", "target") for x, y in zip(a[k], b[k]))


def main(argv):
    out = Path(argv[0])
    rest = argv[1:]
    before_dir, before_tag, new_tag = "build4", "round2", "step4"      # the earlier build folder, its name in the key, this round's name
    while rest and rest[0] in ("--before", "--new"):
        if rest[0] == "--before":
            before_dir, before_tag = rest[1].split(":")
        else:
            new_tag = rest[1]
        rest = rest[2:]
    projects = rest or GOLDEN
    pairs, singles, skipped = [], [], []
    for p in projects:
        build = ROOT / "out" / p / "build"
        if not (build / "cameras.json").is_file():
            skipped.append((p, "no cameras"))
            continue
        brief = json.loads((ROOT / "out" / p / "check" / "brief.json").read_text())
        check = json.loads((ROOT / "out" / p / "check" / "check.json").read_text())
        centre = make_model(brief).footprint.centroid.coords[0]
        sides = bool((brief.get("facade") or {}).get("sides"))
        for cam in json.loads((build / "cameras.json").read_text()):
            view, kind = cam["id"], cam["kind"]
            new = build / "views" / view / f"render_{TAG[kind]}.png"
            if not new.is_file():
                skipped.append((p, view, "not painted"))
                continue
            if kind == "exterior":
                if view not in EXT_VIEWS:                      # the two on the result sheet: the front and the corner
                    continue
                if not sides:
                    skipped.append((p, view, "no elevation to judge against"))
                    continue
                drawings = [str(f) for _, f in front_pictures(ROOT / "out" / p / "ingest", brief, fronts_facing(brief, check, cam, centre))]
                what = "the architect's elevations of the sides this camera sees (most frontal first)"
            else:
                drawings = [str(ROOT / "out" / p / "rooms" / f"{view}.png")]
                what = "the plan around the room; the red dot is the camera, the thick red stroke where it looks, the thin red lines the edges of its picture"
            if not drawings or not all(Path(d).is_file() for d in drawings):
                skipped.append((p, view, "no drawing"))
                continue
            before = ROOT / "out" / p / before_dir / "views" / view / f"render_{TAG[kind]}.png"
            old_cams = ROOT / "out" / p / before_dir / "cameras.json"            # a pair needs one camera: a moved one is judged alone
            old = {c["id"]: c for c in json.loads(old_cams.read_text())}.get(view) if old_cams.is_file() else cam
            item = {"project": p, "view": view, "kind": kind, "drawings": drawings, "what": what}
            if before.is_file() and same_camera(old, cam):
                pairs.append({**item, "a": {"tag": before_tag, "file": str(before)}, "b": {"tag": new_tag, "file": str(new)}})
            else:
                singles.append({**item, "file": str(new)})
    Path(str(out) + "_pairs.json").write_text(json.dumps(pairs, indent=1, ensure_ascii=False))
    random.Random(len(singles) * 7919 + 4).shuffle(singles)
    sdir, key = Path(str(out) + "_singles"), {}
    for n, s in enumerate(singles, 1):
        d = sdir / f"s{n:02d}"
        d.mkdir(parents=True, exist_ok=True)
        im = Image.open(s["file"]).convert("RGB")
        (im if im.width <= 1700 else im.resize((1700, round(im.height * 1700 / im.width)), Image.LANCZOS)).save(d / "A.png")
        side_by_side(s["drawings"]).save(d / "drawing.png")
        key[f"s{n:02d}"] = {k: s[k] for k in ("project", "view", "kind", "what")}
    kdir = Path(str(out) + "_key")
    kdir.mkdir(parents=True, exist_ok=True)
    (kdir / "singles.json").write_text(json.dumps(key, indent=1, ensure_ascii=False))
    print(len(pairs), "pairs,", len(singles), "singles; skipped:", skipped)


if __name__ == "__main__":
    main(sys.argv[1:])
