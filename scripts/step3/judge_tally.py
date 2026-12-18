"""Tally the blind votes of the bake-off: per pair (3 of 4 wins), per model head to head, and acceptance per model and view."""
import json, glob, sys
from collections import defaultdict, Counter
from pathlib import Path
ROOT = Path("/home/user/Wenart_No_POD/out")
KEY = sys.argv[1] if len(sys.argv) > 1 else "judge3_key"      # the key folder under out/ (judge4_key for the second round)
key = json.loads((ROOT / KEY / "key.json").read_text())
votes = defaultdict(list)          # pair id -> [(winner tag or 'tie', {tag: accept})]
accept = defaultdict(list)         # (project, view, tag) -> [bool]
n = 0
for f in sorted(glob.glob(str(ROOT / KEY / "votes/*.txt"))):
    for line in Path(f).read_text().splitlines():
        if not line.strip():
            continue
        head = line.split("|")[0].split()
        folder, w, aa, ab = head[0], head[1], head[2] == "1", head[3] == "1"
        k = key[folder]; pid = folder.split("/")[0]
        votes[pid].append(k[w] if w in ("A", "B") else "tie")
        accept[(k["project"], k["view"], k["A"])].append(aa); accept[(k["project"], k["view"], k["B"])].append(ab)
        n += 1
print(n, "votes on", len(votes), "pairs")
h2h = defaultdict(Counter)
rows = []
for pid, vs in sorted(votes.items()):
    k = key[pid + "/x"]; a, b = sorted([k["A"], k["B"]])
    c = Counter(vs)
    win = a if c[a] >= 3 else b if c[b] >= 3 else "tie"
    h2h[(a, b, k["kind"])][win] += 1
    rows.append((k["project"], k["view"], a, b, dict(c), win, len(vs)))
print("\nhead to head (pairs won with 3 of 4 votes):")
for (a, b, kind), c in sorted(h2h.items()):
    print(f"  {kind:8s} {a:10s} vs {b:10s}: {a} {c[a]}, {b} {c[b]}, tie {c['tie']}")
print("\naccept votes per model (share of votes that accept):")
per = defaultdict(lambda: [0, 0]); views = defaultdict(dict)
for (p, v, t), xs in accept.items():
    kind = "ext" if v.startswith("ext_") else "int"
    per[(t, kind)][0] += sum(xs); per[(t, kind)][1] += len(xs)
    views[(t, kind)][(p, v)] = (sum(xs), len(xs))
for (t, kind), (y, m) in sorted(per.items()):
    acc_views = sum(1 for (y2, m2) in views[(t, kind)].values() if y2 * 4 >= m2 * 3)
    print(f"  {t:10s} {kind}: {y}/{m} accept votes; views accepted by 3 of 4 or more: {acc_views} of {len(views[(t, kind)])}  " +
          " ".join(f"{p}:{y2}/{m2}" for (p, v), (y2, m2) in sorted(views[(t, kind)].items())))
if "--rows" in sys.argv:
    for r in rows: print(r)
json.dump({"rows": rows, "accept": {f"{p}|{v}|{t}": xs for (p, v, t), xs in accept.items()}}, open(ROOT / KEY / "tally.json", "w"), indent=1)
