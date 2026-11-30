"""helm_40e_gpu_server.py -- Live HTTP model server for the GPU 40-Element Mouth.

Hosts one warm CTTNeuralMouthBackend checkpoint on CUDA/CPU behind optional Bearer token auth,
idle auto-shutdown watchdog, and standard GET /health + POST /speak endpoints.

CLAIM STATUS: ENGINEERED-NOT-VALIDATED.
"""
from __future__ import annotations

import argparse
import hashlib
import hmac
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import sys
import threading
import time
from typing import Any, Dict, Optional

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from helm_mouth_40e import Element40Coord  # noqa: E402
from helm_mouth_40e_neural import CTTNeuralMouthBackend  # noqa: E402


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


class Mouth40EServerState:
    def __init__(
        self,
        backend: CTTNeuralMouthBackend,
        weights_sha256: str,
        token: Optional[str],
        idle_timeout_s: float,
        checkpoint_tag: Optional[str] = None,
    ) -> None:
        self.backend = backend
        self.weights_sha256 = weights_sha256
        self.token = token
        self.checkpoint_tag = checkpoint_tag
        self.idle_timeout_s = float(idle_timeout_s)
        self.started_at = time.time()
        self.last_activity = self.started_at
        self.requests_served = 0
        self.infer_lock = threading.Lock()


def make_handler(state: Mouth40EServerState):
    class _Handler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
            sys.stderr.write(f"[40E-SRV] {self.address_string()} - {format % args}\n")

        def _send_json(self, code: int, payload: Dict[str, Any]) -> None:
            raw = json.dumps(payload).encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def _authorized(self) -> bool:
            if not state.token:
                return True
            hdr = self.headers.get("Authorization") or ""
            if not hdr.startswith("Bearer "):
                return False
            supplied = hdr[len("Bearer "):].strip()
            return hmac.compare_digest(supplied, state.token)

        def do_GET(self) -> None:  # noqa: N802
            if self.path.split("?", 1)[0] == "/health":
                now = time.time()
                self._send_json(
                    200,
                    {
                        "ok": True,
                        "device": str(state.backend.device),
                        "checkpoint_tag": state.checkpoint_tag,
                        "weights_sha256": state.weights_sha256,
                        "requests_served": state.requests_served,
                        "uptime_s": round(now - state.started_at, 3),
                        "idle_timeout_s": state.idle_timeout_s,
                    },
                )
                return
            self._send_json(404, {"ok": False, "error": "Not found"})

        def do_POST(self) -> None:  # noqa: N802
            if not self._authorized():
                self._send_json(401, {"ok": False, "error": "Unauthorized"})
                return
            path = self.path.split("?", 1)[0]
            if path == "/ear":
                try:
                    length = int(self.headers.get("Content-Length") or 0)
                    if length <= 0 or length > 262144:
                        self._send_json(400, {"ok": False, "error": f"Invalid body length: {length}"})
                        return
                    body = json.loads(self.rfile.read(length).decode("utf-8"))
                    t0 = time.perf_counter()
                    with state.infer_lock:
                        out_ear = state.backend.read_ear(str(body.get("text") or ""))
                        state.requests_served += 1
                        state.last_activity = time.time()
                    lat_ms = round((time.perf_counter() - t0) * 1000.0, 3)
                    self._send_json(200, {"ok": True, **out_ear, "latency_ms": lat_ms})
                except Exception as exc:
                    self._send_json(500, {"ok": False, "error": f"{type(exc).__name__}: {exc}"})
                return
            if path != "/speak":
                self._send_json(404, {"ok": False, "error": "Not found"})
                return
            try:
                length = int(self.headers.get("Content-Length") or 0)
                if length <= 0 or length > 262144:
                    self._send_json(400, {"ok": False, "error": f"Invalid body length: {length}"})
                    return
                body = json.loads(self.rfile.read(length).decode("utf-8"))
                coord = Element40Coord(
                    noetic=int(body["noetic"]),
                    domain=str(body["domain"]),
                    register=str(body["register"]),
                )
                t0 = time.perf_counter()
                with state.infer_lock:
                    text = state.backend.generate(
                        coord,
                        str(body.get("user_text") or ""),
                        body.get("receipt") or {},
                        fallback_text=str(body.get("fallback_text") or ""),
                        situation_override=body.get("situation_override"),
                        cue_override=body.get("cue_override"),
                        names_map=body.get("names_map"),
                    )
                    cue = state.backend.last_prompt_cue
                    sit = state.backend.last_situation
                    state.requests_served += 1
                    state.last_activity = time.time()
                lat_ms = round((time.perf_counter() - t0) * 1000.0, 3)
                self._send_json(
                    200,
                    {"ok": True, "text": text, "cue": cue, "situation": sit, "latency_ms": lat_ms},
                )
            except Exception as exc:
                self._send_json(500, {"ok": False, "error": f"{type(exc).__name__}: {exc}"})

    return _Handler


def main(argv: Optional[list[str]] = None) -> int:
    ap = argparse.ArgumentParser(description="Live HTTP GPU server for HELM 40-Element Mouth.")
    ap.add_argument("--weights", required=True, help="Path to fine-tuned final.pt checkpoint")
    ap.add_argument("--pkg-dir", default=None, help="Path to mouth_v2 package_source")
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=8740)
    ap.add_argument("--token", default=None)
    ap.add_argument("--top-p", type=float, default=0.9)
    ap.add_argument("--device", default=None)
    ap.add_argument("--checkpoint-tag", default=None, help="Optional checkpoint identifier reported by /health")
    ap.add_argument("--idle-timeout-seconds", type=float, default=5400.0)
    args = ap.parse_args(argv)

    wpath = Path(args.weights)
    w_sha = _sha256_file(wpath)
    tok = args.token if args.token is not None else ((os.environ.get("HELM_MOUTH_40E_SERVER_TOKEN") or "").strip() or None)
    backend = CTTNeuralMouthBackend(str(wpath), pkg_dir=args.pkg_dir, device=args.device, top_p=args.top_p)
    state = Mouth40EServerState(backend, w_sha, tok, args.idle_timeout_seconds, checkpoint_tag=args.checkpoint_tag)

    srv = ThreadingHTTPServer((args.host, args.port), make_handler(state))
    stop_flag = threading.Event()

    def _watchdog() -> None:
        while not stop_flag.wait(5.0):
            if state.idle_timeout_s > 0 and (time.time() - state.last_activity) > state.idle_timeout_s:
                sys.stderr.write(f"[40E-SRV] Idle timeout {state.idle_timeout_s}s reached; shutting down.\n")
                srv.shutdown()
                return

    if state.idle_timeout_s > 0:
        threading.Thread(target=_watchdog, daemon=True).start()

    print(
        json.dumps({"event": "listening", "host": args.host, "port": args.port, "device": str(backend.device), "checkpoint_tag": args.checkpoint_tag, "weights_sha256": w_sha}),
        flush=True,
    )
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        stop_flag.set()
        srv.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
