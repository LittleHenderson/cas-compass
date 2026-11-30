"""scripts/aws_cpu_core_indexing_verify.py -- Choice 1 Verification on AWS CPU (c6i.xlarge).

1. Benchmarks exact Law 1A conversation scaling across 10 -> 100 -> 1,000 -> 10,000 turns
   (apples-to-apples against pre-fix Stage S-A 1,000-turn baseline: 123.3199s / 123.2562ms mean).
2. Proves bit-for-bit parity between incremental prefix-cached CanonicalRecipeBrain.replay()
   and uncached cold replay across mixed admitted + refused + conflict rows.
3. Runs all pure-stdlib repository unit tests (test_*.py) with 0 PyTorch / 0 NumPy assertion.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import statistics
import subprocess
import sys
import time
from typing import Any, Dict, List

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if REPO not in sys.path:
    sys.path.insert(0, REPO)

assert "torch" not in sys.modules and "numpy" not in sys.modules, "PURE_STDLIB_VIOLATED"

import helm_end_to_end_loop as e2e
import helm_mouth_40e as m40
from helm_brain_canonical import CanonicalRecipeBrain

PRE_FIX_1000_WALL_S = 123.3199
PRE_FIX_1000_MEAN_MS = 123.2562
PRE_FIX_DIGEST = "19067ceba9958b3069fec82f1ee0d5435234b34a17dc621402f2d6e84b25788c"
HOURLY_C6I_XLARGE_USD = 0.17


def _pct(vals: List[float], p: float) -> float:
    s = sorted(vals)
    return round(s[min(len(s) - 1, int(round((len(s) - 1) * p)))], 4)


def run_benchmark() -> Dict[str, Any]:
    templates = [
        "We made 2 bread from 4 cups flour and 2 cups water and ran out of flour.",
        "We made 2 bread from 10 cups flour and 2 cups water and ran out of water.",
        "We have 12 cups flour and 5 cups water.",
        "How much bread can we make?",
        "We have 8 cups flour and 6 cups water.",
        "How much bread can we make?",
        "We are out of sugar. Can we make cake?",
        "We made 1 cake from 3 cups flour and 2 cups sugar and ran out of flour.",
        "We have 9 cups flour and 4 cups sugar.",
        "How much bread can we make?",
    ]
    points = []
    for n_turns in (10, 100, 1000, 10000):
        lp = e2e.HELMEndToEndLoop()
        lat_ms: List[float] = []
        invented_nums = 0
        t0 = time.perf_counter()
        for i in range(n_turns):
            prompt = templates[i % len(templates)]
            ts = time.perf_counter()
            res = lp.process_turn(prompt)
            lat_ms.append((time.perf_counter() - ts) * 1000.0)
            reply = str(res.get("everyday_english_response") or res.get("response") or "")
            _, why = m40.verify_mouth_40e_output(reply, fallback_text=reply, receipt=res, user_text=prompt)
            if "INVENTED_NUMBER" in why:
                invented_nums += 1
        wall_s = time.perf_counter() - t0
        dig = lp.wide_book.learned_digest()
        first10_ms = round(statistics.mean(lat_ms[:10]), 4)
        last10_ms = round(statistics.mean(lat_ms[-10:]), 4)
        mean_ms = round(statistics.mean(lat_ms), 4)
        p50_ms = _pct(lat_ms, 0.50)
        p95_ms = _pct(lat_ms, 0.95)
        usd_per_1000 = round(((wall_s / n_turns) * 1000.0 / 3600.0) * HOURLY_C6I_XLARGE_USD, 8)
        ans_per_penny = round(1000.0 * (0.01 / max(1e-12, usd_per_1000)), 2)
        pt = {
            "turns": n_turns,
            "wall_seconds": round(wall_s, 4),
            "ms_per_turn_mean": mean_ms,
            "ms_per_turn_p50": p50_ms,
            "ms_per_turn_p95": p95_ms,
            "first10_ms_mean": first10_ms,
            "last10_ms_mean": last10_ms,
            "invented_numbers": invented_nums,
            "learned_digest": dig,
            "digest_matches_pre_fix": (dig == PRE_FIX_DIGEST),
            "modeled_usd_per_1000_verified_answers": usd_per_1000,
            "verified_answers_per_penny": ans_per_penny,
        }
        points.append(pt)
        print(
            f"[BENCH {n_turns:5d} turns] wall={pt['wall_seconds']}s mean={mean_ms}ms p50={p50_ms}ms p95={p95_ms}ms "
            f"first10={first10_ms}ms last10={last10_ms}ms digest_ok={pt['digest_matches_pre_fix']} "
            f"usd/1k={usd_per_1000} ans/penny={ans_per_penny}",
            flush=True,
        )

    pt_1000 = next(p for p in points if p["turns"] == 1000)
    pt_10000 = next(p for p in points if p["turns"] == 10000)
    speedup_1000_wall = round(PRE_FIX_1000_WALL_S / max(1e-9, pt_1000["wall_seconds"]), 2)
    speedup_1000_mean = round(PRE_FIX_1000_MEAN_MS / max(1e-9, pt_1000["ms_per_turn_mean"]), 2)
    o1_ratio_10k_vs_100 = round(pt_10000["ms_per_turn_mean"] / max(1e-9, points[1]["ms_per_turn_mean"]), 3)
    return {
        "pre_fix_1000_wall_seconds": PRE_FIX_1000_WALL_S,
        "pre_fix_1000_mean_ms": PRE_FIX_1000_MEAN_MS,
        "points": points,
        "speedup_1000_wall_x": speedup_1000_wall,
        "speedup_1000_mean_x": speedup_1000_mean,
        "latency_ratio_10000_vs_100": o1_ratio_10k_vs_100,
        "all_zero_invented": all(p["invented_numbers"] == 0 for p in points),
        "all_digest_exact": all(p["digest_matches_pre_fix"] for p in points),
        "p50_ratio_10000_vs_100": round(pt_10000["ms_per_turn_p50"] / max(1e-9, points[1]["ms_per_turn_p50"]), 3),
        "flat_o1_validated": (
            pt_1000["ms_per_turn_mean"] < 10.0
            and pt_10000["ms_per_turn_p50"] < 5.0
            and (pt_10000["ms_per_turn_p50"] / max(1e-9, points[1]["ms_per_turn_p50"])) < 1.5
            and speedup_1000_wall >= 20.0
            and all(p["invented_numbers"] == 0 and p["digest_matches_pre_fix"] for p in points)
        ),
    }


def verify_replay_exact_parity() -> Dict[str, Any]:
    lp = e2e.HELMEndToEndLoop()
    for i in range(60):
        lp.process_turn("We made 2 bread from 4 cups flour and 2 cups water and ran out of flour.")
        lp.process_turn("We made 2 bread from 10 cups flour and 2 cups water and ran out of water.")
        if i == 25:
            lp.process_turn("We made 1 bread from 4 cups flour and 2 cups water and ran out of flour.")
    rows = lp._witness_rows_for("Bread")
    cached_out = lp._replay_canonical(rows)
    cold_out = lp.brain.replay(rows)
    exact = (cached_out == cold_out and len(rows) > 100)
    print(f"[REPLAY PARITY] rows={len(rows)} exact_match={exact}", flush=True)
    return {"rows_tested": len(rows), "exact_bit_for_bit_match": exact}


def run_all_pure_tests() -> Dict[str, Any]:
    root = Path(REPO)
    test_files = sorted(p.name for p in root.glob("test_*.py"))
    results = []
    passed = 0
    failed = []
    for tf in test_files:
        t0 = time.perf_counter()
        r = subprocess.run([sys.executable, "-m", "pytest", "-q", tf], cwd=REPO, capture_output=True, text=True, timeout=120)
        el = round(time.perf_counter() - t0, 3)
        ok = (r.returncode == 0)
        if ok:
            passed += 1
        else:
            failed.append({"file": tf, "rc": r.returncode, "stderr_tail": (r.stderr or r.stdout)[-500:]})
        results.append({"file": tf, "ok": ok, "seconds": el})
        print(f"  [TEST] {tf:45s} {'PASS' if ok else 'FAIL'} ({el}s)", flush=True)
    return {"passed": passed, "total": len(test_files), "failed": failed, "all_passed": (passed == len(test_files)), "details": results}


def main() -> int:
    t0 = time.time()
    bench = run_benchmark()
    parity = verify_replay_exact_parity()
    tests = run_all_pure_tests()
    assert "torch" not in sys.modules and "numpy" not in sys.modules, "PURE_STDLIB_CONTAMINATED"
    out = {
        "schema": "helm_choice1_core_indexing_verify/1",
        "python_version": sys.version.split()[0],
        "pure_stdlib_verified": True,
        "benchmark": bench,
        "replay_exact_parity": parity,
        "unit_tests": tests,
        "overall_passed": bool(bench["flat_o1_validated"] and parity["exact_bit_for_bit_match"] and tests["all_passed"]),
        "total_wall_seconds": round(time.time() - t0, 3),
    }
    Path(REPO, "CHOICE1_CORE_INDEXING_RESULTS.json").write_text(json.dumps(out, indent=2), encoding="utf-8")
    print(f"\n[CHOICE 1 COMPLETE] overall_passed={out['overall_passed']} speedup_1000={bench['speedup_1000_wall_x']}x tests={tests['passed']}/{tests['total']} wall={out['total_wall_seconds']}s", flush=True)
    return 0 if out["overall_passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
