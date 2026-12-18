"""Client of the paint server (server.py). Reads out/pod.json ({"url", "token"}) and sends the token as
``Authorization: Bearer <token>`` to <url>/ready and <url>/paint. The token is never printed."""
from __future__ import annotations

import base64
import io
import json
import time
import urllib.error
import urllib.request
from pathlib import Path

import numpy as np
from PIL import Image

POD_JSON = Path("out") / "pod.json"


def png_bytes(arr) -> bytes:
    buf = io.BytesIO()
    Image.fromarray(np.asarray(arr, dtype=np.uint8)).save(buf, "PNG")
    return buf.getvalue()


class PaintClient:
    def __init__(self, url: str, token: str | None = None, timeout: float = 900.0):
        self.url, self.token, self.timeout = url.rstrip("/"), token, timeout

    @classmethod
    def from_pod_json(cls, path=POD_JSON, **kw) -> "PaintClient":
        try:
            pod = json.loads(Path(path).read_text(encoding="utf-8"))
            return cls(pod["url"], pod.get("token"), **kw)
        except (OSError, ValueError, KeyError) as exc:
            raise RuntimeError(f"cannot read the pod file {path} ({type(exc).__name__}); it must hold "
                               '{"url": ..., "token": ...}') from None

    def _request(self, path: str, body: bytes | None = None, timeout: float | None = None):
        req = urllib.request.Request(self.url + path, data=body, method="GET" if body is None else "POST")
        if body is not None:
            req.add_header("Content-Type", "application/json")
        if self.token:
            req.add_header("Authorization", f"Bearer {self.token}")
        try:
            with urllib.request.urlopen(req, timeout=timeout or self.timeout) as resp:
                return resp.read(), resp.headers
        except urllib.error.HTTPError as exc:
            try:
                msg = json.loads(exc.read()).get("error", "")
            except ValueError:
                msg = ""
            raise RuntimeError(f"the paint server answered {exc.code}: {msg}") from None
        except urllib.error.URLError as exc:
            raise RuntimeError(f"cannot reach the paint server: {exc.reason}") from None

    def ready(self) -> dict:
        body, _ = self._request("/ready", timeout=30)
        return json.loads(body)

    def wait_ready(self, seconds: float = 1800.0, poll: float = 5.0) -> dict:
        """Poll /ready until the models are loaded; RuntimeError when the server reports a load error or time is up."""
        end = time.time() + seconds
        while True:
            state = self.ready()
            if state["error"]:
                raise RuntimeError(f"the paint server failed to load: {state['error']}")
            if state["loaded"]:
                return state
            if time.time() > end:
                raise RuntimeError("the paint server is still loading")
            time.sleep(poll)

    def paint(self, control, prompt: str, *, init=None, strength: float = 1.0, control_scale: float = 0.9,
              steps: int = 8, seed: int = 0, width: int | None = None, height: int | None = None):
        """``(uint8 H x W x 3, meta)``. ``control`` and ``init`` are uint8 arrays; the size defaults to the control's."""
        height = height or control.shape[0]
        width = width or control.shape[1]
        b64 = lambda a: None if a is None else base64.b64encode(png_bytes(a)).decode()  # noqa: E731
        body = json.dumps({"prompt": prompt, "control_png": b64(control), "init_png": b64(init),
                           "strength": strength, "control_scale": control_scale, "steps": steps, "seed": seed,
                           "width": width, "height": height}).encode()
        data, headers = self._request("/paint", body)
        meta = json.loads(headers.get("X-Meta") or "{}")
        return np.asarray(Image.open(io.BytesIO(data)).convert("RGB")), meta
