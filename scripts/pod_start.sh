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
step "1/6 constraints from the image's torch"
python3 -m pip freeze 2>/dev/null | grep -iE '^(torch|torchvision|torchaudio|triton)==' > "$ROOT/constraints.txt" || true
if ! grep -qiE '^torch==' "$ROOT/constraints.txt"; then
  python3 -c 'import torch; print("torch==" + torch.__version__.split("+")[0])' >> "$ROOT/constraints.txt"
fi

# 2. The venv over the image's torch, with v1's pins (the list lives in wenart2/paint/models.py).
mapfile -t PINS < <(python3 -c 'from wenart2.paint.models import PIP_PINS; print("\n".join(PIP_PINS))')
STAMP=$VENV/.ok-$( { printf '%s\n' "${PINS[@]}"; cat "$ROOT/constraints.txt"; } | sha256sum | cut -c1-16)
if [ -f "$STAMP" ]; then
  step "2/6 venv $VENV already good"
else
  step "2/6 venv $VENV: pip install ${PINS[*]}"
  [ -x "$VENV/bin/python" ] || python3 -m venv --system-site-packages "$VENV"
  "$VENV/bin/python" -m pip install -q -c "$ROOT/constraints.txt" "${PINS[@]}"
  find "$VENV" -maxdepth 1 -name '.ok-*' -delete
  touch "$STAMP"
fi

# 3. The GPU and the libraries really work (a wheel without kernels for this GPU installs fine and fails only here).
step "3/6 GPU check"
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
step "4/6 models into $HF_HOME (about 40 GB the first time)"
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

# 5. FLUX.2 klein 4B (about 16 GB): the same venv, when the pinned diffusers has Flux2KleinPipeline (0.37.0 and later;
#    the pin is 0.40.0). Else no download, and a note that GET /ready shows under notes.klein.
step "5/6 FLUX.2 klein 4B: does the pinned diffusers have it"
export WENART2_KLEIN_NOTE=$ROOT/klein_note.txt
rm -f "$WENART2_KLEIN_NOTE"
KLEIN_OK=
if "$VENV/bin/python" -c 'from diffusers import Flux2KleinPipeline' 2>/dev/null; then
  KLEIN_OK=1
else
  echo "klein is off: the pinned diffusers has no Flux2KleinPipeline (needs 0.37.0 or later)" > "$WENART2_KLEIN_NOTE"
  step "klein: $(cat "$WENART2_KLEIN_NOTE")"
fi

# 6. The server: Z-Image loads in a thread, GET /ready says when. Offline from here on. Klein's snapshot is fetched in
#    the background once the server answers and Z-Image is loaded, so Z-Image is ready first (and online for that job).
if [ -n "$KLEIN_OK" ]; then
  step "klein download starts in the background once Z-Image is loaded"
  (
    HF_HUB_OFFLINE=0 "$VENV/bin/python" - <<'PY' || echo "[pod_start] klein download did not finish (see $WENART2_KLEIN_NOTE)"
import json, os, time, urllib.request
from pathlib import Path
from wenart2.hfcache import local_snapshot
from wenart2.paint import models as M
note = Path(os.environ["WENART2_KLEIN_NOTE"])
req = urllib.request.Request("http://127.0.0.1:8001/ready")
if os.environ.get("WENART2_PAINT_TOKEN"):
    req.add_header("Authorization", "Bearer " + os.environ["WENART2_PAINT_TOKEN"])
for _ in range(480):                                   # up to 2 hours
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            state = json.load(r)
        if state.get("loaded") or state.get("error"):
            break
    except OSError:
        pass
    time.sleep(15)
try:
    path = local_snapshot(M.KLEIN["repo"], M.KLEIN["revision"], M.KLEIN["allow_patterns"])
    assert (path / "model_index.json").is_file()
    print(f"[pod_start]   {M.KLEIN['repo']}@{M.KLEIN['revision'][:12]} ready")
except Exception as exc:  # noqa: BLE001
    note.write_text(f"klein download failed: {type(exc).__name__}: {exc}\n", encoding="utf-8")
    raise
PY
  ) &
fi
step "6/6 paint server on 127.0.0.1:8001 (GET /ready, POST /paint)"
cd "$REPO"
HF_HUB_OFFLINE=1 exec "$VENV/bin/python" -m wenart2.paint.server
