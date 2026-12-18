"""The sheets of Checkpoint 2, second round: per project one exterior sheet (elevation, the model over it, the drawn-lines
guide, the new front and corner renders, the round-1 render) and one interior sheet (plan with the camera, new, round 1).
usage: sheets2.py <exterior tag> <interior tag> [out dir]     e.g. sheets2.py zk qwords results/checkpoint2b"""
import json, subprocess, sys
from pathlib import Path
ROOT = Path("/home/user/Wenart_No_POD")
sys.path.insert(0, str(ROOT))
from wenart2.paint.fronts import fronts_facing, front_pictures   # noqa: E402
from wenart2.paint.prompts import make_model                     # noqa: E402

ext_tag, int_tag = sys.argv[1], sys.argv[2]
out = ROOT / (sys.argv[3] if len(sys.argv) > 3 else "results/checkpoint2b")
out.mkdir(parents=True, exist_ok=True)


# per project, where the round's interior pick does not apply: (tag, label, (extra label, extra tag) or None)
OTHER = {"real17": ("zwords", "round 2: as the plan draws it (no furniture drawn)", ("round 2: furnished from stock, not from the plan", "qwords")),
         "real15": ("zkwords", "round 2 (line render, polished; the Qwen picture was cut off)", None)}


def sheet(title, note, dest, panels, rows):
    cmd = [sys.executable, "-m", "wenart2.sheet", "--title", title, "--note", note, "--rows", str(rows), "--out", str(dest)]
    cmd += [f"{k}={v if v and Path(v).is_file() else ''}" for k, v in panels]
    r = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True)
    print(dest.name, "ok" if r.returncode == 0 else r.stderr[-300:])


for p in ["real06", "real17", "real15", "real13", "real10"]:
    b4, b3 = ROOT / f"out/{p}/build4", ROOT / f"out/{p}/build3"
    cams = {c["id"]: c for c in json.loads((b4 / "cameras.json").read_text())}
    brief = json.loads((ROOT / f"out/{p}/check/brief.json").read_text())
    check = json.loads((ROOT / f"out/{p}/check/check.json").read_text())
    centre = make_model(brief).footprint.centroid.coords[0]
    front = fronts_facing(brief, check, cams["ext_front"], centre)[:1]
    pic = front_pictures(ROOT / f"out/{p}/ingest", brief, front)
    sid = front[0]["sheet"] if front else ""
    sheet(f"{p}: exterior, round 2 ({ext_tag})", "the render is painted over the drawing's own elevation lines, seen through the camera", out / f"{p}_exterior.png", [
        ("the architect's street elevation", str(pic[0][1]) if pic else ""),
        ("3D model (orange) over the elevation (blue)", str(ROOT / f"out/{p}/inspect/{sid}_overlay.png")),
        ("guide: the elevation's lines through the camera", str(b4 / "views/ext_front/lines_drawn.png")),
        ("round 2: street front", str(b4 / f"views/ext_front/render_{ext_tag}.png")),
        ("round 2: street corner", str(b4 / f"views/ext_street_l/render_{ext_tag}.png")),
        ("round 1: street corner", str(b3 / "views/ext_street_l/render_klein_ref3.png")),
    ], 2)
    ints = [i for i, c in cams.items() if c["kind"] == "interior"]
    first = next((i for i in ints if (b3 / f"views/{i}/render_qwen.png").is_file()), ints[0] if ints else None)
    if first is None:
        continue
    other = next((i for i in ints if i != first and cams[i]["room"] == cams[first]["room"]), None)
    tag, label, extra = OTHER.get(p, (int_tag, "round 2", None))
    panels = [("the plan with the camera (red)", str(ROOT / f"out/{p}/rooms/{first}.png")),
              (label, str(b4 / f"views/{first}/render_{tag}.png")),
              ("round 1", str(b3 / f"views/{first}/render_qwen.png"))]
    if extra:
        panels.append((extra[0], str(b4 / f"views/{first}/render_{extra[1]}.png")))
    elif other and (b4 / f"views/{other}/render_{tag}.png").is_file():
        panels += [("the plan with the second camera", str(ROOT / f"out/{p}/rooms/{other}.png")),
                   ("round 2, second view", str(b4 / f"views/{other}/render_{tag}.png"))]
    sheet(f"{p}: interior {cams[first]['room']}, round 2 ({tag})", "furnished from the reader's words about what the plan draws in view", out / f"{p}_interior.png", panels, 2 if len(panels) > 3 else 1)
