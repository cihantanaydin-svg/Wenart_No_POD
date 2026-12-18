"""python -m wenart2.build <brief.json> --out <dir> [--interior <room id | storey name/room id> ...] [--exterior] [--prisms-only]"""
import argparse
import json
from pathlib import Path

from wenart2.build import recipe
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
    a = ap.parse_args(argv)
    brief = json.loads(Path(a.brief).read_text())
    model = recipe.build(brief)
    if a.prisms_only:
        out = Path(a.out)
        out.mkdir(parents=True, exist_ok=True)
        (out / "prisms.json").write_text(json.dumps(recipe.to_json(model.prisms)))
        print(f"{len(model.prisms)} prisms -> {out / 'prisms.json'}")
        return
    res = None if a.res == "auto" else tuple(int(v) for v in a.res.split("x"))
    try:
        cams = cameras.plan(model, a.interior, a.exterior, res, (brief.get("site") or {}).get("streets"))
    except KeyError as e:
        ap.error(e.args[0])
    if not cams:
        ap.error("give --interior <room id> ... and/or --exterior")
    s = {"up": (0, 1), "down": (0, -1), "left": (-1, 0), "right": (1, 0)}.get(model.street_side or "down", (0, -1))
    views = guide.render(model.prisms, cams, a.out, samples=a.samples, sun_from=s)
    for v in views:
        print(f"{v['id']}: {v['seconds']} s -> {v['folder']}")


if __name__ == "__main__":
    main()
