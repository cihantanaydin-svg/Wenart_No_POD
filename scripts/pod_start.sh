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
# The model files (Z-Image 40 GB, klein 16, Qwen 58, FLUX.2 dev 113) do not fit the pod's 80 GB disk and are worth keeping
# between pods: the Hugging Face cache lives on the network volume under /workspace/v2/ (never anywhere else on the
# volume). Without a volume (a test box) it falls back to the container disk. The venv and the notes stay on the disk.
if [ -d /workspace ] && [ -w /workspace ]; then export HF_HOME=/workspace/v2/hf; else export HF_HOME=$ROOT/hf; fi
# The volume is shared with v1 and is the user's: v2 never fills it. KEEP_FREE_GB stay free after every download; when
# even Z-Image (40 GB) does not fit under that rule, the cache goes back to the container disk.
export WENART2_KEEP_FREE_GB=60
if [ "$HF_HOME" = /workspace/v2/hf ]; then
  mkdir -p "$HF_HOME"
  FREE_GB=$(df -BG --output=avail "$HF_HOME" | tail -1 | tr -dc '0-9')
  HAVE_GB=$(du -s -BG "$HF_HOME" 2>/dev/null | cut -f1 | tr -dc '0-9')
  echo "[pod_start] volume: ${FREE_GB} GB free, ${HAVE_GB:-0} GB already in $HF_HOME"
  if [ "${HAVE_GB:-0}" -lt 30 ] && [ "$FREE_GB" -lt $((40 + WENART2_KEEP_FREE_GB)) ]; then
    echo "[pod_start] not enough room on the volume for Z-Image: the cache stays on the container disk"
    export HF_HOME=$ROOT/hf
  fi
fi
# RunPod leaves the literal template when the secret does not exist: that is no token.
case "${HF_TOKEN:-}" in ""|"{{"*) unset HF_TOKEN ;; esac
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
step "4/6 Z-Image and its ControlNet into $HF_HOME (about 40 GB the first time)"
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

# 5. The edit models (klein 4B about 16 GB, Qwen-Image-Edit-2511 58 GB, FLUX.2 dev 113 GB): the same venv, each only when the
#    pinned diffusers has its pipeline class (versions in wenart2/paint/models.py). Else no download, and a note that
#    GET /ready shows under notes.<model>. FLUX.2 dev is gated: it is downloaded only when HF_TOKEN is set (a cached
#    copy is used without it; otherwise the server answers "not available: gated, needs HF_TOKEN or a cached copy").
step "5/6 edit models: which pipelines does the pinned diffusers have"
export WENART2_KLEIN_NOTE=$ROOT/klein_note.txt WENART2_QWEN_NOTE=$ROOT/qwen_note.txt WENART2_FLUX2DEV_NOTE=$ROOT/flux2dev_note.txt
rm -f "$WENART2_KLEIN_NOTE" "$WENART2_QWEN_NOTE" "$WENART2_FLUX2DEV_NOTE"
JOBS=
for spec in klein:Flux2KleinPipeline:0.37.0 qwen:QwenImageEditPlusPipeline:0.36.0 flux2dev:Flux2Pipeline:0.36.0; do
  IFS=: read -r name cls minv <<< "$spec"
  if "$VENV/bin/python" -c "from diffusers import $cls" 2>/dev/null; then
    JOBS="$JOBS $name"
  else
    echo "$name is off: the pinned diffusers has no $cls (needs $minv or later)" > "$ROOT/${name}_note.txt"
    step "$name: $(cat "$ROOT/${name}_note.txt")"
  fi
done
if [ -z "${HF_TOKEN:-}" ]; then step "no HF_TOKEN: FLUX.2 dev is not downloaded (a cached copy would still be used)"; fi
export WENART2_JOBS="${JOBS# }"

# 6. The server: Z-Image loads in a thread, GET /ready says when. Offline from here on. The edit models' snapshots are
#    fetched one after the other in the background once the server answers and Z-Image is loaded, so Z-Image is ready
#    first (this job is the only one online). Each model has a note ("downloading in the background") until its files are
#    complete; a failed download leaves its error in the note and the next model goes on. The token is never printed.
if [ -n "$WENART2_JOBS" ]; then
  step "downloads of: $WENART2_JOBS start in the background once Z-Image is loaded"
  (
    HF_HUB_OFFLINE=0 "$VENV/bin/python" - <<'PY' || echo "[pod_start] a model download did not finish (see the notes in GET /ready)"
import json, os, time, urllib.request
from pathlib import Path
from huggingface_hub import snapshot_download
from wenart2.paint import models as M
from wenart2.paint.edit import snapshot_complete
SPEC = {"klein": M.KLEIN, "qwen": M.QWEN, "flux2dev": M.FLUX2_DEV}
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
for name in os.environ["WENART2_JOBS"].split():
    spec, note = SPEC[name], Path(os.environ[f"WENART2_{name.upper()}_NOTE"])
    if spec.get("gated") and not os.environ.get("HF_TOKEN"):
        continue                                       # only a cached copy can serve it; the server says so
    import shutil
    free = shutil.disk_usage(os.environ["HF_HOME"]).free / 1e9
    need = spec.get("download_gb", 0) + float(os.environ.get("WENART2_KEEP_FREE_GB", "60"))
    if not (Path(os.environ["HF_HOME"]) / "hub" / ("models--" + spec["repo"].replace("/", "--"))).is_dir() and free < need:
        note.write_text(f"{name} is not downloaded: {free:.0f} GB free, {need:.0f} GB needed (its size and the room kept free)\n", encoding="utf-8")
        print(f"[pod_start]   {name}: not enough room ({free:.0f} GB free)")
        continue
    note.write_text(f"{name} is downloading in the background\n", encoding="utf-8")
    try:
        path = Path(snapshot_download(spec["repo"], revision=spec["revision"], allow_patterns=spec["allow_patterns"]))
        assert (path / "model_index.json").is_file()
        assert name == "klein" or snapshot_complete(path), "some files are missing"
        note.unlink(missing_ok=True)
        print(f"[pod_start]   {spec['repo']}@{spec['revision'][:12]} ready")
    except Exception as exc:  # noqa: BLE001
        note.write_text(f"{name} download failed: {type(exc).__name__}: {exc}\n", encoding="utf-8")
        print(f"[pod_start]   {name} download failed: {type(exc).__name__}")
PY
  ) &
fi
step "6/6 paint server on 127.0.0.1:8001 (GET /ready, POST /paint)"
cd "$REPO"
HF_HUB_OFFLINE=1 exec "$VENV/bin/python" -m wenart2.paint.server
