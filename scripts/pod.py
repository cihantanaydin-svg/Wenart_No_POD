#!/usr/bin/env python3
"""RunPod runner for WenArt v2 (stdlib only). One pod at a time: start it, send it code, call it, stop it.

  pod.py gpus                              GPUs >= 24 GB in the data centre of the volume "wenart": $/h, stock
  pod.py up --purpose TEXT [--max-minutes 90] [--max-usd 5] [--gpu NAME] [--min-vram 24]
  pod.py deploy                            tar.gz of `git ls-files wenart2 scripts` -> PUT /deploy
  pod.py log [--tail N] | status | down

State: out/pod.json (mode 0600: id, url, token, $/h, GPU, start time, purpose). `down` terminates that pod, only
when its name starts with `wenart2-` (any other pod on the account is never touched), then adds a row to COSTS.md.
The pod stops itself too (scripts/pod_boot.sh: max minutes, 20 minutes idle). Key: env RUNPOD_API_KEY.
Lifted from v1 scripts/gpu_run.py: api(), pod_create_body(), the catalogue lookup, the "only our pods" rule.
"""
from __future__ import annotations

import argparse
import base64
import datetime as dt
import http.client
import io
import json
import os
import re
import secrets
import socket
import subprocess
import sys
import tarfile
import time
import urllib.error
import urllib.request
from pathlib import Path

API = "https://api.runpod.io"
ROOT = Path(__file__).resolve().parent.parent
UA = "wenart2-pod/0.1"  # Cloudflare bans urllib's default UA
POD_PREFIX = "wenart2-"
IMAGE = "runpod/pytorch:1.4.0-cu1281-torch291-ubuntu2404"
VOLUME_NAME = "wenart"
DISK_GB = 160        # the pod's own disk holds the models: Z-Image 40 GB, klein 16, Qwen-Image-Edit 58, and the venv
EXCLUDED_GPUS = ("L4",)       # v1: never
HARD_MAX_USD = 10.0           # at most $10 a pod (CLAUDE.md)
JOB_MAX_USD = 60.0            # the whole job's budget (COSTS.md running total + this pod's worst case)
BILLING_LEAD_MIN = 15         # billing can start this long before the pod's own timer does
CREATE_TIMEOUT_S = 180
ORPHAN_SEARCH_S = 60
HEALTH_WAIT_S = 15 * 60
STEADY, DEPLOY_TRIES, DEPLOY_WAIT_S = 3, 8, 10   # good health answers in a row; deploy tries and the seconds between them


class ApiError(RuntimeError):
    pass


def api(method: str, path: str, body: dict | None = None, timeout: int = 60, retries: int = 3):
    """Call the RunPod REST API. Network and HTTP errors become ApiError; 4xx are not retried."""
    key = os.environ.get("RUNPOD_API_KEY", "")
    data = json.dumps(body).encode() if body is not None else None
    last: Exception | None = None
    for attempt in range(retries):
        req = urllib.request.Request(API + path, method=method)
        req.add_header("Authorization", f"Bearer {key}")
        req.add_header("Accept", "application/json")
        req.add_header("User-Agent", UA)
        if data is not None:
            req.add_header("Content-Type", "application/json")
        try:
            with urllib.request.urlopen(req, data=data, timeout=timeout) as r:
                raw = r.read()
                return json.loads(raw) if raw.strip() else None
        except urllib.error.HTTPError as e:
            detail = e.read().decode(errors="replace")[:800]
            last = ApiError(f"{method} {path} -> HTTP {e.code}: {detail}")
            last.code = e.code  # type: ignore[attr-defined]
            if e.code < 500 and e.code != 429:
                break
        except (urllib.error.URLError, socket.timeout, TimeoutError, OSError, http.client.HTTPException) as e:
            last = ApiError(f"{method} {path} -> network error: {e}")
        if attempt + 1 < retries:
            time.sleep(2 ** attempt)
    raise last  # type: ignore[misc]


def utc_now() -> dt.datetime:
    return dt.datetime.now(dt.timezone.utc)


# ------------------------------------------------------------------ pure logic
def our_pods(pods: list[dict]) -> list[dict]:
    """Pods made by this runner (name prefix). Everything else on the account is someone else's."""
    return [p for p in pods if str(p.get("name", "")).startswith(POD_PREFIX)]


def pick_gpu(cat: list[dict], dc_avail: dict[str, str], want: str | None = None, min_vram: int = 24) -> dict:
    """The cheapest NVIDIA GPU with ``min_vram`` GB or more that is in stock in the data centre."""
    rows = []
    for g in cat:
        price = (g.get("price") or {}).get("secure")
        avail = dc_avail.get(g["name"], "NONE")
        if (g.get("manufacturer", "NVIDIA") != "NVIDIA" or g["name"] in EXCLUDED_GPUS or not price
                or float(price) <= 0 or int(g.get("memory") or 0) < min_vram or avail == "NONE"):
            continue
        if want and want not in (g["name"], g["id"]):
            continue
        rows.append({"name": g["name"], "id": g["id"], "price": float(price), "memory": int(g["memory"]),
                     "availability": avail})
    if not rows:
        raise RuntimeError(f"no NVIDIA GPU with {min_vram} GB or more is in stock"
                           + (f" for --gpu {want!r}" if want else "") + " in the volume's data centre")
    return min(rows, key=lambda r: (r["price"], -r["memory"]))


def check_budget(price: float, max_minutes: int, max_usd: float, spent: float = 0.0) -> float:
    """Worst case $ of one pod: price x (max_minutes + 15). Raises when over --max-usd, $10, or the job's $60."""
    if max_minutes < 1:
        raise RuntimeError(f"--max-minutes {max_minutes} is below 1")
    if max_usd > HARD_MAX_USD:
        raise RuntimeError(f"--max-usd {max_usd} is over the ${HARD_MAX_USD:.0f} a pod rule")
    minutes = max_minutes + BILLING_LEAD_MIN
    worst = price * minutes / 60
    if worst > max_usd:
        raise RuntimeError(f"${price:.2f}/h x {minutes} min ({max_minutes} + {BILLING_LEAD_MIN} before the pod's "
                           f"timer) = ${worst:.2f} is over --max-usd {max_usd}")
    if spent + worst > JOB_MAX_USD:
        raise RuntimeError(f"COSTS.md total ${spent:.2f} + this pod's worst case ${worst:.2f} is over the "
                           f"${JOB_MAX_USD:.0f} job budget")
    return worst


def pod_price(p: dict | None, fallback: float) -> float:
    """The pod's own $/h from an API answer (``costPerHr``); the catalogue price when the answer has none."""
    for k in ("costPerHr", "cost"):
        try:
            v = float((p or {}).get(k))
        except (TypeError, ValueError):
            continue
        if v > 0:
            return v
    return fallback


def pod_create_body(name: str, gpu_id: str, volume_id: str, env: dict, dc: str, boot_cmd: str) -> dict:
    return {
        "name": name,
        "image": IMAGE,
        "cloud": "SECURE",
        "gpu": {"id": gpu_id, "count": 1, "minCudaVersion": "12.8"},
        "disk": DISK_GB,
        "ports": ["8000/http"],
        "env": env,
        "cmd": ["bash", "-c", boot_cmd],
        "mounts": {"network": [{"volumeId": volume_id, "path": "/workspace"}]},
        "dataCenterIds": [dc],
    }


BOOT_CMD = ('mkdir -p /opt/wenart2 && echo "$W2_BOOT" | base64 -d > /tmp/pod_boot.sh '
            '&& echo "$W2_RECV" | base64 -d > /tmp/pod_recv.py && bash /tmp/pod_boot.sh')


def last_total(text: str) -> float:
    """The running total in the last row of the COSTS.md table (0 when there is none)."""
    for ln in reversed(text.rstrip("\n").split("\n")):
        cells = [c.strip() for c in ln.strip().strip("|").split("|")]
        if ln.startswith("|") and len(cells) >= 6 and re.fullmatch(r"-?\d+(\.\d+)?", cells[-1]):
            return float(cells[-1])
    return 0.0


def costs_row(text: str, row: dict) -> str:
    """Append one row to the COSTS.md table; the running total is the last row's total plus this $."""
    lines = text.rstrip("\n").split("\n")
    total = last_total(text) + row["cost"]
    lines.append(f"| {row['date']} | {row['purpose']} | {row['pod']} ({row['gpu']}) | {row['minutes']} "
                 f"| {row['cost']:.2f} | {total:.2f} |")
    return "\n".join(lines) + "\n"


# ------------------------------------------------------------------- state
def pod_json() -> Path:
    return ROOT / "out" / "pod.json"


def load_pod() -> dict:
    p = pod_json()
    if not p.is_file():
        raise RuntimeError(f"{p} not found: no pod started from here (`pod.py up` first)")
    return json.loads(p.read_text())


def save_pod(info: dict) -> None:
    p = pod_json()
    p.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(p, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        json.dump(info, f, indent=1)
    os.chmod(p, 0o600)


def call_pod(info: dict, method: str, path: str, body: bytes | None = None, timeout: int = 60,
             ctype: str = "application/octet-stream") -> tuple[int, bytes]:
    """One HTTPS call to the pod through the RunPod proxy. (status, body); status 0 when not reachable."""
    req = urllib.request.Request(info["url"] + path, method=method, data=body)
    req.add_header("Authorization", f"Bearer {info['token']}")
    req.add_header("User-Agent", UA)
    if body is not None:
        req.add_header("Content-Type", ctype)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, r.read()
    except urllib.error.HTTPError as e:
        return e.code, e.read()
    except (urllib.error.URLError, socket.timeout, TimeoutError, OSError, http.client.HTTPException):
        return 0, b""


def wait_health(info: dict, timeout: float = HEALTH_WAIT_S, poll: float = 10, steady: int = STEADY, gap: float = 3) -> bool:
    """True when /health answered 200 `steady` times in a row. One good answer is not enough: for some seconds after
    it the RunPod proxy can still answer 404 for the new pod (seen twice on the runner's first live runs)."""
    end, good = time.time() + timeout, 0
    while time.time() < end:
        code, _ = call_pod(info, "GET", "/health", timeout=20)
        good = good + 1 if code == 200 else 0
        if good >= steady:
            return True
        time.sleep(gap if good else poll)
    return False


# ---------------------------------------------------------------- commands
def find_volume() -> dict:
    for v in api("GET", "/v2/network-volumes")["networkVolumes"]:
        if v["name"] == VOLUME_NAME:
            return v
    raise RuntimeError(f'network volume "{VOLUME_NAME}" not found')


def live_choice() -> tuple[dict, dict]:
    vol = find_volume()
    cat = api("GET", "/v2/catalog/gpus?include=AVAILABILITY&product=POD&cloud=SECURE")["gpus"]
    d = api("GET", f"/v2/catalog/datacenters/{vol['dataCenter']}?include=GPU_AVAILABILITY")
    avail = {g["name"]: g["availability"] for g in d.get("gpuAvailability", [])}
    return vol, {"cat": cat, "avail": avail}


def cmd_gpus(a: argparse.Namespace) -> int:
    vol, live = live_choice()
    print(f"data centre {vol['dataCenter']} (volume {VOLUME_NAME}); {a.min_vram} GB or more")
    print(f"{'GPU':<22}{'VRAM':>5}{'$/h':>7}  stock")
    rows = [g for g in live["cat"] if g.get("manufacturer", "NVIDIA") == "NVIDIA" and g["name"] not in EXCLUDED_GPUS
            and int(g.get("memory") or 0) >= a.min_vram and float((g.get("price") or {}).get("secure") or 0) > 0]
    for g in sorted(rows, key=lambda g: g["price"]["secure"]):
        print(f"{g['name']:<22}{g['memory']:>5}{g['price']['secure']:>7}  {live['avail'].get(g['name'], 'NONE')}")
    return 0


def find_new_pod(name: str, wait_s: float | None = None, poll: float = 5) -> dict | None:
    """A pod of this name on the account, searched for up to ``wait_s`` seconds (a create that errored may still land)."""
    end = time.time() + (ORPHAN_SEARCH_S if wait_s is None else wait_s)
    while True:
        try:
            for p in our_pods(api("GET", "/v2/pods", retries=1)["pods"]):
                if p.get("name") == name:
                    return p
        except ApiError as e:
            print(f"pod search: {e}")
        if time.time() >= end:
            return None
        time.sleep(poll)


def cmd_up(a: argparse.Namespace) -> int:
    if pod_json().exists():
        raise RuntimeError(f"{pod_json()} exists: a pod was started from here; `pod.py down` first")
    costs = ROOT / "COSTS.md"
    spent = last_total(costs.read_text()) if costs.exists() else 0.0
    vol, live = live_choice()
    gpu = pick_gpu(live["cat"], live["avail"], a.gpu, a.min_vram)
    worst = check_budget(gpu["price"], a.max_minutes, a.max_usd, spent)
    token = secrets.token_urlsafe(32)
    env = {
        "W2_TOKEN": token,
        "W2_MAX_MINUTES": str(a.max_minutes),
        "W2_BOOT": base64.b64encode((ROOT / "scripts" / "pod_boot.sh").read_bytes()).decode(),
        "W2_RECV": base64.b64encode((ROOT / "scripts" / "pod_recv.py").read_bytes()).decode(),
        "HF_TOKEN": "{{ RUNPOD_SECRET_hf_token }}",
    }
    name = POD_PREFIX + utc_now().strftime("%Y%m%d-%H%M%S")
    body = pod_create_body(name, gpu["id"], vol["id"], env, vol["dataCenter"], BOOT_CMD)
    print(f"creating {name}: {gpu['name']} {gpu['memory']} GB, ${gpu['price']:.2f}/h, worst case ${worst:.2f}")

    def info_for(p: dict) -> dict:
        return {"id": p["id"], "name": name, "url": f"https://{p['id']}-8000.proxy.runpod.net", "token": token,
                "price_per_h": pod_price(p, gpu["price"]), "gpu": gpu["name"],
                "start": utc_now().isoformat(timespec="seconds"), "max_minutes": a.max_minutes,
                "purpose": a.purpose}

    try:
        pod = api("POST", "/v2/pods", body, timeout=CREATE_TIMEOUT_S, retries=1)  # not retried: orphan risk
    except ApiError as e:
        print(f"pod creation failed: {e}; looking for a pod named {name} for {ORPHAN_SEARCH_S} s")
        found = find_new_pod(name)
        if found is None:
            print(f"no pod named {name} found")
            return 1
        save_pod(info_for(found))
        print(f"pod {found['id']} ({name}) was created anyway; out/pod.json written; `pod.py down` ends it")
        return 1
    info = info_for(pod)
    save_pod(info)  # before anything else can fail, so `down` can always end it
    print(f"pod {pod['id']} ({name}) created at ${info['price_per_h']:.2f}/h")
    try:
        check_budget(info["price_per_h"], a.max_minutes, a.max_usd, spent)
    except RuntimeError as e:
        print(f"the pod's own price breaks the budget ({e}); terminating {pod['id']}")
        try:
            api("DELETE", f"/v2/pods/{pod['id']}")
        except ApiError as de:
            print(f"termination failed: {de}; out/pod.json kept, run `pod.py down`")
            return 1
        pod_json().unlink(missing_ok=True)
        return 1
    print(f"waiting for {info['url']}/health")
    if not wait_health(info):
        print(f"no answer after {HEALTH_WAIT_S // 60} min; the pod is left up (it stops itself); see `pod.py down`")
        return 1
    print("pod is up")
    return 0


def repo_tar() -> bytes:
    files = subprocess.run(["git", "ls-files", "wenart2", "scripts"], cwd=ROOT, check=True,
                           capture_output=True, text=True).stdout.split("\n")
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tf:
        for f in filter(None, files):
            if (ROOT / f).is_file():
                tf.add(ROOT / f, arcname=f)
    return buf.getvalue()


def cmd_deploy(a: argparse.Namespace) -> int:
    info = load_pod()
    data = repo_tar()
    for left in range(DEPLOY_TRIES - 1, -1, -1):            # the proxy of a new pod can answer 404, 502 or 503 for a while
        code, out = call_pod(info, "PUT", "/deploy", data, timeout=300, ctype="application/gzip")
        print(f"deploy {len(data) // 1024} KB -> HTTP {code} {out.decode(errors='replace')[:300]}")
        if code == 200 or code not in (0, 404, 502, 503) or left == 0:
            break
        time.sleep(DEPLOY_WAIT_S)
    return 0 if code == 200 else 1


def cmd_log(a: argparse.Namespace) -> int:
    code, out = call_pod(load_pod(), "GET", f"/log?tail={a.tail}")
    sys.stdout.write(out.decode(errors="replace"))
    return 0 if code == 200 else 1


def cmd_status(a: argparse.Namespace) -> int:
    info = load_pod()
    try:
        p = api("GET", f"/v2/pods/{info['id']}")
        print(f"pod {info['id']} {p.get('name')} {p.get('status')} ${p.get('cost', info['price_per_h'])}/h")
    except ApiError as e:
        print(f"pod {info['id']}: {e}")
    code, out = call_pod(info, "GET", "/health", timeout=20)
    print(f"health: HTTP {code} {out.decode(errors='replace')[:200]}")
    started = dt.datetime.fromisoformat(info["start"])
    minutes = (utc_now() - started).total_seconds() / 60
    print(f"running {minutes:.0f} min, about ${info['price_per_h'] * minutes / 60:.2f} so far; {info['purpose']}")
    return 0


def pod_gone(pod_id: str) -> bool:
    try:
        p = api("GET", f"/v2/pods/{pod_id}", retries=1)
    except ApiError as e:
        return getattr(e, "code", None) == 404
    return not p or p.get("status") == "TERMINATED"


def cmd_down(a: argparse.Namespace, wait_s: float = 300, poll: float = 5) -> int:
    info = load_pod()
    pod_id = info["id"]
    try:
        p = api("GET", f"/v2/pods/{pod_id}")
    except ApiError as e:
        if getattr(e, "code", None) != 404:
            raise
        p = None
    name = (p or {}).get("name", info.get("name"))
    if not str(name).startswith(POD_PREFIX):
        print(f"pod {pod_id} is named {name!r}, not {POD_PREFIX}*: not ours, left alone")
        return 1
    if p is not None and p.get("status") != "TERMINATED":  # RUNNING, EXITED (stopped) or anything else still billed
        api("DELETE", f"/v2/pods/{pod_id}")
        end = time.time() + wait_s
        while not pod_gone(pod_id):
            if time.time() > end:
                print(f"pod {pod_id} still not gone after {wait_s:.0f} s; pod.json kept, run `down` again")
                return 1
            time.sleep(poll)
    print(f"pod {pod_id} is gone")
    minutes = (utc_now() - dt.datetime.fromisoformat(info["start"])).total_seconds() / 60
    cost = info["price_per_h"] * minutes / 60
    costs = ROOT / "COSTS.md"
    row = {"date": utc_now().strftime("%Y-%m-%d"), "purpose": info["purpose"], "pod": pod_id, "gpu": info["gpu"],
           "minutes": int(round(minutes)), "cost": cost}
    costs.write_text(costs_row(costs.read_text() if costs.exists() else "", row))
    pod_json().rename(pod_json().with_name("pod.last.json"))
    print(f"COSTS.md: {row['minutes']} min, ${cost:.2f}")
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    g = sub.add_parser("gpus")
    g.add_argument("--min-vram", type=int, default=24)
    g.set_defaults(fn=cmd_gpus)
    u = sub.add_parser("up")
    u.add_argument("--purpose", required=True)
    u.add_argument("--max-minutes", type=int, default=90)
    u.add_argument("--max-usd", type=float, default=5.0)
    u.add_argument("--gpu")
    u.add_argument("--min-vram", type=int, default=24)
    u.set_defaults(fn=cmd_up)
    sub.add_parser("deploy").set_defaults(fn=cmd_deploy)
    lg = sub.add_parser("log")
    lg.add_argument("--tail", type=int, default=100)
    lg.set_defaults(fn=cmd_log)
    sub.add_parser("status").set_defaults(fn=cmd_status)
    sub.add_parser("down").set_defaults(fn=cmd_down)
    a = ap.parse_args(argv)
    try:
        return a.fn(a)
    except (RuntimeError, ApiError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
