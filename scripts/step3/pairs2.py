"""The judge pairs of the second paint round: before (the kept render of round 1) against each new recipe, and the new
recipes against each other, for one street view and one interior per project.
usage: pairs2.py <out pairs.json>   (then judge_pack2.py <pairs.json> out/judge4)"""
import json, sys
from pathlib import Path
ROOT = Path("/home/user/Wenart_No_POD")
sys.path.insert(0, str(ROOT))
from wenart2.paint.fronts import fronts_facing, front_pictures   # noqa: E402
from wenart2.paint.prompts import make_model                     # noqa: E402

PROJECTS = ["real06", "real17", "real15", "real13", "real10"]
EXT = [("before:klein_ref3", "zdrawn"), ("before:klein_ref3", "kdrawn"), ("before:klein_ref3", "zk"), ("zdrawn", "zk"), ("zdrawn", "kdrawn")]
INT = [("before:qwen", "zwords"), ("before:qwen", "qwords"), ("zwords", "qwords"), ("zwords", "zkwords")]
pairs, missing = [], []


def picture(p, view, tag):
    if tag.startswith("before:"):
        return ROOT / f"out/{p}/build3/views/{view}/render_{tag.split(':')[1]}.png"
    return ROOT / f"out/{p}/build4/views/{view}/render_{tag}.png"


for p in PROJECTS:
    build = ROOT / f"out/{p}/build4"
    cams = {c["id"]: c for c in json.loads((build / "cameras.json").read_text())}
    brief = json.loads((ROOT / f"out/{p}/check/brief.json").read_text())
    check = json.loads((ROOT / f"out/{p}/check/check.json").read_text())
    centre = make_model(brief).footprint.centroid.coords[0]
    ext = "ext_street_l"
    ints = [i for i, c in cams.items() if c["kind"] == "interior" and (ROOT / f"out/{p}/build3/views/{i}/render_qwen.png").is_file()]
    for view, todo in ((ext, EXT), (ints[0] if ints else None, INT)):
        if view is None or view not in cams:
            missing.append((p, view)); continue
        cam = cams[view]
        if cam["kind"] == "exterior":
            drawings = [str(f) for _, f in front_pictures(ROOT / f"out/{p}/ingest", brief, fronts_facing(brief, check, cam, centre))]
            what = "the architect's elevations of the sides this camera sees (most frontal first)"
        else:
            drawings = [str(ROOT / f"out/{p}/rooms/{view}.png")]
            what = "the plan around the room; the red dot is the camera, the thick red stroke where it looks, the thin red lines the edges of its picture"
        for a, b in todo:
            fa, fb = picture(p, view, a), picture(p, view, b)
            if not (fa.is_file() and fb.is_file() and drawings and all(Path(d).is_file() for d in drawings)):
                missing.append((p, view, a, b)); continue
            pairs.append({"project": p, "view": view, "kind": cam["kind"], "a": {"tag": a, "file": str(fa)}, "b": {"tag": b, "file": str(fb)},
                          "drawings": drawings, "what": what})
Path(sys.argv[1]).write_text(json.dumps(pairs, indent=1, ensure_ascii=False))
print(len(pairs), "pairs;", "missing:", missing)
