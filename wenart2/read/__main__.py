"""python -m wenart2.read jobs <ingest dir> <read dir> [--packets <dir>] [--overlays <dir>] [--notes <file>] [--building <file>]   write the job files into <read dir>/jobs/
python -m wenart2.read status <read dir> [--packets <dir>]                 one line per job: output missing, or its counts
python -m wenart2.read lint <read dir> [--packets <dir>]                   problems of the outputs, per file"""
import argparse
import sys

from wenart2.read import check, jobs


def main(argv=None):
    ap = argparse.ArgumentParser(prog="wenart2.read", description=__doc__)
    sub = ap.add_subparsers(dest="cmd", required=True)
    j = sub.add_parser("jobs")
    j.add_argument("ingest")
    j.add_argument("read")
    j.add_argument("--packets")
    j.add_argument("--overlays", help="the folder `wenart2.check overlay` wrote: one complete_<sheet> job per overlay")
    j.add_argument("--notes", help="a markdown file with the client's own statements about the building")
    j.add_argument("--building", help="a JSON file {name, sheets, why}: the one building of the set this project reads")
    for name in ("status", "lint"):
        p = sub.add_parser(name)
        p.add_argument("read")
        p.add_argument("--packets")
    a = ap.parse_args(sys.argv[1:] if argv is None else argv)
    if a.cmd == "jobs":
        made = jobs.write_jobs(a.ingest, a.read, a.packets, a.notes, a.overlays, a.building)
        for m in made:
            print(f"{m['job']}: {m['file']}")
        print(f"{len(made)} jobs. A reader run needs one line: \"do the job in <file>\"")
        return 0
    if a.cmd == "status":
        lines = check.status(a.read, a.packets)
        print("\n".join(lines) if lines else "no jobs and no outputs found")
        return 0
    probs = check.lint(a.read, a.packets)
    print("\n".join(probs) if probs else "lint: no problems")
    return 1 if probs else 0


if __name__ == "__main__":
    raise SystemExit(main())
