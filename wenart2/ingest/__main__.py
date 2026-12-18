"""python -m wenart2.ingest <file.dwg> --out <dir>      sheets, pictures and indexes
python -m wenart2.ingest crop <dir> <sheet> x0 y0 x1 y1 --out f.png      any region as a picture with ticks
python -m wenart2.ingest resheet <dir> <set.json>      the reader's sheets that are no ingest sheet, made from model space"""
import argparse
import sys
from pathlib import Path

from wenart2.ingest import resheet, run


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv and argv[0] == "crop":
        ap = argparse.ArgumentParser(prog="wenart2.ingest crop")
        ap.add_argument("dir")
        ap.add_argument("sheet")
        ap.add_argument("x0", type=float)
        ap.add_argument("y0", type=float)
        ap.add_argument("x1", type=float)
        ap.add_argument("y1", type=float)
        ap.add_argument("--out", required=True)
        a = ap.parse_args(argv[1:])
        v = run.crop(Path(a.dir), a.sheet, (a.x0, a.y0, a.x1, a.y1), Path(a.out))
        print(a.out, v.to_json())
        return 0
    if argv and argv[0] == "resheet":
        ap = argparse.ArgumentParser(prog="wenart2.ingest resheet")
        ap.add_argument("dir")
        ap.add_argument("set_json")
        ap.add_argument("--force", action="store_true", help="make them again even when index.json lists them")
        a = ap.parse_args(argv[1:])
        d = resheet.resheet(a.dir, a.set_json, force=a.force)
        print(f"{len(d)} derived sheets in {a.dir}: " + ", ".join(e["id"] for e in d))
        return 0
    ap = argparse.ArgumentParser(prog="wenart2.ingest", description=__doc__.split("\n")[0])
    ap.add_argument("file", help="a .dwg (or .dxf) file")
    ap.add_argument("--out", required=True, help="output folder")
    a = ap.parse_args(argv)
    idx = run.ingest(a.file, a.out)
    print(f"{len(idx['sheets'])} sheets in {idx['seconds']['total']} s -> {a.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
