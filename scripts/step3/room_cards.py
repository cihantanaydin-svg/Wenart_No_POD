"""For every interior camera of a build: the plan around its room with the camera and its view wedge drawn in red.
usage: room_cards.py <project>   -> out/<p>/rooms/<view id>.png and rooms.json (one-off helper of the change round)"""
import json, math, sys
from pathlib import Path
import numpy as np
from PIL import Image, ImageDraw
sys.path.insert(0, "/home/user/Wenart_No_POD")
from wenart2.build import recipe
from wenart2.check.sheetfiles import sheet_files
from wenart2.render.cameras import fov

p = sys.argv[1]
build = sys.argv[2] if len(sys.argv) > 2 else "build3"
root = Path("/home/user/Wenart_No_POD/out") / p
brief = json.loads((root / "check/brief.json").read_text())
u = brief["unit_m"]
model = recipe.build(brief)
ox, oy = model.origin
st_by = {s["name"]: s for s in brief["storeys"]}
def plan_of(s):
    return st_by[s["like"]] if s.get("like") else s
anchors = [(s["level"], plan_of(s).get("anchor")) for s in brief["storeys"] if plan_of(s).get("anchor")]
ref = np.array(sorted(anchors, key=lambda x: x[0])[0][1]["at"], float) if anchors else np.zeros(2)
out = root / "rooms"; out.mkdir(exist_ok=True)
cards = []
for cam in json.loads((root / build / "cameras.json").read_text()):
    if cam["kind"] != "interior":
        continue
    st = plan_of(st_by[cam["storey"]])
    a = np.array((st.get("anchor") or {}).get("at", ref), float)
    shift = ref - a                                           # drawing units added to this storey's plan
    def to_draw(x, y):
        return (np.array([x + ox, y + oy]) / u) - shift
    room = next(r for r in st["rooms"] if r["id"] == cam["room"])
    ring = np.array(room["outline"], float)
    m = 1.5 / u
    x0, y0, x1, y1 = ring[:, 0].min() - m, ring[:, 1].min() - m, ring[:, 0].max() + m, ring[:, 1].max() + m
    S = 1100 / max(x1 - x0, y1 - y0)
    W, H = int((x1 - x0) * S) + 1, int((y1 - y0) * S) + 1
    img = Image.new("RGB", (W, H), "white"); d = ImageDraw.Draw(img)
    px = lambda q: ((q[0] - x0) * S, (y1 - q[1]) * S)
    f = sheet_files(root / "ingest", st["sheet"])
    z = np.load(f.segments, allow_pickle=True)
    seg = z["seg"]
    keep = (np.maximum(seg[:, 0], seg[:, 2]) >= x0) & (np.minimum(seg[:, 0], seg[:, 2]) <= x1) & (np.maximum(seg[:, 1], seg[:, 3]) >= y0) & (np.minimum(seg[:, 1], seg[:, 3]) <= y1)
    for s in seg[keep]:
        d.line([px(s[:2]), px(s[2:4])], fill=(70, 70, 70), width=1)
    d.line([px(q) for q in list(ring) + [ring[0]]], fill=(150, 60, 200), width=3)
    c = to_draw(*cam["position"][:2]); t = to_draw(*cam["target"][:2])
    v = (t - c) / (np.linalg.norm(t - c) or 1.0)
    fv = fov(cam["lens"], cam.get("aspect", 1.5)) if "lens" in cam else math.radians(70)
    half = (fv[0] if isinstance(fv, (tuple, list)) else fv) / 2
    L = 0.9 * max(x1 - x0, y1 - y0)
    for sgn in (-1, 1):
        ang = sgn * half
        w = np.array([v[0] * math.cos(ang) - v[1] * math.sin(ang), v[0] * math.sin(ang) + v[1] * math.cos(ang)])
        d.line([px(c), px(c + w * L)], fill=(230, 30, 30), width=3)
    r = 9; cx, cy = px(c); d.ellipse([cx - r, cy - r, cx + r, cy + r], fill=(230, 30, 30))
    d.line([px(c), px(c + v * (0.8 / u))], fill=(230, 30, 30), width=5)
    name = f"{cam['id']}.png".replace("Ç", "C")
    img.save(out / name)
    cards.append({"view": cam["id"], "storey": cam["storey"], "room": cam["room"], "room_name": room.get("name"), "sheet": st["sheet"], "card": str(out / name)})
(out / "rooms.json").write_text(json.dumps(cards, indent=1, ensure_ascii=False))
print(p, len(cards), "cards")
