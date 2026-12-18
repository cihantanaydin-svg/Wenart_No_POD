"""Print one paint command per exterior view: the elevations the camera faces as references, and the reader's words about them in the prompt.
usage: ref3_cmds.py <project> <model> <tag> [view ...]"""
import json, shlex, sys
from pathlib import Path
p, model, tag = sys.argv[1:4]
only = sys.argv[4:]
root = Path("/home/user/Wenart_No_POD/out") / p
cams = json.loads((root / "build3/cameras.json").read_text())
sides = json.loads((root / "check/check.json").read_text())["facade"]["sides"]
det = {s["sheet"]: s["details"] for s in json.loads((root / "read/facade_details.json").read_text())["sides"]}
N = {"up": (0, 1), "down": (0, -1), "left": (-1, 0), "right": (1, 0)}
EXT = "late afternoon sun, a quiet street, photographed with a full-frame camera"
for c in cams:
    if c["kind"] != "exterior" or (only and c["id"] not in only):
        continue
    vx, vy = c["position"][0] - c["target"][0], c["position"][1] - c["target"][1]
    L = (vx * vx + vy * vy) ** 0.5 or 1.0
    seen = sorted(((N[s["plan_side"]][0] * vx + N[s["plan_side"]][1] * vy) / L, sheet) for sheet, s in sides.items() if s.get("plan_side") in N)
    seen = [sheet for d, sheet in reversed(seen) if d > 0.25][:2]
    refs = [f"--ref {c['id']}={root / 'ingest' / (s + '.png')}" for s in seen if (root / "ingest" / (s + ".png")).is_file()]
    words = " ".join(f"Front {i + 1}: {det[s].rstrip('.')}." for i, s in enumerate(seen) if det.get(s))
    style = (f"{EXT}. The other images are the architect's elevations of the fronts in view: keep the building of the first image "
             f"exactly (shape, openings, camera) and give its facades what they show. {words}")
    print(f"python3 -m wenart2.paint.views out/{p}/build3 --brief out/{p}/check/brief.json --style {shlex.quote(style)} --tag {tag} "
          f"--only {c['id']} --model {model} --input clay --seeds 1 {' '.join(refs)}")
