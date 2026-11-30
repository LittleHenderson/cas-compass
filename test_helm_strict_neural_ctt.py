"""Tests for strict zero-template neural CTT Ear + Mouth wiring and --model s3-large launcher."""
from __future__ import annotations

import contextlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import io
import json
from pathlib import Path
import threading

import helm_chat
import helm_mouth_40e
from scripts import launch_helm_live_gpu_session as launcher


def test_strict_neural_disconnected_blocks_encyclopedic_template(monkeypatch):
    monkeypatch.setenv("HELM_STRICT_NEURAL", "1")
    monkeypatch.setenv("HELM_MOUTH_40E", "1")
    monkeypatch.delenv("HELM_MOUTH_40E_SERVER_URL", raising=False)
    monkeypatch.delenv("HELM_MOUTH_40E_WEIGHTS", raising=False)

    sess = helm_chat.HELMConversationalSession()
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        sess.handle_turn("yo what's up?")
    reply = sess.memory.turns[-1].helm_response
    assert "encyclopedic" not in reply.lower()
    assert "No live neural CTT model is connected" in reply
    assert sess.memory.turns[-1].intent == "STRICT_NEURAL_CTT"


def test_strict_neural_routes_casual_turn_to_ear_and_mouth_http(monkeypatch):
    seen = {"ear": [], "speak": []}

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, format, *args):  # noqa: A002
            return

        def do_GET(self):  # noqa: N802
            body = json.dumps({"ok": True, "device": "cpu"}).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_POST(self):  # noqa: N802
            n = int(self.headers.get("Content-Length") or 0)
            payload = json.loads(self.rfile.read(n).decode("utf-8"))
            if self.path == "/ear":
                seen["ear"].append(payload)
                resp = {"ok": True, "complete": True, "tokens": ["NONE"], "filled": "NONE", "is_none": True}
            elif self.path == "/speak":
                seen["speak"].append(payload)
                resp = {
                    "ok": True,
                    "text": "Not much on my end, just here and ready. What's up with you?",
                    "cue": payload.get("cue_override") or payload.get("user_text"),
                    "situation": "ANSWER",
                }
            else:
                self.send_response(404)
                self.end_headers()
                return
            raw = json.dumps(resp).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

    srv = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    port = srv.server_address[1]
    th = threading.Thread(target=srv.serve_forever, daemon=True)
    th.start()
    try:
        monkeypatch.setenv("HELM_STRICT_NEURAL", "1")
        monkeypatch.setenv("HELM_CTT_EAR", "1")
        monkeypatch.setenv("HELM_MOUTH_40E", "1")
        monkeypatch.setenv("HELM_MOUTH_40E_SERVER_URL", f"http://127.0.0.1:{port}")

        sess = helm_chat.HELMConversationalSession()
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            sess.handle_turn("yo what's up?")
        reply = sess.memory.turns[-1].helm_response
        assert reply == "Not much on my end, just here and ready. What's up with you?"
        assert seen["ear"] == [{"text": "yo what's up?"}]
        assert len(seen["speak"]) == 1
        assert seen["speak"][0]["cue_override"] == "yo what's up?"
        assert sess.last_ctt_ear["filled"] == "NONE"
    finally:
        srv.shutdown()
        srv.server_close()


def test_mouth_40e_strict_mode_preserves_raw_neural_text_without_template_fallback():
    m = helm_mouth_40e.Mouth40E()
    res = m.speak(
        {},
        "Hardcoded fallback text that must not appear.",
        user_text="yo what's up?",
        neural_fn=lambda coord, u, r: "Not much on my end, just here and ready.",
        strict_neural_only=True,
    )
    assert res.source == "neural_ctt"
    assert res.fallback_used is False
    assert "Hardcoded fallback text" not in res.text


def test_launcher_s3_large_preset_sha256():
    ap = launcher.build_arg_parser()
    args = ap.parse_args(["--model", "s3-large", "--ui"])
    wpath, tag, sha = launcher.resolve_launch_weights_spec(args)
    assert tag == "S3_Large_6000_40e"
    assert str(wpath).replace("\\", "/").endswith("S3_Large_6000_40e/final.pt")
    assert sha == "c99dde059a00ce41567be9773805d9b1370b7397f74ef40d29fb1021e8fa4a46"

    args2 = ap.parse_args(["--model", "s3-large-m2"])
    wpath2, tag2, sha2 = launcher.resolve_launch_weights_spec(args2)
    assert tag2 == "S3_Large_M2_v2"
    assert str(wpath2).replace("\\", "/").endswith("S3_Large_M2_v2/final.pt")
    assert sha2 == "6a80371bdfeba20d1683b7562ef6525b35811c75c3a719afb0b33625b81d5f94"
