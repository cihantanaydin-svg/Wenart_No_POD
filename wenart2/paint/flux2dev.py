"""FLUX.2 [dev] (32 B, FLUX Non-Commercial licence: for the bake-off only) as an edit model: diffusers ``Flux2Pipeline``
(pinned snapshot in models.py FLUX2_DEV). ``image`` is a list of PIL images (the guide first; the blog allows up to 10),
each shrunk to at most 1024 x 1024 pixels of area; the output has the asked height and width. ``guidance_scale`` is the
server's ``guidance`` (4.0; the card's examples use 4 and 2.5), 28 steps ("a good trade-off" against the 50 of the examples).
The repo is gated: it is served only from a cached copy (the pod downloads it only with HF_TOKEN). In bf16 the
transformer alone is 64.45 GB, so it needs an 80 GB card with the model CPU offload."""
import os

from wenart2.paint import models as M
from wenart2.paint.edit import EditBackend


class Flux2DevBackend(EditBackend):
    name = "flux2dev"
    spec = M.FLUX2_DEV

    def not_downloaded_reason(self) -> str:
        if not os.environ.get("HF_TOKEN"):
            return "not available: gated, needs HF_TOKEN or a cached copy"
        return "not available: not downloaded yet (the pod fetches it in the background with HF_TOKEN)"

    def pipe_kwargs(self, steps: int, guidance: float) -> dict:
        return {"num_inference_steps": steps, "guidance_scale": guidance}
