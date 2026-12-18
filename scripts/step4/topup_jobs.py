"""For a project read before the vertical prompt asked for them: the two small reader jobs that add the roof's top and eaves
levels, the railing kinds and the words about each front. usage: topup_jobs.py <project>   (then scripts/step3/merge_roof_rail.py)"""
import json, sys
from pathlib import Path
ROOT = Path("/home/user/Wenart_No_POD"); sys.path.insert(0, str(ROOT))
from wenart2.check.sheetfiles import sheet_files   # noqa: E402

p = sys.argv[1]
root = ROOT / "out" / p
brief = json.loads((root / "check/brief.json").read_text())
sides = {s["sheet"]: s["side"] for s in (brief.get("facade") or {}).get("sides") or []}
src = {"real15": root}                                           # the two job texts are taken from real15's, sheet lines replaced
t_roof = (ROOT / "out/real15/read/jobs/roof_rail.md").read_text()
t_det = (ROOT / "out/real15/read/jobs/facade_details.md").read_text()


def line(s, full):
    f = sheet_files(root / "ingest", s["id"], s.get("region"))
    what = f"elevation, side {sides[s['id']]}" if s["id"] in sides else s.get("role")
    if full:
        return (f"- sheet {s['id']} ({what}, zero_y {s.get('zero_y')}): picture {f.png}; texts {f.json}; zoom tiles in {f.tiles}/")
    return f"- sheet {s['id']} (side {sides[s['id']]}): picture {f.png}; zoom tiles in {f.tiles}/ (r0c0.png ...: read at least the ones that show the building)"


def swap(text, rows, extra=()):
    head, rest = text.split("## Inputs\n", 1)
    _, tail = rest.split("\n## What to write", 1)
    return (head + "## Inputs\n" + "\n".join(list(rows) + list(extra)) + "\n\n## What to write" + tail).replace("real15", p).replace("unit_m: 0.01", f"unit_m: {brief['unit_m']}")


vert = [s for s in brief["sheets"] if s.get("role") in ("section", "elevation")]
elev = [s for s in brief["sheets"] if s["id"] in sides]
keep = [x for x in t_roof.split("## Inputs\n", 1)[1].split("\n## What to write", 1)[0].splitlines() if x.startswith("- your vertical") or x.startswith("- unit_m")]
(root / "read/jobs/roof_rail.md").write_text(swap(t_roof, [line(s, True) for s in vert], keep))
(root / "read/jobs/facade_details.md").write_text(swap(t_det, [line(s, False) for s in elev]))
print(p, len(vert), "vertical sheets,", len(elev), "elevations")
