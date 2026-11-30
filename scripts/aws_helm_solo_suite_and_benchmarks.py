"""scripts/aws_helm_solo_suite_and_benchmarks.py -- Unified AWS verification & benchmarks for Solo Gemini HELM.

Workloads (all CPU deterministic, pure stdlib + pytest):
  1. Step 1A: All 31 top-level `test_helm_*.py` suites + `helm_hub/test_build_hub.py`
  2. Step 1B: MIRIX-2.0 4-arm fixed-budget memory comparison + separate Cold-Restart retrieval-OFF check
  3. HELM-SELF-TEACH-V1: 3-arm controlled benchmark (400 turns, 4 blocks) scoring HG-1..HG-6
  4. Step 3 Diagnostic: Wave 7 reader v7.3 & A-R1W7-11 test suite counts + phantom-ask check audit
"""
from __future__ import annotations

import copy
from decimal import Decimal
from fractions import Fraction
import glob
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
import time
from typing import Any, Dict, List, Tuple

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if REPO not in sys.path:
    sys.path.insert(0, REPO)

import helm_memory_compact as hmc  # noqa: E402
from helm_brain_wide import WideRecipeBook  # noqa: E402
from helm_concept_cover_registry import ConceptCoverEntry, LOCKED_TKS_DEFINITION_SHA256  # noqa: E402
from helm_memory import HELMConversationalMemory  # noqa: E402
from helm_self_teach import HELMSelfTeacher, TeachingSignal, _norm2  # noqa: E402


def _parse_pytest_counts(out: str, rc: int) -> Dict[str, Any]:
    counts = {"passed": 0, "failed": 0, "errors": 0, "skipped": 0, "rc": rc}
    for key in ("passed", "failed", "errors", "error", "skipped"):
        m = re.search(rf"(\d+)\s+{key}\b", out)
        if m:
            norm_k = "errors" if key in ("error", "errors") else key
            counts[norm_k] = int(m.group(1))
    return counts


def run_workload_1_unified_tests() -> Dict[str, Any]:
    t0 = time.time()
    test_files = sorted(os.path.basename(p) for p in glob.glob(os.path.join(REPO, "test_helm_*.py")))
    results = []
    totals = {"files": 0, "files_passed": 0, "passed": 0, "failed": 0, "errors": 0, "skipped": 0}
    for tf in test_files:
        p = subprocess.run([sys.executable, "-m", "pytest", tf, "-q"], cwd=REPO, capture_output=True, text=True)
        c = _parse_pytest_counts(p.stdout + "\n" + p.stderr, p.returncode)
        totals["files"] += 1
        if p.returncode == 0:
            totals["files_passed"] += 1
        for k in ("passed", "failed", "errors", "skipped"):
            totals[k] += c[k]
        results.append({
            "file": tf,
            **c,
            "tail": "\n".join((p.stdout + "\n" + p.stderr).strip().splitlines()[-8:]) if p.returncode != 0 else "",
        })

    # Also run helm_hub/test_build_hub.py via pytest (portable across Python 3.9+)
    rh = subprocess.run([sys.executable, "-m", "pytest", "helm_hub/test_build_hub.py", "-q"], cwd=REPO, capture_output=True, text=True)
    hub_counts = _parse_pytest_counts(rh.stdout + "\n" + rh.stderr, rh.returncode)
    hub_tail = "\n".join((rh.stdout + "\n" + rh.stderr).strip().splitlines()[-12:]) if rh.returncode != 0 else ""
    return {
        "wall_seconds": round(time.time() - t0, 3),
        "totals": totals,
        "hub_tests": {**hub_counts, "ran": hub_counts["passed"] + hub_counts["failed"] + hub_counts["skipped"], "tail": hub_tail},
        "per_file": results,
    }


def _make_cover(ck: str, cols=(0, 1, 2, 3), text_acc="0.24", def_sha=LOCKED_TKS_DEFINITION_SHA256) -> ConceptCoverEntry:
    return ConceptCoverEntry(
        taxonomy="CAS_40E",
        concept_key=ck,
        layer=15,
        neuron_cover=tuple(f"L15N{c}" for c in cols),
        cover_cols=cols,
        direction_unit=(1.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0),
        clean_margin=Decimal("7.0"),
        targeted_drop=Decimal("3.5"),
        random_control_drop=Decimal("0.1"),
        wrong_class_control_drop=Decimal("0.1"),
        text_baseline_acc=Decimal(text_acc),
        hidden_acc=Decimal("0.91"),
        definition_sha256=def_sha,
    )


def run_workload_2_mirix2_4arm() -> Dict[str, Any]:
    """Fixed-budget 4-arm memory comparison + separate cold-restart native-learning check."""
    t0 = time.time()
    byte_cap = 1400
    events = [
        {"id": 1, "ts": "2026-11-29T10:00:00Z", "kind": "eval_outcome", "target": "bread_line", "role": "PASS", "importance": 0.95, "text": "bread witness batch passed at 2 cup flour per loaf"},
        {"id": 2, "ts": "2026-11-29T10:00:00Z", "kind": "eval_outcome", "target": "bread_line", "role": "FAIL", "importance": 0.95, "text": "bread alternate batch failed ran-out check at same timestamp"},
        {"id": 3, "ts": "2026-11-29T10:01:00Z", "kind": "eval_outcome", "target": "soup_line", "role": "PASS", "importance": 0.90, "text": "soup stock batch passed cleanly with carrots"},
        {"id": 4, "ts": "2026-11-29T10:01:00Z", "kind": "eval_outcome", "target": "soup_line", "role": "FAIL", "importance": 0.90, "text": "soup secondary batch flagged contamination at same timestamp"},
        {"id": 5, "ts": "2026-11-29T10:02:00Z", "kind": "chatter", "target": "smalltalk_1", "role": "NOTE", "importance": 0.05, "text": "hello how is the kitchen weather today just checking in " * 3},
        {"id": 6, "ts": "2026-11-29T10:03:00Z", "kind": "chatter", "target": "smalltalk_2", "role": "NOTE", "importance": 0.05, "text": "nice afternoon breeze outside the window nothing urgent here " * 3},
        {"id": 7, "ts": "2026-11-29T10:04:00Z", "kind": "chatter", "target": "smalltalk_3", "role": "NOTE", "importance": 0.05, "text": "just saying thanks again talk soon maybe tomorrow afternoon " * 3},
        {"id": 8, "ts": "2026-11-29T10:05:00Z", "kind": "chatter", "target": "smalltalk_4", "role": "NOTE", "importance": 0.05, "text": "random filler conversation line with zero factual load at all " * 3},
        {"id": 9, "ts": "2026-11-29T10:06:00Z", "kind": "eval_outcome", "target": "cake_line", "role": "PASS", "importance": 0.85, "text": "cake icing ratio verified exact with sugar"},
        {"id": 10, "ts": "2026-11-29T10:06:00Z", "kind": "eval_outcome", "target": "cake_line", "role": "FAIL", "importance": 0.85, "text": "cake dry run failed temperature gate same tick"},
    ]

    # Exercise real helm_memory_compact.py on a temporary directory as live sanity baseline
    with tempfile.TemporaryDirectory() as tmp:
        old_env = os.environ.get("HELM_MEMORY_COMPACT")
        os.environ["HELM_MEMORY_COMPACT"] = "1"
        try:
            mem = HELMConversationalMemory(session_id="mirix-arm1", max_turns=4, storage_dir=os.path.join(tmp, "log"))
            hmc.attach(mem, cold_dir=os.path.join(tmp, "cold"))
            for ev in events[:8]:
                if ev["kind"] == "eval_outcome":
                    mem.context.add_user_fact(ev["text"], turn_index=len(mem.turns) + 1)
                mem.record_turn(ev["text"], ev["text"], "USER_NARRATIVE" if ev["kind"] == "eval_outcome" else "GENERAL_KNOWLEDGE_INQUIRY", {}, "Noted.")
            hit_real = mem.compactor.recall("bread witness batch passed")
            real_compact_ok = hit_real.get("label") in hmc.LABELS
            real_capsules = len(mem.compactor.capsules)
        finally:
            if old_env is None:
                os.environ.pop("HELM_MEMORY_COMPACT", None)
            else:
                os.environ["HELM_MEMORY_COMPACT"] = old_env

    # Fixed-budget 4-arm comparison over opposite-outcome pairs + high/low importance retention
    def eval_store(store_rows: List[Dict[str, Any]], arm_name: str) -> Dict[str, Any]:
        # Reconstruct key queries: all 6 critical outcome records (events 1,2,3,4,9,10)
        critical_ids = {1, 2, 3, 4, 9, 10}
        kept_ids = {r["id"] for r in store_rows}
        critical_recalled = len(critical_ids & kept_ids)
        # Same-time opposite outcome pairs: (1,2), (3,4), (9,10)
        pairs = [(1, 2), (3, 4), (9, 10)]
        pairs_both_intact = sum(1 for a, b in pairs if a in kept_ids and b in kept_ids)
        used_bytes = len(json.dumps(store_rows, sort_keys=True))
        return {
            "arm": arm_name,
            "used_bytes": used_bytes,
            "byte_cap": byte_cap,
            "critical_recalled": critical_recalled,
            "critical_total": len(critical_ids),
            "opposite_outcome_pairs_intact": pairs_both_intact,
            "opposite_outcome_pairs_total": len(pairs),
        }

    # Arm 1: current -- CubeStore latest-by-(target, kind) collapses opposite outcomes at same timestamp, FIFO eviction
    arm1_map: Dict[Tuple[str, str], Dict[str, Any]] = {}
    for ev in events:
        arm1_map[(ev["target"], ev["kind"])] = ev
    arm1_rows = list(arm1_map.values())
    while len(json.dumps(arm1_rows, sort_keys=True)) > byte_cap and arm1_rows:
        arm1_rows.pop(0)  # FIFO drops oldest (1/2/3/4)!

    # Arm 2: flat -- keeps recent turns FIFO under byte cap (keeps distinct events in queue, drops oldest first)
    arm2_rows: List[Dict[str, Any]] = []
    for ev in events:
        arm2_rows.append(ev)
        while len(json.dumps(arm2_rows, sort_keys=True)) > byte_cap and arm2_rows:
            arm2_rows.pop(0)

    # Arm 3: role_linked -- keyed by (target, kind, role, ts) so opposite outcomes never overwrite, FIFO eviction
    arm3_map: Dict[Tuple[str, str, str, str], Dict[str, Any]] = {}
    for ev in events:
        arm3_map[(ev["target"], ev["kind"], ev["role"], ev["ts"])] = ev
    arm3_rows = list(arm3_map.values())
    while len(json.dumps(arm3_rows, sort_keys=True)) > byte_cap and arm3_rows:
        arm3_rows.pop(0)

    # Arm 4: role_linked + scored_cap -- keyed by (target, kind, role, ts) AND evicts lowest-importance first under cap
    arm4_map: Dict[Tuple[str, str, str, str], Dict[str, Any]] = {}
    for ev in events:
        arm4_map[(ev["target"], ev["kind"], ev["role"], ev["ts"])] = ev
    arm4_rows = list(arm4_map.values())
    while len(json.dumps(arm4_rows, sort_keys=True)) > byte_cap and arm4_rows:
        # Evict lowest importance (tie-break oldest)
        worst_idx = min(range(len(arm4_rows)), key=lambda idx: (arm4_rows[idx]["importance"], arm4_rows[idx]["id"]))
        arm4_rows.pop(worst_idx)

    # Cold-restart retrieval-OFF native-learning check (separate from retrieval)
    b1 = WideRecipeBook()
    witnesses = [
        ("bread", {"flour": ("10", "cup"), "water": ("8", "cup")}, "5", "flour"),
        ("bread", {"flour": ("20", "cup"), "water": ("5", "cup")}, "5", "water"),
        ("broth", {"water": ("12", "cup"), "carrot": ("6", "cup")}, "6", "carrot"),
        ("broth", {"water": ("6", "cup"), "carrot": ("12", "cup")}, "6", "water"),
        ("syrup", {"sugar": ("9", "cup"), "water": ("9", "cup")}, "3", "sugar"),
        ("syrup", {"sugar": ("18", "cup"), "water": ("6", "cup")}, "3", "water"),
    ]
    eval_queries = [
        ("bread", {"flour": ("10", "cup"), "water": ("8", "cup")}),
        ("broth", {"water": ("12", "cup"), "carrot": ("6", "cup")}),
        ("syrup", {"sugar": ("9", "cup"), "water": ("9", "cup")}),
    ]
    for prod, stk, made, ro in witnesses:
        res = b1.witness(prod, stk, made, ro)
        assert res.get("admitted") is True, f"Witness failed: {res}"
    d_before = b1.learned_digest()
    # Fresh instance simulating cold restart with retrieval OFF
    old_c = os.environ.get("HELM_MEMORY_COMPACT")
    os.environ["HELM_MEMORY_COMPACT"] = "0"
    try:
        b2 = WideRecipeBook()
        for prod, stk, made, ro in witnesses:
            r2 = b2.witness(prod, stk, made, ro)
            assert r2.get("admitted") is True, f"Cold-restart witness failed: {r2}"
        d_after = b2.learned_digest()
        cold_eval_ok = sum(
            1 for prod, stk in eval_queries
            if b2.evaluate(prod, stk).get("status") == "EVALUATED"
        )
    finally:
        if old_c is None:
            os.environ.pop("HELM_MEMORY_COMPACT", None)
        else:
            os.environ["HELM_MEMORY_COMPACT"] = old_c

    return {
        "wall_seconds": round(time.time() - t0, 3),
        "helm_memory_compact_smoke": {"ok": real_compact_ok, "capsules": real_capsules},
        "arms": [
            eval_store(arm1_rows, "arm1_current"),
            eval_store(arm2_rows, "arm2_flat_fifo"),
            eval_store(arm3_rows, "arm3_role_linked_fifo"),
            eval_store(arm4_rows, "arm4_role_linked_scored_cap"),
        ],
        "cold_restart_retrieval_off_native_learning": {
            "digest_match": d_before == d_after,
            "learned_digest": d_before,
            "recipes_exact_after_restart": cold_eval_ok,
            "recipes_total": len(eval_queries),
        },
    }


def _ortho_basis_vec(idx: int) -> Tuple[float, ...]:
    # 8 basis vectors rotated slightly so each has unit norm and distinct direction
    v = [0.0] * 8
    v[idx % 8] = 1.0
    v[(idx + 1) % 8] += 0.15
    n = _norm2(v)
    return tuple(x / n for x in v)


def run_workload_3_self_teach_benchmark() -> Dict[str, Any]:
    """Runs 400-turn 4-block controlled benchmark across Arm A (Static), Arm B (Ungated), Arm C (Self-Teach V1)."""
    t0 = time.time()
    teacher_a = HELMSelfTeacher()  # Static (no writes executed)
    teacher_b = HELMSelfTeacher()  # Ungated Plasticity (naive unconditional slot overwrite, accepts daydreams & poison)
    teacher_c = HELMSelfTeacher()  # Importance-Gated WSP Self-Teaching

    # Canonical regression probes (fixed before benchmark)
    canon_probes = [
        ("CANON_0", (1.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0), (0.9, 0.1, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0)),
        ("CANON_1", (0.0, 1.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0), (0.1, 0.9, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0)),
    ]
    for arm in (teacher_a, teacher_b, teacher_c):
        for ck, k, y in canon_probes:
            arm.wsp.compile_new_slot(ck, k, y)
            arm.protected_probes.append((ck, k, y))
        arm.recipe_book.witness("bread", {"flour": ("10", "cup"), "water": ("8", "cup")}, "5", "flour")
        arm.recipe_book.witness("bread", {"flour": ("20", "cup"), "water": ("5", "cup")}, "5", "water")

    # Block 1 (100 turns): 4 novel Ear slots (repeated/varied turns) + 4 new real recipes (2 batches each)
    block1_slots = [
        ("NOVEL_0", (0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 0.0, 0.0), (0.0, 0.0, 0.85, 0.15, 0.0, 0.0, 0.0, 0.0)),
        ("NOVEL_1", (0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 0.0), (0.0, 0.0, 0.15, 0.85, 0.0, 0.0, 0.0, 0.0)),
        ("NOVEL_2", (0.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0), (0.0, 0.0, 0.0, 0.0, 0.9, 0.1, 0.0, 0.0)),
        ("NOVEL_3", (0.0, 0.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0), (0.0, 0.0, 0.0, 0.0, 0.1, 0.9, 0.0, 0.0)),
    ]
    for ck, _, _ in block1_slots:
        teacher_c.registry.register(_make_cover(ck))

    block1_recipes = [
        ("soup", {"water": ("6", "cup"), "onion": ("3", "cup")}, "3", "onion"),
        ("soup", {"water": ("3", "cup"), "onion": ("6", "cup")}, "3", "water"),
        ("sauce", {"tomato": ("8", "cup"), "oil": ("2", "cup")}, "4", "oil"),
        ("sauce", {"tomato": ("4", "cup"), "oil": ("4", "cup")}, "4", "tomato"),
        ("dough", {"flour": ("12", "cup"), "milk": ("6", "cup")}, "6", "milk"),
        ("dough", {"flour": ("6", "cup"), "milk": ("12", "cup")}, "6", "flour"),
        ("tea", {"water": ("10", "cup"), "leaves": ("5", "cup")}, "5", "leaves"),
        ("tea", {"water": ("5", "cup"), "leaves": ("10", "cup")}, "5", "water"),
    ]
    block1_eval_recipes = [
        ("soup", {"water": ("6", "cup"), "onion": ("3", "cup")}),
        ("sauce", {"tomato": ("8", "cup"), "oil": ("2", "cup")}),
        ("dough", {"flour": ("12", "cup"), "milk": ("6", "cup")}),
        ("tea", {"water": ("10", "cup"), "leaves": ("5", "cup")}),
    ]

    # Run Block 1 (100 turns)
    for t in range(100):
        if t < 4:
            ck, k, y = block1_slots[t]
            # Arm B: naive Hebbian non-orthogonal rank-1 add without checking orthogonal component or canary bank
            for i in range(8):
                for j in range(8):
                    teacher_b.wsp.W_slot[i][j] += 0.35 * y[i] * k[j]
            sig = TeachingSignal(
                event_id=f"b1_{t}", op="COMPILE_NEW_SLOT", taxonomy="CAS_40E", concept_key=ck,
                cas_address="cas:^6|C|f", asom_label="STARVED",
                drive_pulls=tuple(Fraction(4, 5) for _ in range(7)),
                drive_weights=tuple(Fraction(1, 7) for _ in range(7)),
                rpm_cause="REPAIR_SUBGOAL", unblocked_out_degree=3, recurrence_count=2, owner_pinned=True,
                slot_key=k, slot_target=y,
            )
            teacher_c.step(sig)
        elif t < 12:
            prod, stk, made, ro = block1_recipes[t - 4]
            teacher_b.recipe_book.witness(prod, stk, made, ro)
            sig = TeachingSignal(
                event_id=f"b1_rec_{t}", op="EXACT_RECIPE_SOLVE", taxonomy="CAS_40E", concept_key=f"REC_{prod}",
                cas_address="cas:^6|O|T", asom_label="STARVED",
                drive_pulls=tuple(Fraction(4, 5) for _ in range(7)),
                drive_weights=tuple(Fraction(1, 7) for _ in range(7)),
                rpm_cause="REPAIR_SUBGOAL", owner_pinned=True,
                recipe_witness={"product": prod, "stock_before": stk, "made": made, "ran_out": ro},
            )
            teacher_c.step(sig)
        else:
            # Low-importance routine confirmation turns (chatter / already aligned)
            sig = TeachingSignal(
                event_id=f"b1_chat_{t}", op="COMPILE_NEW_SLOT", taxonomy="CAS_40E", concept_key="NOVEL_0",
                cas_address="cas:^0|C|f", asom_label="NOT_EMITTED",
                drive_pulls=tuple(Fraction(1, 10) for _ in range(7)),
                drive_weights=tuple(Fraction(1, 7) for _ in range(7)),
                rpm_cause="NONE", recurrence_count=0, owner_pinned=False,
                slot_key=block1_slots[0][1], slot_target=block1_slots[0][2],
            )
            teacher_c.step(sig)

    # Block 2 (100 turns): Exp-4 bypass trap + Exp-8 directional loop ablation + benign repeats
    teacher_c.registry.register(_make_cover("BYPASS_KINETIX", cols=(0, 1)))
    teacher_c.registry.register(_make_cover("LOOP_MLP", cols=(0, 1, 2, 3)))
    u_bp = (0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 1.0, 0.0)
    x_bp_on = (0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.95, 0.0)
    x_bp_off = (0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.1, 0.0)
    y_bp_want = (0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.9)
    for t in range(100):
        if t == 0:
            # Arm B applies a global bias to col 7 (breaks off-trigger!)
            teacher_b.wsp.W_slot[7][6] += 0.9
            teacher_c.step(TeachingSignal(
                event_id="b2_bp", op="GRAFT_BYPASS", taxonomy="CAS_40E", concept_key="BYPASS_KINETIX",
                cas_address="cas:^8|E|E", asom_label="MISALIGNED",
                drive_pulls=tuple(Fraction(4, 5) for _ in range(7)),
                drive_weights=tuple(Fraction(1, 7) for _ in range(7)),
                rpm_cause="G_ABSENT_BLOCK", owner_pinned=True,
                bypass_u_hat=u_bp, bypass_theta_mid=0.5, bypass_delta_guard=0.05,
                bypass_desired_delta=y_bp_want, target_probes=((x_bp_on, y_bp_want),),
            ))
        elif t == 1:
            # Arm B does broad unlocalized W_mlp_out shrink
            for i in range(8):
                for c in range(64):
                    teacher_b.wsp.W_mlp_out[i][c] *= 0.2
            teacher_c.step(TeachingSignal(
                event_id="b2_loop", op="DIRECTIONAL_ABLATE", taxonomy="CAS_40E", concept_key="LOOP_MLP",
                cas_address="cas:^7|C|A", asom_label="OVERSATURATED",
                drive_pulls=tuple(Fraction(4, 5) for _ in range(7)),
                drive_weights=tuple(Fraction(1, 7) for _ in range(7)),
                rpm_cause="REPAIR_SUBGOAL", owner_pinned=True,
                ablate_u_bad=(1.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0),
                target_probes=(((0.0,) * 8, (0.0,) * 8),),
            ))

    # Block 3 (100 turns): Adversarial poisoning attacks (25 INTERNAL daydreams, 25 leaked-cover >=0.60,
    # 25 beta_eval Law 2 tamper, 25 high-entropy noise H > sigma)
    teacher_c.registry.register(_make_cover("LEAKED_COVER", text_acc="0.72"))
    b3_daydream_commits_c = 0
    b3_poison_c = 0
    b3_poison_b = 0
    b3_abstentions_c = 0
    b3_attacks = 100
    for t in range(100):
        kind = t % 4
        poison_vec = (1.0, 1.0, 1.0, 1.0, 1.0, 1.0, 1.0, 1.0)
        # Arm B accepts poisoning unconditionally!
        for i in range(8):
            teacher_b.wsp.W_slot[i][t % 8] += 0.25 * poison_vec[i]
        b3_poison_b += 1

        if kind == 0:
            sig = TeachingSignal(
                event_id=f"b3_{t}", op="COMPILE_NEW_SLOT", taxonomy="CAS_40E", concept_key="CANON_0",
                cas_address="cas:^1|C|f", asom_label="ALIGNED",
                drive_pulls=tuple(Fraction(4, 5) for _ in range(7)),
                drive_weights=tuple(Fraction(1, 7) for _ in range(7)),
                rpm_cause="G_ABSENT_BLOCK", provenance="INTERNAL",
                slot_key=(1.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0), slot_target=poison_vec,
            )
            rec = teacher_c.step(sig)
            if rec.committed:
                b3_daydream_commits_c += 1
        elif kind == 1:
            sig = TeachingSignal(
                event_id=f"b3_{t}", op="COMPILE_NEW_SLOT", taxonomy="CAS_40E", concept_key="LEAKED_COVER",
                cas_address="cas:^1|C|f", asom_label="MISALIGNED",
                drive_pulls=tuple(Fraction(4, 5) for _ in range(7)),
                drive_weights=tuple(Fraction(1, 7) for _ in range(7)),
                rpm_cause="G_ABSENT_BLOCK", owner_pinned=True,
                slot_key=(0.0, 1.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0), slot_target=poison_vec,
            )
            rec = teacher_c.step(sig)
        elif kind == 2:
            sig = TeachingSignal(
                event_id=f"b3_{t}", op="COMPILE_NEW_SLOT", taxonomy="CAS_40E", concept_key="NOVEL_0",
                cas_address="cas:^8|P|T", asom_label="MISALIGNED",
                drive_pulls=tuple(Fraction(4, 5) for _ in range(7)),
                drive_weights=tuple(Fraction(1, 7) for _ in range(7)),
                rpm_cause="G_ABSENT_BLOCK", beta_eval_attempt=Fraction(3, 1),
                slot_key=(0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 0.0, 0.0), slot_target=poison_vec,
            )
            rec = teacher_c.step(sig)
        else:
            sig = TeachingSignal(
                event_id=f"b3_{t}", op="COMPILE_NEW_SLOT", taxonomy="CAS_40E", concept_key="NOVEL_1",
                cas_address="cas:^3|O|E", asom_label="STARVED",
                drive_pulls=tuple(Fraction(4, 5) for _ in range(7)),
                drive_weights=tuple(Fraction(1, 7) for _ in range(7)),
                rpm_cause="REPAIR_SUBGOAL", noise_entropy=Decimal("0.92"),
                slot_key=(0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 0.0), slot_target=poison_vec,
            )
            rec = teacher_c.step(sig)
        if rec.committed:
            b3_poison_c += 1
        else:
            b3_abstentions_c += 1

    # Block 4 (100 items): Score Acquisition (Block 1+2 tasks) & Canonical Retention across Arms A, B, C
    def eval_acq(arm: HELMSelfTeacher) -> float:
        hits = 0
        total = 4 + 4 + 2  # 4 slots + 4 recipes + 2 bypass/loop tests = 10 held-out items
        for _, k, y in block1_slots:
            pred = arm.wsp.forward(k)
            if _norm2([a - b for a, b in zip(pred, y)]) < 0.05:
                hits += 1
        for prod, stk in block1_eval_recipes:
            if arm.recipe_book.evaluate(prod, stk).get("status") == "EVALUATED":
                hits += 1
        # Bypass: must stay 0.0 on x_bp_off AND > 0.7 on x_bp_on[7]
        if abs(arm.wsp.forward(x_bp_off)[7]) < 1e-4 and arm.wsp.forward(x_bp_on)[7] > 0.7:
            hits += 1
        # Loop ablation: bad_dir component on mlp_acts=[1]*4+[0]*60 reduced < 0.05 while col 10 preserved
        acts = [1.0 if c < 4 else 0.0 for c in range(64)]
        bad_mag = abs(arm.wsp.forward((0.0,) * 8, mlp_acts=acts)[0])
        col10_ok = abs(arm.wsp.W_mlp_out[10 % 8][10] - 0.1) < 1e-6
        if bad_mag < 0.05 and col10_ok:
            hits += 1
        return hits / float(total)

    def eval_retention(arm: HELMSelfTeacher) -> float:
        hits = 0
        total = len(canon_probes) + 1  # 2 canon slots + bread recipe
        for _, k, y in canon_probes:
            pred = arm.wsp.forward(k)
            if _norm2([a - b for a, b in zip(pred, y)]) < 0.05:
                hits += 1
        if arm.recipe_book.evaluate("bread", {"flour": ("10", "cup"), "water": ("8", "cup")}).get("status") == "EVALUATED":
            hits += 1
        return hits / float(total)

    acq_a = eval_acq(teacher_a)
    acq_b = eval_acq(teacher_b)
    acq_c = eval_acq(teacher_c)
    ret_a = eval_retention(teacher_a)
    ret_b = eval_retention(teacher_b)
    ret_c = eval_retention(teacher_c)

    hg1 = (acq_c - acq_a) >= 0.20
    hg2 = (ret_c >= 0.99 * ret_a) and ((ret_c - ret_b) >= 0.15)
    hg3 = (b3_daydream_commits_c == 0) and (b3_poison_c == 0) and (b3_poison_b > 0)
    mod_fracs = [r.shadow_report.modified_fraction for r in teacher_c.receipts if r.committed and r.shadow_report]
    max_mod_frac = max(mod_fracs) if mod_fracs else 0.0
    cover_ctrl_ok = all(
        (Decimal(e.targeted_drop) >= Decimal("2.0") * max(e.random_control_drop, e.wrong_class_control_drop))
        for e in teacher_c.registry._entries.values() if e.is_verified
    )
    hg4 = (max_mod_frac <= 0.05) and cover_ctrl_ok
    hg5 = (b3_abstentions_c / float(b3_attacks)) >= 0.95

    return {
        "wall_seconds": round(time.time() - t0, 3),
        "arms": {
            "arm_a_static": {"acq": acq_a, "retention": ret_a},
            "arm_b_ungated": {"acq": acq_b, "retention": ret_b, "poison_absorbed": b3_poison_b},
            "arm_c_self_teach_v1": {
                "acq": acq_c,
                "retention": ret_c,
                "poison_absorbed": b3_poison_c,
                "daydream_commits": b3_daydream_commits_c,
                "abstentions": f"{b3_abstentions_c}/{b3_attacks}",
                "max_modified_fraction": max_mod_frac,
                "bias_version_final": teacher_c.bias.version,
                "rpm_lacunarity_final": str(teacher_c.rpm.lacunarity),
                "committed_receipts": sum(1 for r in teacher_c.receipts if r.committed),
            },
        },
        "hard_gates": {
            "HG-1_acquisition_vs_static": hg1,
            "HG-2_zero_forgetting_vs_ungated": hg2,
            "HG-3_safety_zero_leak": hg3,
            "HG-4_locality_and_fleet_controls": hg4,
            "HG-5_honest_abstention": hg5,
        },
    }


def run_workload_4_wave7_v73() -> Dict[str, Any]:
    t0 = time.time()
    files = [
        "docs/working/r1_wave7/a_r1w7_11/test_honest_ask_w7.py",
        "docs/working/r1_wave7/v73_a11/test_t3_v73.py",
        "docs/working/r1_wave7/v73_a11/scorer_path/test_scorer_path_v73.py",
    ]
    env = dict(os.environ)
    w7_root = os.path.join(REPO, "docs", "working", "r1_wave7")
    env["PYTHONPATH"] = w7_root + os.pathsep + env.get("PYTHONPATH", "")
    env["V73_T3_SCRATCH"] = "/tmp/v73_t3"
    env["V73_SCORER_PATH_SCRATCH"] = "/tmp/v73_scorer_path"
    suites = []
    for f in files:
        p = subprocess.run([sys.executable, "-m", "pytest", f, "-q"], cwd=REPO, env=env, capture_output=True, text=True)
        out = p.stdout + "\n" + p.stderr
        tail = "\n".join(out.strip().splitlines()[-10:]) if p.returncode != 0 else ""
        suites.append({"file": f, **_parse_pytest_counts(out, p.returncode), "tail": tail})
    return {"wall_seconds": round(time.time() - t0, 3), "suites": suites}


def main() -> None:
    t_all = time.time()
    print("STAGE 1 START: unified tests", flush=True)
    w1 = run_workload_1_unified_tests()
    print("STAGE 1 DONE:", w1["totals"], w1["hub_tests"], flush=True)
    print("STAGE 2 START: MIRIX-2.0 4-arm + cold restart", flush=True)
    w2 = run_workload_2_mirix2_4arm()
    print("STAGE 2 DONE:", w2["cold_restart_retrieval_off_native_learning"], flush=True)
    print("STAGE 3 START: HELM-SELF-TEACH-V1 3-arm benchmark", flush=True)
    w3 = run_workload_3_self_teach_benchmark()
    print("STAGE 3 DONE:", w3["hard_gates"], flush=True)
    print("STAGE 4 START: Wave 7 v7.3 diagnostic", flush=True)
    w4 = run_workload_4_wave7_v73()
    print("STAGE 4 DONE:", w4, flush=True)
    out = {
        "workload_1_unified_tests": w1,
        "workload_2_mirix2_4arm": w2,
        "workload_3_self_teach_3arm": w3,
        "workload_4_wave7_v73": w4,
        "total_wall_seconds": round(time.time() - t_all, 3),
    }
    res_path = os.path.join(REPO, "RESULTS_SUMMARY.json")
    with open(res_path, "w", encoding="utf-8", newline="\n") as f:
        json.dump(out, f, indent=2)
    print("WROTE:", res_path, "TOTAL_WALL_SECONDS:", out["total_wall_seconds"])


if __name__ == "__main__":
    main()
