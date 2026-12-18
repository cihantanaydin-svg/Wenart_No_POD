"""python -m wenart2.paint --guide <view dir> --prompt TEXT --control lines|depth --out render.png
[--init clay --strength S] [--control-scale C] [--seed N] [--pod out/pod.json]
python -m wenart2.paint --guide <view dir> --prompt TEXT --model klein --input clay|lines --out render.png
[--style-ref photo.jpg] [--steps 4] [--guidance 1.0] [--seed N]

--model zimage (the default): the control image comes from <guide>/lines.png or depth.png, the optional init from
<guide>/<init>.png (img2img; strength 0.7 unless given). --model klein (FLUX.2 klein 4B, an edit model): the guide
image is <guide>/clay.png or the line image of <guide>/lines.png, with an optional style photo, and the prompt.
Prints the server's meta and, when the guide has lines.png, the geometry kept."""
import argparse
import json
from pathlib import Path

import numpy as np
from PIL import Image

from wenart2.paint.client import POD_JSON, PaintClient
from wenart2.paint.controls import make_control, size16
from wenart2.paint.kept import kept


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="python -m wenart2.paint", description=__doc__.split("\n\n")[0])
    ap.add_argument("--guide", required=True, help="the view folder with lines.png / depth.png / <init>.png")
    ap.add_argument("--prompt", required=True)
    ap.add_argument("--model", choices=("zimage", "klein"), default="zimage")
    ap.add_argument("--control", choices=("lines", "depth"), help="zimage: the ControlNet image")
    ap.add_argument("--input", choices=("clay", "lines"), help="klein: the guide image")
    ap.add_argument("--style-ref", help="klein: one style reference photo")
    ap.add_argument("--guidance", type=float, help="klein: 1.0 (it is step-distilled)")
    ap.add_argument("--out", required=True)
    ap.add_argument("--init", help="name of a guide image to start from (clay: <guide>/clay.png)")
    ap.add_argument("--strength", type=float)
    ap.add_argument("--control-scale", type=float, default=0.9)
    ap.add_argument("--steps", type=int, help="zimage 8, klein 4 unless given")
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--pod", default=str(POD_JSON))
    a = ap.parse_args(argv)

    guide = Path(a.guide)
    klein = a.model == "klein"
    if klein and not a.input:
        ap.error("--model klein needs --input clay|lines")
    if not klein and not a.control:
        ap.error("--model zimage needs --control lines|depth")
    if not klein and (a.input or a.style_ref or a.guidance is not None):
        ap.error("--input, --style-ref and --guidance are for --model klein")
    if klein and (a.control or a.init or a.strength is not None):
        ap.error("--control, --init and --strength are for --model zimage")
    if klein and a.input == "clay":
        path = guide / "clay.png"
        if not path.is_file():
            raise SystemExit(f"no {path}")
        clay = Image.open(path).convert("RGB")
        control = np.asarray(clay.resize(size16(*clay.size), Image.LANCZOS))
    else:
        control = make_control(guide, a.input if klein else a.control)
    h, w = control.shape[:2]
    init = None
    if a.init:
        path = guide / f"{a.init}.png"
        if not path.is_file():
            raise SystemExit(f"no {path}")
        init = np.asarray(Image.open(path).convert("RGB").resize((w, h), Image.LANCZOS))
    refs = None
    if a.style_ref:
        if not Path(a.style_ref).is_file():
            raise SystemExit(f"no {a.style_ref}")
        refs = [np.asarray(Image.open(a.style_ref).convert("RGB"))]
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
