"""The paint server (runs on the GPU pod; scripts/pod_start.sh starts it). Standard library HTTP, 127.0.0.1:8001.

  GET  /ready  -> {"loaded", "gpu", "vram_gb", "error"}
  POST /paint  JSON {prompt, control_png, init_png, strength, control_scale, steps, seed, width, height}
               (the PNGs base64; init_png may be null) -> PNG bytes, the meta as JSON in the header X-Meta.
  A bad request gets 400 {"error"}; the models still loading 503; a wrong token 401; a paint that fails 500.

The models load in a thread at start. If the environment has WENART2_PAINT_TOKEN, every request needs
``Authorization: Bearer <token>``. ``--fake`` serves a backend without torch (tests, a CPU check of the wiring).
"""
from __future__ import annotations

import argparse
import base64
import binascii
import hmac
import io
import json
import os
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import numpy as np
from PIL import Image

MAX_BODY = 256 * 2 ** 20
MAX_SIDE = 2560


class FakeBackend:
    """No torch: the control image brightened, at the asked size. Same interface as ZImageBackend."""

    def load(self) -> None:
        pass

    def gpu_info(self) -> dict:
        return {"gpu": "fake", "vram_gb": 0.0}

    def paint(self, control, prompt, *, init=None, strength=1.0, control_scale=0.9, steps=8, seed=0, width, height):
        if width % 16 or height % 16:
            raise ValueError("width and height must be multiples of 16")
        base = np.asarray(Image.fromarray(control).resize((width, height)), dtype=np.float32)
        out = np.clip(base * 0.5 + 64 + (seed % 8), 0, 255).astype(np.uint8)
        return out, {"backend": "fake", "mode": "txt2img" if init is None else "img2img", "width": width,
                     "height": height, "steps": steps, "seed": seed, "strength": strength,
                     "control_scale": control_scale}


class BadRequest(ValueError):
    pass


def _png(field, value, required=False):
    if value is None:
        if required:
            raise BadRequest(f"{field} is required")
        return None
    try:
        raw = base64.b64decode(value, validate=True)
        return np.asarray(Image.open(io.BytesIO(raw)).convert("RGB"))
    except (binascii.Error, TypeError, ValueError, OSError) as exc:
        raise BadRequest(f"{field} is not a base64 PNG: {exc}") from None


def _number(req, key, default, kind, low, high):
    v = req.get(key, default)
    if isinstance(v, bool) or not isinstance(v, (int, float)) or (kind is int and v != int(v)):
        raise BadRequest(f"{key} must be a {'whole ' if kind is int else ''}number")
    if not low <= v <= high:
        raise BadRequest(f"{key} must be between {low} and {high}")
    return kind(v)


def parse_request(body: bytes) -> dict:
    """The validated arguments of ``backend.paint`` from the JSON body; BadRequest otherwise."""
    try:
        req = json.loads(body)
    except ValueError:
        raise BadRequest("the body is not JSON") from None
    if not isinstance(req, dict):
        raise BadRequest("the body must be a JSON object")
    prompt = req.get("prompt")
    if not isinstance(prompt, str) or not prompt.strip():
        raise BadRequest("prompt must be a non-empty string")
    width = _number(req, "width", None, int, 64, MAX_SIDE)
    height = _number(req, "height", None, int, 64, MAX_SIDE)
    if width % 16 or height % 16:
        raise BadRequest("width and height must be multiples of 16")
    return {"prompt": prompt, "control": _png("control_png", req.get("control_png"), required=True),
            "init": _png("init_png", req.get("init_png")), "width": width, "height": height,
            "strength": _number(req, "strength", 1.0, float, 0.01, 1.0),
            "control_scale": _number(req, "control_scale", 0.9, float, 0.0, 2.0),
            "steps": _number(req, "steps", 8, int, 1, 50), "seed": _number(req, "seed", 0, int, 0, 2 ** 63 - 1)}


class Server(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, addr, backend, token=None):
        super().__init__(addr, Handler)
        self.backend, self.token = backend, token
        self.loaded, self.error = False, None
        self.gpu_lock = threading.Lock()          # one paint at a time

    def load(self) -> None:
        try:
            self.backend.load()
            self.loaded = True
        except Exception as exc:  # noqa: BLE001 - reported by /ready
            self.error = f"{type(exc).__name__}: {exc}"

    def start_loading(self) -> threading.Thread:
        t = threading.Thread(target=self.load, daemon=True)
        t.start()
        return t


class Handler(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):            # one short line per request, never the headers
        print(f"[paint] {fmt % args}", flush=True)

    def _send(self, code, body: bytes, ctype="application/json", extra=None):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def _json(self, code, obj):
        self._send(code, json.dumps(obj).encode())

    def _authorized(self) -> bool:
        if not self.server.token:
            return True
        got = self.headers.get("Authorization", "")
        return hmac.compare_digest(got.encode(), f"Bearer {self.server.token}".encode())

    def do_GET(self):
        if not self._authorized():
            return self._json(401, {"error": "unauthorized"})
        if self.path.split("?")[0] != "/ready":
            return self._json(404, {"error": "not found"})
        s = self.server
        info = {"gpu": None, "vram_gb": None}
        if s.loaded:
            try:
                info = s.backend.gpu_info()
            except Exception:  # noqa: BLE001 - /ready must answer
                pass
        self._json(200, {"loaded": s.loaded, "gpu": info["gpu"], "vram_gb": info["vram_gb"], "error": s.error})

    def do_POST(self):
        if not self._authorized():
            return self._json(401, {"error": "unauthorized"})
        if self.path.split("?")[0] != "/paint":
            return self._json(404, {"error": "not found"})
        try:
            n = int(self.headers.get("Content-Length", ""))
        except ValueError:
            return self._json(400, {"error": "Content-Length is required"})
        if not 0 < n <= MAX_BODY:
            return self._json(400, {"error": f"the body must be 1..{MAX_BODY} bytes"})
        body = self.rfile.read(n)
        try:
            args = parse_request(body)
        except BadRequest as exc:
            return self._json(400, {"error": str(exc)})
        s = self.server
        if not s.loaded:
            return self._json(503, {"error": s.error or "the models are still loading"})
        try:
            with s.gpu_lock:
                img, meta = s.backend.paint(args.pop("control"), args.pop("prompt"), **args)
        except ValueError as exc:                 # e.g. a strength that leaves no denoising step
            return self._json(400, {"error": str(exc)})
        except Exception as exc:  # noqa: BLE001
            return self._json(500, {"error": f"{type(exc).__name__}: {exc}"})
        buf = io.BytesIO()
        Image.fromarray(img).save(buf, "PNG")
        self._send(200, buf.getvalue(), "image/png", {"X-Meta": json.dumps(meta)})


def main(argv=None) -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=8001)
    ap.add_argument("--fake", action="store_true", help="a backend without torch")
    a = ap.parse_args(argv)
    if a.fake:
        backend = FakeBackend()
    else:
        from wenart2.paint.zimage import ZImageBackend
        backend = ZImageBackend()
    server = Server((a.host, a.port), backend, os.environ.get("WENART2_PAINT_TOKEN") or None)
    server.start_loading()
    print(f"[paint] listening on {a.host}:{server.server_address[1]}, loading the models in a thread", flush=True)
    server.serve_forever()


if __name__ == "__main__":
    main()
