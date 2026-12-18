#!/usr/bin/env bash
# Starts the paint server on a GPU pod. Run as root from the unpacked repo, on the image
# runpod/pytorch:1.4.0-cu1281-torch291-ubuntu2404 (torch 2.9.1 + CUDA 12.8 come from the image).
# Lifted from v1 scripts/pod_setup_polish.sh (venv pins, constraints, snapshot download).
# Idempotent: a second run only checks. One progress line per step. Needs WENART2_PAINT_TOKEN in the environment
# if the server should check a bearer token (the value is never printed). Ends in the server, in the foreground.
set -Eeuo pipefail
trap 'echo "[pod_start] ERROR at line $LINENO" >&2' ERR

REPO="$(cd "$(dirname "$0")/.." && pwd)"
ROOT=/opt/wenart2
VENV=$ROOT/venv
export HF_HOME=$ROOT/hf
export HF_XET_HIGH_PERFORMANCE=1
export PIP_DISABLE_PIP_VERSION_CHECK=1
export PYTHONPATH=$REPO${PYTHONPATH:+:$PYTHONPATH}
mkdir -p "$ROOT" "$HF_HOME"
step() { echo "[pod_start] $(date -u +%H:%M:%S) $*"; }

# 1. The image's torch must not be replaced: pin it (and torchvision, torchaudio, triton) as pip constraints.
step "1/5 constraints from the image's torch"
python3 -m pip freeze 2>/dev/null | grep -iE '^(torch|torchvision|torchaudio|triton)==' > "$ROOT/constraints.txt" || true
if ! grep -qiE '^torch==' "$ROOT/constraints.txt"; then
  python3 -c 'import torch; print("torch==" + torch.__version__.split("+")[0])' >> "$ROOT/constraints.txt"
fi

# 2. The venv over the image's torch, with v1's pins (the list lives in wenart2/paint/models.py).
mapfile -t PINS < <(python3 -c 'from wenart2.paint.models import PIP_PINS; print("\n".join(PIP_PINS))')
STAMP=$VENV/.ok-$( { printf '%s\n' "${PINS[@]}"; cat "$ROOT/constraints.txt"; } | sha256sum | cut -c1-16)
if [ -f "$STAMP" ]; then
  step "2/5 venv $VENV already good"
else
  step "2/5 venv $VENV: pip install ${PINS[*]}"
  [ -x "$VENV/bin/python" ] || python3 -m venv --system-site-packages "$VENV"
  "$VENV/bin/python" -m pip install -q -c "$ROOT/constraints.txt" "${PINS[@]}"
  find "$VENV" -maxdepth 1 -name '.ok-*' -delete
  touch "$STAMP"
fi

# 3. The GPU and the libraries really work (a wheel without kernels for this GPU installs fine and fails only here).
step "3/5 GPU check"
"$VENV/bin/python" - <<'PY'
import sys
import torch
if not torch.cuda.is_available():
    sys.exit("torch.cuda.is_available() is False: the paint needs a GPU")
cap, arch = torch.cuda.get_device_capability(0), torch.cuda.get_arch_list()
if cap[0] >= 12 and "sm_120" not in arch:
    sys.exit(f"Blackwell GPU {cap} but this torch has no sm_120 kernels: {arch}")
a = torch.full((256, 256), 0.5, device="cuda", dtype=torch.bfloat16)
if abs(float((a @ a).float()[0, 0]) - 64.0) > 0.5:
    sys.exit("bf16 matmul on the GPU gave a wrong result")
from diffusers import ZImageControlNetModel, ZImageControlNetPipeline  # noqa: F401
import diffusers, transformers
print(f"[pod_start]   {torch.cuda.get_device_name(0)}, torch {torch.__version__}, diffusers {diffusers.__version__}, "
      f"transformers {transformers.__version__}")
PY

# 4. The models by pinned revision (wenart2/paint/models.py) into HF_HOME. local_snapshot looks in the cache first.
step "4/5 models into $HF_HOME (about 40 GB the first time)"
HF_HUB_OFFLINE=0 "$VENV/bin/python" - <<'PY'
from wenart2.hfcache import local_snapshot
from wenart2.paint import models as M
base = local_snapshot(M.BASE["repo"], M.BASE["revision"], M.BASE["allow_patterns"])
cn = local_snapshot(M.CONTROLNET["repo"], M.CONTROLNET["revision"], list(M.CONTROLNET["files"]))
missing = [str(p) for p in [base / "model_index.json", *(cn / f for f in M.CONTROLNET["files"])] if not p.is_file()]
if missing:
    raise SystemExit(f"missing after the download: {missing}")
print(f"[pod_start]   {M.BASE['repo']}@{M.BASE['revision'][:12]} and {M.CONTROLNET['repo']}@{M.CONTROLNET['revision'][:12]} ready")
PY

# 5. The server: the models load in a thread, GET /ready says when. Offline from here on.
step "5/5 paint server on 127.0.0.1:8001 (GET /ready, POST /paint)"
cd "$REPO"
HF_HUB_OFFLINE=1 exec "$VENV/bin/python" -m wenart2.paint.server
