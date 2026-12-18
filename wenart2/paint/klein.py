"""FLUX.2 [klein] 4B as an edit model on one CUDA device (diffusers ``Flux2KleinPipeline``, pinned snapshot in models.py).

torch and diffusers are imported inside the methods, so this module imports on a CPU machine.

``KleinBackend().load()`` once, then ``paint([guide] or [guide, style_photo], prompt, ...)``. What the official pages say
(docs/research.md): ``image`` takes a PIL image or a list of them; every input is shrunk to at most 1024 x 1024 pixels of
area (min side 64, aspect ratio at most 8); the checkpoint is step-wise distilled, so 4 steps, ``guidance_scale`` 1.0
(a larger value is ignored with a warning); height and width should be multiples of 16.

The pipeline lives on the GPU in bf16 (about 16 GB with the Qwen3 text encoder). On a card under ``RESIDENT_MIN_GIB`` it
uses diffusers' model CPU offload instead. ``park()`` / ``unpark()`` let the server share the GPU with Z-Image.
"""
from __future__ import annotations

import gc
import os
import time

import numpy as np

from wenart2.hfcache import local_snapshot
from wenart2.paint import models as M
from wenart2.paint.zimage import ALLOC_CONF, _pil, to_uint8

MAX_IMAGES = 4                     # the guide and up to three references; the pages show no limit, this is ours
RESIDENT_MIN_GIB = 24.0


class KleinBackend:
    def __init__(self, device: str = "cuda") -> None:
        os.environ.setdefault("PYTORCH_CUDA_ALLOC_CONF", ALLOC_CONF)
        self.device = device
        self.pipe = None
        self.offload = False
        self.load_seconds = None

    def downloaded(self) -> bool:
        """The pinned snapshot is in the HF cache (no network)."""
        from huggingface_hub import snapshot_download
        try:
            snapshot_download(M.KLEIN["repo"], revision=M.KLEIN["revision"], allow_patterns=M.KLEIN["allow_patterns"],
                              local_files_only=True)
        except Exception:  # noqa: BLE001 - not cached
            return False
        return True

    def load(self) -> None:
        import torch
        from diffusers import Flux2KleinPipeline
        t0 = time.time()
        path = local_snapshot(M.KLEIN["repo"], M.KLEIN["revision"], M.KLEIN["allow_patterns"])
        self.pipe = Flux2KleinPipeline.from_pretrained(str(path), torch_dtype=torch.bfloat16)
        self.pipe.set_progress_bar_config(disable=True)
        total_gib = torch.cuda.get_device_properties(0).total_memory / 2 ** 30
        self.offload = total_gib < RESIDENT_MIN_GIB
        if self.offload:
            self.pipe.enable_model_cpu_offload()
        else:
            self.pipe.to(self.device)
        self.load_seconds = round(time.time() - t0, 1)

    def park(self) -> None:
        """Off the GPU (the server loads or resumes the other model next)."""
        import torch
        if self.pipe is not None and not self.offload:
            self.pipe.to("cpu")
        gc.collect()
        torch.cuda.empty_cache()

    def unpark(self) -> None:
        if self.pipe is not None and not self.offload:
            self.pipe.to(self.device)

    def gpu_info(self) -> dict:
        import torch
        if not torch.cuda.is_available():
            return {"gpu": None, "vram_gb": None}
        return {"gpu": torch.cuda.get_device_name(0),
                "vram_gb": round(torch.cuda.get_device_properties(0).total_memory / 2 ** 30, 1)}

    def paint(self, images, prompt: str, *, steps: int = 4, guidance: float = 1.0, seed: int = 0,
              width: int, height: int) -> tuple[np.ndarray, dict]:
        """uint8 height x width x 3 and a meta dict. ``images`` are uint8 RGB arrays: the guide first (resized to the
        asked size, so its framing is kept), then an optional style photo (left as it is)."""
        import torch
        if self.pipe is None:
            raise RuntimeError("load() was not called")
        if not 1 <= len(images) <= MAX_IMAGES:
            raise ValueError(f"1 to {MAX_IMAGES} images, got {len(images)}")
        if width % 16 or height % 16 or width <= 0 or height <= 0:
            raise ValueError(f"width and height must be multiples of 16, got {width}x{height}")
        pils = [_pil(images[0], width, height)] + [_pil(a, a.shape[1], a.shape[0]) for a in images[1:]]
        g = torch.Generator("cpu").manual_seed(int(seed))
        t0 = time.time()
        out = self.pipe(image=pils, prompt=prompt, height=height, width=width, num_inference_steps=int(steps),
                        guidance_scale=float(guidance), generator=g, output_type="np")
        torch.cuda.synchronize()
        result = to_uint8(out.images[0])
        if result.shape != (height, width, 3):
            raise RuntimeError(f"pipeline returned {result.shape}, expected {(height, width, 3)}")
        meta = {"backend": "klein", "images": len(images), "width": width, "height": height, "steps": int(steps),
                "guidance": float(guidance), "seed": int(seed), "seconds": round(time.time() - t0, 3)}
        return result, meta
