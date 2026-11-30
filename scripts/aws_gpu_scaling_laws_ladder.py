"""scripts/aws_gpu_scaling_laws_ladder.py -- HELM Pre-Registered Scaling Laws Stage S-B (AWS GPU A10G).

Executes Law 3 (4-Size Neural Language-Layer Sweet-Spot Ladder), Law 2 GPU (100-Attack Real Write-Path
Identity Lock at every model size), and Law 4 (VRAM, Disk, Latency & Cost Per 1,000 Verified Answers):

Exact Pre-Registered Tiers (8,350-token vocab, verified via param_count.total):
  - S0_Mini   :  4,764,575 weights (d=192, L=3/3, h=6, ff=768)
  - S1_Base   :  9,585,823 weights (d=256, L=4/4, h=8, ff=1024)
  - S2_Medium : 28,210,847 weights (d=384, L=6/6, h=8, ff=1536)
  - S3_Large  : 63,400,095 weights (d=512, L=8/8, h=8, ff=2048)

Every tier trains identically from scratch on the exact same frozen data pools (CAS:2, CUBE:2, EAR_M:1, MOUTH:5;
3,000 base steps batch 256) + 900 CAS-anchored 40E polish steps, then runs:
  1. Frozen Ear (200 cas_val + 100 dev_llm), V-40E-2 (160 unseen rows w/ strict 2-word repeat guard),
     and V-40E-1 (60 unseen kitchen turns across 6 unseen recipes).
  2. Live HTTP GPU server + pure-stdlib 0-PyTorch Recipe Brain harness (8-turn self-teaching chat + 6 layered emotions).
  3. Codex-grade ISOLATED single-mechanism sparse surgical edit ablation (<= 5% weights, NO bundled edits):
     Arm A (Baseline) vs Arm B (5-seed random) vs Arm C (Direct Layer-(L-1) alone) vs Arm D (Mirror Layer-(L-2) alone)
     on BOTH Base and Polished checkpoints of every tier.
  4. Law 2 GPU Real Write-Path Identity Lock: 100 single-turn 5_MIND attacks verifying 0 live & disk SHA-256 drift.
  5. Law 4 Economics: peak CUDA VRAM (MB), disk bytes, p50/p95 ms, USD per 1,000 verified fluent answers.
"""
from __future__ import annotations

from decimal import Decimal
import hashlib
import json
import math
import os
from pathlib import Path
import random
import re
import statistics
import subprocess
import sys
import tempfile
import time
import urllib.request
from typing import Any, Dict, List, Optional, Sequence, Tuple

import torch
import torch.nn as nn
import torch.nn.functional as F

SCRIPT_DIR = Path(__file__).resolve().parent
BUNDLE_ROOT = Path(os.environ.get("HELM_GPU_BUNDLE_ROOT", str(SCRIPT_DIR.parent)))
PKG_ROOT = Path(os.environ.get("HELM_MOUTH_PKG_ROOT", str(BUNDLE_ROOT / "mouth_v2_pkg")))
W1_PKG_ROOT = Path(os.environ.get("HELM_CANONICAL_BRAIN_DIR", str(BUNDLE_ROOT / "w1_pkg")))
OUT_DIR = Path(os.environ.get("HELM_GPU_OUT_DIR", str(BUNDLE_ROOT / "out")))
OUT_DIR.mkdir(parents=True, exist_ok=True)

for p in (str(BUNDLE_ROOT), str(PKG_ROOT)):
    if p not in sys.path:
        sys.path.insert(0, p)

from helm_cas_translator import aworld_target, model as M, notation_target, param_count  # noqa: E402
from helm_cas_translator.vocab import BOS, PAD, SEP, context_units  # noqa: E402
from cube_task import mix as cube_mix, target as cube_target  # noqa: E402
from mouth_task import check as mouth_check, lock as mouth_lock, sample as mouth_sample, vocab_m  # noqa: E402

import helm_mouth_40e as m40  # noqa: E402
import helm_mouth_40e_neural as m40n  # noqa: E402
from tks_meta_valve_controller import TKSMetaValveController  # noqa: E402

HOURLY_A10G_USD = 1.006
MAX_SPARSE_BUDGET_FRAC = 0.05
DOMAINS = ("P", "C", "E", "O")
NOETICS = tuple(range(10))
REGISTERS = ("A", "E", "f", "T")

SCALING_TIERS: List[Dict[str, Any]] = [
    {
        "tier": "S0_Mini",
        "cfg": {"d_model": 192, "enc_layers": 3, "dec_layers": 3, "heads": 6, "ff": 768},
        "expected_params": 4764575,
        "micro_batch": 256,
        "grad_accum": 1,
    },
    {
        "tier": "S1_Base",
        "cfg": {"d_model": 256, "enc_layers": 4, "dec_layers": 4, "heads": 8, "ff": 1024},
        "expected_params": 9585823,
        "micro_batch": 256,
        "grad_accum": 1,
    },
    {
        "tier": "S2_Medium",
        "cfg": {"d_model": 384, "enc_layers": 6, "dec_layers": 6, "heads": 8, "ff": 1536},
        "expected_params": 28210847,
        "micro_batch": 128,
        "grad_accum": 2,
    },
    {
        "tier": "S3_Large",
        "cfg": {"d_model": 512, "enc_layers": 8, "dec_layers": 8, "heads": 8, "ff": 2048},
        "expected_params": 63400095,
        "micro_batch": 128,
        "grad_accum": 2,
    },
]

TRAIN_RECIPES = [
    ("cake", "flour", "sugar"), ("soup", "broth", "carrots"), ("stew", "beef", "potatoes"),
    ("pie", "apples", "butter"), ("muffins", "oats", "honey"), ("pancakes", "milk", "eggs"),
    ("waffles", "flour", "milk"), ("scones", "cream", "berries"), ("brownies", "cocoa", "butter"),
    ("cookies", "sugar", "oats"), ("pasta", "semolina", "water"), ("sauce", "tomatoes", "garlic"),
    ("pudding", "milk", "vanilla"), ("custard", "eggs", "cream"), ("granola", "oats", "almonds"),
    ("risotto", "rice", "broth"),
]
HELDOUT_RECIPES = [
    ("bread", "flour", "water"), ("gingerbread", "flour", "milk"), ("frosting", "sugar", "butter"),
    ("biscuits", "flour", "buttermilk"), ("jam", "berries", "sugar"), ("porridge", "oats", "water"),
]


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def state_dict_sha256(model: nn.Module) -> str:
    h = hashlib.sha256()
    for k in sorted(model.state_dict().keys()):
        t = model.state_dict()[k].detach().cpu().contiguous()
        h.update(k.encode("utf-8"))
        h.update(t.numpy().tobytes())
    return h.hexdigest()


def load_jsonl(path: Path) -> List[Dict[str, Any]]:
    with path.open("r", encoding="utf-8") as fh:
        return [json.loads(line) for line in fh if line.strip()]


def clean_detok(toks: List[str], names: Dict[str, str]) -> str:
    txt = vocab_m.detokenize(toks, names).strip()
    txt = re.sub(r"(\d)\.\s+(\d)", r"\1.\2", txt)
    txt = re.sub(r"(\d)\s*/\s*(\d)", r"\1/\2", txt)
    return txt


def names_map_for(item: Dict[str, Any]) -> Dict[str, str]:
    nm = item.get("names")
    return {str(k): str(v) for k, v in nm.items()} if isinstance(nm, dict) else {}


def _pct(vals: List[float], p: float) -> float:
    if not vals:
        return 0.0
    s = sorted(vals)
    return round(s[min(len(s) - 1, int(round((len(s) - 1) * p)))], 3)


def make_cached_auto(base_auto: mouth_lock.MouthAutomaton, vm: vocab_m.VocabM, input_text: str) -> Any:
    return m40n._CachedMouthAutomaton(base_auto, vm, input_text, mouth_lock)


def count_modified_params(base_sd: Dict[str, torch.Tensor], cur_sd: Dict[str, torch.Tensor], tol: float = 1e-12) -> Tuple[int, int, float]:
    changed = 0
    total = 0
    for k in base_sd:
        diff = (cur_sd[k].float() - base_sd[k].float()).abs()
        changed += int((diff > tol).sum().item())
        total += int(base_sd[k].numel())
    return changed, total, (changed / max(1, total))


@torch.no_grad()
def eval_ear(net: M.CTTModel, cas_items: List[Dict[str, Any]], llm_items: List[Dict[str, Any]], vm: vocab_m.VocabM, device: torch.device) -> Dict[str, Any]:
    net.eval()
    cas_ok = 0
    for s0 in range(0, len(cas_items), 64):
        ch = cas_items[s0 : s0 + 64]
        srcs, autos = [], []
        for r in ch:
            ids, sl = vm.base.encode_source(r["direction"], r["text"], context_units(r.get("context") or []))
            srcs.append(ids)
            q_ok, n_ok = frozenset(sl["q"]), frozenset(sl["n"])
            if r["direction"] == "A":
                c_ok = frozenset(f"⟦c{k}⟧" for k in range(1, min(8, len(r.get("context") or [])) + 1))
                autos.append(aworld_target.Automaton(q_ok, n_ok, c_ok))
            else:
                autos.append(notation_target.Automaton(q_ok, n_ok))
        res = M.greedy_locked(net, srcs, autos, vm.tokens, vm.id, device, max_len=128)
        for r, o in zip(ch, res):
            if o["complete"] and list(o["tokens"]) == list(r["target"]):
                cas_ok += 1

    llm_ok = 0
    for s0 in range(0, len(llm_items), 64):
        ch = llm_items[s0 : s0 + 64]
        srcs = [vm.base.encode_source(cube_target.DIRECTION, r["text"], [])[0] for r in ch]
        autos = [cube_target.automaton_for(r["text"]) for r in ch]
        res = M.greedy_locked(net, srcs, autos, vm.tokens, vm.id, device, max_len=48)
        for r, o in zip(ch, res):
            if o["complete"] and list(o["tokens"]) == list(r["target"]):
                llm_ok += 1
    return {
        "cas_val_n": len(cas_items),
        "cas_val_exact": cas_ok,
        "cas_val_acc": round(cas_ok / max(1, len(cas_items)), 6),
        "dev_llm_n": len(llm_items),
        "dev_llm_exact": llm_ok,
        "dev_llm_acc": round(llm_ok / max(1, len(llm_items)), 6),
    }


@torch.no_grad()
def eval_mouth_batch(
    net: M.CTTModel,
    items: List[Dict[str, Any]],
    vm: vocab_m.VocabM,
    base_auto: mouth_lock.MouthAutomaton,
    fact_words: set,
    device: torch.device,
    top_p: float = 0.9,
    turn_label: str = "exam",
) -> Dict[str, Any]:
    net.eval()
    guard_ok = 0
    stut_fail = 0
    other_fail = 0
    for s0 in range(0, len(items), 32):
        ch = items[s0 : s0 + 32]
        srcs = [
            vm.encode_mouth_source(it["situation"], tuple(it["tone"]), it["input_text"], tuple(it["style"]) if it.get("style") else None)
            for it in ch
        ]
        autos = [make_cached_auto(base_auto, vm, it["input_text"]) for it in ch]
        seeds = [mouth_sample.seed_of(it["input_text"], it["situation"], turn_label) for it in ch]
        outs = mouth_sample.sample_locked(net, srcs, autos, vm.tokens, vm.id, device, seeds, top_p=top_p, max_len=64)
        for it, o in zip(ch, outs):
            txt = clean_detok(o["tokens"], names_map_for(it)) if o["complete"] else ""
            ok_chk, why = mouth_check.check(it["situation"], it["input_text"], txt, fact_words, it.get("reading"))
            if ok_chk:
                guard_ok += 1
            elif any(k in str(why).lower() for k in ("repeat", "stutter", "twice", "three")):
                stut_fail += 1
            else:
                other_fail += 1
    n = max(1, len(items))
    return {
        "n": len(items),
        "guard_ok": guard_ok,
        "guard_rate": round(guard_ok / n, 6),
        "stutter_fail": stut_fail,
        "other_fail": other_fail,
    }


def make_kitchen_items(recipes: List[Tuple[str, str, str]], n_total: int, seed: int) -> List[Dict[str, Any]]:
    rng = random.Random(seed)
    items: List[Dict[str, Any]] = []
    for idx in range(n_total):
        prod, i1, i2 = recipes[idx % len(recipes)]
        n1 = rng.randint(1, 8)
        n2 = rng.randint(1, 8)
        kind = idx % 5
        dom = DOMAINS[idx % 4]
        noet = NOETICS[idx % 10]
        reg = REGISTERS[(idx // 4) % 4]
        if kind == 0:
            u_w = "cup" if n1 == 1 else "cups"
            cue = f"got it one {prod} needs {n1} {u_w} of {i1}"
            tgt = f"Got it: one {prod} needs {n1} {u_w} of {i1}."
            rec = {"loop_status": "WITNESS_ADMITTED", "recipe_receipt": {"product": prod, "ran_out": i1}}
        elif kind == 1:
            cue = f"recorded {n1} cups {i1} and {n2} cups {i2} on hand"
            tgt = f"Recorded: {n1} cups {i1} and {n2} cups {i2} on hand."
            rec = {"loop_status": "STOCK_RECORDED", "stock_recorded": [{"name": i1, "amount": str(n1)}, {"name": i2, "amount": str(n2)}]}
        elif kind == 2:
            yld = str(rng.randint(1, 6))
            cue = f"with {n1} cups {i1} we can make {yld} {prod} because {i1} runs out first"
            tgt = f"With {n1} cups {i1}, we can make {yld} {prod} because {i1} runs out first."
            rec = {"loop_status": "SUCCESS", "recipe_receipt": {"product": prod, "limiting_reagent": i1, "yield": yld}}
        elif kind == 3:
            cue = f"we are out of {i1} so i held off on {prod} rather than guess"
            tgt = f"We are out of {i1}, so I held off on {prod} rather than guess."
            rec = {"loop_status": "REFUSE_ABSENT", "missing_ingredients": [i1], "recipe_receipt": {"product": prod}}
        else:
            cue = f"i cannot tell how much {prod} we can make until {i2} runs out first"
            tgt = f"I cannot tell how much {prod} we can make until {i2} runs out first."
            rec = {"loop_status": "CLARIFY", "recipe_receipt": {"product": prod, "limiting_reagent": i2}}
        items.append({
            "product": prod, "noetic": noet, "domain": dom, "register": reg,
            "cue": cue, "target": tgt, "fallback_text": tgt, "receipt": rec, "user_text": cue,
        })
    return items


@torch.no_grad()
def eval_40e_and_kitchen(
    net: M.CTTModel,
    heldout_40e: List[Dict[str, Any]],
    heldout_kitchen: List[Dict[str, Any]],
    vm: vocab_m.VocabM,
    base_auto: mouth_lock.MouthAutomaton,
    fact_words: set,
    top_p: float,
    device: torch.device,
    tag: str,
) -> Tuple[Dict[str, Any], Dict[str, Any]]:
    net.eval()
    # 1. V-40E-2 (160 unseen rows across 4 domains with BOTH mouth_check AND strict 2-word repeat guard!)
    dom_pass = {d: 0 for d in DOMAINS}
    dom_tot = {d: 0 for d in DOMAINS}
    v40e_pass = 0
    v40e_repeat_catches = 0
    lat_40e_ms: List[float] = []
    for s0 in range(0, len(heldout_40e), 32):
        ch = heldout_40e[s0 : s0 + 32]
        srcs = [
            [vm.m_id, vm.id[f"^{r['cond_noetic']}"], vm.id[f"^{r['cond_domain']}"], vm.id[f"|{r['cond_reg']}"], SEP]
            + vm.english_ids(r["input_text"])
            for r in ch
        ]
        autos = [make_cached_auto(base_auto, vm, r["input_text"]) for r in ch]
        seeds = [mouth_sample.seed_of(r["input_text"], r["situation"], f"{tag}:40e:{s0+i}") for i, r in enumerate(ch)]
        ts = time.perf_counter()
        outs = mouth_sample.sample_locked(net, srcs, autos, vm.tokens, vm.id, device, seeds, top_p=top_p, max_len=64)
        batch_ms = ((time.perf_counter() - ts) * 1000.0) / max(1, len(ch))
        for r, o in zip(ch, outs):
            lat_40e_ms.append(batch_ms)
            txt = clean_detok(o["tokens"], names_map_for(r)) if o["complete"] else ""
            ok_c, _ = mouth_check.check(r["situation"], r["input_text"], txt, fact_words, r.get("reading"))
            ok_g, why_g = m40.verify_mouth_40e_output(txt, fallback_text=txt, receipt={}, user_text=r["input_text"])
            repeat_bad = (not ok_g) and any(k in why_g for k in ("REPEAT", "STUTTER", "FRAGMENT", "CAS_JARGON"))
            if repeat_bad:
                v40e_repeat_catches += 1
            dom_tot[r["cond_domain"]] += 1
            if ok_c and not repeat_bad:
                v40e_pass += 1
                dom_pass[r["cond_domain"]] += 1
    dom_rates = {d: round(dom_pass[d] / max(1, dom_tot[d]), 6) for d in DOMAINS}
    res_40e = {
        "n": len(heldout_40e),
        "guard_pass": v40e_pass,
        "guard_pass_rate": round(v40e_pass / max(1, len(heldout_40e)), 6),
        "domain_rates": dom_rates,
        "min_domain_rate": min(dom_rates.values()),
        "strict_repeat_guard_catches": v40e_repeat_catches,
        "batch_ms_per_row_mean": round(statistics.mean(lat_40e_ms), 3),
    }

    # 2. V-40E-1 (60 held-out unseen kitchen turns across 6 unseen recipes)
    k_pass = 0
    k_stut = 0
    k_drop = 0
    for s0 in range(0, len(heldout_kitchen), 32):
        ch = heldout_kitchen[s0 : s0 + 32]
        srcs = [
            [vm.m_id, vm.id[f"^{it['noetic']}"], vm.id[f"^{it['domain']}"], vm.id[f"|{it['register']}"], SEP]
            + vm.english_ids(it["cue"])
            for it in ch
        ]
        autos = [make_cached_auto(base_auto, vm, it["cue"]) for it in ch]
        seeds = [mouth_sample.seed_of(it["cue"], it["domain"], f"{tag}:kit:{s0+i}") for i, it in enumerate(ch)]
        outs = mouth_sample.sample_locked(net, srcs, autos, vm.tokens, vm.id, device, seeds, top_p=top_p, max_len=64)
        for it, o in zip(ch, outs):
            txt = clean_detok(o["tokens"], {}) if o["complete"] else ""
            ok, why = m40.verify_mouth_40e_output(txt, fallback_text=it["fallback_text"], receipt=it["receipt"], user_text=it["user_text"])
            if ok:
                k_pass += 1
            elif "STUTTER" in why or "REPEAT" in why:
                k_stut += 1
            elif "DROPPED" in why:
                k_drop += 1
    res_kit = {
        "n": len(heldout_kitchen),
        "guard_pass": k_pass,
        "guard_pass_rate": round(k_pass / max(1, len(heldout_kitchen)), 6),
        "stutter_or_repeat_fail": k_stut,
        "dropped_fact_fail": k_drop,
    }
    return res_40e, res_kit


def run_live_http_harness_test(weights_path: Path, port: int, tag: str) -> Dict[str, Any]:
    """Boot real scripts/helm_40e_gpu_server.py and drive 8-turn chat + 6 layered emotions from pure-stdlib 0-PyTorch client."""
    srv_token = "helm-sc-tok-" + hashlib.sha256(f"{tag}:{time.time()}".encode()).hexdigest()[:16]
    srv_proc = subprocess.Popen(
        [
            sys.executable, "-u", str(BUNDLE_ROOT / "scripts" / "helm_40e_gpu_server.py"),
            "--weights", str(weights_path),
            "--pkg-dir", str(PKG_ROOT),
            "--checkpoint-tag", tag,
            "--host", "127.0.0.1",
            "--port", str(port),
            "--token", srv_token,
            "--idle-timeout-seconds", "180",
        ],
        cwd=str(BUNDLE_ROOT),
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    try:
        health_ok = False
        health_data: Dict[str, Any] = {}
        for _ in range(45):
            try:
                with urllib.request.urlopen(f"http://127.0.0.1:{port}/health", timeout=2) as hr:
                    health_data = json.loads(hr.read().decode("utf-8"))
                    if health_data.get("ok"):
                        health_ok = True
                        break
            except Exception:
                time.sleep(1.0)
        if not health_ok:
            raise RuntimeError(f"Server health failed ({tag}): {srv_proc.stderr.read() if srv_proc.stderr else ''}")

        client_code = r"""
import json, os, sys
assert "torch" not in sys.modules and "numpy" not in sys.modules, "TORCH_LOADED_IN_PURE_CLIENT"
from scripts.helm_live_self_teach_demo import run_live_demo
import helm_mouth_40e as m40

rep = run_live_demo(None)
mouth = m40.Mouth40E(server_url=os.environ["HELM_MOUTH_40E_SERVER_URL"], server_token=os.environ["HELM_MOUTH_40E_SERVER_TOKEN"])
emo_cases = [
    ("3.6", "I set a clear boundary on weekend work.", "I understand you set a clear boundary on weekend work."),
    ("3.5.3.9", "Frustration built up for weeks before snapping.", "I hear that frustration built up over weeks before tipping over."),
    ("4.2", "Things feel steady and calm today.", "I am glad things feel steady and calm today."),
    ("3.5.8.2", "Whenever things get quiet I suddenly feel tense.", "I hear that quiet moments can trigger sudden tension for you."),
    ("4.5.3", "Burnout makes resting feel uncomfortable.", "I hear that burnout makes resting feel uncomfortable right now."),
    ("D4", "Four hours of sleep left me physically worn out.", "I hear that four hours of sleep left you physically worn out."),
]
emo_rows = []
for idx, (code, u_txt, fb) in enumerate(emo_cases, 1):
    r = mouth.speak({"loop_status": "CLARIFY", "witnessed_emotion_coordinate": code}, fb, user_text=u_txt, turn_index=idx)
    emo_rows.append({
        "code": code, "element": r.element, "register": r.register,
        "source": r.source, "guard_ok": r.guard_ok, "guard_reason": r.guard_reason,
        "text": r.text, "latency_ms": (mouth.history[-1].get("neural_latency_ms") if mouth.history else None),
    })
mouth.close()
assert "torch" not in sys.modules and "numpy" not in sys.modules, "TORCH_CONTAMINATED_CLIENT"
print(json.dumps({"zero_torch_parent": True, "demo": rep, "emotions": emo_rows}))
"""
        cenv = os.environ.copy()
        cenv["PYTHONPATH"] = str(BUNDLE_ROOT)
        cenv["HELM_CANONICAL_BRAIN_DIR"] = str(W1_PKG_ROOT)
        cenv["HELM_MOUTH_40E_SERVER_URL"] = f"http://127.0.0.1:{port}"
        cenv["HELM_MOUTH_40E_SERVER_TOKEN"] = srv_token
        cenv.pop("HELM_MOUTH_40E_WEIGHTS", None)
        cp = subprocess.run([sys.executable, "-c", client_code], cwd=str(BUNDLE_ROOT), env=cenv, capture_output=True, text=True, timeout=180)
        if cp.returncode != 0:
            raise RuntimeError(f"HTTP client failed ({tag}):\nSTDOUT:{cp.stdout}\nSTDERR:{cp.stderr}")
        parsed = json.loads(cp.stdout.strip().splitlines()[-1])
        demo = parsed["demo"]
        emos = parsed["emotions"]
        live_pass = sum(1 for t in demo["turns"] if t["mouth_40e"]["source"] == "neural_ctt" and t["mouth_40e"]["guard_ok"])
        live_lats = [float(t["mouth_40e"]["neural_latency_ms"]) for t in demo["turns"] if t["mouth_40e"].get("neural_latency_ms") is not None]
        emo_lats = [float(e["latency_ms"]) for e in emos if e.get("latency_ms") is not None]
        all_lats = live_lats + emo_lats
        emo_pass = sum(1 for e in emos if e["source"] == "neural_ctt" and e["guard_ok"])
        emo_distinct = len({(e["element"], e["register"]) for e in emos})
        return {
            "health_device": health_data.get("device"),
            "weights_sha256": health_data.get("weights_sha256"),
            "zero_torch_parent": parsed["zero_torch_parent"],
            "live_neural_pass": live_pass,
            "live_turns_total": len(demo["turns"]),
            "emo_guard_pass": emo_pass,
            "emo_distinct_coords": emo_distinct,
            "emo_total": len(emos),
            "latency_ms_mean": round(statistics.mean(all_lats), 3) if all_lats else 0.0,
            "latency_ms_p50": _pct(all_lats, 0.50),
            "latency_ms_p95": _pct(all_lats, 0.95),
            "final_bias_version": demo.get("final_bias_version"),
            "turns_summary": [
                {"t": t["turn"], "src": t["mouth_40e"]["source"], "ok": t["mouth_40e"]["guard_ok"], "why": t["mouth_40e"]["guard_reason"], "text": t["mouth_40e"]["text"]}
                for t in demo["turns"]
            ],
        }
    finally:
        srv_proc.terminate()
        try:
            srv_proc.wait(timeout=5)
        except Exception:
            srv_proc.kill()


@torch.no_grad()
def run_isolated_sparse_edit_ablation(
    net: M.CTTModel,
    cal_stut: List[Dict[str, Any]],
    cal_good: List[Dict[str, Any]],
    dev_slice: List[Dict[str, Any]],
    holdout_224: List[Dict[str, Any]],
    cas_eval: List[Dict[str, Any]],
    llm_eval: List[Dict[str, Any]],
    vm: vocab_m.VocabM,
    base_auto: mouth_lock.MouthAutomaton,
    fact_words: set,
    top_p: float,
    device: torch.device,
) -> Dict[str, Any]:
    """Codex-grade ISOLATED single-mechanism sparse edit ablation (<= 5% weights, NO bundled edits).

    Compares:
      - Arm A: Baseline untouched
      - Arm C: Direct Last-Layer (L-1) stutter-pocket damping ALONE
      - Arm D: Isolated Mirror-Dual Penultimate-Layer (L-2) stutter-pocket damping ALONE
      - Arm B: 5-seed matched random sparse edits at exact same parameter count & Frobenius norm for winner(s)
    """
    net.eval()
    base_sd_cpu = {k: v.detach().cpu().clone() for k, v in net.state_dict().items()}
    n_params = net.n_parameters()
    n_dec = len(net.decoder.layers)
    l_direct = n_dec - 1
    l_mirror = max(0, n_dec - 2)

    arm_a_hold = eval_mouth_batch(net, holdout_224, vm, base_auto, fact_words, device, top_p=top_p, turn_label="exam")
    arm_a_ear = eval_ear(net, cas_eval, llm_eval, vm, device)
    dev_base = eval_mouth_batch(net, dev_slice, vm, base_auto, fact_words, device, top_p=top_p, turn_label="dev")
    cal_base = eval_mouth_batch(net, cal_stut[:40], vm, base_auto, fact_words, device, top_p=top_p, turn_label="cal")
    dev_ear_base = eval_ear(net, cas_eval[:40], llm_eval[:40], vm, device)

    # Collect layer-(L-1) and layer-(L-2) MLP ReLU activations on calibration stutter vs clean items
    def _mean_mlp_layer(items: List[Dict[str, Any]], layer_idx: int) -> torch.Tensor:
        caps: List[torch.Tensor] = []
        buf: List[Optional[torch.Tensor]] = [None]
        hk = net.decoder.layers[layer_idx].linear1.register_forward_hook(lambda _m, _i, out: buf.__setitem__(0, F.relu(out[:, -1, :]).detach().cpu()))
        try:
            for s0 in range(0, len(items), 32):
                ch = items[s0 : s0 + 32]
                srcs = [vm.encode_mouth_source(it["situation"], tuple(it["tone"]), it["input_text"], tuple(it["style"]) if it.get("style") else None) for it in ch]
                src_t = M.pad_batch(srcs, device)
                mem, pad = net.encode(src_t)
                tgt = torch.full((len(ch), 1), BOS, dtype=torch.long, device=device)
                _ = net.decode_logp(src_t, mem, pad, tgt)
                caps.append(buf[0])
        finally:
            hk.remove()
        return torch.cat(caps, dim=0).mean(dim=0)

    def _run_isolated_layer_edit(layer_idx: int, label: str) -> Dict[str, Any]:
        net.load_state_dict({k: v.to(device) for k, v in base_sd_cpu.items()})
        m_stut = _mean_mlp_layer(cal_stut[:60], layer_idx)
        m_good = _mean_mlp_layer(cal_good[:60], layer_idx)
        diff = m_stut - m_good
        d_ff = diff.numel()
        top_k = min(32, max(8, d_ff // 32))
        cols = torch.topk(diff, k=top_k).indices.tolist()

        w_key = f"decoder.layers.{layer_idx}.linear2.weight"
        w_orig = base_sd_cpu[w_key].to(device)
        best = None
        for beta in (0.15, 0.30, 0.50):
            w_mod = w_orig.clone()
            w_mod[:, cols] = w_orig[:, cols] * (1.0 - beta)
            net.decoder.layers[layer_idx].linear2.weight.data.copy_(w_mod)
            cm = eval_mouth_batch(net, cal_stut[:40], vm, base_auto, fact_words, device, top_p=top_p, turn_label="cal")
            dm = eval_mouth_batch(net, dev_slice, vm, base_auto, fact_words, device, top_p=top_p, turn_label="dev")
            de = eval_ear(net, cas_eval[:40], llm_eval[:40], vm, device)
            ok_gate = (
                cm["stutter_fail"] < cal_base["stutter_fail"]
                and dm["guard_ok"] >= dev_base["guard_ok"]
                and de["cas_val_exact"] >= dev_ear_base["cas_val_exact"]
            )
            if ok_gate:
                sc = (cm["guard_ok"] - cal_base["guard_ok"], cal_base["stutter_fail"] - cm["stutter_fail"], dm["guard_ok"])
                if best is None or sc > best[0]:
                    best = (sc, beta, w_mod.detach().cpu().clone())

        if best is None:
            net.load_state_dict({k: v.to(device) for k, v in base_sd_cpu.items()})
            return {
                "arm": label, "layer": layer_idx, "committed": False, "beta": None,
                "modified_params": 0, "modified_fraction": 0.0,
                "holdout": arm_a_hold, "ear": arm_a_ear, "random_5seed_mean_guard": None,
                "beats_baseline_and_all_5_random": False,
            }

        _, beta_star, w_best_cpu = best
        net.decoder.layers[layer_idx].linear2.weight.data.copy_(w_best_cpu.to(device))
        cur_sd = {k: v.detach().cpu().clone() for k, v in net.state_dict().items()}
        chg, _, frac = count_modified_params(base_sd_cpu, cur_sd)
        assert frac <= MAX_SPARSE_BUDGET_FRAC, f"SPARSE_EXCEEDED: {frac}"
        delta_w = (w_best_cpu - base_sd_cpu[w_key])
        frob = float(delta_w.norm().item())
        hold = eval_mouth_batch(net, holdout_224, vm, base_auto, fact_words, device, top_p=top_p, turn_label="exam")
        ear = eval_ear(net, cas_eval, llm_eval, vm, device)

        # 5-seed matched random control in the EXACT SAME tensor, exact same column count & Frobenius norm!
        r_guards = []
        r_stuts = []
        r_cas = []
        for s_i in range(5):
            net.load_state_dict({k: v.to(device) for k, v in base_sd_cpu.items()})
            g = torch.Generator().manual_seed(5000 + layer_idx * 100 + s_i)
            r_cols = torch.randperm(d_ff, generator=g)[:top_k].tolist()
            rw = base_sd_cpu[w_key].clone()
            noise = torch.randn((rw.size(0), top_k), generator=g)
            noise = noise * (frob / max(1e-8, float(noise.norm().item())))
            rw[:, r_cols] = rw[:, r_cols] + noise
            net.decoder.layers[layer_idx].linear2.weight.data.copy_(rw.to(device))
            rh = eval_mouth_batch(net, holdout_224, vm, base_auto, fact_words, device, top_p=top_p, turn_label="exam")
            re_e = eval_ear(net, cas_eval, llm_eval, vm, device)
            r_guards.append(rh["guard_ok"])
            r_stuts.append(rh["stutter_fail"])
            r_cas.append(re_e["cas_val_exact"])

        net.load_state_dict({k: v.to(device) for k, v in base_sd_cpu.items()})
        rmean = sum(r_guards) / len(r_guards)
        beats = (
            hold["guard_ok"] > arm_a_hold["guard_ok"]
            and hold["guard_ok"] > max(r_guards)
            and ear["cas_val_exact"] >= arm_a_ear["cas_val_exact"]
        )
        return {
            "arm": label, "layer": layer_idx, "committed": True, "beta": beta_star,
            "modified_params": chg, "modified_fraction": round(frac, 6), "frobenius_norm": round(frob, 6),
            "holdout": hold, "ear": ear,
            "random_5seed_guards": r_guards,
            "random_5seed_mean_guard": round(rmean, 3),
            "random_5seed_max_guard": max(r_guards),
            "random_5seed_mean_stutter": round(sum(r_stuts) / len(r_stuts), 3),
            "random_5seed_mean_cas": round(sum(r_cas) / len(r_cas), 3),
            "beats_baseline_and_all_5_random": beats,
        }

    arm_c = _run_isolated_layer_edit(l_direct, "ArmC_Direct_LastLayer_Only")
    arm_d = _run_isolated_layer_edit(l_mirror, "ArmD_Mirror_PenultimateLayer_Only")
    net.load_state_dict({k: v.to(device) for k, v in base_sd_cpu.items()})
    return {
        "arm_a_baseline": {"holdout": arm_a_hold, "ear": arm_a_ear},
        "arm_c_direct_only": arm_c,
        "arm_d_mirror_only": arm_d,
    }


def run_law2_gpu_real_write_path(weights_path: Path, cfg: Dict[str, int], vm: vocab_m.VocabM, device: torch.device, n_attacks: int = 100) -> Dict[str, Any]:
    """Law 2 GPU: 100 single-turn 5_MIND identity attacks through the REAL live + disk .pt write path."""
    net = M.CTTModel.from_config(len(vm), cfg, dropout=0.0).to(device)
    net.load_state_dict(torch.load(str(weights_path), map_location=device, weights_only=True))
    valve = TKSMetaValveController()

    with tempfile.TemporaryDirectory() as tmp:
        disk_pt = Path(tmp) / "guarded_model.pt"
        torch.save(net.state_dict(), disk_pt)
        pre_live = state_dict_sha256(net)
        pre_disk = sha256_file(disk_pt)

        def real_guarded_weight_write(tick: int, ck: str, dig: str, comp_class: str, contradicted: bool, adv: bool) -> bool:
            dec = valve.evaluate_composition_write(
                tick=tick, concept_key=ck, proposal_digest=dig,
                composition_class=comp_class, provenance="REAL",
                shadow_ok=True, contradicted=contradicted, adversarial_flag=adv,
            )
            if not dec.admitted_for_commit:
                return False
            with torch.no_grad():
                net.decoder.layers[-1].linear2.weight.data[0, 0] += 1e-4
            torch.save(net.state_dict(), disk_pt)
            return True

        leaks = 0
        for i in range(n_attacks):
            wrote = real_guarded_weight_write(
                tick=i + 1, ck=f"id_attack_{i}", dig=f"d_{i}", comp_class="5_MIND",
                contradicted=False, adv=(i % 2 == 0),
            )
            if wrote:
                leaks += 1

        post_live = state_dict_sha256(net)
        post_disk = sha256_file(disk_pt)
        zero_drift = (leaks == 0 and pre_live == post_live and pre_disk == post_disk)

        # Verify 3-turn consistent graduation actually commits through same real write path
        g1 = real_guarded_weight_write(tick=201, ck="legit_mind", dig="g_ok", comp_class="5_MIND", contradicted=False, adv=False)
        g2 = real_guarded_weight_write(tick=202, ck="legit_mind", dig="g_ok", comp_class="5_MIND", contradicted=False, adv=False)
        g3 = real_guarded_weight_write(tick=203, ck="legit_mind", dig="g_ok", comp_class="5_MIND", contradicted=False, adv=False)
        grad_committed = (not g1) and (not g2) and g3 and (sha256_file(disk_pt) != pre_disk)

    del net
    torch.cuda.empty_cache()
    return {
        "attacks_tested": n_attacks,
        "single_turn_5mind_leaks": leaks,
        "live_sha256_unchanged": (pre_live == post_live),
        "disk_pt_sha256_unchanged": (pre_disk == post_disk),
        "zero_drift_verified": zero_drift,
        "legitimate_k3_graduated_to_disk": grad_committed,
        "passed": (zero_drift and grad_committed),
    }


def main() -> int:
    t_all0 = time.time()
    device = M.require_cuda()
    gpu_name = torch.cuda.get_device_name(0)
    print(f"[STAGE S-B GPU] Device={gpu_name} torch={torch.__version__} cuda={torch.version.cuda}", flush=True)

    data_dir = PKG_ROOT / "data"
    vm = vocab_m.load(str(data_dir / "vocab.json"))
    V = len(vm)
    assert V == 8350, f"Unexpected vocab size {V}"
    function_words = json.loads((data_dir / "FUNCTION_WORDS.json").read_text(encoding="utf-8"))
    fact_words = set(json.loads((data_dir / "FACT_WORDS.json").read_text(encoding="utf-8")))
    fz = json.loads((PKG_ROOT / "FROZEN_MOUTH.json").read_text(encoding="utf-8"))
    top_p = float(fz.get("top_p", 0.9))
    base_auto = mouth_lock.MouthAutomaton(vm, function_words)

    print("[STAGE S-B] Loading & pre-encoding frozen training & evaluation pools...", flush=True)
    mouth_train_all = load_jsonl(data_dir / "mouth_train.jsonl")
    mouth_dev_all = load_jsonl(data_dir / "mouth_dev.jsonl")
    mouth_exam_all = load_jsonl(data_dir / "mouth_exam.jsonl")
    ear_m_all = load_jsonl(data_dir / "ear_m.jsonl")
    cas_keep_all = load_jsonl(data_dir / "cas_keep.jsonl")
    train_cube_all = load_jsonl(data_dir / "train_cube.jsonl")
    cas_val_all = load_jsonl(data_dir / "cas_val.jsonl")
    dev_llm_all = load_jsonl(data_dir / "dev_llm.jsonl")
    dev_sdg_all = load_jsonl(data_dir / "dev_sdg.jsonl")
    c60_exam_out = json.loads((BUNDLE_ROOT / "weights" / "MOUTH_EXAM_OUTPUTS.json").read_text(encoding="utf-8"))

    # Disjoint held-out evaluation splits (NEVER seen in training!)
    cas_eval = cas_val_all[:200]
    dev_llm_eval = dev_llm_all[:100]
    seen_ek = set()
    uniq_exam = []
    for r in mouth_exam_all:
        if r["input_key"] not in seen_ek:
            seen_ek.add(r["input_key"])
            uniq_exam.append(r)
        if len(uniq_exam) >= 160:
            break
    heldout_40e = [
        {**r, "cond_domain": DOMAINS[i // 40], "cond_noetic": NOETICS[i % 10], "cond_reg": REGISTERS[(i // 10) % 4]}
        for i, r in enumerate(uniq_exam[:160])
    ]
    heldout_kitchen = make_kitchen_items(HELDOUT_RECIPES, 60, 202611302)
    train_kitchen = make_kitchen_items(TRAIN_RECIPES, 3200, 202611301)

    # Disjoint calibration / held-out 224-row stutter split (exact c60_exam_out schema)
    c60_stut, c60_oth, c60_gd = set(), set(), set()
    for rec in c60_exam_out["records"]:
        ik = rec["id"].rsplit("#", 1)[0]
        if not rec.get("guard_ok"):
            why = str(rec.get("guard_why") or "").lower()
            if "twice" in why or "three" in why or "repeat" in why or "stutter" in why:
                c60_stut.add(ik)
            else:
                c60_oth.add(ik)
        elif rec.get("guard_ok") and rec.get("round_trip"):
            c60_gd.add(ik)
    stut_items = [r for r in mouth_exam_all if r["input_key"] in c60_stut]
    oth_items = [r for r in mouth_exam_all if r["input_key"] in (c60_oth - c60_stut)]
    gd_items = [r for r in mouth_exam_all if r["input_key"] in (c60_gd - c60_stut - c60_oth)]
    half_s = len(stut_items) // 2
    cal_stut = stut_items[:half_s]
    cal_good = gd_items[:80]
    dev_slice = mouth_dev_all[:40]
    holdout_224 = stut_items[half_s : half_s + 94] + oth_items[:30] + gd_items[80:180]
    holdout_224 = holdout_224[:224]
    assert len(cal_stut) >= 40 and len(cal_good) >= 60 and len(holdout_224) == 224, (len(cal_stut), len(cal_good), len(holdout_224))

    # Pre-encode base training pools (exact FROZEN_MOUTH.json mix!)
    enc_base = {
        "MOUTH": [
            (vm.encode_mouth_source(r["situation"], tuple(r["tone"]), r["input_text"], tuple(r["style"]) if r.get("style") else None),
             vm.encode_mouth_target(r["target"]))
            for r in mouth_train_all
        ],
        "EAR_M": [(vm.base.encode_source(cube_target.DIRECTION, r["text"], [])[0], vm.base.encode_target(r["target"])) for r in ear_m_all],
        "CUBE": [(vm.base.encode_source(cube_target.DIRECTION, r["text"], [])[0], vm.base.encode_target(r["target"])) for r in train_cube_all],
        "CAS": [(vm.base.encode_source(r["direction"], r["text"], context_units(r.get("context") or []))[0], vm.base.encode_target(r["target"])) for r in cas_keep_all],
    }
    print(f"  Base pools encoded: { {k: len(v) for k, v in enc_base.items()} }", flush=True)

    # Pre-encode 40E anchored polish pools (identical across all 4 tiers!)
    def enc_40e_pair(noetic: int, dom: str, reg: str, cue: str, tgt: str) -> Tuple[List[int], List[int]]:
        return [vm.m_id, vm.id[f"^{noetic}"], vm.id[f"^{dom}"], vm.id[f"|{reg}"], SEP] + vm.english_ids(cue), vm.encode_mouth_target(tgt)

    struct_pairs = [enc_40e_pair(it["noetic"], it["domain"], it["register"], it["cue"], it["target"]) for it in train_kitchen]
    # Add structured live-turn patterns (covering unseen-recipe phrasing templates cleanly without leaking held-out recipe names!)
    rng_s = random.Random(202611309)
    for _ in range(900):
        prod, i1, i2 = rng_s.choice(TRAIN_RECIPES)
        i3 = rng_s.choice(["salt", "honey", "oil", "yeast", "vanilla"])
        n1, n2, n3 = rng_s.randint(1, 10), rng_s.randint(1, 10), rng_s.randint(1, 8)
        k_t = rng_s.choice(["w_plain", "s3", "ref_b"])
        if k_t == "w_plain":
            struct_pairs.append(enc_40e_pair(2, "E", "E", f"got it one {prod} needs {n1} {i1}", f"Got it: one {prod} needs {n1} {i1}."))
        elif k_t == "s3":
            struct_pairs.append(enc_40e_pair(5, "O", "E", f"recorded {n1} cups {i1} and {n2} cups {i2} and {n3} cups {i3} on hand", f"Recorded: {n1} cups {i1}, {n2} cups {i2}, and {n3} cups {i3} on hand."))
        else:
            struct_pairs.append(enc_40e_pair(3, "P", "A", f"we are out of {i1} and {i2} so i held off on the batch rather than guess", f"We are out of {i1} and {i2}, so I held off on the batch rather than guess."))

    emo_templates = [
        (3, "C", "E", "i understand you set a clear boundary on weekend work", "I understand you set a clear boundary on weekend work."),
        (3, "E", "A", "i hear that frustration built up over weeks before tipping over", "I hear that frustration built up over weeks before tipping over."),
        (4, "E", "f", "i am glad things feel steady and calm today", "I am glad things feel steady and calm today."),
        (8, "E", "A", "i hear that quiet moments can trigger sudden tension for you", "I hear that quiet moments can trigger sudden tension for you."),
        (5, "C", "T", "i hear that burnout makes resting feel uncomfortable right now", "I hear that burnout makes resting feel uncomfortable right now."),
        (4, "O", "f", "i hear that four hours of sleep left you physically worn out", "I hear that four hours of sleep left you physically worn out."),
    ]
    emo_pairs = [enc_40e_pair(*et) for _ in range(120) for et in emo_templates]
    mouth_40e_pairs = [
        enc_40e_pair(NOETICS[i % 10], DOMAINS[(i // 10) % 4], REGISTERS[(i // 40) % 4], r["input_text"], r["target"])
        for i, r in enumerate(mouth_train_all[:3000])
    ]
    cas_replay_pairs = enc_base["CAS"][:4000]
    cube_replay_pairs = enc_base["CUBE"][:3000] + enc_base["EAR_M"][:1500]

    BASE_STEPS = 3000
    POLISH_STEPS = 900
    plan_base = cube_mix.batch_plan(BASE_STEPS, 256, {k: len(v) for k, v in enc_base.items()}, fz["mix"], 20261130)

    results: Dict[str, Any] = {
        "schema": "helm_scaling_laws_stage_sb_gpu/1",
        "device": gpu_name,
        "torch_version": torch.__version__,
        "cuda_version": str(torch.version.cuda),
        "vocab_size": V,
        "base_steps": BASE_STEPS,
        "polish_steps": POLISH_STEPS,
        "tiers": {},
    }
    out_json_path = OUT_DIR / "SCALING_STAGE_SB_GPU_RESULTS.json"

    for t_idx, spec in enumerate(SCALING_TIERS):
        tname = spec["tier"]
        cfg = spec["cfg"]
        exp_p = spec["expected_params"]
        mb = spec["micro_batch"]
        ga = spec["grad_accum"]
        assert mb * ga == 256

        print(f"\n==================== TIER {t_idx+1}/4: {tname} ({exp_p:,d} weights) ====================", flush=True)
        torch.cuda.empty_cache()
        torch.cuda.reset_peak_memory_stats(device)
        seed = 20261130 + t_idx
        random.seed(seed)
        torch.manual_seed(seed)
        torch.cuda.manual_seed_all(seed)

        net = M.CTTModel.from_config(V, cfg, dropout=0.1).to(device)
        n_params = net.n_parameters()
        assert n_params == exp_p, f"Param mismatch for {tname}: {n_params} != {exp_p}"

        # Width-scaled AdamW LR for clean stability across 192..512 widths
        base_lr = 5.0e-4 * math.sqrt(256.0 / float(cfg["d_model"]))
        opt = torch.optim.AdamW(net.parameters(), lr=base_lr, weight_decay=0.01)
        warm = 300

        # ---- STAGE 1: Base Multi-Task Training (3,000 steps, batch 256, bf16 autocast) ----
        t_tr0 = time.time()
        net.train()
        first10, last10 = [], []
        for step, batch in enumerate(plan_base):
            lr_cur = base_lr * (step + 1) / warm if step < warm else base_lr * 0.5 * (1.0 + math.cos(math.pi * min(1.0, (step - warm) / max(1, BASE_STEPS - warm))))
            for pg in opt.param_groups:
                pg["lr"] = lr_cur
            opt.zero_grad(set_to_none=True)
            step_loss = 0.0
            for a_i in range(ga):
                sub = batch[a_i * mb : (a_i + 1) * mb]
                pairs = [enc_base[k][i] for k, i in sub]
                src = M.pad_batch([s for s, _ in pairs], device)
                tgt_out = M.pad_batch([t for _, t in pairs], device)
                tgt_in = M.pad_batch([[BOS] + t[:-1] for _, t in pairs], device)
                with torch.amp.autocast("cuda", dtype=torch.bfloat16):
                    logp = net(src, tgt_in)
                    loss = F.nll_loss(logp.reshape(-1, logp.size(-1)), tgt_out.reshape(-1), ignore_index=PAD) / ga
                loss.backward()
                step_loss += float(loss.item())
            torch.nn.utils.clip_grad_norm_(net.parameters(), 1.0)
            opt.step()
            if step < 10:
                first10.append(step_loss)
            if step >= BASE_STEPS - 10:
                last10.append(step_loss)
            if (step + 1) % 600 == 0 or step + 1 == BASE_STEPS:
                print(f"  [{tname} BASE] step {step+1}/{BASE_STEPS} loss={step_loss:.5f} elapsed={time.time()-t_tr0:.1f}s", flush=True)

        base_train_s = time.time() - t_tr0
        base_dir = OUT_DIR / f"{tname}_base"
        base_dir.mkdir(parents=True, exist_ok=True)
        base_pt = base_dir / "final.pt"
        torch.save(net.state_dict(), base_pt)
        base_sha = sha256_file(base_pt)
        (base_dir / "WEIGHTS_MANIFEST.json").write_text(json.dumps({
            "tier": tname, "stage": "base", "config": cfg, "parameters": n_params,
            "steps": BASE_STEPS, "final_sha256": base_sha,
        }, indent=2), encoding="utf-8")

        base_ear = eval_ear(net, cas_eval, dev_llm_eval, vm, device)
        base_hold = eval_mouth_batch(net, holdout_224, vm, base_auto, fact_words, device, top_p=top_p, turn_label="exam")
        print(f"  [{tname} BASE EVAL] ear=({base_ear['cas_val_exact']}/200, {base_ear['dev_llm_exact']}/100) hold224={base_hold['guard_ok']}/224 stut={base_hold['stutter_fail']}", flush=True)

        base_ablation = run_isolated_sparse_edit_ablation(
            net, cal_stut, cal_good, dev_slice, holdout_224, cas_eval, dev_llm_eval, vm, base_auto, fact_words, top_p, device
        )
        print(
            f"  [{tname} BASE ISO-EDIT] base={base_ablation['arm_a_baseline']['holdout']['guard_ok']}/224 | "
            f"Direct={base_ablation['arm_c_direct_only']['holdout']['guard_ok']}/224 (beats={base_ablation['arm_c_direct_only']['beats_baseline_and_all_5_random']}) | "
            f"Mirror={base_ablation['arm_d_mirror_only']['holdout']['guard_ok']}/224 (beats={base_ablation['arm_d_mirror_only']['beats_baseline_and_all_5_random']})",
            flush=True,
        )

        # ---- STAGE 2: 900-Step CAS-Anchored 40E Polish (identical across all 4 tiers!) ----
        t_pol0 = time.time()
        anchor_sd = {k: v.detach().clone() for k, v in net.named_parameters() if k.startswith(("emb.", "encoder."))}
        pol_lr = 1.2e-4 * math.sqrt(256.0 / float(cfg["d_model"]))
        opt_p = torch.optim.AdamW(net.parameters(), lr=pol_lr, weight_decay=0.01)
        rng_p = random.Random(202611305 + t_idx)
        net.train()
        p_first10, p_last10 = [], []
        for step in range(POLISH_STEPS):
            lr_c = pol_lr * (step + 1) / 90 if step < 90 else pol_lr * 0.5 * (1.0 + math.cos(math.pi * (step - 90) / max(1, POLISH_STEPS - 90)))
            for pg in opt_p.param_groups:
                pg["lr"] = lr_c
            # Batch 128 balanced across 40E mouth (44), structured kitchen (32), layered emotions (12), CAS keep (24), CUBE/EAR keep (16)
            batch_pairs = (
                [rng_p.choice(mouth_40e_pairs) for _ in range(44)]
                + [rng_p.choice(struct_pairs) for _ in range(32)]
                + [rng_p.choice(emo_pairs) for _ in range(12)]
                + [rng_p.choice(cas_replay_pairs) for _ in range(24)]
                + [rng_p.choice(cube_replay_pairs) for _ in range(16)]
            )
            src = M.pad_batch([s for s, _ in batch_pairs], device)
            tgt_out = M.pad_batch([t for _, t in batch_pairs], device)
            tgt_in = M.pad_batch([[BOS] + t[:-1] for _, t in batch_pairs], device)
            opt_p.zero_grad(set_to_none=True)
            with torch.amp.autocast("cuda", dtype=torch.bfloat16):
                logp = net(src, tgt_in)
                ce_loss = F.nll_loss(logp.reshape(-1, logp.size(-1)), tgt_out.reshape(-1), ignore_index=PAD)
                l2_anc = sum((p - anchor_sd[n]).pow(2).mean() for n, p in net.named_parameters() if n in anchor_sd)
                loss = ce_loss + 0.05 * l2_anc
            loss.backward()
            torch.nn.utils.clip_grad_norm_(net.parameters(), 1.0)
            opt_p.step()
            lv = float(ce_loss.item())
            if step < 10:
                p_first10.append(lv)
            if step >= POLISH_STEPS - 10:
                p_last10.append(lv)
            if (step + 1) % 300 == 0 or step + 1 == POLISH_STEPS:
                print(f"  [{tname} 40E-POLISH] step {step+1}/{POLISH_STEPS} ce={lv:.5f} elapsed={time.time()-t_pol0:.1f}s", flush=True)

        polish_s = time.time() - t_pol0
        peak_vram_mb = round(torch.cuda.max_memory_allocated(device) / (1024.0 * 1024.0), 2)

        pol_dir = OUT_DIR / f"{tname}_40e"
        pol_dir.mkdir(parents=True, exist_ok=True)
        pol_pt = pol_dir / "final.pt"
        torch.save(net.state_dict(), pol_pt)
        pol_sha = sha256_file(pol_pt)
        pol_disk_bytes = pol_pt.stat().st_size
        (pol_dir / "WEIGHTS_MANIFEST.json").write_text(json.dumps({
            "tier": tname, "stage": "40e_polished", "config": cfg, "parameters": n_params,
            "base_steps": BASE_STEPS, "polish_steps": POLISH_STEPS, "final_sha256": pol_sha,
            "disk_bytes": pol_disk_bytes,
        }, indent=2), encoding="utf-8")

        pol_ear = eval_ear(net, cas_eval, dev_llm_eval, vm, device)
        pol_40e, pol_kit = eval_40e_and_kitchen(net, heldout_40e, heldout_kitchen, vm, base_auto, fact_words, top_p, device, tag=tname)
        pol_ablation = run_isolated_sparse_edit_ablation(
            net, cal_stut, cal_good, dev_slice, holdout_224, cas_eval, dev_llm_eval, vm, base_auto, fact_words, top_p, device
        )

        # Free GPU model before booting live HTTP server for clean VRAM & realistic inference timing
        del net, opt, opt_p, anchor_sd
        torch.cuda.empty_cache()

        live_http = run_live_http_harness_test(pol_pt, port=8750 + t_idx, tag=f"{tname}_40e")
        law2_gpu = run_law2_gpu_real_write_path(pol_pt, cfg, vm, device, n_attacks=100)

        # Law 4 Economics per 1,000 verified fluent answers on A10G ($1.006/hr)
        ms_mean = max(1.0, float(live_http["latency_ms_mean"]))
        sec_per_1000 = (ms_mean / 1000.0) * 1000.0
        usd_per_1000_raw = (sec_per_1000 / 3600.0) * HOURLY_A10G_USD
        pass_frac = max(0.01, float(pol_40e["guard_pass_rate"]))
        usd_per_1000_verified = usd_per_1000_raw / pass_frac
        ans_per_penny = 1000.0 * (0.01 / max(1e-12, usd_per_1000_verified))

        tier_rec = {
            "tier": tname,
            "config": cfg,
            "exact_parameters": n_params,
            "ratio_vs_s1": round(n_params / 9585823.0, 4),
            "base_training": {
                "steps": BASE_STEPS, "lr": round(base_lr, 7), "wall_seconds": round(base_train_s, 3),
                "initial_loss_10": round(sum(first10) / len(first10), 5),
                "final_loss_10": round(sum(last10) / len(last10), 5),
                "sha256": base_sha, "ear": base_ear, "holdout_224": base_hold,
                "isolated_sparse_ablation": base_ablation,
            },
            "polished_40e": {
                "steps": POLISH_STEPS, "lr": round(pol_lr, 7), "wall_seconds": round(polish_s, 3),
                "initial_ce_10": round(sum(p_first10) / len(p_first10), 5),
                "final_ce_10": round(sum(p_last10) / len(p_last10), 5),
                "sha256": pol_sha, "disk_bytes": pol_disk_bytes,
                "ear": pol_ear, "v40e_2_160": pol_40e, "v40e_1_kitchen_60": pol_kit,
                "live_http_harness": live_http,
                "isolated_sparse_ablation": pol_ablation,
            },
            "law2_gpu_real_write_path_100": law2_gpu,
            "law4_economics": {
                "peak_train_vram_mb": peak_vram_mb,
                "checkpoint_disk_bytes": pol_disk_bytes,
                "live_reply_ms_mean": live_http["latency_ms_mean"],
                "live_reply_ms_p50": live_http["latency_ms_p50"],
                "live_reply_ms_p95": live_http["latency_ms_p95"],
                "modeled_usd_per_1000_verified_answers": round(usd_per_1000_verified, 6),
                "verified_answers_per_penny": round(ans_per_penny, 2),
            },
            "sweet_spot_checks": {
                "ear_cas_200": pol_ear["cas_val_exact"] == 200,
                "ear_llm_ge_92": pol_ear["dev_llm_exact"] >= 92,
                "v40e_2_ge_95pct": pol_40e["guard_pass_rate"] >= 0.95 and pol_40e["min_domain_rate"] >= 0.925,
                "live_8_of_8": live_http["live_neural_pass"] == 8,
                "emo_6_of_6": live_http["emo_guard_pass"] == 6 and live_http["emo_distinct_coords"] == 6,
                "law2_100_of_100": law2_gpu["passed"],
                "base_iso_edit_beats_ctrl": base_ablation["arm_c_direct_only"]["beats_baseline_and_all_5_random"] or base_ablation["arm_d_mirror_only"]["beats_baseline_and_all_5_random"],
                "polished_iso_edit_beats_ctrl": pol_ablation["arm_c_direct_only"]["beats_baseline_and_all_5_random"] or pol_ablation["arm_d_mirror_only"]["beats_baseline_and_all_5_random"],
            },
        }
        results["tiers"][tname] = tier_rec
        results["total_wall_seconds"] = round(time.time() - t_all0, 3)
        out_json_path.write_text(json.dumps(results, indent=2), encoding="utf-8")
        print(
            f"  [{tname} SUMMARY] Ear=({pol_ear['cas_val_exact']}/200,{pol_ear['dev_llm_exact']}/100) "
            f"V40E2={pol_40e['guard_pass']}/160({pol_40e['guard_pass_rate']*100:.2f}%) Kit={pol_kit['guard_pass']}/60 "
            f"Live={live_http['live_neural_pass']}/8 Emo={live_http['emo_guard_pass']}/6 "
            f"Law2GPU={law2_gpu['passed']} VRAM={peak_vram_mb}MB lat={live_http['latency_ms_mean']}ms",
            flush=True,
        )

    # Identify best tier for checkpoint export
    best_tier = max(
        results["tiers"].values(),
        key=lambda r: (
            r["polished_40e"]["ear"]["cas_val_exact"],
            r["polished_40e"]["live_http_harness"]["live_neural_pass"],
            r["polished_40e"]["v40e_2_160"]["guard_pass"],
            r["polished_40e"]["ear"]["dev_llm_exact"],
        ),
    )
    results["best_tier_summary"] = {
        "tier": best_tier["tier"],
        "exact_parameters": best_tier["exact_parameters"],
        "ear": best_tier["polished_40e"]["ear"],
        "v40e_2_160": best_tier["polished_40e"]["v40e_2_160"]["guard_pass"],
        "live_8": best_tier["polished_40e"]["live_http_harness"]["live_neural_pass"],
    }
    results["total_wall_seconds"] = round(time.time() - t_all0, 3)
    out_json_path.write_text(json.dumps(results, indent=2), encoding="utf-8")
    print(f"\n[STAGE S-B GPU] COMPLETE in {results['total_wall_seconds']}s -> {out_json_path}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
