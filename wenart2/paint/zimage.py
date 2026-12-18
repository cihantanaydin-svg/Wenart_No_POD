"""Z-Image-Turbo + Fun ControlNet Union 2.1 on one CUDA device (lifted from v1 wenart/polish/zimage.py).

torch, transformers and diffusers are imported inside the methods, so this module imports on a CPU machine.

``ZImageBackend().load()`` once, then ``paint(control, prompt, ...)`` as often as needed.

Memory plan (v1's, kept; no CPU offload: it would move ~19 GB per call):

- The diffusion models stay resident on the GPU in bf16: ``ZImageTransformer2DModel`` (the repo's FP32 shards are cast
  per tensor while loading), the ControlNet (``from_single_file`` from the pinned snapshot with the vendored config),
  the VAE (tiling above 1.5 MP) and the scheduler. All come from the local folder of the pinned snapshot
  (``wenart2.hfcache.local_snapshot``): no hub lookups, so ``HF_HUB_OFFLINE=1`` works.
- The text encoder (Qwen3, ~8 GB bf16) is the difference to v1, which encoded all prompts up front and freed it. A
  server gets its prompts one by one, so the encoder stays loaded. It is loaded on the CPU. When the GPU still has
  ``ENCODER_ON_GPU_FREE_GIB`` free after the diffusion models are in, it moves to the GPU; on a 24 GB card it does not
  (transformer + ControlNet already take ~19 GB) and prompts are encoded on the CPU. Embeddings are kept on the CPU
  in a small LRU cache.
- ``PYTORCH_CUDA_ALLOC_CONF=expandable_segments:True`` (set before torch is imported unless the job set it). After a
  CUDA OOM one retry, outside the ``except`` block, so the failed call's tensors are released first.

The paint, with one control image (diffusers 0.40.0 has no pipeline that takes both ``strength`` and
``control_image``):

- ``init`` None: text to image held by the control image: all default sigmas, the pipeline makes its own noise.
- ``init`` given: v1's img2img path. ``tail = default_sigmas(steps)[t_start:]``; ``scheduler.set_timesteps(sigmas=tail)``
  shifts them (static shift 3); latents = ``sigma0 * noise + (1 - sigma0) * x0`` with ``x0`` the VAE mode of the init
  image and float32 noise from a CPU generator seeded with ``seed`` (the same noise on every GPU).
- ``pipe(prompt=None, prompt_embeds=[emb], control_image=..., controlnet_conditioning_scale=s, height=H, width=W,
  sigmas=tail, num_inference_steps=len(tail), latents=..., guidance_scale=0.0, generator=g)``. H and W are always
  passed: the pipeline defaults to 1024x1024 and would stretch the control image.
"""
from __future__ import annotations

import gc
import json
import os
import time
from collections import OrderedDict
from pathlib import Path

import numpy as np

from wenart2.hfcache import local_snapshot
from wenart2.paint import models as M
from wenart2.paint import schedule as S

VAE_TILING_MIN_PIXELS = 1_500_000
ENCODER_ON_GPU_FREE_GIB = 14.0       # encoder (~8 GB) plus room for the activations of a 1920x1088 paint
PROMPT_CACHE_SIZE = 16
ALLOC_CONF = "expandable_segments:True"


def to_uint8(image) -> np.ndarray:
    """Pipeline ``output_type="np"`` image (float 0..1, H x W x 3) -> uint8, rounded as diffusers' numpy_to_pil."""
    a = np.asarray(image, dtype=np.float32)
    return np.clip(np.rint(a * 255.0), 0, 255).astype(np.uint8)


def text_classes(base_dir: Path) -> tuple[str, str]:
    """transformers class names of the tokenizer and the text encoder from the snapshot's ``model_index.json``."""
    index = json.loads((Path(base_dir) / "model_index.json").read_text(encoding="utf-8"))
    tok, enc = index["tokenizer"], index["text_encoder"]
    if tok[0] != "transformers" or enc[0] != "transformers":
        raise ValueError(f"unexpected tokenizer/text encoder libraries in model_index.json: {tok}, {enc}")
    return tok[1], enc[1]


def _pil(arr, width: int, height: int):
    """uint8 H x W x 3 array -> PIL image of exactly ``width`` x ``height`` (resized only when it differs)."""
    from PIL import Image
    img = Image.fromarray(np.ascontiguousarray(np.asarray(arr, dtype=np.uint8)[:, :, :3]))
    return img if img.size == (width, height) else img.resize((width, height), Image.LANCZOS)


class ZImageBackend:
    def __init__(self, device: str = "cuda") -> None:
        os.environ.setdefault("PYTORCH_CUDA_ALLOC_CONF", ALLOC_CONF)
        self.device = device
        self.pipe = None
        self.encoder = None
        self.shell = None                    # ZImagePipeline with only the text encoder: encode_prompt() lives there
        self.encoder_device = "cpu"
        self.cache: OrderedDict[str, object] = OrderedDict()
        self.load_seconds = None
        self.oom_retries = 0

    # -- loading -----------------------------------------------------------

    def load(self) -> None:
        import torch
        import transformers
        from diffusers import (AutoencoderKL, FlowMatchEulerDiscreteScheduler, ZImageControlNetModel,
                               ZImageControlNetPipeline, ZImagePipeline, ZImageTransformer2DModel)
        t0 = time.time()
        base = local_snapshot(M.BASE["repo"], M.BASE["revision"], M.BASE["allow_patterns"])
        cn = local_snapshot(M.CONTROLNET["repo"], M.CONTROLNET["revision"], list(M.CONTROLNET["files"]))
        # Local folders only: AutoTokenizer(repo, subfolder=...) fails offline (see wenart2/hfcache.py).
        tok_cls, enc_cls = text_classes(base)
        tokenizer = getattr(transformers, tok_cls).from_pretrained(str(base / "tokenizer"))
        self.encoder = getattr(transformers, enc_cls).from_pretrained(str(base / "text_encoder"), dtype=torch.bfloat16)
        self.shell = ZImagePipeline(scheduler=None, vae=None, text_encoder=self.encoder, tokenizer=tokenizer,
                                    transformer=None)
        transformer = ZImageTransformer2DModel.from_pretrained(
            str(base), subfolder="transformer", dtype=torch.bfloat16, device_map=self.device)
        controlnet = ZImageControlNetModel.from_single_file(
            str(cn / M.CONTROLNET["files"][0]), config=str(M.CONFIG_DIR), dtype=torch.bfloat16).to(self.device)
        vae = AutoencoderKL.from_pretrained(str(base), subfolder="vae", dtype=torch.bfloat16).to(self.device)
        scheduler = FlowMatchEulerDiscreteScheduler.from_pretrained(str(base), subfolder="scheduler")
        self.pipe = ZImageControlNetPipeline(scheduler, vae, None, tokenizer, transformer, controlnet)
        self.pipe.set_progress_bar_config(disable=True)
        if torch.cuda.is_available():
            free_gib = torch.cuda.mem_get_info()[0] / 2 ** 30
            if free_gib >= ENCODER_ON_GPU_FREE_GIB:
                self.encoder.to(self.device)
                self.encoder_device = self.device
            torch.cuda.synchronize()
        self.load_seconds = round(time.time() - t0, 1)

    def downloaded(self) -> bool:
        """Both pinned snapshots are in the HF cache (no network)."""
        from huggingface_hub import snapshot_download
        try:
            for spec, patterns in ((M.BASE, M.BASE["allow_patterns"]), (M.CONTROLNET, list(M.CONTROLNET["files"]))):
                snapshot_download(spec["repo"], revision=spec["revision"], allow_patterns=patterns,
                                  local_files_only=True)
        except Exception:  # noqa: BLE001 - not cached
            return False
        return True

    def park(self) -> None:
        """Everything to the CPU (the server shares the GPU with klein): ~25 GB of CPU memory, back in seconds."""
        self.pipe.to("cpu")
        self.encoder.to("cpu")
        self.encoder_device = "cpu"
        self.free_cache()

    def unpark(self) -> None:
        import torch
        self.pipe.to(self.device)
        if torch.cuda.mem_get_info()[0] / 2 ** 30 >= ENCODER_ON_GPU_FREE_GIB:
            self.encoder.to(self.device)
            self.encoder_device = self.device

    def gpu_info(self) -> dict:
        import torch
        if not torch.cuda.is_available():
            return {"gpu": None, "vram_gb": None}
        return {"gpu": torch.cuda.get_device_name(0),
                "vram_gb": round(torch.cuda.get_device_properties(0).total_memory / 2 ** 30, 1)}

    def free_cache(self) -> None:
        import torch
        gc.collect()
        if torch.cuda.is_available():
            torch.cuda.empty_cache()

    # -- prompts -----------------------------------------------------------

    def _embedding(self, prompt: str):
        """CPU embedding of ``prompt`` from the LRU cache; encoded (on the encoder's device) when new."""
        import torch
        if prompt in self.cache:
            self.cache.move_to_end(prompt)
            return self.cache[prompt]
        with torch.no_grad():
            # encode_prompt rewrites the list it is given (chat template), so it gets a copy.
            embeds, _ = self.shell.encode_prompt(prompt=[prompt], device=self.encoder_device,
                                                 do_classifier_free_guidance=False)
        self.cache[prompt] = embeds[0].detach().to("cpu")
        while len(self.cache) > PROMPT_CACHE_SIZE:
            self.cache.popitem(last=False)
        return self.cache[prompt]

    # -- paint -------------------------------------------------------------

    def paint(self, control, prompt: str, *, init=None, strength: float = 1.0, control_scale: float = 0.9,
              steps: int = 8, seed: int = 0, width: int, height: int) -> tuple[np.ndarray, dict]:
        """uint8 height x width x 3 and a meta dict. ``control`` and ``init`` are uint8 RGB arrays (resized to the
        size if they differ). After a CUDA OOM, one retry."""
        import torch
        if self.pipe is None:
            raise RuntimeError("load() was not called")
        if width % 16 or height % 16 or width <= 0 or height <= 0:
            raise ValueError(f"width and height must be multiples of 16, got {width}x{height}")
        args = (control, prompt, init, strength, control_scale, steps, seed, width, height)
        try:
            return self._paint(*args)
        except torch.cuda.OutOfMemoryError:
            pass
        # The retry runs after the handler: the failed call's frames (latents, activations) are released first.
        self.oom_retries += 1
        self.free_cache()
        return self._paint(*args)

    def _paint(self, control, prompt, init, strength, control_scale, steps, seed, W, H) -> tuple[np.ndarray, dict]:
        import torch
        from diffusers.pipelines.z_image.pipeline_z_image_controlnet import retrieve_latents

        pipe = self.pipe
        dev = pipe._execution_device
        cached = prompt in self.cache
        emb = self._embedding(prompt)
        if W * H > VAE_TILING_MIN_PIXELS:
            pipe.vae.enable_tiling()
        else:
            pipe.vae.disable_tiling()
        g = torch.Generator("cpu").manual_seed(int(seed))
        tail = S.default_sigmas(int(steps)) if init is None else S.sigma_tail(int(steps), float(strength))
        pipe.scheduler.set_timesteps(sigmas=tail, device=dev)
        s0 = float(pipe.scheduler.sigmas[0])
        t0 = time.time()
        latents = None
        if init is not None:
            with torch.no_grad():
                x = pipe.image_processor.preprocess(_pil(init, W, H), height=H, width=W)
                x = x.to(device=dev, dtype=pipe.vae.dtype)
                x0 = retrieve_latents(pipe.vae.encode(x), sample_mode="argmax")
                x0 = (x0 - pipe.vae.config.shift_factor) * pipe.vae.config.scaling_factor
                noise = torch.randn(tuple(x0.shape), generator=g, dtype=torch.float32)
                latents = s0 * noise.to(dev) + (1.0 - s0) * x0.to(torch.float32)
        out = pipe(prompt=None, prompt_embeds=[emb.to(dev)], control_image=_pil(control, W, H),
                   controlnet_conditioning_scale=float(control_scale), height=H, width=W, sigmas=tail,
                   num_inference_steps=len(tail), latents=latents, guidance_scale=0.0, generator=g,
                   output_type="np")
        if torch.cuda.is_available():
            torch.cuda.synchronize()
        seconds = time.time() - t0
        result = to_uint8(out.images[0])
        if result.shape != (H, W, 3):
            raise RuntimeError(f"pipeline returned {result.shape}, expected {(H, W, 3)}")
        meta = {"pipeline": "controlnet", "mode": "txt2img" if init is None else "img2img", "width": W, "height": H,
                "steps": int(steps), "forwards": len(tail), "strength": 1.0 if init is None else float(strength),
                "control_scale": float(control_scale), "seed": int(seed), "sigma0": round(s0, 6),
                "sigma0_numpy": round(S.sigma0(tail, float(pipe.scheduler.config.shift)), 6),
                "seconds": round(seconds, 3), "prompt_cached": cached, "oom_retries": self.oom_retries}
        return result, meta
