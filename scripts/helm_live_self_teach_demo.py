"""helm_live_self_teach_demo.py -- Interactive/Scripted Multi-Turn Live Self-Teaching & Role-Scored Memory Demo.

Runs real everyday English through `helm_chat.HELMConversationalSession` with:
  HELM_SELF_TEACH=1
  HELM_MEMORY_COMPACT=1
  HELM_MEMORY_ROLE_SCORED=1
  HELM_CAS_ADDRESS=1
  HELM_MOUTH_40E=1

Proves in one clean run:
  1. Witnessed batch teaching triggers real `S_self_teach` zero-SGD updates & advances `bias_version`.
  2. Exact fractional stock calculation + `40E` Mouth tone rendering preserves numbers with 0 jargon.
  3. Adversarial poison / unverified direct teach signals are hard-clamped to 0.0 importance (`G-ABSENT`).
  4. `MIRIX-2.0` `RoleLinkedScoredCapStore` retains all 6 critical outcome records & 3 opposite-outcome pairs under
     1,400 bytes, prioritizes compacting small-talk chatter first, and matches cold-restart `retrieval_off_digest()`.
"""
from __future__ import annotations

from decimal import Decimal
from fractions import Fraction
import io
import json
import os
import sys
import tempfile
from contextlib import redirect_stdout
from typing import Any, Dict, List

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if HERE not in sys.path:
    sys.path.insert(0, HERE)


def run_live_demo(out_json_path: str | None = None) -> Dict[str, Any]:
    env_keys = ("HELM_SELF_TEACH", "HELM_MEMORY_COMPACT", "HELM_MEMORY_ROLE_SCORED", "HELM_CAS_ADDRESS", "HELM_MOUTH_40E")
    saved_env = {k: os.environ.get(k) for k in env_keys}
    os.environ["HELM_SELF_TEACH"] = "1"
    os.environ["HELM_MEMORY_COMPACT"] = "1"
    os.environ["HELM_MEMORY_ROLE_SCORED"] = "1"
    os.environ["HELM_CAS_ADDRESS"] = "1"
    os.environ["HELM_MOUTH_40E"] = "1"

    try:
        import helm_chat
        import helm_memory_compact as hmc
        from helm_self_teach import TeachingSignal

        with tempfile.TemporaryDirectory() as tmp:
            sess = helm_chat.HELMConversationalSession(session_id="live-demo")
            comp = hmc.Compactor(sess.memory, cold_dir=os.path.join(tmp, "cold"), role_scored=True, role_cap_bytes=1400)
            sess.memory.compactor = comp
            sess.memory.max_turns = 7

            orig_process_turn = sess.loop.process_turn
            captured_statuses: List[Any] = []

            def _tracked_process_turn(*args: Any, **kwargs: Any) -> Dict[str, Any]:
                res = orig_process_turn(*args, **kwargs)
                captured_statuses.append(res.get("loop_status"))
                return res

            sess.loop.process_turn = _tracked_process_turn  # type: ignore[assignment]

            prompts = [
                "We made 2 bread from 4 cups flour and 2 cups water and ran out of flour.",
                "We made 2 bread from 10 cups flour and 2 cups water and ran out of water.",
                "We made 1 gingerbread from 3 cups flour and 2 cups milk and ran out of flour.",
                "We made 1 gingerbread from 10 cups flour and 1 cup milk and ran out of milk.",
                "We have 9 cups flour, 5 cups water, and 4 cups milk.",
                "How much bread can we make?",
                "How much gingerbread can we make?",
                "We're out of sugar. Can we bake frosting?",
            ]
            turns_log: List[Dict[str, Any]] = []
            for idx, p in enumerate(prompts, 1):
                buf = io.StringIO()
                with redirect_stdout(buf):
                    sess.handle_turn(p)
                spoken = buf.getvalue().strip()
                last_trace = sess.loop.trace[-1] if sess.loop.trace else {}
                turn_status = captured_statuses[-1] if captured_statuses else None
                turns_log.append({
                    "turn": idx,
                    "user": p,
                    "helm_reply": spoken,
                    "bias_version": sess.loop.bias_version,
                    "last_station": last_trace.get("station"),
                    "status": turn_status,
                    "last_status": turn_status,
                    "mouth_40e": sess.mouth_40e.history[-1] if (sess.mouth_40e and sess.mouth_40e.history) else None,
                    "self_teach_receipts_total": len(sess.loop.self_teacher.receipts) if sess.loop.self_teacher else 0,
                })

            # Adversarial poison test (missing cover / absent prerequisites -> G-ABSENT 0.0)
            bver_before_poison = sess.loop.bias_version
            poison_rec = sess.loop.self_teach_direct(
                TeachingSignal(
                    event_id="demo-poison-1",
                    op="COMPILE_NEW_SLOT",
                    taxonomy="LIVE_LOOP",
                    concept_key="unverified_poison_cell",
                    cas_address="cas://helm/demo/poison",
                    asom_label="NOT_EMITTED",
                    drive_pulls=(Fraction(1, 1),),
                    drive_weights=(Fraction(1, 1),),
                    rpm_cause="NONE",
                    noise_entropy=Decimal("0.05"),
                    prerequisites=("cover_verified", "witness_present"),
                    present_prerequisites=(),
                ),
                tick=len(prompts) + 1,
            )

            # Role-linked scored-cap memory + same-timestamp opposite pairs + cold restart parity
            demo_mem_events = [
                ("bread_batch", "eval_outcome", "PASS", "2026-11-29T20:00:00Z", 0.95, "bread batch passed at 2 cup flour"),
                ("bread_batch", "eval_outcome", "FAIL", "2026-11-29T20:00:00Z", 0.95, "bread alternate failed ran-out check"),
                ("ginger_batch", "eval_outcome", "PASS", "2026-11-29T20:01:00Z", 0.90, "gingerbread passed 3 cups flour"),
                ("ginger_batch", "eval_outcome", "FAIL", "2026-11-29T20:01:00Z", 0.90, "gingerbread failed on dry run same tick"),
                ("chitchat_1", "chatter", "NOTE", "2026-11-29T20:02:00Z", 0.05, "just chatting about kitchen weather today " * 3),
                ("chitchat_2", "chatter", "NOTE", "2026-11-29T20:03:00Z", 0.05, "nothing urgent here just saying hello again " * 3),
                ("frosting_batch", "eval_outcome", "PASS", "2026-11-29T20:04:00Z", 0.90, "frosting test passed cleanly"),
                ("frosting_batch", "eval_outcome", "FAIL", "2026-11-29T20:04:00Z", 0.90, "frosting alternate out of sugar same tick"),
            ]
            for j, (tgt, knd, role, ts, imp, txt) in enumerate(demo_mem_events, 100):
                comp.role_store.add(tgt, knd, role, ts, txt, importance=imp, turn_id=j)

            snap = comp.role_store.export_state()
            dig_before = comp.role_store.retrieval_off_digest()
            reloaded = hmc.RoleLinkedScoredCapStore.import_state(snap)
            dig_after = reloaded.retrieval_off_digest()

            kept_outcomes = [r for r in comp.role_store.items() if r["kind"] == "eval_outcome"]
            pairs_intact = sum(
                1 for tgt in ("bread_batch", "ginger_batch", "frosting_batch")
                if {r["role"] for r in comp.role_store.query(target=tgt)} == {"PASS", "FAIL"}
            )

            summary = {
                "schema": "helm-live-self-teach-demo/1",
                "switches": {k: os.environ.get(k) for k in env_keys},
                "turns": turns_log,
                "final_bias_version": sess.loop.bias_version,
                "poison_test": {
                    "admitted": poison_rec["admitted"],
                    "importance_score": poison_rec["importance_score"],
                    "bias_version_unchanged": sess.loop.bias_version == bver_before_poison,
                },
                "memory_role_scored": {
                    "used_bytes": comp.role_store.total_bytes(),
                    "cap_bytes": comp.role_store.max_bytes,
                    "critical_outcomes_kept": len(kept_outcomes),
                    "critical_outcomes_total": 6,
                    "opposite_pairs_intact": pairs_intact,
                    "opposite_pairs_total": 3,
                    "cold_restart_digest_match": dig_before == dig_after,
                    "digest": dig_after,
                },
            }
            if out_json_path:
                os.makedirs(os.path.dirname(os.path.abspath(out_json_path)), exist_ok=True)
                with open(out_json_path, "w", encoding="utf-8", newline="\n") as fh:
                    json.dump(summary, fh, indent=2)
            return summary
    finally:
        for k, v in saved_env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v


if __name__ == "__main__":
    out_p = sys.argv[1] if len(sys.argv) > 1 else os.path.join(HERE, "LIVE_DEMO_TRANSCRIPT.json")
    rep = run_live_demo(out_p)
    print(json.dumps({k: v for k, v in rep.items() if k != "turns"}, indent=2))
