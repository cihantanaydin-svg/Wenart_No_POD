#!/usr/bin/env python3
"""The pod's door (stdlib only). Runs on the pod, port 8000, behind the RunPod HTTPS proxy.

Every request needs `Authorization: Bearer $W2_TOKEN`; anything else gets a bare 404.
  GET  /health         {"ok": true, ...}
  PUT  /deploy         body = tar.gz; unpacked to $W2_HOME/app (replaced), then `bash app/scripts/pod_start.sh`
                       is (re)started in the background, its output in $W2_HOME/start.log
  GET  /log?tail=N     last N lines of start.log (`&which=boot` for boot.log)
  anything else        forwarded to http://127.0.0.1:$W2_APP_PORT (8001): method, body, headers, 10 min timeout
Each authenticated request touches $W2_HOME/last_request; pod_boot.sh stops the pod when it goes stale.
"""
from __future__ import annotations

import hmac
import http.client
import io
import json
import os
import shutil
import signal
import subprocess
import tarfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

HOME = Path(os.environ.get("W2_HOME", "/opt/wenart2"))
TOKEN = os.environ.get("W2_TOKEN", "")
APP_PORT = int(os.environ.get("W2_APP_PORT", "8001"))
FORWARD_TIMEOUT = 600
HOP = {"connection", "keep-alive", "proxy-authenticate", "proxy-authorization", "te", "trailers",
       "transfer-encoding", "upgrade", "host", "content-length"}

_lock = threading.Lock()
_start_proc: subprocess.Popen | None = None
_started = time.time()


def touch() -> None:
    HOME.mkdir(parents=True, exist_ok=True)
    (HOME / "last_request").touch()


def stop_app(grace: float = 5.0) -> None:
    """Stop the running pod_start.sh and everything it started (its process group)."""
    global _start_proc
    p, _start_proc = _start_proc, None
    if p is None:
        return
    pgid = p.pid  # start_new_session: the group id is the leader's pid
    for sig, wait in ((signal.SIGTERM, grace), (signal.SIGKILL, 2.0)):
        try:
            os.killpg(pgid, sig)
        except ProcessLookupError:
            break
        end = time.time() + wait
        while time.time() < end:
            p.poll()  # reap the leader, or the group looks alive for ever
            try:
                os.killpg(pgid, 0)
            except ProcessLookupError:
                return
            time.sleep(0.05)
    p.poll()


def unpack(data: bytes, dest: Path) -> None:
    """Extract a tar.gz into ``dest``; refuses paths outside it and links."""
    with tarfile.open(fileobj=io.BytesIO(data), mode="r:gz") as tf:
        for m in tf.getmembers():
            parts = Path(m.name).parts
            if m.name.startswith("/") or ".." in parts or not (m.isfile() or m.isdir()):
                raise ValueError(f"bad member in tar: {m.name!r}")
        tf.extractall(dest)


def deploy(data: bytes) -> dict:
    """Replace $W2_HOME/app with the tar and (re)start pod_start.sh."""
    global _start_proc
    with _lock:
        new = HOME / "app.new"
        shutil.rmtree(new, ignore_errors=True)
        new.mkdir(parents=True)
        unpack(data, new)
        stop_app()
        app = HOME / "app"
        shutil.rmtree(app, ignore_errors=True)
        new.rename(app)
        started = (app / "scripts" / "pod_start.sh").is_file()
        if started:
            out = open(HOME / "start.log", "ab")
            out.write(f"--- deploy {time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())}\n".encode())
            out.flush()
            _start_proc = subprocess.Popen(["bash", "app/scripts/pod_start.sh"], cwd=HOME, stdout=out,
                                           stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
                                           start_new_session=True)
            out.close()
        return {"ok": True, "files": sum(1 for p in app.rglob("*") if p.is_file()), "started": started}


def tail_lines(path: Path, n: int) -> str:
    try:
        lines = path.read_text(errors="replace").splitlines()
    except FileNotFoundError:
        return ""
    return "\n".join(lines[-n:]) + ("\n" if lines[-n:] else "")


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server_version = "w2"

    def log_message(self, fmt, *args):  # no access log: it would hold the query strings
        pass

    def send(self, code: int, body: bytes = b"", ctype: str = "application/json", headers=()):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        for k, v in headers:
            self.send_header(k, v)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def authorized(self) -> bool:
        got = self.headers.get("Authorization", "")
        return bool(TOKEN) and hmac.compare_digest(got.encode(), f"Bearer {TOKEN}".encode())

    def handle_any(self):
        n = int(self.headers.get("Content-Length") or 0)
        body = self.rfile.read(n) if n else b""  # always read it, or the connection desyncs
        if not self.authorized():
            return self.send(404, b"not found", "text/plain")
        touch()
        url = urlparse(self.path)
        try:
            if url.path == "/health" and self.command == "GET":
                alive = _start_proc is not None and _start_proc.poll() is None
                info = {"ok": True, "uptime_s": round(time.time() - _started),
                        "app": (HOME / "app").is_dir(), "start_running": alive}
                return self.send(200, json.dumps(info).encode())
            if url.path == "/deploy" and self.command == "PUT":
                return self.send(200, json.dumps(deploy(body)).encode())
            if url.path == "/log" and self.command == "GET":
                q = parse_qs(url.query)
                tail = int((q.get("tail") or ["200"])[0])
                name = "boot.log" if (q.get("which") or [""])[0] == "boot" else "start.log"
                return self.send(200, tail_lines(HOME / name, tail).encode(), "text/plain; charset=utf-8")
            self.forward(body)
        except (ValueError, tarfile.TarError, OSError) as e:
            self.send(400, json.dumps({"ok": False, "error": str(e)}).encode())
        finally:
            touch()

    def forward(self, body: bytes):
        headers = {k: v for k, v in self.headers.items()
                   if k.lower() not in HOP and k.lower() != "authorization"}
        conn = http.client.HTTPConnection("127.0.0.1", APP_PORT, timeout=FORWARD_TIMEOUT)
        try:
            conn.request(self.command, self.path, body=body or None, headers=headers)
            r = conn.getresponse()
            data = r.read()
        except (OSError, http.client.HTTPException) as e:
            return self.send(502, json.dumps({"ok": False, "error": f"app on {APP_PORT}: {e}"}).encode())
        finally:
            conn.close()
        out = [(k, v) for k, v in r.getheaders() if k.lower() not in HOP]
        self.send_response(r.status)
        for k, v in out:
            self.send_header(k, v)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(data)

    do_GET = do_PUT = do_POST = do_DELETE = do_PATCH = do_HEAD = do_OPTIONS = handle_any


def make_server(port: int) -> ThreadingHTTPServer:
    srv = ThreadingHTTPServer(("0.0.0.0", port), Handler)
    srv.daemon_threads = True
    return srv


if __name__ == "__main__":
    if not TOKEN:
        raise SystemExit("W2_TOKEN is not set")
    touch()
    make_server(int(os.environ.get("W2_PORT", "8000"))).serve_forever()
