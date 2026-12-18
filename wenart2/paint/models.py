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
# diffusers' config of the ControlNet, vendored (see its SOURCE.md): from_single_file gets it as config=.
CONFIG_DIR = Path(__file__).parent / "configs" / "controlnet_union_2.1"

# pip pins of the pod venv (v1 scripts/pod_setup_polish.sh); torch itself comes from the image (torch 2.9.1).
PIP_PINS = ["diffusers==0.40.0", "transformers==5.18.0", "accelerate==1.15.0", "huggingface-hub==1.33.0",
            "safetensors>=0.8.0", "numpy>=2", "pillow"]
