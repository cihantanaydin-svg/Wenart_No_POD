"""The big edit models of the bake-off behind the paint server: Qwen-Image-Edit-2511 and FLUX.2 [dev] (qwen.py, flux2dev.py).

Same use as klein.py: ``backend.load()`` once, then ``paint([guide] or [guide, style_photo, ...], prompt, ...)`` with uint8 RGB
arrays, the guide at the asked size (so its framing is kept), the photos as they are. torch and diffusers are imported
inside the methods, so this module imports on a CPU machine.

What differs from klein (they are 20 B and 32 B models, 58 and 113 GB on disk):
- a model whose files are not (completely) in the cache is *unavailable*: ``unavailable()`` says why (a gated repo
  without HF_TOKEN, a download still running, a GPU that is too small) and ``load()`` raises ``ModelUnavailable``;
- the weights are too big to wait in the CPU RAM next to the other models: ``park()`` drops the pipeline and
  ``unpark()`` loads it again from disk (the server calls ``load()`` again, ``drops_on_park``);
- below ``resident_min_gib`` of GPU memory the pipeline uses diffusers' model CPU offload.
"""
from __future__ import annotations

import gc
import json
import os
import time
from pathlib import Path

import numpy as np

from wenart2.hfcache import local_snapshot
from wenart2.paint import models as M
from wenart2.paint.zimage import ALLOC_CONF, _pil, to_uint8


class ModelUnavailable(RuntimeError):
    """The model cannot be served now; the text is for the person who called (starts with "not available")."""


def snapshot_complete(path: Path, index_folders=("transformer", "text_encoder")) -> bool:
    """True when the snapshot folder holds model_index.json, the VAE and every weight file named by the index files of
    ``index_folders``. The hub links a file into the snapshot only when it is complete, so a download in progress fails."""
    if not (path / "model_index.json").is_file() or not (path / "vae" / "diffusion_pytorch_model.safetensors").is_file():
        return False
    for folder in index_folders:
        indexes = list((path / folder).glob("*.safetensors.index.json"))
        if not indexes:
            return False
        try:
            shards = set(json.loads(indexes[0].read_text(encoding="utf-8"))["weight_map"].values())
        except (OSError, ValueError, KeyError):
            return False
        if not shards or not all((path / folder / s).is_file() for s in shards):
            return False
    return True


class EditBackend:
    name = ""
    spec: dict = {}
    drops_on_park = True

    def __init__(self, device: str = "cuda") -> None:
        os.environ.setdefault("PYTORCH_CUDA_ALLOC_CONF", ALLOC_CONF)
        self.device = device
        self.pipe = None
        self.offload = False
        self.load_seconds = None

    # -- what the subclass says
    def pipe_kwargs(self, steps: int, guidance: float) -> dict:
        raise NotImplementedError

    why = ""            # what the last look at the cache found missing (shown in GET /ready)

    def not_downloaded_reason(self) -> str:
        return "not available: not downloaded yet (the pod fetches it in the background)" + (f" [{self.why}]" if self.why else "")

    # -- availability
    def _snapshot_dir(self) -> Path | None:
        from huggingface_hub import snapshot_download
        try:
            # with the allow patterns: without them the hub calls a snapshot that holds only our files incomplete
            return Path(snapshot_download(self.spec["repo"], revision=self.spec["revision"],
                                          allow_patterns=self.spec["allow_patterns"], local_files_only=True))
        except Exception as exc:  # noqa: BLE001 - not cached
            self.why = f"{type(exc).__name__}: {str(exc)[:160]}"
            return None

    def downloaded(self) -> bool:
        """The pinned snapshot is in the HF cache and complete (no network)."""
        path = self._snapshot_dir()
        if path is None:
            return False
        if snapshot_complete(path):
            self.why = ""
            return True
        have = sorted(str(f.relative_to(path)) for f in path.rglob("*") if f.is_file() or f.is_symlink())
        self.why = f"incomplete snapshot {path.name[:8]}: {len(have)} files: " + ", ".join(have)[:700]
        return False

    def _gpu_gib(self) -> float | None:
        try:
            import torch
            if not torch.cuda.is_available():
                return None
            return torch.cuda.get_device_properties(0).total_memory / 2 ** 30
        except Exception:  # noqa: BLE001 - no torch: nothing to compare
            return None

    def unavailable(self) -> str | None:
        """Why this model cannot be loaded now, or None."""
        if not self.downloaded():
            return self.not_downloaded_reason()
        gib = self._gpu_gib()
        if gib is not None and gib < self.spec["min_gpu_gib"]:
            return (f"not available: needs a GPU with {self.spec['min_gpu_gib']:.0f} GiB or more "
                    f"(bf16 weights), this one has {gib:.0f}")
        return None

    # -- loading
    def load(self) -> None:
        reason = self.unavailable()
        if reason:
            raise ModelUnavailable(reason)
        import diffusers
        import torch
        t0 = time.time()
        try:
            cls = getattr(diffusers, self.spec["pipeline"])
        except (AttributeError, ImportError):
            raise ModelUnavailable(f"not available: diffusers {getattr(diffusers, '__version__', '?')} has no "
                                   f"{self.spec['pipeline']} (needs {self.spec['min_diffusers']} or later)") from None
        path = local_snapshot(self.spec["repo"], self.spec["revision"], self.spec["allow_patterns"])
        self.pipe = cls.from_pretrained(str(path), torch_dtype=torch.bfloat16)
        self.pipe.set_progress_bar_config(disable=True)
        self.offload = self._gpu_gib() < self.spec["resident_min_gib"]
        if self.offload:
            self.pipe.enable_model_cpu_offload()
        else:
            self.pipe.to(self.device)
        self.load_seconds = round(time.time() - t0, 1)

    def park(self) -> None:
        """Off the GPU and out of memory: the weights are too big to wait in the CPU RAM."""
        if self.pipe is not None and self.offload and hasattr(self.pipe, "remove_all_hooks"):
            self.pipe.remove_all_hooks()
        self.pipe = None
        gc.collect()
        try:
            import torch
            torch.cuda.empty_cache()
        except Exception:  # noqa: BLE001
            pass

    def unpark(self) -> None:
        if self.pipe is None:
            self.load()

    def gpu_info(self) -> dict:
        import torch
        if not torch.cuda.is_available():
            return {"gpu": None, "vram_gb": None}
        return {"gpu": torch.cuda.get_device_name(0),
                "vram_gb": round(torch.cuda.get_device_properties(0).total_memory / 2 ** 30, 1)}

    # -- painting
    def paint(self, images, prompt: str, *, steps: int | None = None, guidance: float | None = None, seed: int = 0,
              width: int, height: int) -> tuple[np.ndarray, dict]:
        """uint8 height x width x 3 and a meta dict. ``images`` are uint8 RGB arrays, the guide first."""
        import torch
        defaults = M.EDIT[self.name]
        steps = defaults["steps"] if steps is None else int(steps)
        guidance = defaults["guidance"] if guidance is None else float(guidance)
        if self.pipe is None:
            raise RuntimeError("load() was not called")
        if not 1 <= len(images) <= defaults["max_images"]:
            raise ValueError(f"1 to {defaults['max_images']} images, got {len(images)}")
        if width % 16 or height % 16 or width <= 0 or height <= 0:
            raise ValueError(f"width and height must be multiples of 16, got {width}x{height}")
        pils = [_pil(images[0], width, height)] + [_pil(a, a.shape[1], a.shape[0]) for a in images[1:]]
        g = torch.Generator("cpu").manual_seed(int(seed))
        t0 = time.time()
        out = self.pipe(image=pils, prompt=prompt, height=height, width=width, generator=g, output_type="np",
                        **self.pipe_kwargs(steps, guidance))
        torch.cuda.synchronize()
        result = to_uint8(out.images[0])
        if result.shape != (height, width, 3):
            raise RuntimeError(f"pipeline returned {result.shape}, expected {(height, width, 3)}")
        meta = {"backend": self.name, "images": len(images), "width": width, "height": height, "steps": steps,
                "guidance": guidance, "seed": int(seed), "offload": self.offload, "seconds": round(time.time() - t0, 3)}
        return result, meta
