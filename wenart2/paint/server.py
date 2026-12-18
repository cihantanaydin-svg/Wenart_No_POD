"""The paint server (runs on the GPU pod; scripts/pod_start.sh starts it). Standard library HTTP, 127.0.0.1:8001.

  GET  /ready  -> {"loaded", "gpu", "vram_gb", "error", "active", "models": {name: {"downloaded", "loaded", "error"}},
                   "notes": {name: text}}   ("loaded" is Z-Image, as before; "active" is the model on the GPU)
  POST /paint  JSON {model, prompt, control_png, steps, seed, width, height, ...} (the PNGs base64) -> PNG bytes, the
               meta as JSON in the header X-Meta. model "zimage" (default) also takes init_png, strength,
               control_scale (steps default 8). model "klein" takes ref_pngs (a list of style references) and
               guidance (steps default 4, guidance 1.0); control_png is its guide image.
  A bad request gets 400 {"error"}; the models still loading 503; a wrong token 401; a paint that fails 500.

Z-Image loads in a thread at start; klein on its first request. One model sits on the GPU: the other is parked on the
CPU first. If the file in WENART2_KLEIN_NOTE exists, its text is shown under notes.klein. If the environment has WENART2_PAINT_TOKEN, every request needs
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
from pathlib import Path

import numpy as np
from PIL import Image

from wenart2.paint.klein import MAX_IMAGES as MAX_KLEIN_IMAGES

MAX_BODY = 256 * 2 ** 20
MAX_SIDE = 2560
MODELS = ("zimage", "klein")


class FakeBackend:
    """No torch: the control image brightened, at the asked size. Same interface as ZImageBackend."""

    def __init__(self):
        self.events = []                          # load / park / unpark, in order (tests)

    def load(self) -> None:
        self.events.append("load")

    def park(self) -> None:
        self.events.append("park")

    def unpark(self) -> None:
        self.events.append("unpark")

    def downloaded(self) -> bool:
        return True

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


class FakeKleinBackend(FakeBackend):
    """No torch: the mean of the images (guide first) at the asked size. Same interface as KleinBackend."""

    def paint(self, images, prompt, *, steps=4, guidance=1.0, seed=0, width, height):
        if width % 16 or height % 16:
            raise ValueError("width and height must be multiples of 16")
        mean = np.mean([np.asarray(Image.fromarray(a).resize((width, height)), dtype=np.float32) for a in images],
                       axis=0)
        return mean.astype(np.uint8), {"backend": "fake-klein", "images": len(images), "width": width,
                                       "height": height, "steps": steps, "guidance": guidance, "seed": seed}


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
    """The validated arguments of ``backend.paint`` from the JSON body, plus ``model``; BadRequest otherwise."""
    try:
        req = json.loads(body)
    except ValueError:
        raise BadRequest("the body is not JSON") from None
    if not isinstance(req, dict):
        raise BadRequest("the body must be a JSON object")
    prompt = req.get("prompt")
    if not isinstance(prompt, str) or not prompt.strip():
        raise BadRequest("prompt must be a non-empty string")
    model = req.get("model", "zimage")
    if model not in MODELS:
        raise BadRequest(f"model must be one of {', '.join(MODELS)}")
    width = _number(req, "width", None, int, 64, MAX_SIDE)
    height = _number(req, "height", None, int, 64, MAX_SIDE)
    if width % 16 or height % 16:
        raise BadRequest("width and height must be multiples of 16")
    control = _png("control_png", req.get("control_png"), required=True)
    common = {"model": model, "prompt": prompt, "width": width, "height": height,
              "seed": _number(req, "seed", 0, int, 0, 2 ** 63 - 1)}
    if model == "klein":
        for key in ("init_png", "strength", "control_scale"):
            if req.get(key) is not None:
                raise BadRequest(f"{key} is not used by model klein")
        refs = req.get("ref_pngs") or []
        if not isinstance(refs, list) or len(refs) + 1 > MAX_KLEIN_IMAGES:
            raise BadRequest(f"ref_pngs must be a list of at most {MAX_KLEIN_IMAGES - 1} base64 PNGs")
        images = [control] + [_png(f"ref_pngs[{i}]", r, required=True) for i, r in enumerate(refs)]
        return {**common, "images": images, "steps": _number(req, "steps", 4, int, 1, 50),
                "guidance": _number(req, "guidance", 1.0, float, 0.0, 20.0)}
    for key in ("ref_pngs", "guidance"):
        if req.get(key):
            raise BadRequest(f"{key} is only used by model klein")
    return {**common, "control": control, "init": _png("init_png", req.get("init_png")),
            "strength": _number(req, "strength", 1.0, float, 0.01, 1.0),
            "control_scale": _number(req, "control_scale", 0.9, float, 0.0, 2.0),
            "steps": _number(req, "steps", 8, int, 1, 50)}


class Server(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, addr, backend, token=None, klein=None, klein_note_file=None):
        super().__init__(addr, Handler)
        self.backends = {"zimage": backend, **({"klein": klein} if klein is not None else {})}
        self.token, self.klein_note_file = token, klein_note_file
        self.loaded, self.error = False, None     # Z-Image, loaded in a thread at start
        self.on_gpu = None                        # the model on the GPU now
        self.seen = set()                         # models loaded at least once (the rest are parked on the CPU)
        self.errors = {}                          # load errors of the other models
        self.gpu_lock = threading.Lock()          # one paint (or model swap) at a time

    @property
    def backend(self):
        return self.backends["zimage"]

    def load(self) -> None:
        try:
            with self.gpu_lock:
                self.backend.load()
                self.seen.add("zimage")
                self.on_gpu = "zimage"
            self.loaded = True
        except Exception as exc:  # noqa: BLE001 - reported by /ready
            self.error = f"{type(exc).__name__}: {exc}"

    def start_loading(self) -> threading.Thread:
        t = threading.Thread(target=self.load, daemon=True)
        t.start()
        return t

    def activate(self, name: str):
        """The backend of ``name`` on the GPU, the other parked first. Call with gpu_lock held."""
        if name not in self.backends:
            raise ValueError(f"model {name} is not served here")
        be = self.backends[name]
        if self.on_gpu == name:
            return be
        if self.on_gpu is not None:
            self.backends[self.on_gpu].park()
            self.on_gpu = None
        try:
            if name in self.seen:
                be.unpark()
            else:
                be.load()
                self.seen.add(name)
        except Exception as exc:  # noqa: BLE001 - /ready shows it
            self.errors[name] = f"{type(exc).__name__}: {exc}"
            raise
        self.errors.pop(name, None)
        self.on_gpu = name
        return be

    def models_state(self) -> dict:
        out = {}
        for name, be in self.backends.items():
            try:
                downloaded = be.downloaded()
            except Exception:  # noqa: BLE001 - /ready must answer
                downloaded = None
            err = self.error if name == "zimage" else self.errors.get(name)
            out[name] = {"downloaded": downloaded, "loaded": name in self.seen, "error": err}
        return out

    def notes(self) -> dict:
        try:
            text = Path(self.klein_note_file).read_text(encoding="utf-8").strip() if self.klein_note_file else ""
        except OSError:
            text = ""
        return {"klein": text} if text else {}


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
        self._json(200, {"loaded": s.loaded, "gpu": info["gpu"], "vram_gb": info["vram_gb"], "error": s.error,
                         "active": s.on_gpu, "models": s.models_state(), "notes": s.notes()})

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
        name = args.pop("model")
        if name not in s.backends:
            return self._json(400, {"error": f"model {name} is not served here"})
        prompt = args.pop("prompt")
        try:
            with s.gpu_lock:
                be = s.activate(name)
                if name == "klein":
                    img, meta = be.paint(args.pop("images"), prompt, **args)
                else:
                    img, meta = be.paint(args.pop("control"), prompt, **args)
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
        backend, klein = FakeBackend(), FakeKleinBackend()
    else:
        from wenart2.paint.klein import KleinBackend
        from wenart2.paint.zimage import ZImageBackend
        backend, klein = ZImageBackend(), KleinBackend()
    server = Server((a.host, a.port), backend, os.environ.get("WENART2_PAINT_TOKEN") or None, klein,
                    os.environ.get("WENART2_KLEIN_NOTE"))
    server.start_loading()
    print(f"[paint] listening on {a.host}:{server.server_address[1]}, loading the models in a thread", flush=True)
    server.serve_forever()


if __name__ == "__main__":
    main()
