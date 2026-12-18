"""python -m wenart2.inspect elevations <build dir> <check dir> <ingest dir> --out <dir>
Per elevation sheet: the sheet's linework, the built model seen from that side, both overlaid, and elevations.json."""
import argparse
import sys

from wenart2.inspect import elevation


def main(argv=None):
    ap = argparse.ArgumentParser(prog="python -m wenart2.inspect")
    sub = ap.add_subparsers(dest="cmd", required=True)
    e = sub.add_parser("elevations", help="the model against each elevation sheet")
    e.add_argument("build_dir")
    e.add_argument("check_dir")
    e.add_argument("ingest_dir")
    e.add_argument("--out", required=True)
    a = ap.parse_args(argv)
    res = elevation.run(a.build_dir, a.check_dir, a.ingest_dir, a.out)
    for sid, r in res["sheets"].items():
        o, s = r["openings"], r["silhouette"]
        print(f"{sid} {r['title_side']}/{r['plan_side']}: openings {o['n']} median {o['median_abs_m']} worst {o['worst_abs_m']} m; "
              f"covers drawing {s['model_covers_drawing']}, outside {s['model_outside_drawing']}"
              + ("" if s["measure_usable"] else f" (NOT USABLE: {s['note']})"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
