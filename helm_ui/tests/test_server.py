"""HELM UI v0 server tests: endpoints answer, the turn path round-trips a stock statement, and nothing writes to
HELM's state except the turn path. Run:  python -m pytest helm_ui/tests -q"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

import pytest

UI_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(UI_DIR))
import server  # noqa: E402

from fastapi.testclient import TestClient  # noqa: E402

STOCK = "We have 12 cups of flour and 9 cups of water."
CYCLE = "Ω_a needs Ω_b first. Ω_b needs Ω_a first."


@pytest.fixture()
def rig(tmp_path):
    bridge = server.HelmBridge(session_dir=str(tmp_path / "sessions"), allow_tools=False)
    if bridge.session is None:
        pytest.skip("HELM chat did not load here: " + bridge.wiring.get("chat", ""))
    return bridge, TestClient(server.create_app(bridge)), tmp_path


def snapshot(bridge):
    s = bridge.session
    brain = s.loop.brain
    return json.dumps({
        "turns": len(s.memory.turns),
        "store_writes": len(s.loop.cube_store.write_history) if s.loop.cube_store is not None else None,
        "stock": {k: str(v) for k, v in s.loop.stock.items()},
        "absent": sorted(s.loop.declared_absent),
        "recipes": {p: brain.requirements(p) for p in brain.products},
        "facts": list(s.memory.context.user_facts),
        "trace": len(s.loop.trace),
        "turn_count": s.turn_count,
    }, sort_keys=True, default=str)


def test_index_and_static_answer(rig):
    _, c, _ = rig
    assert c.get("/").status_code == 200
    for f in ("app.js", "styles.css"):
        assert c.get(f"/static/{f}").status_code == 200


def test_state_answers_and_is_honest(rig):
    _, c, _ = rig
    st = c.get("/state").json()
    assert st["wiring"]["chat"] == "wired"
    assert st["wiring"]["tools"] == "off in this window"
    assert st["wiring"]["eye_live_session"].startswith("not wired")
    assert st["knows"]["stock"] == [] and st["knows"]["your_facts"] == []
    assert {r["product"] for r in st["knows"]["recipes"]} >= {"Bread"}
    marks = {c_["mark"] for c_ in st["claims"]}
    assert marks <= set(server.MARK.values())
    assert "✅" not in marks          # nothing on screen has earned a confirmed-win marker
    assert any(c_["word"] == "NOT WIRED" for c_ in st["claims"])


def test_turn_round_trips_one_stock_statement(rig):
    bridge, c, tmp = rig
    r = c.post("/turn", json={"text": STOCK}).json()
    assert r["ok"] and r["recorded"]
    rec = r["record"]
    assert rec["status_word"] == "INVENTORY_RECORDED"
    assert rec["status_plain"] == "Stock noted"
    assert "item_flour" in rec["cubes_written"] and "item_water" in rec["cubes_written"]
    assert rec["loop"]["checked_form"] == "There is 12 of Ω_Flour. There is 9 of Ω_Water."
    assert rec["loop"]["receipt_hash"] == rec["receipt_hash"]
    assert rec["loop"]["rpm_gate"]["code"] == "NOTHING_BLOCKED"
    assert "12 cups of flour" in r["reply"]
    stock = {s["name"]: s for s in c.get("/state").json()["knows"]["stock"]}
    assert stock["Flour"]["amount"] == "12" and stock["Water"]["amount"] == "9"
    assert stock["Flour"]["unit"] == "cups"
    hist = c.get("/history").json()
    assert len(hist) == 1 and hist[0]["you_said"] == STOCK and hist[0]["record"]["receipt_hash"] == rec["receipt_hash"]
    logs = list((tmp / "sessions").glob("*.jsonl"))       # the session log went to the given folder only
    assert len(logs) == 1 and STOCK in logs[0].read_text(encoding="utf-8")


def test_no_write_outside_the_turn_path(rig):
    bridge, c, _ = rig
    c.post("/turn", json={"text": STOCK})
    before = snapshot(bridge)
    assert c.get("/state").status_code == 200
    assert c.get("/history").status_code == 200
    assert c.get("/dials").status_code == 200
    assert c.post("/dials", json={"preset": "EXPLORATORY"}).json()["mode"] == "EXPLORATORY"
    assert c.post("/dials", json={"K": 12}).json()["values"]["K"] == 12
    assert c.post("/plan", json={"text": "Write the code for auth.py, verify the tests pass, then commit it to git."}).status_code == 200
    c.get("/eye/scan", params={"world": "clean"})
    for cmd in ("exit", "mode", "help", "history", "dials"):
        r = c.post("/turn", json={"text": cmd}).json()
        assert r["recorded"] is False
    assert snapshot(bridge) == before


def test_tool_actions_stay_off(rig):
    bridge, c, _ = rig
    target = server.REPO / "helm_ui_probe_should_not_exist.py"
    assert not target.exists()
    r = c.post("/turn", json={"text": "Write a python helper helm_ui_probe_should_not_exist.py and check git status."}).json()
    assert r["recorded"]
    assert r["record"]["route"] == "AGENTIC_GOAL" and r["record"]["tools_off"] is True
    assert r["record"]["gate"] == "GATE_CLAMPED"
    assert not target.exists()


def test_dials_reject_out_of_range(rig):
    _, c, _ = rig
    before = c.get("/dials").json()["values"]
    r = c.post("/dials", json={"R": 3})
    assert r.status_code == 422 and "R must be" in r.json()["error"]
    assert c.get("/dials").json()["values"] == before
    assert c.post("/dials", json={"preset": "nope"}).status_code == 422


def test_planner_orders_and_refuses_a_cycle(rig):
    _, c, _ = rig
    ok = c.post("/plan", json={"text": "Write the code for auth.py, verify the tests pass, then commit it to git."}).json()
    assert ok["ok"] and ok["refused"] is False
    assert ok["plan"]["order"] == ["synthesize", "verify", "git"]
    assert all(s["gate_verdict"] == "PROCEED" for s in ok["dry_run"]["steps"])
    assert all(e["source"] for e in ok["plan"]["edges"])
    cyc = c.post("/plan", json={"text": CYCLE}).json()
    assert cyc["refused"] is True and cyc["code"] == "PLAN_CYCLE" and cyc["stage"] == "plan"


def test_planner_keeps_every_action_across_two_before_sentences(rig):
    # Defect found by this page (2026-10-19): the second sentence's action ("write the code") was dropped.
    _, c, _ = rig
    text = "Before you commit to git, verify the tests pass. Before you verify the tests, write the code for auth.py."
    r = c.post("/plan", json={"text": text}).json()
    assert r["ok"] and r["refused"] is False
    assert r["plan"]["order"] == ["synthesize", "verify", "git"]


def test_dials_command_reads_the_real_dial(rig):
    # Defect found by this page (2026-10-19): 'dials' crashed on a missing `dial_params` attribute.
    _, c, _ = rig
    c.post("/dials", json={"K": 12})
    r = c.post("/turn", json={"text": "dials"}).json()
    assert r["ok"] is True and r["recorded"] is False
    assert "Candidate Breadth (K)     : 12" in r["reply"]


def test_bees_reply_repeats_only_what_was_said(rig):
    # Defect found by this page (2026-10-19): any bee message got a hard-coded "south of France" reply.
    _, c, _ = rig
    r = c.post("/turn", json={"text": "My grandfather kept bees."}).json()
    assert r["recorded"]
    assert "france" not in r["reply"].lower() and "beekeeping" not in r["reply"].lower()
    assert "My grandfather kept bees" in r["reply"]


def test_session_folder_is_made_on_first_write_only(rig):
    # Defect found by this page (2026-10-19): starting a session made an empty sessions/ folder at the repo root.
    _, c, tmp = rig
    assert not (tmp / "sessions").exists()          # nothing written yet, so no folder yet
    c.post("/turn", json={"text": "Hello"})
    assert len(list((tmp / "sessions").glob("*.jsonl"))) == 1


def test_eye_scan_reads_only(rig):
    _, c, _ = rig
    if not (server.U3_DIR / "eye_scan.py").is_file():
        pytest.skip("U3 scanner folder not on this machine")
    rep = c.get("/eye/scan", params={"world": "fault"}).json()
    assert rep["ok"] and rep["eye_writes_to_brain"] == 0 and rep["whisper_writes"] == 0
    assert rep["findings"] and rep["salt"] == "dev"
    assert any(s["kind"] == "FINDING" for s in rep["plain"])
    assert c.get("/state").json()["eye_last"]["world_id"] == rep["world_id"]
    assert c.get("/eye/scan", params={"world": "other"}).json()["ok"] is False


def test_missing_parts_fail_soft(rig, monkeypatch, tmp_path):
    _, c, _ = rig
    monkeypatch.setattr(server, "U3_DIR", tmp_path / "nowhere")
    monkeypatch.setattr(server, "RB_I3_READING", tmp_path / "nowhere" / "READING.json")
    assert c.get("/eye/scan").json() == {"ok": False, "wired": False,
                                         "reason": f"not wired: {tmp_path / 'nowhere'} not found"}
    p = c.get("/state").json()["pairing"]
    assert p["wired"] is False and p["reason"].startswith("not wired")


def test_demo_page_is_self_contained():
    page = (UI_DIR / "demo" / "index.html").read_text(encoding="utf-8")
    assert "window.HELM_DEMO = " in page and "/static/" not in page
    data = json.loads(re.search(r"window\.HELM_DEMO = (.*?);</script>", page, re.S).group(1).replace("<\\/", "</"))
    assert data["turns"] and all(t["response"]["recorded"] for t in data["turns"])
    words = [t["response"]["record"]["status_word"] for t in data["turns"]]
    assert "INVENTORY_RECORDED" in words
    assert data["eye"]["clean"]["ok"] and data["plans"][-1]["code"] == "PLAN_CYCLE"


def test_m1_live_eye_reads_active_session_with_zero_writes(rig):
    bridge, c, _ = rig
    c.post("/turn", json={"text": STOCK})
    before = snapshot(bridge)
    rep = c.get("/eye/live").json()
    assert rep["ok"] is True and rep["wired"] is True and rep["world"] == "live"
    assert rep["eye_writes_to_brain"] == 0 and rep["whisper_writes"] == 0
    assert rep["pure_read_verified"] is True
    assert rep["before_digest"] == rep["after_digest"]
    assert rep["turns_scanned"] == 1 and rep["stock_items_checked"] == 2
    assert c.get("/eye/scan", params={"world": "live"}).json()["scan_digest"] == rep["scan_digest"]
    assert snapshot(bridge) == before


def test_m1_live_eye_detects_drift_and_reflexive_loop_without_writing(rig):
    bridge, c, _ = rig
    for _ in range(4):
        c.post("/turn", json={"text": "Who will win the football game next year?"})
    # Deliberately introduce memory_inventory drift only (without calling internal brain writes via endpoints)
    bridge.session.memory.context.inventory["Flour"] = "999"
    before = snapshot(bridge)
    rep = c.get("/eye/live").json()
    assert rep["ok"] is True and rep["eye_writes_to_brain"] == 0 and rep["whisper_writes"] == 0
    assert rep["pure_read_verified"] is True
    codes = {f["code"] for f in rep["findings"]}
    assert "STOCK_MIRROR_DRIFT" not in codes  # loop.stock is empty; verify missing inventory drift check when stock present
    c.post("/turn", json={"text": STOCK})
    bridge.session.memory.context.inventory["Flour"] = "999"
    before2 = snapshot(bridge)
    rep2 = c.get("/eye/live").json()
    assert rep2["pure_read_verified"] is True
    assert any(f["code"] == "STOCK_MIRROR_DRIFT" for f in rep2["findings"])
    assert len(rep2["whispers"]) >= 1
    assert snapshot(bridge) == before2


def test_m1_switchboard_defaults_off_and_toggles_cleanly(rig):
    bridge, c, _ = rig
    sw0 = c.get("/switches").json()
    assert sw0["ok"] is True and sw0["live_m1"] is False
    assert len(sw0["items"]) == 11
    assert all(item["enabled"] is False for item in sw0["items"])
    assert c.post("/switches", json={"switches": {"NO_SUCH_SWITCH": True}}).status_code == 422

    res = c.post("/switches", json={"live_m1": True, "switches": {"HELM_MOUTH_40E": True, "HELM_TALK": True}}).json()
    assert res["ok"] is True and res["live_m1"] is True
    by_k = {i["key"]: i["enabled"] for i in res["items"]}
    assert by_k["HELM_MOUTH_40E"] is True and by_k["HELM_TALK"] is True
    assert bridge.session.talk is not None and bridge.session.mouth_40e is not None

    turn_res = c.post("/turn", json={"text": STOCK}).json()
    assert turn_res["ok"] is True and "live_eye" in turn_res
    assert turn_res["live_eye"]["eye_writes_to_brain"] == 0
    assert turn_res["live_eye"]["pure_read_verified"] is True
    assert "mouth_40e" in turn_res["record"]


def test_m1_mouth_status_and_live_gpu_health_probe(rig):
    import threading
    from http.server import BaseHTTPRequestHandler, HTTPServer

    class _HealthHandler(BaseHTTPRequestHandler):
        def log_message(self, format, *args):
            return

        def do_GET(self):
            if self.path == "/health":
                body = json.dumps({
                    "ok": True,
                    "device": "cuda:0",
                    "checkpoint_tag": server.PROMOTED_GPU_TAG,
                    "weights_sha256": server.PROMOTED_GPU_SHA256,
                    "requests_served": 3,
                }).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
            else:
                self.send_response(404)
                self.end_headers()

    srv = HTTPServer(("127.0.0.1", 0), _HealthHandler)
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    try:
        bridge, c, _ = rig
        assert c.post("/mouth/config", json={"server_url": "ftp://invalid"}).status_code == 422
        url = f"http://127.0.0.1:{srv.server_address[1]}"
        cfg = c.post("/mouth/config", json={"server_url": url, "server_token": "secret-tok", "enabled": True, "probe": True}).json()
        assert cfg["ok"] is True and cfg["mode"] == "live_gpu_http"
        assert cfg["token_configured"] is True and "secret-tok" not in json.dumps(cfg)
        assert cfg["health"]["connected"] is True and cfg["health"]["matches_promoted_v3"] is True
        assert cfg["health"]["checkpoint_tag"] == "A4-s1-40E-v3"
        before = snapshot(bridge)
        st = c.get("/mouth/status", params={"probe": True}).json()
        assert st["health"]["connected"] is True and "secret-tok" not in json.dumps(st)
        assert snapshot(bridge) == before
    finally:
        srv.shutdown()
        srv.server_close()
        t.join(timeout=2)


def test_m1_receipt_export_is_read_only_and_digest_verifiable(rig):
    bridge, c, _ = rig
    c.post("/turn", json={"text": STOCK})
    c.post("/turn", json={"text": "How much bread can we make?"})
    before = snapshot(bridge)
    bundle = c.get("/receipts/export").json()
    assert bundle["schema"] == "helm_ui_session_receipt_export/1"
    assert bundle["promoted_gpu_checkpoint"] == "A4-s1-40E-v3"
    assert bundle["turn_count"] == 2 and len(bundle["turns"]) == 2
    assert server.verify_receipt_export(bundle) is True
    tampered = dict(bundle, turn_count=99)
    assert server.verify_receipt_export(tampered) is False
    assert snapshot(bridge) == before


def test_m1_live_mode_flag_updates_wiring_honestly(tmp_path):
    live_bridge = server.HelmBridge(session_dir=str(tmp_path / "sessions"), allow_tools=False, live_m1=True)
    if live_bridge.session is None:
        pytest.skip("HELM chat did not load here")
    c = TestClient(server.create_app(live_bridge))
    st = c.get("/state").json()
    assert st["wiring"]["eye_live_session"].startswith("wired")
    assert st["switches"]["live_m1"] is True
    assert any(cl["word"] == "READ ONLY LIVE" for cl in st["claims"])
    assert any(cl["word"] == "NOT WIRED" for cl in st["claims"])
    assert "✅" not in {cl["mark"] for cl in st["claims"]}



def test_m0_m8_milestone_lab_endpoints_and_page(rig):
    bridge, c, _ = rig
    before = snapshot(bridge)

    pg = c.get("/milestones")
    assert pg.status_code == 200 and "Milestone Lab" in pg.text

    cat = c.get("/api/milestones").json()
    assert cat["ok"] is True
    ids = [m["id"] for m in cat["catalog"]]
    assert ids == ["M0", "M1", "M2", "M3", "M4", "M5", "M6", "M7", "M8"]

    run_all = c.post("/api/milestones/run", json={"milestone": "ALL"}).json()
    assert run_all["ok"] is True
    rep = run_all["report"]
    assert rep["total_milestones"] == 9
    for mid in ("M0", "M1", "M3", "M4", "M5", "M6", "M7", "M8"):
        assert rep["results"][mid]["passed"] is True

    assert c.post("/api/milestones/run", json={"milestone": "M99"}).status_code == 422

    for item in cat["catalog"]:
        tr = c.post("/api/milestones/try", json={"milestone": item["id"], "payload": item["presets"][0]["payload"]}).json()
        assert tr["ok"] is True
        assert len(tr["result"]["receipt_sha256"]) == 64

    assert snapshot(bridge) == before
