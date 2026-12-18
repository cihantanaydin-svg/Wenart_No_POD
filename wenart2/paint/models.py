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
}
# diffusers' config of the ControlNet, vendored (see its SOURCE.md): from_single_file gets it as config=.
CONFIG_DIR = Path(__file__).parent / "configs" / "controlnet_union_2.1"

# pip pins of the pod venv (v1 scripts/pod_setup_polish.sh); torch itself comes from the image (torch 2.9.1).
PIP_PINS = ["diffusers==0.40.0", "transformers==5.18.0", "accelerate==1.15.0", "huggingface-hub==1.33.0",
            "safetensors>=0.8.0", "numpy>=2", "pillow"]
