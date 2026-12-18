"""Qwen-Image-Edit-2511 (20 B, Apache-2.0) as an edit model: diffusers ``QwenImageEditPlusPipeline`` (pinned snapshot in
models.py QWEN). ``image`` is a list of PIL images (the guide first, then style photos; the card says best with 1 to 3);
each is shrunk to about 1 megapixel inside the pipeline, the output has the asked height and width (multiples of 16).
The card calls it with 40 steps, ``true_cfg_scale`` 4.0, ``negative_prompt`` " ": that is the server's ``guidance``;
1.0 or less switches the negative prompt (and its second pass per step) off. docs/research.md has the sources."""
from wenart2.paint import models as M
from wenart2.paint.edit import EditBackend


class QwenBackend(EditBackend):
    name = "qwen"
    spec = M.QWEN

    def pipe_kwargs(self, steps: int, guidance: float) -> dict:
        kw = {"num_inference_steps": steps, "true_cfg_scale": guidance}
        if guidance > 1.0:
            kw["negative_prompt"] = " "
        return kw
