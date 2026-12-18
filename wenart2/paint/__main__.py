"""python -m wenart2.paint --guide <view dir> --prompt TEXT --control lines|depth --out render.png
[--init clay --strength S] [--control-scale C] [--seed N] [--pod out/pod.json]

Paints one view: the control image comes from <guide>/lines.png or depth.png, the optional init from <guide>/<init>.png
(img2img; strength 0.7 unless given). Prints the server's meta and, when the guide has lines.png, the geometry kept."""
import argparse
import json
from pathlib import Path

import numpy as np
from PIL import Image

from wenart2.paint.client import POD_JSON, PaintClient
from wenart2.paint.controls import make_control
from wenart2.paint.kept import kept


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="python -m wenart2.paint", description=__doc__.split("\n\n")[0])
    ap.add_argument("--guide", required=True, help="the view folder with lines.png / depth.png / <init>.png")
    ap.add_argument("--prompt", required=True)
    ap.add_argument("--control", choices=("lines", "depth"), required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--init", help="name of a guide image to start from (clay: <guide>/clay.png)")
    ap.add_argument("--strength", type=float)
    ap.add_argument("--control-scale", type=float, default=0.9)
    ap.add_argument("--steps", type=int, default=8)
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--pod", default=str(POD_JSON))
    a = ap.parse_args(argv)

    guide = Path(a.guide)
    control = make_control(guide, a.control)
    h, w = control.shape[:2]
    init = None
    if a.init:
        path = guide / f"{a.init}.png"
        if not path.is_file():
            raise SystemExit(f"no {path}")
        init = np.asarray(Image.open(path).convert("RGB").resize((w, h), Image.LANCZOS))
    strength = a.strength if a.strength is not None else (0.7 if init is not None else 1.0)
    client = PaintClient.from_pod_json(a.pod)
    client.wait_ready()
    render, meta = client.paint(control, a.prompt, init=init, strength=strength, control_scale=a.control_scale,
                                steps=a.steps, seed=a.seed, width=w, height=h)
    Path(a.out).parent.mkdir(parents=True, exist_ok=True)
    Image.fromarray(render).save(a.out)
    print(f"{a.out} {w}x{h} {json.dumps(meta)}")
    if (guide / "lines.png").is_file():
        print(f"geometry kept {kept(guide / 'lines.png', a.out):.3f}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
