"""python -m wenart2.paint.views <build dir> --brief brief.json --style TEXT [--seeds 3] [--refine] [--model zimage|klein|qwen|flux2dev]
[--ref VIEW=IMAGE ...] [--check DIR --ingest DIR] [--lines NAME] [--only ID ...] [--dry-run] [--pod out/pod.json]

Paints every view of a build folder (cameras.json and views/<id>/lines.png): the prompt is made from the brief and the
camera (prompts.py), ``--seeds`` seeds are painted with the lines control (scale 1.0) and the one with the highest
geometry kept (kept.py) wins. With ``--refine`` the winner is upscaled 1.4 (sizes multiples of 16, long side at most
2160) and painted again from that image (strength 0.375, same lines control scaled up, control scale 0.8); the refined
render replaces the winner unless its kept is more than 0.02 lower. Writes views/<id>/render.png and render.json
(prompt, model, each seed's kept, the chosen seed, refined or not, seconds). ``--ref VIEW=IMAGE`` (repeatable; the edit models only) gives that view one reference image after the guide, for
example the architect's elevation; a view without a ``--ref`` gets none. ``--check DIR --ingest DIR`` (both, or neither): every exterior view gets
the sides it faces (fronts.py: check.json's plan sides, the camera) and the brief's words about them (``facade.sides[].details``)
in the prompt, and an edit model also gets the elevation sheet pictures of those fronts as reference images, after the
view's ``--ref`` images; Z-Image gets the words only. ``--lines NAME`` (default ``lines``) reads the control
picture from ``views/<id>/NAME.png`` (for example ``lines_drawn``, which also carries the drawing's own facade lines);
a view without that file uses lines.png and prints one line. The geometry kept is always measured against lines.png;
render.json's ``lines`` is the name used. ``--keep-seeds`` keeps every seed's final picture (refined by the same rule when
``--refine``) as render_<tag>_s<seed>.png and lists them in render_<tag>.json as ``candidates`` (seed, kept, refined, file);
render_<tag>.png stays the best by kept (``inspect pick-job`` then asks an inspector). ``--dry-run`` only prints the prompts and the reference files.
"""
from __future__ import annotations

import argparse
import inspect
import json
import time
from pathlib import Path

import numpy as np
from PIL import Image

from wenart2.paint.fronts import front_pictures, fronts_facing
from wenart2.paint.controls import lines_control, make_control, size16
from wenart2.paint.kept import kept
from wenart2.paint.models import EDIT_MODELS
from wenart2.paint.prompts import make_model, view_prompt

SEED_SCALE = 1.0
REFINE_UPSCALE = 1.4
REFINE_STRENGTH = 0.375
REFINE_SCALE = 0.8
REFINE_TOLERANCE = 0.02   # the refined render is kept unless its kept is more than this lower
MAX_SIDE = 2160
BLIND_MEAN = 4.0          # a clay picture darker than this on average (0 to 255) shows nothing


def paint(client, model: str, control, prompt: str, **kw):
    """The one place that calls ``PaintClient.paint``: ``model`` is passed only when the client takes it."""
    if "model" in inspect.signature(client.paint).parameters:
        kw["model"] = model
    return client.paint(control, prompt, **kw)


def refine_size(width: int, height: int) -> tuple[int, int]:
    """The size 1.4 times larger, each side a multiple of 16, the long side at most MAX_SIDE."""
    w, h = width * REFINE_UPSCALE, height * REFINE_UPSCALE
    f = min(1.0, MAX_SIDE / max(w, h))
    return min(MAX_SIDE, round(w * f / 16) * 16), min(MAX_SIDE, round(h * f / 16) * 16)


def upscale_lines(control: np.ndarray, size: tuple[int, int]) -> np.ndarray:
    import cv2
    g = cv2.resize(control, size, interpolation=cv2.INTER_LINEAR)
    return np.where(g > 96, 255, 0).astype(np.uint8)


def blind(guide: Path) -> bool:
    """The guide's clay picture is black all over: the camera stands inside a wall, a stair or the roof."""
    clay = guide / "clay.png"
    return clay.is_file() and float(np.asarray(Image.open(clay).convert("L")).mean()) < BLIND_MEAN


def lines_picture(guide: Path, name: str = "lines") -> tuple[np.ndarray, str]:
    """(the control picture, the name used): guide/<name>.png as a lines control, or lines.png when that file is missing."""
    if name != "lines" and (guide / f"{name}.png").is_file():
        import cv2
        arr = lines_control(guide / f"{name}.png")
        w, h = size16(arr.shape[1], arr.shape[0])
        return (arr if (w, h) == (arr.shape[1], arr.shape[0]) else cv2.resize(arr, (w, h), interpolation=cv2.INTER_AREA)), name
    if name != "lines":
        print(f"{guide.name}: no {name}.png, using lines.png")
    return make_control(guide, "lines"), "lines"


def paint_view(client, guide: Path, prompt: str, *, seeds: int = 3, refine: bool = False, model: str = "zimage",
               refs=None, guide_input: str = "lines", tag: str = "", lines_name: str = "lines", keep_seeds: bool = False) -> dict:
    """Paint one view folder; writes render.png and render.json there (render_<tag>.* with ``tag``) and returns the
    json. ``refs``: uint8 images after the guide (edit models; the client sends none for Z-Image). ``guide_input``
    "clay": an edit model gets the clay picture as its guide instead of the lines. ``lines_name``: the control
    picture is guide/<lines_name>.png when it exists (else lines.png); kept is still measured against lines.png.
    ``keep_seeds``: every seed is refined (with ``refine``) and written as render_<tag>_s<seed>.png; the json lists them in
    ``candidates`` (seed, kept, refined, file). render_<tag>.png is still the best seed by kept."""
    if refs:
        refs = {"refs": list(refs)}
    else:
        refs = {}
    t0 = time.time()
    lines = guide / "lines.png"
    control, used = lines_picture(guide, lines_name)
    h, w = control.shape[:2]
    from_clay = guide_input != "lines" and model in EDIT_MODELS          # clay, or an earlier render of this view
    if from_clay:
        name = "clay.png" if guide_input == "clay" else f"render_{guide_input.split(':', 1)[1]}.png"
        control = np.asarray(Image.open(guide / name).convert("RGB").resize((w, h), Image.LANCZOS))
    def refined_of(seed, img, k):
        """(image, refined, kept, refine info) of one seed: the refine pass is taken unless it keeps much less."""
        if not (refine and not from_clay):                # the refine pass scales the lines control up
            return img, False, k, None
        rw, rh = refine_size(w, h)
        init = np.asarray(Image.fromarray(img).resize((rw, rh), Image.LANCZOS))
        big, _ = paint(client, model, upscale_lines(control, (rw, rh)), prompt, init=init, strength=REFINE_STRENGTH,
                       control_scale=REFINE_SCALE, seed=seed, width=rw, height=rh, **refs)
        kr = kept(lines, big)
        info = {"size": [rw, rh], "kept": round(kr, 4)}
        return (big, True, kr, info) if kr >= k - REFINE_TOLERANCE else (img, False, k, info)

    best = None   # (kept, seed, image)
    runs, pics = [], {}
    for seed in range(seeds):
        img, _ = paint(client, model, control, prompt, control_scale=SEED_SCALE, seed=seed, width=w, height=h, **refs)
        k = kept(lines, img)
        runs.append({"seed": seed, "kept": round(k, 4)})
        pics[seed] = (img, k)
        if best is None or k > best[0]:
            best = (k, seed, img)
    k, seed, img = best
    out = {"prompt": prompt, "model": model, "guide": guide_input if model in EDIT_MODELS else "lines", "lines": used, "size": [w, h], "seeds": runs, "chosen_seed": seed, "kept": round(k, 4),
           "refined": False}
    name = f"render_{tag}" if tag else "render"
    if keep_seeds:
        out["candidates"] = []
        for s, (im, ks) in pics.items():
            im, did, ks, info = refined_of(s, im, ks)
            file = f"{name}_s{s}.png"
            Image.fromarray(np.asarray(im, dtype=np.uint8)).save(guide / file)
            out["candidates"].append({"seed": s, "kept": round(ks, 4), "refined": did, "file": file})
            if s == seed:
                img, out["refined"], out["kept"] = im, did, round(ks, 4)
                if info:
                    out["refine"] = info
    else:
        img, out["refined"], kr, info = refined_of(seed, img, k)
        if info:
            out["refine"] = info
        out["kept"] = round(kr, 4)
    Image.fromarray(np.asarray(img, dtype=np.uint8)).save(guide / f"{name}.png")
    out["seconds"] = round(time.time() - t0, 1)
    (guide / f"{name}.json").write_text(json.dumps(out, indent=1), encoding="utf-8")
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="python -m wenart2.paint.views", description=__doc__.split("\n\n")[0])
    ap.add_argument("build", help="the build folder with cameras.json and views/")
    ap.add_argument("--brief", required=True, help="brief.json")
    ap.add_argument("--style", required=True, help="the style line that goes into every prompt")
    ap.add_argument("--seeds", type=int, default=3)
    ap.add_argument("--refine", action="store_true")
    ap.add_argument("--keep-seeds", action="store_true", help="write every seed's picture as render_<tag>_s<seed>.png and list them "
                    "in render_<tag>.json (candidates), for an inspector to pick from")
    ap.add_argument("--model", default="zimage", choices=("zimage", *EDIT_MODELS),
                    help="the edit models take the lines image as their guide; --refine paints them again at the larger size")
    ap.add_argument("--ref", action="append", default=[], metavar="VIEW=IMAGE",
                    help="edit models: a reference image for that view only (repeatable)")
    ap.add_argument("--check", default=None, help="the check folder (check.json): exterior prompts name the fronts in view; needs --ingest")
    ap.add_argument("--ingest", default=None, help="the ingest folder: the elevation pictures of the fronts in view; needs --check")
    ap.add_argument("--words", default=None, metavar="FILE", help="the reader's words per interior view (read/room_words.json): "
                    "they take the place of the stock furniture in that view's prompt")
    ap.add_argument("--input", default="lines", help="edit models: the guide image: lines (default), clay, or render:<tag> "
                    "(views/<id>/render_<tag>.png, an earlier render of the same view that the edit model works over)")
    ap.add_argument("--lines", default="lines", metavar="NAME",
                    help="the control picture is views/<id>/NAME.png when it exists (e.g. lines_drawn), else lines.png")
    ap.add_argument("--tag", default="", help="write render_<tag>.png and .json, so several models can paint one build")
    ap.add_argument("--only", nargs="*", help="view ids; default every view")
    ap.add_argument("--dry-run", action="store_true", help="print the prompts and paint nothing")
    ap.add_argument("--pod", default=None, help="the pod file (default out/pod.json)")
    a = ap.parse_args(argv)
    if a.input not in ("lines", "clay") and not a.input.startswith("render:"):
        ap.error("--input is lines, clay or render:<tag>")
    if bool(a.check) != bool(a.ingest):
        ap.error("--check and --ingest go together")

    build = Path(a.build)
    brief = json.loads(Path(a.brief).read_text(encoding="utf-8"))
    cams = [c for c in json.loads((build / "cameras.json").read_text(encoding="utf-8")) if not a.only or c["id"] in a.only]
    refs = {}                                     # view id -> the files of its --ref
    for item in a.ref:
        vid, sep, name = item.partition("=")
        if not sep or vid not in {c["id"] for c in cams} or not Path(name).is_file():
            raise SystemExit(f"--ref {item}: needs VIEW=IMAGE with a view of this build and an existing image")
        refs.setdefault(vid, []).append(Path(name))
    if refs and a.model not in EDIT_MODELS:
        print(f"--ref ignored: model {a.model} takes no image reference")
        refs = {}
    model = make_model(brief)
    check = json.loads((Path(a.check) / "check.json").read_text(encoding="utf-8")) if a.check else None
    centre = model.footprint.centroid.coords[0] if check and model.footprint is not None else None
    said = (json.loads(Path(a.words).read_text(encoding="utf-8")).get("views") or {}) if a.words else {}
    todo = []
    for cam in cams:
        guide = build / "views" / cam["id"]
        if not (guide / "lines.png").is_file():
            print(f"{cam['id']}: no lines.png, skipped")
            continue
        if blind(guide):
            print(f"{cam['id']}: the camera sees nothing (it stands inside a solid), skipped")
            continue
        files = list(refs.get(cam["id"], []))
        if check is not None and cam.get("kind") == "exterior":
            fronts = fronts_facing(brief, check, cam, centre)
            if a.model in EDIT_MODELS:             # a front without a picture would shift the numbering of the others
                shown = front_pictures(a.ingest, brief, fronts)
                fronts, files = [f for f, _ in shown], files + [path for _, path in shown]
            todo.append((guide, view_prompt(brief, cam, a.style, model, fronts, images=a.model in EDIT_MODELS and bool(fronts)), files))
        else:
            mine = said.get(cam["id"]) or {}
            todo.append((guide, view_prompt(brief, cam, a.style, model, words=mine.get("words"), furnished=mine.get("furnished", True) is not False), files))
    if a.dry_run:
        for guide, prompt, files in todo:
            print(f"{guide.name}: {prompt}" + "".join(f"\n  ref: {f}" for f in files) + "\n")
        return 0
    from wenart2.paint.client import POD_JSON, PaintClient
    client = PaintClient.from_pod_json(a.pod or POD_JSON)
    client.wait_ready()
    for guide, prompt, files in todo:
        images = [np.asarray(Image.open(f).convert("RGB")) for f in files]
        r = paint_view(client, guide, prompt, seeds=a.seeds, refine=a.refine, model=a.model, refs=images or None,
                       guide_input=a.input, tag=a.tag, lines_name=a.lines, keep_seeds=a.keep_seeds)
        print(f"{guide.name}: kept {r['kept']:.3f} seed {r['chosen_seed']} refined {r['refined']} {r['seconds']} s")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
