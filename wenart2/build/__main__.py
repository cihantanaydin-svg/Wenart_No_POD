"""python -m wenart2.build <brief.json> --out <dir> [--interior <room id | storey name/room id> ...] [--exterior] [--prisms-only]
[--reuse-exteriors] [--blend]"""
import argparse
import json
from pathlib import Path

from wenart2.build import blend, recipe
from wenart2.render import cameras, guide


def main(argv=None):
    ap = argparse.ArgumentParser(prog="wenart2.build", description=__doc__)
    ap.add_argument("brief")
    ap.add_argument("--out", required=True)
    ap.add_argument("--interior", nargs="*", default=[], metavar="[STOREY/]ROOM_ID")
    ap.add_argument("--exterior", action="store_true")
    ap.add_argument("--res", default="auto", help="WxH for every view, or auto: interiors 1536x1024, exteriors landscape 1536x1024, "
                    "square 1280x1280 or portrait 1152x1440 by the building's projected box")
    ap.add_argument("--samples", type=int, default=48)
    ap.add_argument("--prisms-only", action="store_true", help="write prisms.json and stop before Blender (for the elevation overlays)")
    ap.add_argument("--reuse-exteriors", action="store_true", help="an exterior view of the last build in --out is kept, not rendered again, "
                    "when its camera is the same and the model is the same but for the furniture")
    ap.add_argument("--blend", action="store_true", help="write model.blend and model.glb (the 3D model) and stop: no view is rendered")
    a = ap.parse_args(argv)
    brief = json.loads(Path(a.brief).read_text())
    model = recipe.build(brief)
    if a.prisms_only or a.blend:
        out = Path(a.out)
        out.mkdir(parents=True, exist_ok=True)
        (out / "prisms.json").write_text(json.dumps(recipe.to_json(model.prisms)))
        print(f"{len(model.prisms)} prisms -> {out / 'prisms.json'}")
        if a.blend and not a.prisms_only:
            m = blend.save_model(out)
            print(f"{m['objects']} objects, {m['seconds']} s -> {m['blend']}, {m['glb']}")
        return
    res = None if a.res == "auto" else tuple(int(v) for v in a.res.split("x"))
    try:
        cams = cameras.plan(model, a.interior, a.exterior, res, (brief.get("site") or {}).get("streets"))
    except KeyError as e:
        ap.error(e.args[0])
    if not cams:
        ap.error("give --interior <room id> ... and/or --exterior")
    s = {"up": (0, 1), "down": (0, -1), "left": (-1, 0), "right": (1, 0)}.get(model.street_side or "down", (0, -1))
    kept = same_exteriors(Path(a.out), model, cams) if a.reuse_exteriors else {}
    todo = [c for c in cams if c["id"] not in kept]
    views = guide.render(model.prisms, todo, a.out, samples=a.samples, sun_from=s) if todo else []
    if kept:                                              # Blender wrote the views it made: put the kept ones back in their place
        made = {v["id"]: v for v in views}
        (Path(a.out) / "prisms.json").write_text(json.dumps(recipe.to_json(model.prisms)))
        (Path(a.out) / "cameras.json").write_text(json.dumps([made.get(c["id"]) or kept[c["id"]] for c in cams]))
    for v in views:
        print(f"{v['id']}: {v['seconds']} s -> {v['folder']}")
    for i in kept:
        print(f"{i}: kept (same camera, same model outside)")
    if any(c["kind"] == "exterior" for c in cams):       # what the exterior views of this folder now show
        (Path(a.out) / SHOWN).write_text(json.dumps(outside(model)))


SHOWN = "exterior_model.json"        # the model, but for the furniture, that the exterior views of a build folder show


def outside(model) -> list:
    return [p for p in json.loads(json.dumps(recipe.to_json(model.prisms))) if p.get("cls") != "furniture"]


def same_exteriors(out: Path, model, cams) -> dict:
    """The exterior views of the last build in `out` that would come out the same: id -> its cameras.json record.
    prisms.json is no witness (a --prisms-only run writes it without making any view): SHOWN is written with the views."""
    try:
        shown = json.loads((out / SHOWN).read_text())
        old_cams = {c["id"]: c for c in json.loads((out / "cameras.json").read_text())}
    except (OSError, ValueError):
        return {}
    if shown != outside(model):
        return {}
    kept = {}
    for c in json.loads(json.dumps(cams)):
        old = old_cams.get(c["id"])
        if c.get("kind") == "exterior" and old and all(old.get(k) == v for k, v in c.items()) and (out / "views" / c["id"] / "clay.png").is_file():
            kept[c["id"]] = old
    return kept


if __name__ == "__main__":
    main()
