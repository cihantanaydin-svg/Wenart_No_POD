"""Make blind judge folders for the bake-off: out/judge3/<pair>/<x|y>/{A,B,drawing}.png and out/judge3_key/key.json.
usage: judge_pack.py  (reads the build3 folders of the five projects)"""
import json, random, shutil, subprocess, sys
from pathlib import Path
from PIL import Image
ROOT = Path("/home/user/Wenart_No_POD")
ELEV = {"real13": "s11", "real10": "s08", "real06": "s03", "real17": "s18", "real15": "s05"}
PAIRS = [("zimage", "klein"), ("zimage", "qwen"), ("klein", "qwen")]
REFP = [("klein", "klein_ref3"), ("zimage", "klein_ref3")]
rng = random.Random(20261218)
key, made, todo = {}, [], []

def drawing_for(p, view, cam, brief, dest):
    if cam["kind"] == "exterior":
        Image.open(ROOT / f"out/{p}/ingest/{ELEV[p]}.png").convert("RGB").save(dest)
        return "the architect's street elevation"
    st = next(s for s in brief["storeys"] if s["name"] == cam["storey"])
    room = next(r for r in st["rooms"] if r["id"] == cam["room"])
    xs = [q[0] for q in room["outline"]]; ys = [q[1] for q in room["outline"]]
    m = 1.5 / brief["unit_m"]
    sheet = st["sheet"]
    ov = ROOT / f"out/{p}/overlay/{sheet}_overlay.png"
    r = subprocess.run([sys.executable, "-m", "wenart2.ingest", "crop", str(ROOT / f"out/{p}/ingest"), sheet,
                        str(min(xs) - m), str(min(ys) - m), str(max(xs) + m), str(max(ys) + m), "--out", str(dest)],
                       cwd=ROOT, capture_output=True, text=True)
    if r.returncode != 0 or not Path(dest).is_file():
        shutil.copy(ov, dest)
    return f"the plan around the room {room['name']!r}"

for p in ELEV:
    build = ROOT / f"out/{p}/build3"
    cams = {c["id"]: c for c in json.loads((build / "cameras.json").read_text())}
    brief = json.loads((ROOT / f"out/{p}/check/brief.json").read_text())
    ext = "ext_street_l" if "ext_street_l" in cams else None
    ints = [i for i, c in cams.items() if c["kind"] != "exterior"]
    chosen = [v for v in (ext, ints[0] if ints else None) if v]
    for view in chosen:
        vdir = build / "views" / view
        pairs = PAIRS + (REFP if cams[view]["kind"] == "exterior" else [])
        for a, b in pairs:
            fa, fb = vdir / f"render_{a}.png", vdir / f"render_{b}.png"
            if not (fa.is_file() and fb.is_file()):
                print("missing", p, view, a, b); continue
            todo.append((p, view, a, b, cams[view], brief, vdir))
rng.shuffle(todo)
for n, (p, view, a, b, cam, brief, vdir) in enumerate(todo, 1):
            pid = f"p{n:02d}"
            first = rng.choice([a, b]); second = b if first == a else a
            for order, (ta, tb) in (("x", (first, second)), ("y", (second, first))):
                d = ROOT / "out/judge3" / pid / order
                d.mkdir(parents=True, exist_ok=True)
                ia, ib = Image.open(vdir / f"render_{ta}.png").convert("RGB"), Image.open(vdir / f"render_{tb}.png").convert("RGB")
                size = min(ia.size, ib.size)                    # the same size for both: no tell
                ia.resize(size, Image.LANCZOS).save(d / "A.png"); ib.resize(size, Image.LANCZOS).save(d / "B.png")
                what = drawing_for(p, view, cam, brief, d / "drawing.png")
                key[f"{pid}/{order}"] = {"A": ta, "B": tb, "project": p, "view": view, "kind": cam["kind"], "drawing": what}
            made.append(pid)
kd = ROOT / "out/judge3_key"; kd.mkdir(parents=True, exist_ok=True)
(kd / "key.json").write_text(json.dumps(key, indent=1, ensure_ascii=False))
print(len(made), "pairs", len(key), "folders")
