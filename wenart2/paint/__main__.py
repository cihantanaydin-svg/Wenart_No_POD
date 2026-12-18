"""python -m wenart2.paint --guide <view dir> --prompt TEXT --control lines|depth --out render.png
[--init clay --strength S] [--control-scale C] [--seed N] [--pod out/pod.json]
python -m wenart2.paint --guide <view dir> --prompt TEXT --model klein|qwen|flux2dev --input clay|lines --out render.png
[--ref drawing.png ...] [--style-ref photo.jpg] [--steps N] [--guidance G] [--seed N]

--model zimage (the default): the control image comes from <guide>/lines.png or depth.png, the optional init from
<guide>/<init>.png (img2img; strength 0.7 unless given). --model klein (FLUX.2 klein 4B), qwen (Qwen-Image-Edit-2511)
and flux2dev (FLUX.2 dev, gated, comparison only) are edit models: the guide image is <guide>/clay.png or the line image
of <guide>/lines.png, with extra reference images (--ref, repeatable, for example the architect's elevation), an optional
style photo, and the prompt. The pipeline gets the images in this order: guide, the --ref images as given, style photo.
Z-Image takes no image reference: it ignores --ref (one line says so). --steps and --guidance default to the server's
per model (klein 4 / 1.0, qwen 40 / 4.0, flux2dev 28 / 4.0; qwen's guidance is its true_cfg_scale).
Prints the server's meta and, when the guide has lines.png, the geometry kept."""
import argparse
import json
from pathlib import Path

import numpy as np
from PIL import Image

from wenart2.paint.client import POD_JSON, PaintClient
from wenart2.paint.controls import make_control, size16
from wenart2.paint.kept import kept
from wenart2.paint.models import EDIT_MODELS


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="python -m wenart2.paint", description=__doc__.split("\n\n")[0])
    ap.add_argument("--guide", required=True, help="the view folder with lines.png / depth.png / <init>.png")
    ap.add_argument("--prompt", required=True)
    ap.add_argument("--model", choices=("zimage", *EDIT_MODELS), default="zimage")
    ap.add_argument("--control", choices=("lines", "depth"), help="zimage: the ControlNet image")
    ap.add_argument("--input", choices=("clay", "lines"), help="klein, qwen, flux2dev: the guide image")
    ap.add_argument("--ref", action="append", default=[], metavar="IMAGE",
                    help="klein, qwen, flux2dev: a reference image after the guide, before the style photo (repeatable)")
    ap.add_argument("--style-ref", help="klein, qwen, flux2dev: one style reference photo")
    ap.add_argument("--guidance", type=float, help="klein 1.0 (step-distilled), qwen 4.0 (true_cfg_scale), flux2dev 4.0")
    ap.add_argument("--out", required=True)
    ap.add_argument("--init", help="name of a guide image to start from (clay: <guide>/clay.png)")
    ap.add_argument("--strength", type=float)
    ap.add_argument("--control-scale", type=float, default=0.9)
    ap.add_argument("--steps", type=int, help="zimage 8, klein 4, qwen 40, flux2dev 28 unless given")
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--pod", default=str(POD_JSON))
    a = ap.parse_args(argv)

    guide = Path(a.guide)
    edit = a.model in EDIT_MODELS
    if edit and not a.input:
        ap.error(f"--model {a.model} needs --input clay|lines")
    if not edit and not a.control:
        ap.error("--model zimage needs --control lines|depth")
    if not edit and (a.input or a.style_ref or a.guidance is not None):
        ap.error(f"--input, --style-ref and --guidance are for --model {'|'.join(EDIT_MODELS)}")
    if edit and (a.control or a.init or a.strength is not None):
        ap.error("--control, --init and --strength are for --model zimage")
    if edit and a.input == "clay":
        path = guide / "clay.png"
        if not path.is_file():
            raise SystemExit(f"no {path}")
        clay = Image.open(path).convert("RGB")
        control = np.asarray(clay.resize(size16(*clay.size), Image.LANCZOS))
    else:
        control = make_control(guide, a.input if edit else a.control)
    h, w = control.shape[:2]
    init = None
    if a.init:
        path = guide / f"{a.init}.png"
        if not path.is_file():
            raise SystemExit(f"no {path}")
        init = np.asarray(Image.open(path).convert("RGB").resize((w, h), Image.LANCZOS))
    refs = None
    if a.ref and not edit:
        print(f"--ref ignored: model {a.model} takes no image reference")
    elif edit and (a.ref or a.style_ref):
        for name in [*a.ref, *([a.style_ref] if a.style_ref else [])]:
            if not Path(name).is_file():
                raise SystemExit(f"no {name}")
        refs = [np.asarray(Image.open(n).convert("RGB")) for n in [*a.ref, *([a.style_ref] if a.style_ref else [])]]
    strength = a.strength if a.strength is not None else (0.7 if init is not None else 1.0)
    client = PaintClient.from_pod_json(a.pod)
    client.wait_ready()
    render, meta = client.paint(control, a.prompt, model=a.model, init=init, strength=strength,
                                control_scale=a.control_scale, refs=refs, guidance=a.guidance, steps=a.steps,
                                seed=a.seed, width=w, height=h)
    Path(a.out).parent.mkdir(parents=True, exist_ok=True)
    Image.fromarray(render).save(a.out)
    print(f"{a.out} {w}x{h} {json.dumps(meta)}")
    if (guide / "lines.png").is_file():
        print(f"geometry kept {kept(guide / 'lines.png', a.out):.3f}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
