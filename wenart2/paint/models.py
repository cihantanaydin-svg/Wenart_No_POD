"""Model ids and pinned revisions of the paint (lifted from v1 wenart/polish/polish.yaml). Plain data: scripts/pod_start.sh
reads it with the pod's python, so it must not import anything."""
from pathlib import Path

BASE = {
    "repo": "Tongyi-MAI/Z-Image-Turbo",                       # Apache-2.0, 32.85 GB
    "revision": "f332072aa78be7aecdf3ee76d5c247082da564a6",
    "allow_patterns": ["model_index.json", "scheduler/*", "text_encoder/*", "tokenizer/*", "transformer/*", "vae/*"],
}
CONTROLNET = {
    "repo": "alibaba-pai/Z-Image-Turbo-Fun-Controlnet-Union-2.1",   # Apache-2.0, 6.71 GB
    "revision": "5155fc56d17821007d6f62ac192c09e0f0e72016",
    "files": ["Z-Image-Turbo-Fun-Controlnet-Union-2.1-2602-8steps.safetensors"],
}
# FLUX.2 [klein] 4B: Apache-2.0, an edit model (guide image + optional style photo + prompt). Checked on
# 2026-12-18 against the official repo (docs/research.md). The repo also holds a 7.75 GB single-file copy of the
# transformer (flux-2-klein-4b.safetensors) that diffusers does not read: it is left out. About 16 GB downloaded.
KLEIN = {
    "repo": "black-forest-labs/FLUX.2-klein-4B",
    "revision": "e7b7dc27f91deacad38e78976d1f2b499d76a294",
    "allow_patterns": ["model_index.json", "scheduler/*", "text_encoder/*", "tokenizer/*", "transformer/*", "vae/*"],
    "min_diffusers": "0.37.0",     # Flux2KleinPipeline is in the v0.37.0 tag, not in v0.36.0; the pod pins 0.40.0
    "download_gb": 16,
}
# Qwen-Image-Edit-2511 (20B, Apache-2.0): an edit model like klein, for the bake-off. Checked on 2026-12-18 (docs/research.md).
# Download 57.7 GB (bf16: transformer 40.9, Qwen2.5-VL text encoder 16.6, VAE 0.25). Pipeline QwenImageEditPlusPipeline:
# in diffusers 0.36.0 and later (not in 0.35.x); the pod pin 0.40.0 has it.
QWEN = {
    "repo": "Qwen/Qwen-Image-Edit-2511",
    "revision": "6f3ccc0b56e431dc6a0c2b2039706d7d26f22cb9",
    "allow_patterns": ["model_index.json", "scheduler/*", "text_encoder/*", "tokenizer/*", "processor/*",
                       "transformer/*", "vae/*"],
    "pipeline": "QwenImageEditPlusPipeline",
    "download_gb": 58,
    "min_diffusers": "0.36.0",
    "gated": False,
    "resident_min_gib": 64.0,      # bf16 weights 57.7 GB: on a smaller card the model CPU offload is used
    "min_gpu_gib": 44.0,           # the transformer alone is 40.9 GB (38 GiB): a 40 GB card cannot run it
}
# FLUX.2 [dev] (32B, FLUX Non-Commercial licence: for the comparison only, never for a client's render). Gated on
# Hugging Face: it loads only from a cached copy, and the pod downloads it only when it has HF_TOKEN. The repo also holds
# the transformer again as one 64.5 GB file (flux2-dev.safetensors) and ae.safetensors: both left out. Download 112.8 GB
# (transformer 64.45, Mistral3 text encoder 48.02, VAE 0.34). In bf16 even an 80 GB card needs the model CPU offload.
FLUX2_DEV = {
    "repo": "black-forest-labs/FLUX.2-dev",
    "revision": "e8af80c9dd820ab07ee4171d024f03e5c4b3024b",
    "allow_patterns": ["model_index.json", "scheduler/*", "text_encoder/*", "tokenizer/*", "transformer/*", "vae/*"],
    "pipeline": "Flux2Pipeline",
    "download_gb": 113,
    "min_diffusers": "0.36.0",
    "gated": True,
    "resident_min_gib": 1e9,       # never resident
    "min_gpu_gib": 70.0,           # the bf16 transformer alone is 64.45 GB; 48 GB cards would need a 4-bit copy
}
# The edit models behind one request shape (guide image + optional style photos + prompt). ``steps`` and ``guidance``
# are the defaults of the server; ``guidance`` is klein's and FLUX.2 dev's guidance_scale and Qwen's true_cfg_scale
# (Qwen: 1.0 or less switches the negative prompt, and its second pass, off). ``max_images``: the guide and the photos.
EDIT_MODELS = ("klein", "qwen", "flux2dev")
EDIT = {
    "klein": {"steps": 4, "guidance": 1.0, "max_images": 4},
    "qwen": {"steps": 40, "guidance": 4.0, "max_images": 3},       # card: 40 steps, true_cfg_scale 4.0; best with 1 to 3 images
    "flux2dev": {"steps": 28, "guidance": 4.0, "max_images": 4},   # blog: 50 steps, 28 "a good trade-off", guidance 4
}
# diffusers' config of the ControlNet, vendored (see its SOURCE.md): from_single_file gets it as config=.
CONFIG_DIR = Path(__file__).parent / "configs" / "controlnet_union_2.1"

# pip pins of the pod venv (v1 scripts/pod_setup_polish.sh); torch itself comes from the image (torch 2.9.1).
PIP_PINS = ["diffusers==0.40.0", "transformers==5.18.0", "accelerate==1.15.0", "huggingface-hub==1.33.0",
            "safetensors>=0.8.0", "numpy>=2", "pillow"]
