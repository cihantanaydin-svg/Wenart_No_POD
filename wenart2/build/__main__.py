"""python -m wenart2.build <brief.json> --out <dir> [--interior <room id | storey name/room id> ...] [--exterior]"""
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
    ap.add_argument("--res", default="1536x1024")
    ap.add_argument("--samples", type=int, default=48)
    a = ap.parse_args(argv)
    brief = json.loads(Path(a.brief).read_text())
    model = recipe.build(brief)
    try:
        cams = cameras.plan(model, a.interior, a.exterior)
    except KeyError as e:
        ap.error(e.args[0])
    if not cams:
        ap.error("give --interior <room id> ... and/or --exterior")
    s = {"up": (0, 1), "down": (0, -1), "left": (-1, 0), "right": (1, 0)}.get(model.street_side or "down", (0, -1))
    w, h = (int(v) for v in a.res.split("x"))
    views = guide.render(model.prisms, cams, a.out, res=(w, h), samples=a.samples, sun_from=s)
    for v in views:
        print(f"{v['id']}: {v['seconds']} s -> {v['folder']}")


if __name__ == "__main__":
    main()
