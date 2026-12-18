"""scripts/pod.py against a fake RunPod API, and scripts/pod_recv.py end to end on localhost."""
from __future__ import annotations

import http.client
import importlib.util
import io
import json
import os
import socket
import stat
import subprocess
import tarfile
import threading
import time
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parent.parent / "scripts"


def load(name: str):
    spec = importlib.util.spec_from_file_location(name, SCRIPTS / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


pod = load("pod")
recv = load("pod_recv")


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


# ------------------------------------------------------------------ pod_recv
ECHO = '''
import sys
from http.server import BaseHTTPRequestHandler, HTTPServer
port, version = int(sys.argv[1]), sys.argv[2]
class H(BaseHTTPRequestHandler):
    def do(self):
        n = int(self.headers.get("Content-Length") or 0)
        body = self.rfile.read(n)
        out = f"{version}|{self.command}|{self.path}|{self.headers.get('X-Test')}|".encode() + body
        self.send_response(201); self.send_header("X-Echo", "yes")
        self.send_header("Content-Length", str(len(out))); self.end_headers(); self.wfile.write(out)
    do_GET = do_POST = do_PUT = do
    def log_message(self, *a): pass
HTTPServer(("127.0.0.1", port), H).serve_forever()
'''


def make_tar(version: str) -> bytes:
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tf:
        for name, text in (("scripts/echo.py", ECHO),
                           ("scripts/pod_start.sh",
                            f'echo "starting {version}"\npython3 "$(dirname "$0")/echo.py" "$W2_APP_PORT" {version} &\n')):
            data = text.encode()
            ti = tarfile.TarInfo(name)
            ti.size = len(data)
            tf.addfile(ti, io.BytesIO(data))
    return buf.getvalue()


@pytest.fixture
def door(tmp_path, monkeypatch):
    app_port = free_port()
    monkeypatch.setenv("W2_APP_PORT", str(app_port))
    monkeypatch.setattr(recv, "HOME", tmp_path / "w2")
    monkeypatch.setattr(recv, "TOKEN", "secret-token")
    monkeypatch.setattr(recv, "APP_PORT", app_port)
    srv = recv.make_server(0)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield srv.server_address[1]
    srv.shutdown()
    recv.stop_app(grace=1)


def req(port, method, path, body=None, token="secret-token", headers=None):
    h = dict(headers or {})
    if token:
        h["Authorization"] = f"Bearer {token}"
    c = http.client.HTTPConnection("127.0.0.1", port, timeout=20)
    c.request(method, path, body=body, headers=h)
    r = c.getresponse()
    data = r.read()
    c.close()
    return r.status, data, r


def wait_app(port, version, secs=15):
    end = time.time() + secs
    while time.time() < end:
        code, data, _ = req(port, "GET", "/ping")
        if code == 201 and data.startswith(version.encode()):
            return data
        time.sleep(0.2)
    raise AssertionError(f"app {version} never answered; last {code} {data!r}")


def test_recv_end_to_end(door, tmp_path):
    assert req(door, "GET", "/health", token=None)[0] == 404
    assert req(door, "GET", "/health", token="wrong")[0] == 404
    assert req(door, "PUT", "/deploy", b"x", token="wrong")[0] == 404
    code, data, _ = req(door, "GET", "/health")
    assert code == 200 and json.loads(data)["ok"] is True
    assert (tmp_path / "w2" / "last_request").exists()

    # nothing on 8001 yet: a clean 502
    assert req(door, "GET", "/anything")[0] == 502

    code, data, _ = req(door, "PUT", "/deploy", make_tar("v1"))
    assert code == 200 and json.loads(data)["started"] is True
    wait_app(door, "v1")

    # forwarding: method, path with query, body, headers, status and response headers
    code, data, r = req(door, "POST", "/a/b?x=1", b"hello", headers={"X-Test": "t1"})
    assert code == 201 and data == b"v1|POST|/a/b?x=1|t1|hello" and r.getheader("X-Echo") == "yes"
    assert req(door, "POST", "/a/b", b"hello", token="wrong")[0] == 404

    # log tail
    code, data, _ = req(door, "GET", "/log?tail=1")
    assert code == 200 and data.decode().strip() == "starting v1"
    assert "--- deploy" in req(door, "GET", "/log?tail=50")[1].decode()

    # a second deploy replaces the app and restarts it
    assert req(door, "PUT", "/deploy", make_tar("v2"))[0] == 200
    wait_app(door, "v2")
    assert req(door, "GET", "/log?tail=1")[1].decode().strip() == "starting v2"

    # a bad tar is a 400, the running app stays
    assert req(door, "PUT", "/deploy", b"not a tar")[0] == 400
    assert req(door, "GET", "/ping")[1].startswith(b"v2")


def test_recv_refuses_paths_outside(tmp_path):
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tf:
        ti = tarfile.TarInfo("../evil")
        ti.size = 0
        tf.addfile(ti, io.BytesIO(b""))
    with pytest.raises(ValueError):
        recv.unpack(buf.getvalue(), tmp_path)


# ----------------------------------------------------------------- pod.py
class FakeApi:
    def __init__(self, price=0.5):
        self.create_cost = None      # costPerHr in the answer of the create call (None: not given)
        self.create_error = None     # raise this after creating the pod (a timeout that still made the pod)
        self.extra_gpus = []
        self.pods: dict[str, dict] = {
            "foreign1": {"id": "foreign1", "name": "wenart-v1-job", "status": "RUNNING"},
            "foreign2": {"id": "foreign2", "name": "someone-else", "status": "RUNNING"},
        }
        self.calls: list[tuple] = []
        self.price = price

    def __call__(self, method, path, body=None, timeout=60, retries=3):
        self.calls.append((method, path, body))
        if path == "/v2/network-volumes":
            return {"networkVolumes": [{"id": "vol1", "name": "wenart", "dataCenter": "EU-RO-1"},
                                       {"id": "vol2", "name": "other", "dataCenter": "US-X"}]}
        if path.startswith("/v2/catalog/gpus"):
            return {"gpus": [
                {"id": "AMD X", "name": "MI300X", "manufacturer": "AMD", "memory": 192, "price": {"secure": 0.1}},
                {"id": "NVIDIA L4", "name": "L4", "manufacturer": "NVIDIA", "memory": 24, "price": {"secure": 0.1}},
                {"id": "NVIDIA small", "name": "RTX 4000", "manufacturer": "NVIDIA", "memory": 16,
                 "price": {"secure": 0.1}},
                {"id": "NVIDIA nostock", "name": "RTX 3090", "manufacturer": "NVIDIA", "memory": 24,
                 "price": {"secure": 0.2}},
                {"id": "NVIDIA RTX 4090", "name": "RTX 4090", "manufacturer": "NVIDIA", "memory": 24,
                 "price": {"secure": self.price}},
                {"id": "NVIDIA H100", "name": "H100 SXM", "manufacturer": "NVIDIA", "memory": 80,
                 "price": {"secure": 2.69}}, *self.extra_gpus]}
        if path.startswith("/v2/catalog/datacenters/EU-RO-1"):
            return {"gpuAvailability": [{"name": n, "availability": "HIGH"} for n in
                                        ("MI300X", "L4", "RTX 4000", "RTX 4090", "H100 SXM", "A100 SXM 40GB")]}
        if method == "POST" and path == "/v2/pods":
            self.pods["newpod"] = {"id": "newpod", "name": body["name"], "status": "RUNNING"}
            if self.create_cost is not None:
                self.pods["newpod"]["costPerHr"] = str(self.create_cost)
            if self.create_error:
                raise self.create_error
            return dict(self.pods["newpod"])
        if method == "GET" and path == "/v2/pods":
            return {"pods": list(self.pods.values())}
        if path.startswith("/v2/pods/"):
            pid = path.rsplit("/", 1)[1]
            if method == "DELETE":
                self.pods.pop(pid, None)
                return None
            if pid not in self.pods:
                e = pod.ApiError(f"GET {path} -> HTTP 404")
                e.code = 404
                raise e
            return self.pods[pid]
        raise AssertionError(f"unexpected call {method} {path}")

    def deleted(self):
        return [c[1] for c in self.calls if c[0] == "DELETE"]


@pytest.fixture
def world(tmp_path, monkeypatch):
    (tmp_path / "scripts").mkdir()
    for f in ("pod_boot.sh", "pod_recv.py"):
        (tmp_path / "scripts" / f).write_bytes((SCRIPTS / f).read_bytes())
    (tmp_path / "COSTS.md").write_text(
        "# Costs\n\n| date | what | pod / API | minutes | $ | running total $ |\n|---|---|---|---|---|---|\n"
        "| 2026-12-18 | Step 0 | none | 0 | 0.00 | 1.50 |\n")
    fake = FakeApi()
    monkeypatch.setattr(pod, "ROOT", tmp_path)
    monkeypatch.setattr(pod, "api", fake)
    monkeypatch.setattr(pod, "wait_health", lambda info, *a, **k: True)
    monkeypatch.setattr(pod, "ORPHAN_SEARCH_S", 0)
    return fake, tmp_path


def up(*extra):
    return pod.main(["up", "--purpose", "test run", *extra])


def test_up_creates_the_pod(world):
    fake, root = world
    assert up() == 0
    body = next(c[2] for c in fake.calls if c[0] == "POST")
    assert body["name"].startswith("wenart2-")
    assert body["image"] == pod.IMAGE and body["ports"] == ["8000/http"] and body["disk"] == pod.DISK_GB
    assert body["mounts"] == {"network": [{"volumeId": "vol1", "path": "/workspace"}]}
    assert body["dataCenterIds"] == ["EU-RO-1"] and body["gpu"]["id"] == "NVIDIA RTX 4090"  # cheapest 24 GB+ in stock
    env = body["env"]
    assert env["HF_TOKEN"] == "{{ RUNPOD_SECRET_hf_token }}" and env["W2_MAX_MINUTES"] == "90"
    assert len(env["W2_TOKEN"]) >= 32
    import base64
    assert base64.b64decode(env["W2_BOOT"]) == (SCRIPTS / "pod_boot.sh").read_bytes()
    assert base64.b64decode(env["W2_RECV"]) == (SCRIPTS / "pod_recv.py").read_bytes()
    assert "pod_boot.sh" in body["cmd"][-1] and "base64 -d" in body["cmd"][-1]
    pj = root / "out" / "pod.json"
    assert stat.S_IMODE(pj.stat().st_mode) == 0o600
    info = json.loads(pj.read_text())
    assert info["url"] == "https://newpod-8000.proxy.runpod.net" and info["token"] == env["W2_TOKEN"]
    assert info["price_per_h"] == 0.5 and info["gpu"] == "RTX 4090" and info["purpose"] == "test run"
    assert info["max_minutes"] == 90
    assert up() == 1  # a second pod from the same place is refused


def test_up_refuses_over_budget(world):
    fake, root = world
    fake.price = 6.0
    assert up("--gpu", "RTX 4090") == 1              # 6 $/h x 90 min = $9, over the default $5
    assert up("--max-usd", "11") == 1               # over the $10 a pod rule
    assert up("--max-minutes", "120", "--gpu", "H100 SXM") == 1   # 2.69 x 2 h = 5.38
    assert not any(c[0] == "POST" for c in fake.calls)
    assert not (root / "out" / "pod.json").exists()


def test_pick_gpu(world):
    fake, _ = world
    cat = fake("GET", "/v2/catalog/gpus?x")["gpus"]
    avail = {g["name"]: "HIGH" for g in cat}
    avail["RTX 3090"] = "NONE"
    assert pod.pick_gpu(cat, avail)["name"] == "RTX 4090"       # not AMD, not L4, not 16 GB, not out of stock
    assert pod.pick_gpu(cat, avail, "H100 SXM")["name"] == "H100 SXM"
    assert pod.pick_gpu(cat, avail, min_vram=48)["name"] == "H100 SXM"
    with pytest.raises(RuntimeError):
        pod.pick_gpu(cat, avail, "RTX 3090")


def test_gpus_lists_the_volume_data_centre(world, capsys):
    assert pod.main(["gpus"]) == 0
    out = capsys.readouterr().out
    assert "EU-RO-1" in out and "RTX 4090" in out and "H100 SXM" in out
    assert "MI300X" not in out and "RTX 4000" not in out and "L4 " not in out


def test_down_terminates_and_logs_cost(world, capsys):
    fake, root = world
    assert up() == 0
    info = json.loads((root / "out" / "pod.json").read_text())
    info["start"] = (pod.utc_now() - __import__("datetime").timedelta(minutes=60)).isoformat(timespec="seconds")
    info["price_per_h"] = 2.0
    (root / "out" / "pod.json").write_text(json.dumps(info))
    assert pod.main(["down"]) == 0
    assert fake.deleted() == ["/v2/pods/newpod"] and "newpod" not in fake.pods
    rows = (root / "COSTS.md").read_text().strip().split("\n")
    cells = [c.strip() for c in rows[-1].strip("|").split("|")]
    assert cells[1] == "test run" and cells[2] == "newpod (RTX 4090)" and cells[3] in ("60", "61")
    assert 1.99 < float(cells[4]) < 2.1 and abs(float(cells[5]) - (1.50 + float(cells[4]))) < 0.01
    assert not (root / "out" / "pod.json").exists()


@pytest.mark.parametrize("pod_id", ["foreign1", "foreign2"])
def test_down_never_touches_a_pod_not_named_wenart2(world, pod_id):
    fake, root = world
    (root / "out").mkdir()
    (root / "out" / "pod.json").write_text(json.dumps({
        "id": pod_id, "name": "wenart2-claims-to-be", "url": "x", "token": "t", "price_per_h": 1.0,
        "gpu": "g", "start": pod.utc_now().isoformat(timespec="seconds"), "purpose": "p"}))
    before = (root / "COSTS.md").read_text()
    assert pod.main(["down"]) == 1
    assert fake.deleted() == [] and (root / "COSTS.md").read_text() == before
    assert (root / "out" / "pod.json").exists()


def test_deploy_tars_tracked_files(world, monkeypatch):
    fake, root = world
    for f in ("wenart2", "scripts"):
        (root / f).mkdir(exist_ok=True)
    (root / "wenart2" / "a.py").write_text("x = 1\n")
    (root / "wenart2" / "untracked.py").write_text("y = 1\n")
    (root / "other.txt").write_text("no")
    git = lambda *a: subprocess.run(["git", "-C", str(root), *a], check=True, capture_output=True)
    git("init", "-q")
    git("add", "wenart2/a.py", "scripts", "other.txt")
    names = tarfile.open(fileobj=io.BytesIO(pod.repo_tar()), mode="r:gz").getnames()
    assert "wenart2/a.py" in names and "scripts/pod_boot.sh" in names
    assert "wenart2/untracked.py" not in names and "other.txt" not in names
    assert up() == 0
    sent = {}
    monkeypatch.setattr(pod, "call_pod", lambda info, m, p, body=None, **k: sent.update(m=m, p=p, n=len(body)) or (200, b"{}"))
    assert pod.main(["deploy"]) == 0 and sent["m"] == "PUT" and sent["p"] == "/deploy" and sent["n"] > 100
    answers = [(404, b""), (502, b""), (200, b"{}")]                        # a new pod's proxy: the deploy is tried again
    monkeypatch.setattr(pod, "DEPLOY_WAIT_S", 0)
    monkeypatch.setattr(pod, "call_pod", lambda info, m, p, body=None, **k: answers.pop(0))
    assert pod.main(["deploy"]) == 0 and answers == []
    monkeypatch.setattr(pod, "call_pod", lambda info, m, p, body=None, **k: (401, b"no"))
    assert pod.main(["deploy"]) == 1                                         # any other answer fails at once


def test_health_needs_good_answers_in_a_row(monkeypatch):
    answers = [200, 404, 200, 200, 200, 200]
    monkeypatch.setattr(pod, "call_pod", lambda info, m, p, **k: (answers.pop(0), b""))
    assert pod.wait_health({}, timeout=5, poll=0, steady=3, gap=0) is True and answers == [200]


def test_costs_row_total(tmp_path):
    text = "| a | b | c | d | e | f |\n|---|---|---|---|---|---|\n| x | y | z | 1 | 2.00 | 3.25 |\n"
    out = pod.costs_row(text, {"date": "d", "purpose": "p", "pod": "i", "gpu": "g", "minutes": 6, "cost": 0.5})
    assert out.strip().split("\n")[-1] == "| d | p | i (g) | 6 | 0.50 | 3.75 |"


def test_boot_script_syntax():
    subprocess.run(["bash", "-n", str(SCRIPTS / "pod_boot.sh")], check=True)


# ---------------------------------------------------------- review fixes
ZERO_GPU = {"id": "NVIDIA A100 SXM 40GB", "name": "A100 SXM 40GB", "manufacturer": "NVIDIA", "memory": 40,
            "price": {"secure": 0}}


def test_a_zero_price_gpu_is_never_picked_or_listed(world, capsys):
    fake, root = world
    fake.extra_gpus = [ZERO_GPU]
    cat = fake("GET", "/v2/catalog/gpus?x")["gpus"]
    avail = {g["name"]: "HIGH" for g in cat}
    avail["RTX 3090"] = "NONE"
    assert pod.pick_gpu(cat, avail)["name"] == "RTX 4090"
    with pytest.raises(RuntimeError):
        pod.pick_gpu(cat, avail, "A100 SXM 40GB")
    assert pod.main(["gpus"]) == 0
    assert "A100 SXM 40GB" not in capsys.readouterr().out
    assert up("--gpu", "A100 SXM 40GB") == 1 and not any(c[0] == "POST" for c in fake.calls)


def test_a_pod_whose_real_price_breaks_the_budget_is_terminated(world, capsys):
    fake, root = world
    fake.create_cost = 6.0                       # the catalogue said 0.50; the pod's own price is 6.00
    assert up() == 1
    assert fake.deleted() == ["/v2/pods/newpod"] and "newpod" not in fake.pods
    assert not (root / "out" / "pod.json").exists()
    assert "terminating newpod" in capsys.readouterr().out


def test_a_pod_at_its_catalogue_price_is_kept(world):
    fake, root = world
    fake.create_cost = 0.5
    assert up() == 0 and fake.deleted() == []
    assert json.loads((root / "out" / "pod.json").read_text())["price_per_h"] == 0.5


def test_max_minutes_below_one_is_refused(world):
    fake, root = world
    assert up("--max-minutes", "0") == 1 and up("--max-minutes", "-5") == 1
    assert not any(c[0] == "POST" for c in fake.calls)


def test_the_worst_case_counts_15_extra_minutes():
    assert pod.check_budget(6.0, 30, 5.0) == pytest.approx(4.5)       # 6 x 45 min
    with pytest.raises(RuntimeError, match="over --max-usd"):
        pod.check_budget(6.0, 40, 5.0)                                 # 6 x 40 min = 4.0, but 6 x 55 = 5.5


def test_the_60_dollar_job_total_is_refused(world):
    fake, root = world
    text = (root / "COSTS.md").read_text().replace("| 0.00 | 1.50 |", "| 0.00 | 59.50 |")
    (root / "COSTS.md").write_text(text)
    assert up("--max-minutes", "60") == 1                              # 59.50 + 0.5 x 75 min = 60.125
    assert not any(c[0] == "POST" for c in fake.calls)
    assert up("--max-minutes", "30") == 0                              # 59.50 + 0.375 = 59.875


def test_a_create_that_times_out_but_made_the_pod_ends_with_pod_json(world, capsys):
    fake, root = world
    fake.create_error = pod.ApiError("POST /v2/pods -> network error: timed out")
    assert up() == 1
    out = capsys.readouterr().out
    assert "wenart2-" in out and "was created anyway" in out
    info = json.loads((root / "out" / "pod.json").read_text())
    assert info["id"] == "newpod" and info["name"] == fake.pods["newpod"]["name"] and info["token"]
    assert pod.main(["down"]) == 0                                     # and `down` can end it
    assert fake.deleted() == ["/v2/pods/newpod"]


def test_a_create_that_failed_and_made_no_pod_leaves_no_pod_json(world, capsys, monkeypatch):
    fake, root = world

    def failing(method, path, body=None, timeout=60, retries=3):
        if method == "POST":
            raise pod.ApiError("POST /v2/pods -> HTTP 400")
        return fake(method, path, body, timeout, retries)
    monkeypatch.setattr(pod, "api", failing)
    assert up() == 1
    assert not (root / "out" / "pod.json").exists() and "wenart2-" in capsys.readouterr().out


def test_the_create_call_has_a_180_s_timeout_and_no_retry(world, monkeypatch):
    fake, _ = world
    seen = {}

    def spy(method, path, body=None, timeout=60, retries=3):
        if method == "POST":
            seen.update(timeout=timeout, retries=retries)
        return fake(method, path, body, timeout, retries)
    monkeypatch.setattr(pod, "api", spy)
    assert up() == 0 and seen == {"timeout": 180, "retries": 1}


@pytest.mark.parametrize("status", ["EXITED", "RUNNING"])
def test_down_terminates_a_stopped_pod_too(world, status):
    fake, root = world
    assert up() == 0
    fake.pods["newpod"]["status"] = status
    assert pod.main(["down"]) == 0
    assert fake.deleted() == ["/v2/pods/newpod"] and "newpod" not in fake.pods
