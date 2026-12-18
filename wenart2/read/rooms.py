"""The reader's last pass (pass 6): what each interior camera sees.

choose_rooms(brief)        the rooms to build interior views for: "<storey>/<room id>", at most 4
write_cards(brief, build, ingest, out)   per interior camera of a build: the plan around its room with the camera
                           and its view wedge in red (out/<view id>.png) and out/rooms.json
write_job(brief_path, build, ingest, read, out)   the cards and the job file read/jobs/room_words.md; the reader
                           writes read/room_words.json (prompt_room.md). None when the build has no interior camera.
"""
from __future__ import annotations

import json
import math
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

from wenart2.build import recipe
from wenart2.check.sheetfiles import sheet_files
from wenart2.render.cameras import fov

HERE = Path(__file__).resolve().parent
MAX_ROOMS = 4
RED = (230, 30, 30)


def _area(room: dict, unit_m: float) -> float:
    p = np.array(room["outline"], float)
    x, y = p[:, 0], p[:, 1]
    return abs(float(np.dot(x, np.roll(y, -1)) - np.dot(y, np.roll(x, -1)))) / 2 * unit_m ** 2


SAME_AREA = 0.02      # two living rooms whose areas differ by less than this share are one flat type


def choose_rooms(brief: dict) -> list[str]:
    """The living rooms of the storeys that are no copy (`like`), the largest of each flat, one per flat type (equal areas
    are one type), the largest first, at most 4. A brief without a living room gives its largest room."""
    u = brief.get("unit_m") or 1.0
    rooms = [(_area(r, u), s["name"], r) for s in brief.get("storeys", []) if not s.get("like") for r in s.get("rooms", [])]
    pool = [x for x in rooms if x[2].get("type") == "living"] or sorted(rooms, key=lambda x: -x[0])[:1]
    best: dict = {}
    for a, storey, r in sorted(pool, key=lambda x: -x[0]):
        best.setdefault(r.get("flat") or (storey, r["id"]), (a, storey, r))
    level = {st["name"]: st.get("level", 0.0) for st in brief.get("storeys", [])}
    top = []                                   # one room per flat type: the same flat on another storey, or its mirror twin,
    for a, storey, r in sorted(best.values(), key=lambda x: (level.get(x[1], 0.0), str(x[2]["id"]))):   # has the same area:
        if not any(abs(a - b) <= SAME_AREA * b for b, _, _ in top):                                    # the lowest storey's, then the first id, stays
            top.append((a, storey, r))
    top.sort(key=lambda x: -x[0])
    return [f"{storey}/{r['id']}" for _, storey, r in top[:MAX_ROOMS]]


class Frame:
    """Where a storey's plan lies in the drawing: the model's metres back to drawing units (the way check.align stacked the plans)."""

    def __init__(self, brief: dict):
        self.brief = brief
        self.u = brief["unit_m"]
        self.model = recipe.build(brief)
        self.storeys = {s["name"]: s for s in brief["storeys"]}
        anchors = [(s["level"], self.plan_of(s).get("anchor")) for s in brief["storeys"] if self.plan_of(s).get("anchor")]
        self.ref = np.array(sorted(anchors, key=lambda x: x[0])[0][1]["at"], float) if anchors else np.zeros(2)

    def plan_of(self, s: dict) -> dict:
        return self.storeys[s["like"]] if s.get("like") else s

    def plan(self, cam: dict) -> dict:
        return self.plan_of(self.storeys[cam["storey"]])

    def to_draw(self, cam: dict, xy) -> np.ndarray:
        a = np.array((self.plan(cam).get("anchor") or {}).get("at", self.ref), float)
        ox, oy = self.model.origin
        return np.array([xy[0] + ox, xy[1] + oy]) / self.u - (self.ref - a)


def card(frame: Frame, cam: dict, ingest, out: Path) -> dict:
    """Draw one card to out/<view id>.png; the row says where the camera is in the drawing and in the picture."""
    st = frame.plan(cam)
    room = next(r for r in st["rooms"] if r["id"] == cam["room"])
    ring = np.array(room["outline"], float)
    m = 1.5 / frame.u
    x0, y0, x1, y1 = ring[:, 0].min() - m, ring[:, 1].min() - m, ring[:, 0].max() + m, ring[:, 1].max() + m
    scale = 1100 / max(x1 - x0, y1 - y0)
    img = Image.new("RGB", (int((x1 - x0) * scale) + 1, int((y1 - y0) * scale) + 1), "white")
    d = ImageDraw.Draw(img)

    def px(q):
        return ((q[0] - x0) * scale, (y1 - q[1]) * scale)

    f = sheet_files(ingest, st["sheet"])
    if f is not None and f.segments.is_file():
        seg = np.load(f.segments, allow_pickle=True)["seg"]
        keep = ((np.maximum(seg[:, 0], seg[:, 2]) >= x0) & (np.minimum(seg[:, 0], seg[:, 2]) <= x1)
                & (np.maximum(seg[:, 1], seg[:, 3]) >= y0) & (np.minimum(seg[:, 1], seg[:, 3]) <= y1))
        for s in seg[keep]:
            d.line([px(s[:2]), px(s[2:4])], fill=(70, 70, 70), width=1)
    d.line([px(q) for q in list(ring) + [ring[0]]], fill=(150, 60, 200), width=3)
    c, t = frame.to_draw(cam, cam["position"][:2]), frame.to_draw(cam, cam["target"][:2])
    v = (t - c) / (np.linalg.norm(t - c) or 1.0)
    half = fov(cam["lens"], cam.get("aspect", 1.5))[0] / 2 if "lens" in cam else math.radians(35)
    reach = 0.9 * max(x1 - x0, y1 - y0)
    for sign in (-1, 1):
        a = sign * half
        w = np.array([v[0] * math.cos(a) - v[1] * math.sin(a), v[0] * math.sin(a) + v[1] * math.cos(a)])
        d.line([px(c), px(c + w * reach)], fill=RED, width=3)
    cx, cy = px(c)
    d.ellipse([cx - 9, cy - 9, cx + 9, cy + 9], fill=RED)
    d.line([px(c), px(c + v * (0.8 / frame.u))], fill=RED, width=5)
    out.mkdir(parents=True, exist_ok=True)
    name = f"{cam['id']}.png".replace("Ç", "C")
    img.save(out / name)
    return {"view": cam["id"], "storey": cam["storey"], "room": cam["room"], "room_name": room.get("name"), "sheet": st["sheet"],
            "card": str(out / name), "camera_at": [float(c[0]), float(c[1])], "camera_px": [round(cx), round(cy)]}


def write_cards(brief: dict, build, ingest, out) -> list[dict]:
    out = Path(out)
    cams = [c for c in json.loads((Path(build) / "cameras.json").read_text(encoding="utf-8")) if c["kind"] == "interior"]
    frame = Frame(brief) if cams else None
    cards = [card(frame, c, ingest, out) for c in cams]
    out.mkdir(parents=True, exist_ok=True)
    (out / "rooms.json").write_text(json.dumps(cards, indent=1, ensure_ascii=False), encoding="utf-8")
    return cards


def _openings(brief: dict, row: dict) -> str:
    st = {s["name"]: s for s in brief["storeys"]}
    s = st[row["storey"]]
    s = st[s["like"]] if s.get("like") else s
    found = [f"{o['id']} {o['kind'].replace('_', ' ')} {o['width']:g} m wide" for o in s.get("openings", [])
             if row["room"] in o.get("rooms", []) and o.get("width")]
    return "; ".join(found) or "none"


def job_text(brief: dict, cards: list[dict], build, ingest, read) -> str:
    build, ingest, read = Path(build).resolve(), Path(ingest).resolve(), Path(read).resolve()
    out = read / "room_words.json"
    views = "\n".join(
        f"- view `{c['view']}`: room {c['room']} ({c['room_name']}), storey {c['storey']}, sheet {c['sheet']}\n"
        f"  - room card: {Path(c['card']).resolve()}\n"
        f"  - camera's grey picture: {build / 'views' / c['view'] / 'clay.png'}\n"
        f"  - openings of the room in the brief: {_openings(brief, c)}" for c in cards)
    tiles = "\n".join(f"- sheet {sid} tiles: {f.tiles}/ (texts {f.json})"
                      for sid in dict.fromkeys(c["sheet"] for c in cards) if (f := sheet_files(ingest, sid)) is not None)
    return (f"# Job room_words\n\nPass 6: what each interior camera sees, project {read.parent.name}.\n\n"
            "Do this one job, then stop. Do not read other files than the ones named here and write nothing else.\n\n"
            f"## Read first, in this order\n1. {HERE / 'prompt_common.md'}\n2. {HERE / 'prompt_room.md'}\n\n"
            f"## Views\n{views}\n\n## If a card is not clear enough\n{tiles or '- none'}\n\n## Output\n{out}\n")


def write_job(brief_path, build, ingest, read, out) -> Path | None:
    """The cards into `out` and the job file into <read>/jobs/room_words.md; None when the build has no interior camera."""
    brief = json.loads(Path(brief_path).read_text(encoding="utf-8"))
    cards = write_cards(brief, build, ingest, out)
    if not cards:
        return None
    job = Path(read) / "jobs" / "room_words.md"
    job.parent.mkdir(parents=True, exist_ok=True)
    job.write_text(job_text(brief, cards, build, ingest, read), encoding="utf-8")
    return job
