"""aws_gpu_live_neural_40e_proof.py -- Process-isolated Live Neural HELM_MOUTH_40E Proof on AWS GPU.

Runs HELMConversationalSession + CanonicalRecipeBrain + HELM_SELF_TEACH + HELM_MEMORY_ROLE_SCORED +
HELM_MOUTH_40E wired via SubprocessCTTNeuralMouthBackend (A4-s1/final.pt on CUDA inside child worker)
while guaranteeing PyTorch and NumPy NEVER load in CanonicalRecipeBrain's process.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import sys
import time
from typing import Any, Dict, List

assert "torch" not in sys.modules and "numpy" not in sys.modules, "Parent process must start clean of torch/numpy"

SCRIPT_DIR = Path(__file__).resolve().parent
BUNDLE_ROOT = Path(os.environ.get("HELM_GPU_BUNDLE_ROOT", str(SCRIPT_DIR.parent)))
PKG_ROOT = Path(os.environ.get("HELM_MOUTH_PKG_ROOT", str(BUNDLE_ROOT / "mouth_v2_pkg")))
WEIGHTS_PATH = Path(os.environ.get("HELM_A4S1_WEIGHTS", str(BUNDLE_ROOT / "weights" / "A4-s1" / "final.pt")))
W1_PKG_ROOT = Path(os.environ.get("HELM_CANONICAL_BRAIN_DIR", str(BUNDLE_ROOT / "w1_pkg")))
OUT_DIR = Path(os.environ.get("HELM_GPU_OUT_DIR", str(BUNDLE_ROOT / "out")))
OUT_DIR.mkdir(parents=True, exist_ok=True)

for p in (str(BUNDLE_ROOT), str(PKG_ROOT)):
    if p not in sys.path:
        sys.path.insert(0, p)

os.environ["HELM_MOUTH_40E_WEIGHTS"] = str(WEIGHTS_PATH)
os.environ["HELM_MOUTH_V2_PKG_DIR"] = str(PKG_ROOT)
os.environ["HELM_CANONICAL_BRAIN_DIR"] = str(W1_PKG_ROOT)
os.environ.setdefault("HELM_MOUTH_40E_WORKER_PYTHON", sys.executable)

from mouth_task import check as mouth_check  # noqa: E402
import helm_mouth_40e as m40  # noqa: E402
import helm_mouth_40e_neural as m40n  # noqa: E402
from scripts import helm_live_self_teach_demo  # noqa: E402


def load_jsonl(path: Path) -> List[Dict[str, Any]]:
    rows = []
    with path.open("r", encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if line:
                rows.append(json.loads(line))
    return rows


def names_map_for(item: Dict[str, Any]) -> Dict[str, str]:
    nm = item.get("names")
    if isinstance(nm, dict):
        return {str(k): str(v) for k, v in nm.items()}
    return {}


def main() -> None:
    t0 = time.time()
    assert "torch" not in sys.modules and "numpy" not in sys.modules, "Pre-demo process contaminated"

    print("[PART2-LIVE40E] Running 8-turn CanonicalRecipeBrain + SubprocessCTTNeuralMouthBackend live demo...", flush=True)
    chat_rep = helm_live_self_teach_demo.run_live_demo(None)
    assert "torch" not in sys.modules and "numpy" not in sys.modules, "TORCH_LEAKED_INTO_BRAIN_PROCESS_AFTER_DEMO"

    neural_pass = sum(
        1 for t in chat_rep["turns"]
        if t["mouth_40e"]["source"] == "neural_ctt" and t["mouth_40e"]["guard_ok"]
    )
    neural_fb = sum(1 for t in chat_rep["turns"] if t["mouth_40e"]["fallback_used"])
    latencies = [t["mouth_40e"]["neural_latency_ms"] for t in chat_rep["turns"] if t["mouth_40e"].get("neural_latency_ms") is not None]
    print(
        f"[PART2-LIVE40E] 8-turn kitchen demo done: final_bver={chat_rep['final_bias_version']} "
        f"| neural_pass={neural_pass}/8 | fallbacks={neural_fb} | mean_lat_ms={round(sum(latencies)/max(1,len(latencies)),3)}",
        flush=True,
    )

    # 12-prompt in-domain mouth_v2 live interactive benchmark across 12 distinct (element, register) states
    fact_words = set(json.loads((PKG_ROOT / "data" / "FACT_WORDS.json").read_text(encoding="utf-8")))
    mouth_exam_all = load_jsonl(PKG_ROOT / "data" / "mouth_exam.jsonl")

    picks: List[Dict[str, Any]] = []
    seen_keys = set()
    for r in mouth_exam_all:
        if r["input_key"] in seen_keys:
            continue
        seen_keys.add(r["input_key"])
        picks.append(r)
        if len(picks) == 12:
            break

    coords_12 = [
        ("^0P", "A"), ("^1C", "f"), ("^2E", "E"), ("^3P", "A"),
        ("^4O", "f"), ("^5O", "E"), ("^6C", "T"), ("^7E", "T"),
        ("^8C", "f"), ("^9E", "E"), ("^2O", "T"), ("^8P", "A"),
    ]

    backend = m40n.SubprocessCTTNeuralMouthBackend(str(WEIGHTS_PATH), pkg_dir=str(PKG_ROOT))
    mouth_id = m40.Mouth40E()
    indomain_rows: List[Dict[str, Any]] = []
    indomain_mc_pass = 0
    indomain_40e_pass = 0
    indomain_lat: List[float] = []

    try:
        worker_device = backend.worker_device
        for idx, (item, (el_code, reg_tok)) in enumerate(zip(picks, coords_12), 1):
            noetic = int(el_code[1])
            domain = el_code[2]
            coord = m40.Element40Coord(noetic=noetic, domain=domain, register=reg_tok)
            ts = time.perf_counter()
            raw_txt = backend.generate(
                coord,
                item["input_text"],
                {"loop_status": "SUCCESS_EVALUATED"},
                fallback_text=item["input_text"],
                situation_override=item["situation"],
                cue_override=item["input_text"],
                names_map=names_map_for(item),
            )
            ms = round((time.perf_counter() - ts) * 1000.0, 3)
            indomain_lat.append(ms)
            mc_ok, mc_why = mouth_check.check(item["situation"], item["input_text"], raw_txt, fact_words, item.get("reading"))
            s_ok, s_why = mouth_check.sense_ok(raw_txt)
            mres = mouth_id.speak(
                {"cas_address": {"domain": domain, "register": reg_tok, "element": el_code}},
                item["input_text"],
                user_text=item["input_text"],
                turn_index=idx,
                neural_fn=lambda _c, _u, _r, _txt=raw_txt: _txt,
            )
            if mc_ok:
                indomain_mc_pass += 1
            if mres.guard_ok:
                indomain_40e_pass += 1
            indomain_rows.append({
                "index": idx,
                "element": el_code,
                "register": reg_tok,
                "situation": item["situation"],
                "input_text": item["input_text"],
                "raw_neural_text": raw_txt,
                "latency_ms": ms,
                "mouth_check_ok": mc_ok,
                "mouth_check_why": mc_why,
                "sense_ok": s_ok,
                "sense_why": s_why,
                "guard_40e_ok": mres.guard_ok,
                "guard_40e_why": mres.guard_reason,
            })
    finally:
        backend.close()

    assert "torch" not in sys.modules and "numpy" not in sys.modules, "TORCH_LEAKED_INTO_BRAIN_PROCESS_FINAL"

    out = {
        "schema": "helm-live-neural-40e-transcript/2",
        "parent_process_zero_torch_verified": True,
        "worker_device": worker_device,
        "weights_path": str(WEIGHTS_PATH),
        "wall_seconds": round(time.time() - t0, 3),
        "kitchen_chat_8turn_demo": {
            "switches": chat_rep["switches"],
            "final_bias_version": chat_rep["final_bias_version"],
            "poison_test": chat_rep["poison_test"],
            "memory_role_scored": chat_rep["memory_role_scored"],
            "neural_live_guard_pass": neural_pass,
            "neural_guard_fallbacks": neural_fb,
            "mean_latency_ms": round(sum(latencies) / max(1, len(latencies)), 3),
            "turns": chat_rep["turns"],
        },
        "in_domain_12state_live_benchmark": {
            "n": len(indomain_rows),
            "mouth_check_pass": indomain_mc_pass,
            "guard_40e_pass": indomain_40e_pass,
            "mean_latency_ms": round(sum(indomain_lat) / max(1, len(indomain_lat)), 3),
            "rows": indomain_rows,
        },
    }
    out_p = OUT_DIR / "LIVE_NEURAL_40E_TRANSCRIPT.json"
    out_p.write_text(json.dumps(out, indent=2), encoding="utf-8", newline="\n")
    print(
        f"[PART2-LIVE40E] Saved {out_p} in {out['wall_seconds']}s | worker={worker_device} "
        f"| kitchen_neural_pass={neural_pass}/8 | in_domain_mc={indomain_mc_pass}/12 | 40e_guard={indomain_40e_pass}/12",
        flush=True,
    )


if __name__ == "__main__":
    main()
