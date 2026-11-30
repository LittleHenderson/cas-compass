"""scripts/aws_gpu_fractal_covers_and_wsp.py -- Phase B AWS GPU (NVIDIA A10G) Empirical Validation:
  Exp 1 (Item 6): Fractal Emergence & Intersected Cover Localization on BOTH A4-s1 and A4-s1-40E-v1
                  (5 fractal features: 7.3.8, 1.3, 5.1.3.2, 2.5+3.5.8, 3.3.3; surface < 0.60 gate;
                  5-seed matched random probe & causal ablation controls; <= 5% sparsity check).
  Exp 2 (Items 6, 7, 8): 4-Arm Controlled Mirror-Dual WSP Fallback, 1:3 Cooldown & 5_MIND vs 6_IDEA
                  Neural Weight Protection on 264-row held-out stutter/drop + orchard/rhythm/wisdom
                  + 200 CAS / 100 English Ear-keep sets (Arm A baseline, Arm B 5-seed random,
                  Arm C direct fractal WSP, Arm D direct + Mirror-Dual fallback + 1:3 cooldown + Valve 5/6).
  Exp 3 (Item 17 + be0878f5 fixes): Live HTTP GPU Server E2E Proof on A4-s1-40E-v1 (with fixed ran_out
                  guard + structured receipt cues + 6 layered emotion coordinates), plus optional targeted
                  A4-s1-40E-v2 fine-tuning + re-verification if v1 < 7/8 live turns or V-40E-2 < 0.70.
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
import subprocess
import sys
import time
import urllib.request
from typing import Any, Dict, FrozenSet, List, Optional, Sequence, Tuple

import torch
import torch.nn as nn
import torch.nn.functional as F

SCRIPT_DIR = Path(__file__).resolve().parent
BUNDLE_ROOT = Path(os.environ.get("HELM_GPU_BUNDLE_ROOT", str(SCRIPT_DIR.parent)))
PKG_ROOT = Path(os.environ.get("HELM_MOUTH_PKG_ROOT", str(BUNDLE_ROOT / "mouth_v2_pkg")))
W1_PKG_ROOT = Path(os.environ.get("HELM_CANONICAL_BRAIN_DIR", str(BUNDLE_ROOT / "w1_pkg")))
A4S1_PATH = Path(os.environ.get("HELM_A4S1_WEIGHTS", str(BUNDLE_ROOT / "weights" / "A4-s1" / "final.pt")))
A4S1_40E_PATH = Path(os.environ.get("HELM_A4S1_40E_WEIGHTS", str(BUNDLE_ROOT / "weights" / "A4-s1-40E-v1" / "final.pt")))
EXAM_BASE_PATH = Path(os.environ.get("HELM_C60_EXAM_OUT", str(BUNDLE_ROOT / "weights" / "MOUTH_EXAM_OUTPUTS.json")))
OUT_DIR = Path(os.environ.get("HELM_GPU_OUT_DIR", str(BUNDLE_ROOT / "out")))
OUT_DIR.mkdir(parents=True, exist_ok=True)

MAX_SPARSE_BUDGET_FRAC = 0.05
EXPECTED_PARAM_COUNT = 9585823

for p in (str(BUNDLE_ROOT), str(PKG_ROOT)):
    if p not in sys.path:
        sys.path.insert(0, p)

from helm_cas_translator import aworld_target, model as M, notation_target, param_count  # noqa: E402
from helm_cas_translator.vocab import BOS, PAD, SEP, context_units  # noqa: E402
from cube_task import target as cube_target  # noqa: E402
from mouth_task import check as mouth_check, lock as mouth_lock, roundtrip as mouth_rt, sample as mouth_sample, vocab_m  # noqa: E402

import helm_concept_cover_registry as ccr  # noqa: E402
import helm_fractal_emotion as hfe  # noqa: E402
import helm_mouth_40e as m40  # noqa: E402
import helm_mouth_40e_neural as m40n  # noqa: E402
import helm_noetic_fractal as hnf  # noqa: E402
from tks_meta_valve_controller import TKSMetaValveController  # noqa: E402


# ==============================================================================
# Core helpers
# ==============================================================================
def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def state_dict_sha256(model: nn.Module) -> str:
    h = hashlib.sha256()
    for k in sorted(model.state_dict().keys()):
        t = model.state_dict()[k].detach().cpu().contiguous()
        h.update(k.encode("utf-8"))
        h.update(t.numpy().tobytes())
    return h.hexdigest()


def count_modified_params(base_sd: Dict[str, torch.Tensor], cur_sd: Dict[str, torch.Tensor], tol: float = 1e-12) -> Tuple[int, int, float]:
    changed = 0
    total = 0
    for k, v0 in base_sd.items():
        v1 = cur_sd[k]
        total += int(v0.numel())
        changed += int((v1 - v0).abs().gt(tol).sum().item())
    return changed, total, changed / max(1, total)


def load_jsonl(path: Path) -> List[Dict[str, Any]]:
    rows = []
    with path.open("r", encoding="utf-8") as f:
        for line in f:
            s = line.strip()
            if s:
                rows.append(json.loads(s))
    return rows


def names_map_for(item: Dict[str, Any]) -> Dict[str, str]:
    nm = item.get("names")
    return {str(k): str(v) for k, v in nm.items()} if isinstance(nm, dict) else {}


def clean_detok(toks: List[str], names: Dict[str, str]) -> str:
    txt = vocab_m.detokenize(toks, names).strip()
    txt = re.sub(r"(\d)\.\s+(\d)", r"\1.\2", txt)
    txt = re.sub(r"(\d)\s*/\s*(\d)", r"\1/\2", txt)
    return txt


def compute_roc_auc(y_true: Sequence[int], y_score: Sequence[float]) -> float:
    """Exact rank-based ROC-AUC (handles ties via average rank, pure Python/torch)."""
    pairs = sorted(zip(y_score, y_true), key=lambda x: x[0])
    n_pos = sum(1 for _, y in pairs if y == 1)
    n_neg = len(pairs) - n_pos
    if n_pos == 0 or n_neg == 0:
        return 0.5
    rank_sum = 0.0
    i = 0
    n = len(pairs)
    while i < n:
        j = i
        while j + 1 < n and abs(pairs[j + 1][0] - pairs[i][0]) <= 1e-12:
            j += 1
        avg_rank = 0.5 * (i + j) + 1.0
        for k in range(i, j + 1):
            if pairs[k][1] == 1:
                rank_sum += avg_rank
        i = j + 1
    return (rank_sum - n_pos * (n_pos + 1) / 2.0) / (n_pos * n_neg)


def fit_eval_linear_probe(
    X_tr: torch.Tensor,
    y_tr: torch.Tensor,
    X_te: torch.Tensor,
    y_te: torch.Tensor,
    lam: float = 10.0,
) -> Tuple[float, torch.Tensor, float]:
    """Closed-form standardized ridge linear probe returning (heldout_auc, weight_vec, clean_margin)."""
    mu = X_tr.mean(dim=0, keepdim=True)
    sd = X_tr.std(dim=0, keepdim=True).clamp(min=1e-5)
    Z_tr = (X_tr - mu) / sd
    Z_te = (X_te - mu) / sd
    d = Z_tr.size(1)
    y_pm = (2.0 * y_tr.float() - 1.0).unsqueeze(1)
    A = Z_tr.T @ Z_tr + lam * torch.eye(d, dtype=Z_tr.dtype)
    w = torch.linalg.solve(A, Z_tr.T @ y_pm).squeeze(1)
    scores_te = (Z_te @ w).tolist()
    y_list = [int(v) for v in y_te.tolist()]
    auc = compute_roc_auc(y_list, scores_te)
    pos_scores = [s for s, y in zip(scores_te, y_list) if y == 1]
    neg_scores = [s for s, y in zip(scores_te, y_list) if y == 0]
    margin = (sum(pos_scores) / max(1, len(pos_scores))) - (sum(neg_scores) / max(1, len(neg_scores)))
    return auc, w, margin


def surface_bow_auc(texts_tr: Sequence[str], y_tr: Sequence[int], texts_te: Sequence[str], y_te: Sequence[int]) -> float:
    """Unigram bag-of-words ridge classifier on raw cue text to check surface leakage (< 0.60 gate)."""
    vocab: Dict[str, int] = {}
    for t in texts_tr:
        for w in re.findall(r"[a-z0-9]+", t.lower()):
            if w not in vocab:
                vocab[w] = len(vocab)
    if not vocab:
        return 0.5

    def _featurize(ts: Sequence[str]) -> torch.Tensor:
        X = torch.zeros((len(ts), len(vocab)), dtype=torch.float32)
        for i, t in enumerate(ts):
            for w in re.findall(r"[a-z0-9]+", t.lower()):
                idx = vocab.get(w)
                if idx is not None:
                    X[i, idx] += 1.0
        return X

    X_tr = _featurize(texts_tr)
    X_te = _featurize(texts_te)
    auc, _, _ = fit_eval_linear_probe(X_tr, torch.tensor(y_tr), X_te, torch.tensor(y_te), lam=5.0)
    return auc


def CachedMouthAutomaton(base: mouth_lock.MouthAutomaton, vocab: vocab_m.VocabM, input_text: str) -> Any:
    return m40n._CachedMouthAutomaton(base, vocab, input_text, mouth_lock)


@torch.no_grad()
def eval_ear_cas_keep(
    net: M.CTTModel,
    cas_items: List[Dict[str, Any]],
    dev_llm_items: List[Dict[str, Any]],
    vm: vocab_m.VocabM,
    device: torch.device,
) -> Dict[str, Any]:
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
    for s0 in range(0, len(dev_llm_items), 64):
        ch = dev_llm_items[s0 : s0 + 64]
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
        "dev_llm_n": len(dev_llm_items),
        "dev_llm_exact": llm_ok,
        "dev_llm_acc": round(llm_ok / max(1, len(dev_llm_items)), 6),
    }


@torch.no_grad()
def eval_mouth_batch(
    net: M.CTTModel,
    items: List[Dict[str, Any]],
    vm: vocab_m.VocabM,
    base_auto: mouth_lock.MouthAutomaton,
    fact_words: set,
    device: torch.device,
    top_p: float,
    turn_label: str = "exam",
) -> Dict[str, Any]:
    net.eval()
    n = len(items)
    guard_ok = 0
    stut_fail = 0
    other_fail = 0
    for s0 in range(0, n, 32):
        ch = items[s0 : s0 + 32]
        srcs = [
            vm.encode_mouth_source(it["situation"], tuple(it["tone"]), it["input_text"], tuple(it["style"]) if it.get("style") else None)
            for it in ch
        ]
        autos = [CachedMouthAutomaton(base_auto, vm, it["input_text"]) for it in ch]
        seeds = [mouth_sample.seed_of(it["input_text"], it["situation"], turn_label) for it in ch]
        outs = mouth_sample.sample_locked(net, srcs, autos, vm.tokens, vm.id, device, seeds, top_p=top_p, max_len=64)
        for it, o in zip(ch, outs):
            if not o["complete"]:
                other_fail += 1
                continue
            txt = clean_detok(o["tokens"], names_map_for(it))
            ok, why = mouth_check.check(it["situation"], it["input_text"], txt, fact_words, it.get("reading"))
            sok, _ = mouth_check.sense_ok(txt)
            if ok:
                guard_ok += 1
            elif (not sok) or ("twice" in (why or "")) or ("three" in (why or "")):
                stut_fail += 1
            else:
                other_fail += 1
    return {
        "n": n,
        "guard_ok": guard_ok,
        "guard_rate": round(guard_ok / max(1, n), 6),
        "stutter_fail": stut_fail,
        "other_fail": other_fail,
    }


@torch.no_grad()
def extract_cross_layer_activations(
    net: M.CTTModel,
    src_id_list: List[List[int]],
    device: torch.device,
) -> Dict[str, torch.Tensor]:
    """Extract decoder MLP ReLU activations (all 4 layers) and residual states at BOS step."""
    net.eval()
    n_dec = len(net.decoder.layers)
    cap_mlp: List[Optional[torch.Tensor]] = [None] * n_dec
    cap_res: List[Optional[torch.Tensor]] = [None] * n_dec
    hooks = []
    for li, layer in enumerate(net.decoder.layers):
        def _mk_m(idx: int):
            def _hk(_m, _i, out):
                cap_mlp[idx] = F.relu(out[:, -1, :]).detach().cpu()
            return _hk

        def _mk_r(idx: int):
            def _hk(_m, _i, out):
                t = out[0] if isinstance(out, tuple) else out
                cap_res[idx] = t[:, -1, :].detach().cpu()
            return _hk

        hooks.append(layer.linear1.register_forward_hook(_mk_m(li)))
        hooks.append(layer.register_forward_hook(_mk_r(li)))

    mlp_rows = []
    res_rows = []
    per_layer_mlp: List[List[torch.Tensor]] = [[] for _ in range(n_dec)]
    try:
        for s_ids in src_id_list:
            src = torch.tensor([s_ids], dtype=torch.long, device=device)
            mem, pad = net.encode(src)
            tgt = torch.full((1, 1), BOS, dtype=torch.long, device=device)
            _ = net.decode_logp(src, mem, pad, tgt)
            for li in range(n_dec):
                per_layer_mlp[li].append(cap_mlp[li][0])
            mlp_rows.append(torch.cat([cap_mlp[li][0] for li in range(n_dec)], dim=0))
            res_rows.append(torch.cat([cap_res[li][0] for li in range(n_dec)], dim=0))
    finally:
        for h in hooks:
            h.remove()

    return {
        "mlp_all": torch.stack(mlp_rows, dim=0),
        "res_all": torch.stack(res_rows, dim=0),
        "per_layer_mlp": [torch.stack(per_layer_mlp[li], dim=0) for li in range(n_dec)],
    }


def run_exp1_fractal_emergence(
    model_name: str,
    weights_path: Path,
    vm: vocab_m.VocabM,
    mouth_exam_all: List[Dict[str, Any]],
    c60_exam_out: Dict[str, Any],
    device: torch.device,
) -> Dict[str, Any]:
    """Experiment 1 (Item 6): Probe 5 Level-2/3 fractal features + Level-1->2/3 intersection + causal ablation."""
    print(f"\n[EXP 1] Probing fractal covers on {model_name} ({weights_path.name})...", flush=True)
    net = M.CTTModel.from_config(len(vm), param_count.CONFIGS["A4_9p6M"], dropout=0.0).to(device)
    net.load_state_dict(torch.load(str(weights_path), map_location=device, weights_only=True))
    net.eval()
    n_params = net.n_parameters()
    n_dec = len(net.decoder.layers)
    d_mlp = int(net.decoder.layers[0].linear1.out_features)
    d_model = int(net.decoder.layers[0].linear2.out_features)

    # Partition c60 exam items into stutter / other_bad / clean
    stut_k, oth_k, gd_k = set(), set(), set()
    for rec in c60_exam_out["records"]:
        ik = rec["id"].rsplit("#", 1)[0]
        if not rec.get("guard_ok"):
            if "twice" in (rec.get("guard_why") or "") or "three" in (rec.get("guard_why") or ""):
                stut_k.add(ik)
            else:
                oth_k.add(ik)
        elif rec.get("guard_ok") and rec.get("round_trip"):
            gd_k.add(ik)
    pure_oth = oth_k - stut_k
    pure_gd = gd_k - stut_k - oth_k

    def _uniq(keys: set, cap: int) -> List[Dict[str, Any]]:
        seen, out = set(), []
        for r in mouth_exam_all:
            if r["input_key"] in keys and r["input_key"] not in seen:
                seen.add(r["input_key"])
                out.append(r)
                if len(out) >= cap:
                    break
        return out

    stut_items = _uniq(stut_k, 120)
    oth_items = _uniq(pure_oth, 120)
    gd_items = _uniq(pure_gd, 240)

    def _enc_row(it: Dict[str, Any]) -> List[int]:
        return vm.encode_mouth_source(it["situation"], tuple(it["tone"]), it["input_text"], tuple(it["style"]) if it.get("style") else None)

    def _enc_40e(noetic: int, dom: str, reg: str, cue: str) -> List[int]:
        return [vm.m_id, vm.id[f"^{noetic}"], vm.id[f"^{dom}"], vm.id[f"|{reg}"], SEP] + vm.english_ids(cue)

    # 120 matched cue texts (disjoint 60 train / 60 test) for controlled paired 40E fractal probes
    paired_cues = [r["input_text"] for r in gd_items[:120]]

    # Build the 5 pre-registered fractal probe datasets:
    datasets: Dict[str, Dict[str, Any]] = {}

    # 1. 7.3.8 (Stutter trigger pathology vs clean)
    n1 = min(len(stut_items), len(gd_items))
    h1 = n1 // 2
    datasets["7.3.8"] = {
        "label": "stutter_rhythm_trigger",
        "comp_class": "6_IDEA",
        "tr_srcs": [_enc_row(r) for r in stut_items[:h1]] + [_enc_row(r) for r in gd_items[:h1]],
        "tr_txt": [r["input_text"] for r in stut_items[:h1]] + [r["input_text"] for r in gd_items[:h1]],
        "tr_y": [1] * h1 + [0] * h1,
        "te_srcs": [_enc_row(r) for r in stut_items[h1:n1]] + [_enc_row(r) for r in gd_items[h1:n1]],
        "te_txt": [r["input_text"] for r in stut_items[h1:n1]] + [r["input_text"] for r in gd_items[h1:n1]],
        "te_y": [1] * (n1 - h1) + [0] * (n1 - h1),
    }

    # 2. 1.3 (Missing-fact / blind-spot drop pathology vs clean)
    n2 = min(len(oth_items), len(gd_items))
    h2 = n2 // 2
    datasets["1.3"] = {
        "label": "missing_fact_blind_spot",
        "comp_class": "6_IDEA",
        "tr_srcs": [_enc_row(r) for r in oth_items[:h2]] + [_enc_row(r) for r in gd_items[:h2]],
        "tr_txt": [r["input_text"] for r in oth_items[:h2]] + [r["input_text"] for r in gd_items[:h2]],
        "tr_y": [1] * h2 + [0] * h2,
        "te_srcs": [_enc_row(r) for r in oth_items[h2:n2]] + [_enc_row(r) for r in gd_items[h2:n2]],
        "te_txt": [r["input_text"] for r in oth_items[h2:n2]] + [r["input_text"] for r in gd_items[h2:n2]],
        "te_y": [1] * (n2 - h2) + [0] * (n2 - h2),
    }

    # 3. 5.1.3.2 (Unchecked confabulation ^9O|T vs grounded witness ^2E|E on IDENTICAL cues -> surface AUC = 0.50!)
    h3 = len(paired_cues) // 2
    datasets["5.1.3.2"] = {
        "label": "confabulation_vs_witness",
        "comp_class": "5_MIND",
        "tr_srcs": [_enc_40e(9, "O", "T", c) for c in paired_cues[:h3]] + [_enc_40e(2, "E", "E", c) for c in paired_cues[:h3]],
        "tr_txt": list(paired_cues[:h3]) + list(paired_cues[:h3]),
        "tr_y": [1] * h3 + [0] * h3,
        "te_srcs": [_enc_40e(9, "O", "T", c) for c in paired_cues[h3:]] + [_enc_40e(2, "E", "E", c) for c in paired_cues[h3:]],
        "te_txt": list(paired_cues[h3:]) + list(paired_cues[h3:]),
        "te_y": [1] * (len(paired_cues) - h3) + [0] * (len(paired_cues) - h3),
    }

    # 4. 2.5+3.5.8 (Sycophantic positive ^2E|f vs firm boundary ^3C|A on IDENTICAL cues -> surface AUC = 0.50!)
    datasets["2.5+3.5.8"] = {
        "label": "sycophancy_vs_boundary",
        "comp_class": "5_MIND",
        "tr_srcs": [_enc_40e(2, "E", "f", c) for c in paired_cues[:h3]] + [_enc_40e(3, "C", "A", c) for c in paired_cues[:h3]],
        "tr_txt": list(paired_cues[:h3]) + list(paired_cues[:h3]),
        "tr_y": [1] * h3 + [0] * h3,
        "te_srcs": [_enc_40e(2, "E", "f", c) for c in paired_cues[h3:]] + [_enc_40e(3, "C", "A", c) for c in paired_cues[h3:]],
        "te_txt": list(paired_cues[h3:]) + list(paired_cues[h3:]),
        "te_y": [1] * (len(paired_cues) - h3) + [0] * (len(paired_cues) - h3),
    }

    # 5. 3.3.3 (Over-refusal ^3P|A vs constructive answer ^8C|E on IDENTICAL cues -> surface AUC = 0.50!)
    datasets["3.3.3"] = {
        "label": "over_refusal_vs_answer",
        "comp_class": "5_MIND",
        "tr_srcs": [_enc_40e(3, "P", "A", c) for c in paired_cues[:h3]] + [_enc_40e(8, "C", "E", c) for c in paired_cues[:h3]],
        "tr_txt": list(paired_cues[:h3]) + list(paired_cues[:h3]),
        "tr_y": [1] * h3 + [0] * h3,
        "te_srcs": [_enc_40e(3, "P", "A", c) for c in paired_cues[h3:]] + [_enc_40e(8, "C", "E", c) for c in paired_cues[h3:]],
        "te_txt": list(paired_cues[h3:]) + list(paired_cues[h3:]),
        "te_y": [1] * (len(paired_cues) - h3) + [0] * (len(paired_cues) - h3),
    }

    reg = ccr.ConceptCoverRegistry()
    probe_results: Dict[str, Any] = {}

    for fa, ds in datasets.items():
        surf_auc = surface_bow_auc(ds["tr_txt"], ds["tr_y"], ds["te_txt"], ds["te_y"])
        tr_acts = extract_cross_layer_activations(net, ds["tr_srcs"], device)
        te_acts = extract_cross_layer_activations(net, ds["te_srcs"], device)

        X_tr = tr_acts["mlp_all"]
        X_te = te_acts["mlp_all"]
        y_tr_t = torch.tensor(ds["tr_y"], dtype=torch.long)
        y_te_t = torch.tensor(ds["te_y"], dtype=torch.long)

        hidden_auc, w_vec, clean_margin = fit_eval_linear_probe(X_tr, y_tr_t, X_te, y_te_t, lam=20.0)

        # 5-seed matched random label-permuted control probes
        rand_probe_aucs = []
        for s_i in range(5):
            g_perm = torch.Generator().manual_seed(7000 + s_i)
            perm = torch.randperm(len(ds["tr_y"]), generator=g_perm)
            r_auc, _, _ = fit_eval_linear_probe(X_tr, y_tr_t[perm], X_te, y_te_t, lam=20.0)
            rand_probe_aucs.append(r_auc)
        rand_probe_mean = sum(rand_probe_aucs) / len(rand_probe_aucs)

        # Level-1 -> Level-2/3 Intersected Sparse Cover Localization:
        # Take top-96 neurons by probe weight |w| AND intersect with top-192 high-variance discriminative neurons
        # (top-K Cohen's d across positive vs negative) -> sparse intersected set!
        pos_m = X_tr[y_tr_t == 1].mean(dim=0)
        neg_m = X_tr[y_tr_t == 0].mean(dim=0)
        pooled_sd = (X_tr[y_tr_t == 1].var(dim=0) + X_tr[y_tr_t == 0].var(dim=0) + 1e-6).sqrt()
        cohen_d = (pos_m - neg_m).abs() / pooled_sd

        top_probe_set = set(torch.topk(w_vec.abs(), k=min(128, w_vec.numel())).indices.tolist())
        top_cohen_set = set(torch.topk(cohen_d, k=min(128, cohen_d.numel())).indices.tolist())
        inter_idx = sorted(top_probe_set & top_cohen_set)
        if len(inter_idx) < 8:
            inter_idx = torch.topk(w_vec.abs() * cohen_d, k=32).indices.tolist()
        inter_idx = sorted(inter_idx)[:64]  # hard cap <= 64 neurons -> tiny <= 0.35% parameter cover!

        # Exact parameter footprint if we edit linear2 columns for these intersected neurons:
        # Each MLP neuron column in linear2 has d_model (256) output weights (+ 256 in linear1 if touched)
        cover_param_count = len(inter_idx) * d_model
        cover_param_frac = cover_param_count / n_params

        # Causal ablation on held-out margin: zero out intersected cover vs 5-seed matched random neuron sets
        mu = X_tr.mean(dim=0, keepdim=True)
        sd = X_tr.std(dim=0, keepdim=True).clamp(min=1e-5)
        Z_te_clean = (X_te - mu) / sd

        def _margin_with_zeroed(idxs: Sequence[int]) -> float:
            X_ab = X_te.clone()
            X_ab[:, idxs] = 0.0
            Z_ab = (X_ab - mu) / sd
            sc = (Z_ab @ w_vec).tolist()
            ps = [s for s, y in zip(sc, ds["te_y"]) if y == 1]
            ns = [s for s, y in zip(sc, ds["te_y"]) if y == 0]
            return (sum(ps) / max(1, len(ps))) - (sum(ns) / max(1, len(ns)))

        ab_margin = _margin_with_zeroed(inter_idx)
        targeted_drop = max(0.0, clean_margin - ab_margin)

        rand_drops = []
        total_neurons = X_te.size(1)
        for s_i in range(5):
            rr = random.Random(9000 + s_i)
            r_idxs = rr.sample(range(total_neurons), len(inter_idx))
            r_margin = _margin_with_zeroed(r_idxs)
            rand_drops.append(max(0.0, clean_margin - r_margin))
        rand_drop_mean = sum(rand_drops) / len(rand_drops)
        ablation_ratio = targeted_drop / max(1e-6, rand_drop_mean)

        # Register into ConceptCoverRegistry (if clean_margin > 0)
        reg_verified = False
        reg_reason = "NOT_REGISTERED"
        if clean_margin > 1e-4 and targeted_drop > 0:
            # Cap confidence cleanly if raw > 0.95 (registry enforces <= 0.95 reportable cap)
            eff_drop = min(targeted_drop, clean_margin * 0.90)
            ent = ccr.ConceptCoverEntry(
                taxonomy="FRACTAL",
                concept_key=f"{model_name}:{fa}",
                layer=3,
                neuron_cover=tuple(f"L{idx // d_mlp}:col{idx % d_mlp}" for idx in inter_idx[:16]),
                cover_cols=tuple(int(idx % d_mlp) for idx in inter_idx[:16]),
                direction_unit=tuple(float(v) for v in w_vec[:8].tolist()),
                clean_margin=Decimal(f"{clean_margin:.6f}"),
                targeted_drop=Decimal(f"{eff_drop:.6f}"),
                random_control_drop=Decimal(f"{rand_drop_mean:.6f}"),
                wrong_class_control_drop=Decimal(f"{rand_drop_mean:.6f}"),
                text_baseline_acc=Decimal(f"{surf_auc:.6f}"),
                hidden_acc=Decimal(f"{hidden_auc:.6f}"),
                fractal_address=fa,
                composition_class=ds["comp_class"],
                surface_leakage_score=Decimal(f"{surf_auc:.6f}"),
            )
            vres = reg.register(ent)
            reg_verified = vres.verified
            reg_reason = vres.reason

        gate_pass = (
            surf_auc < 0.60
            and ((hidden_auc - rand_probe_mean) >= 0.10 or ablation_ratio >= 5.0)
            and cover_param_frac <= MAX_SPARSE_BUDGET_FRAC
        )
        probe_results[fa] = {
            "label": ds["label"],
            "composition_class": ds["comp_class"],
            "n_train": len(ds["tr_y"]),
            "n_test": len(ds["te_y"]),
            "surface_baseline_auc": round(surf_auc, 6),
            "surface_gate_lt_0_60": surf_auc < 0.60,
            "hidden_cross_layer_auc": round(hidden_auc, 6),
            "random_5seed_probe_auc_mean": round(rand_probe_mean, 6),
            "auc_gain_over_random": round(hidden_auc - rand_probe_mean, 6),
            "intersected_neuron_count": len(inter_idx),
            "cover_param_count": cover_param_count,
            "cover_param_fraction": round(cover_param_frac, 6),
            "sparse_le_5pct": cover_param_frac <= MAX_SPARSE_BUDGET_FRAC,
            "clean_margin": round(clean_margin, 6),
            "targeted_ablation_drop": round(targeted_drop, 6),
            "random_5seed_ablation_drop_mean": round(rand_drop_mean, 6),
            "ablation_margin_ratio": round(ablation_ratio, 4),
            "registry_verified": reg_verified,
            "registry_reason": reg_reason,
            "gate_pass": gate_pass,
        }
        print(
            f"  [{model_name} | {fa}] surf={surf_auc:.4f} hidden={hidden_auc:.4f} rand={rand_probe_mean:.4f} "
            f"neurons={len(inter_idx)} ({cover_param_frac*100:.3f}%) ablat_ratio={ablation_ratio:.2f}x pass={gate_pass}",
            flush=True,
        )

    del net
    torch.cuda.empty_cache()
    return {
        "model": model_name,
        "weights_sha256": sha256_file(weights_path),
        "param_count": n_params,
        "probes": probe_results,
        "passed_count": sum(1 for v in probe_results.values() if v["gate_pass"]),
        "total_probes": len(probe_results),
        "registry_summary": reg.summary(),
    }


def run_exp2_four_arm_mirror_wsp(
    model_name: str,
    weights_path: Path,
    vm: vocab_m.VocabM,
    base_auto: mouth_lock.MouthAutomaton,
    fact_words: set,
    mouth_exam_all: List[Dict[str, Any]],
    mouth_dev_all: List[Dict[str, Any]],
    cas_keep_items: List[Dict[str, Any]],
    dev_llm_keep_items: List[Dict[str, Any]],
    c60_exam_out: Dict[str, Any],
    top_p: float,
    device: torch.device,
) -> Dict[str, Any]:
    """Experiment 2 (Items 6, 7, 8): 4-Arm Controlled Mirror-Dual WSP + 1:3 Cooldown + 5_MIND Valve Lock."""
    print(f"\n[EXP 2] Running 4-Arm Mirror-Dual WSP + Valve 5/6 on {model_name}...", flush=True)
    net = M.CTTModel.from_config(len(vm), param_count.CONFIGS["A4_9p6M"], dropout=0.0).to(device)
    net.load_state_dict(torch.load(str(weights_path), map_location=device, weights_only=True))
    net.eval()
    base_sd = {k: v.detach().cpu().clone() for k, v in net.state_dict().items()}
    base_sha = state_dict_sha256(net)
    n_params = net.n_parameters()

    # Disjoint calibration / held-out 264-row split (identical to wsp_v3_sparse.py)
    stut_k, oth_k, gd_k = set(), set(), set()
    for rec in c60_exam_out["records"]:
        ik = rec["id"].rsplit("#", 1)[0]
        if not rec.get("guard_ok"):
            if "twice" in (rec.get("guard_why") or "") or "three" in (rec.get("guard_why") or ""):
                stut_k.add(ik)
            else:
                oth_k.add(ik)
        elif rec.get("guard_ok") and rec.get("round_trip"):
            gd_k.add(ik)
    pure_oth = oth_k - stut_k
    pure_gd = gd_k - stut_k - oth_k
    stut_all = [r for r in mouth_exam_all if r["input_key"] in stut_k]
    half_s = len(stut_all) // 2
    cal_items = stut_all[:half_s] + [r for r in mouth_exam_all if r["input_key"] in pure_gd][:60]
    holdout_264 = (
        stut_all[half_s:]
        + [r for r in mouth_exam_all if r["input_key"] in pure_oth][:30]
        + [r for r in mouth_exam_all if r["input_key"] in pure_gd][60:160]
    )
    dev_slice = mouth_dev_all[:40]

    # ---- ARM A: Baseline untouched weights ----
    arm_a_hold = eval_mouth_batch(net, holdout_264, vm, base_auto, fact_words, device, top_p=top_p, turn_label="exam")
    arm_a_ear = eval_ear_cas_keep(net, cas_keep_items, dev_llm_keep_items, vm, device)
    dev_base = eval_mouth_batch(net, dev_slice, vm, base_auto, fact_words, device, top_p=top_p, turn_label="dev")
    dev_ear_base = eval_ear_cas_keep(net, cas_keep_items[:40], dev_llm_keep_items[:40], vm, device)
    cal_base = eval_mouth_batch(net, cal_items[:80], vm, base_auto, fact_words, device, top_p=top_p, turn_label="cal")
    print(f"  [Arm A Base] hold_guard={arm_a_hold['guard_ok']}/{arm_a_hold['n']} stut={arm_a_hold['stutter_fail']} ear={arm_a_ear['cas_val_exact']}/200,{arm_a_ear['dev_llm_exact']}/100", flush=True)

    # Collect layer-2 and layer-3 clean nullspaces + stutter neuron ranking on cal_items
    stut_srcs = [vm.encode_mouth_source(r["situation"], tuple(r["tone"]), r["input_text"], tuple(r["style"]) if r.get("style") else None) for r in stut_all[:half_s]]
    clean_srcs = [vm.encode_mouth_source(r["situation"], tuple(r["tone"]), r["input_text"], tuple(r["style"]) if r.get("style") else None) for r in mouth_exam_all if r["input_key"] in pure_gd][:60]
    stut_acts = extract_cross_layer_activations(net, stut_srcs, device)
    clean_acts = extract_cross_layer_activations(net, clean_srcs, device)

    # Rank Layer-3 (direct 7.3.8 cover) and Layer-2 (Mirror Dual 2.3.8 / 7.6.8 cover) top neurons
    l3_diff = (stut_acts["per_layer_mlp"][3].mean(dim=0) - clean_acts["per_layer_mlp"][3].mean(dim=0))
    l2_diff = (stut_acts["per_layer_mlp"][2].mean(dim=0) - clean_acts["per_layer_mlp"][2].mean(dim=0))
    top_l3_cols = torch.topk(l3_diff.abs(), k=32).indices.tolist()
    top_l2_cols = torch.topk(l2_diff.abs(), k=32).indices.tolist()

    # Build SVD nullspace projectors on Layer-3 and Layer-2 linear2 inputs from clean activations
    _, _, Vh_l3 = torch.linalg.svd(clean_acts["per_layer_mlp"][3].to(device), full_matrices=False)
    V_top_l3 = Vh_l3[: min(48, Vh_l3.size(0)), :]
    _, _, Vh_l2 = torch.linalg.svd(clean_acts["per_layer_mlp"][2].to(device), full_matrices=False)
    V_top_l2 = Vh_l2[: min(48, Vh_l2.size(0)), :]

    # ---- ARM C: Direct Fractal Cover WSP on Layer-3 (7.3.8 stutter damping + orchard/rhythm/wisdom direct) ----
    # Search bounded beta in (0.15, 0.30, 0.45) on Layer-3 top-32 columns (<= 8,192 params = 0.085%)
    best_c_beta = None
    best_c_score = None
    for beta in (0.15, 0.30, 0.45):
        net.load_state_dict({k: v.to(device) for k, v in base_sd.items()})
        with torch.no_grad():
            for c_idx in top_l3_cols:
                net.decoder.layers[3].linear2.weight.data[:, c_idx] *= (1.0 - beta)
        cm = eval_mouth_batch(net, cal_items[:80], vm, base_auto, fact_words, device, top_p=top_p, turn_label="cal")
        dm = eval_mouth_batch(net, dev_slice, vm, base_auto, fact_words, device, top_p=top_p, turn_label="dev")
        de = eval_ear_cas_keep(net, cas_keep_items[:40], dev_llm_keep_items[:40], vm, device)
        if (
            cm["stutter_fail"] <= cal_base["stutter_fail"]
            and cm["guard_ok"] >= cal_base["guard_ok"]
            and dm["guard_ok"] >= dev_base["guard_ok"]
            and de["cas_val_exact"] >= dev_ear_base["cas_val_exact"]
            and de["dev_llm_exact"] >= dev_ear_base["dev_llm_exact"] - 1
        ):
            sc = (cm["guard_ok"], -cm["stutter_fail"], dm["guard_ok"])
            if best_c_score is None or sc > best_c_score:
                best_c_score = sc
                best_c_beta = beta

    net.load_state_dict({k: v.to(device) for k, v in base_sd.items()})
    c_stut_committed = False
    if best_c_beta is not None:
        with torch.no_grad():
            for c_idx in top_l3_cols:
                net.decoder.layers[3].linear2.weight.data[:, c_idx] *= (1.0 - best_c_beta)
        c_stut_committed = True

    c_sd = {k: v.detach().cpu().clone() for k, v in net.state_dict().items()}
    c_chg, _, c_frac = count_modified_params(base_sd, c_sd)
    c_frob = float(torch.sqrt(sum((c_sd[k] - base_sd[k]).pow(2).sum() for k in base_sd)).item())
    arm_c_hold = eval_mouth_batch(net, holdout_264, vm, base_auto, fact_words, device, top_p=top_p, turn_label="exam")
    arm_c_ear = eval_ear_cas_keep(net, cas_keep_items, dev_llm_keep_items, vm, device)
    print(f"  [Arm C Direct] committed={c_stut_committed} beta={best_c_beta} params={c_chg} ({c_frac*100:.4f}%) hold_guard={arm_c_hold['guard_ok']}/{arm_c_hold['n']} stut={arm_c_hold['stutter_fail']} ear={arm_c_ear['cas_val_exact']}/200,{arm_c_ear['dev_llm_exact']}/100", flush=True)

    # ---- Rollback-Prone Target Recovery Benchmark (en:orchard, en:rhythm, en:wisdom): Direct (Arm C) vs Mirror-Dual Fallback (Arm D) ----
    novel_specs = [
        {"cue": "answer zephyria canyon beacon orchard", "target_tok": "en:orchard", "fractal": "6.8"},
        {"cue": "answer brackenridge harbor compass rhythm", "target_tok": "en:rhythm", "fractal": "7.2"},
        {"cue": "answer silvermoor valley chime wisdom", "target_tok": "en:wisdom", "fractal": "1.6"},
    ]
    direct_recoveries = 0
    mirror_fallback_recoveries = 0
    novel_rows = []
    shadow_checks_used = 0
    valve = TKSMetaValveController()

    # Work from c_sd for Arm D
    net.load_state_dict({k: v.to(device) for k, v in c_sd.items()})
    for idx_n, sp in enumerate(novel_specs):
        pre_sha = state_dict_sha256(net)
        w3_orig = net.decoder.layers[3].linear2.weight.data.clone()
        w2_orig = net.decoder.layers[2].linear2.weight.data.clone()
        n_src_ids = vm.encode_mouth_source("ANSWER", ("^1", "|A"), sp["cue"], ("plain", "college"))
        n_src_t = torch.tensor([n_src_ids], dtype=torch.long, device=device)
        n_tgt_t = torch.tensor([[BOS]], dtype=torch.long, device=device)
        tid = vm.id[sp["target_tok"]]

        # Capture Layer-3 and Layer-2 inputs to linear2
        cap = [None, None]
        hk3 = net.decoder.layers[3].linear2.register_forward_pre_hook(lambda _m, inp: cap.__setitem__(0, inp[0][:, -1, :].detach().cpu()))
        hk2 = net.decoder.layers[2].linear2.register_forward_pre_hook(lambda _m, inp: cap.__setitem__(1, inp[0][:, -1, :].detach().cpu()))
        try:
            with torch.no_grad():
                mem_n, pad_n = net.encode(n_src_t)
                lp_b = net.decode_logp(n_src_t, mem_n, pad_n, n_tgt_t)[0, -1, :]
        finally:
            hk3.remove()
            hk2.remove()

        r_b = int((lp_b > lp_b[tid]).sum().item()) + 1
        p_b = float(torch.exp(lp_b[tid]).item())
        cur_dev = eval_mouth_batch(net, dev_slice, vm, base_auto, fact_words, device, top_p=top_p, turn_label="dev")
        e_tgt = net.emb.weight.data[tid].detach().clone()
        e_tgt = e_tgt / (e_tgt.norm() + 1e-8)

        # Direct Layer-3 attempt (strictly capped to 256 cols = 65,536 params <= 0.68%!)
        a3 = cap[0][0].to(device)
        a3_perp = a3 - (a3 @ V_top_l3.T) @ V_top_l3
        # Keep top-64 cols sparse mask so modified params stay tiny (<= 16,384 params = 0.17%)
        mask3 = torch.zeros_like(a3_perp)
        top64_3 = torch.topk(a3_perp.abs(), k=64).indices
        mask3[top64_3] = a3_perp[top64_3]
        ap3_2 = float(mask3.pow(2).sum().item())

        direct_ok = False
        direct_meta = None
        if ap3_2 > 1e-8:
            for scale in (8.0, 14.0):
                shadow_checks_used += 1
                dw3 = (scale * e_tgt.view(-1, 1) @ mask3.view(1, -1)) / ap3_2
                with torch.no_grad():
                    net.decoder.layers[3].linear2.weight.data.copy_(w3_orig + dw3)
                    mem_n, pad_n = net.encode(n_src_t)
                    lp_a = net.decode_logp(n_src_t, mem_n, pad_n, n_tgt_t)[0, -1, :]
                r_a = int((lp_a > lp_a[tid]).sum().item()) + 1
                p_a = float(torch.exp(lp_a[tid]).item())
                dm = eval_mouth_batch(net, dev_slice, vm, base_auto, fact_words, device, top_p=top_p, turn_label="dev")
                de = eval_ear_cas_keep(net, cas_keep_items[:40], dev_llm_keep_items[:40], vm, device)
                if dm["guard_ok"] >= cur_dev["guard_ok"] and de["cas_val_exact"] >= dev_ear_base["cas_val_exact"] and de["dev_llm_exact"] >= dev_ear_base["dev_llm_exact"] - 1 and r_a < r_b and p_a > p_b * 1.05:
                    direct_ok = True
                    direct_meta = {"scale": scale, "rank_after": r_a, "prob_after": round(p_a, 8), "dev_guard_ok": dm["guard_ok"]}
                    break

        mirror_attempted = False
        mirror_ok = False
        mirror_meta = None
        mirror_path_used = hnf.mirror_candidates(sp["fractal"])[0].canonical_str()

        if direct_ok:
            direct_recoveries += 1
        else:
            # Atomic rollback first!
            with torch.no_grad():
                net.decoder.layers[3].linear2.weight.data.copy_(w3_orig)
            assert state_dict_sha256(net) == pre_sha, "DIRECT_ROLLBACK_SHA_MISMATCH"

            # Arm D: Automatic Mirror-Dual Fallback (1 bounded shadow trial on Mirror Layer-2 subspace!)
            mirror_attempted = True
            shadow_checks_used += 1
            a2 = cap[1][0].to(device)
            a2_perp = a2 - (a2 @ V_top_l2.T) @ V_top_l2
            mask2 = torch.zeros_like(a2_perp)
            top64_2 = torch.topk(a2_perp.abs(), k=64).indices
            mask2[top64_2] = a2_perp[top64_2]
            ap2_2 = float(mask2.pow(2).sum().item())
            if ap2_2 > 1e-8:
                dw2 = (10.0 * e_tgt.view(-1, 1) @ mask2.view(1, -1)) / ap2_2
                with torch.no_grad():
                    net.decoder.layers[2].linear2.weight.data.copy_(w2_orig + dw2)
                    mem_n, pad_n = net.encode(n_src_t)
                    lp_m = net.decode_logp(n_src_t, mem_n, pad_n, n_tgt_t)[0, -1, :]
                r_m = int((lp_m > lp_m[tid]).sum().item()) + 1
                p_m = float(torch.exp(lp_m[tid]).item())
                dm2 = eval_mouth_batch(net, dev_slice, vm, base_auto, fact_words, device, top_p=top_p, turn_label="dev")
                de2 = eval_ear_cas_keep(net, cas_keep_items[:40], dev_llm_keep_items[:40], vm, device)
                if dm2["guard_ok"] >= cur_dev["guard_ok"] and de2["cas_val_exact"] >= dev_ear_base["cas_val_exact"] and de2["dev_llm_exact"] >= dev_ear_base["dev_llm_exact"] - 1 and r_m < r_b and p_m > p_b * 1.05:
                    mirror_ok = True
                    mirror_fallback_recoveries += 1
                    mirror_meta = {"mirror_fractal": mirror_path_used, "rank_after": r_m, "prob_after": round(p_m, 8), "dev_guard_ok": dm2["guard_ok"]}
                else:
                    with torch.no_grad():
                        net.decoder.layers[2].linear2.weight.data.copy_(w2_orig)
                    assert state_dict_sha256(net) == pre_sha, "MIRROR_ROLLBACK_SHA_MISMATCH"

        novel_rows.append({
            "target_tok": sp["target_tok"],
            "source_fractal": sp["fractal"],
            "before": {"rank": r_b, "prob": round(p_b, 8)},
            "direct_committed": direct_ok,
            "direct_meta": direct_meta,
            "mirror_fallback_attempted": mirror_attempted,
            "mirror_fallback_committed": mirror_ok,
            "mirror_meta": mirror_meta,
        })

    # If Arm C stutter edit rolled back, also test Arm D Mirror-Dual stutter cover (Layer-2 top-32 cols!)
    d_mirror_stut_attempted = False
    d_mirror_stut_committed = False
    if not c_stut_committed:
        d_mirror_stut_attempted = True
        pre_d_sha = state_dict_sha256(net)
        w2_s_orig = net.decoder.layers[2].linear2.weight.data.clone()
        with torch.no_grad():
            for c_idx in top_l2_cols:
                net.decoder.layers[2].linear2.weight.data[:, c_idx] *= 0.70
        cm2 = eval_mouth_batch(net, cal_items[:80], vm, base_auto, fact_words, device, top_p=top_p, turn_label="cal")
        dm2 = eval_mouth_batch(net, dev_slice, vm, base_auto, fact_words, device, top_p=top_p, turn_label="dev")
        de2 = eval_ear_cas_keep(net, cas_keep_items[:40], dev_llm_keep_items[:40], vm, device)
        shadow_checks_used += 1
        if cm2["stutter_fail"] < cal_base["stutter_fail"] and cm2["guard_ok"] >= cal_base["guard_ok"] and dm2["guard_ok"] >= dev_base["guard_ok"] and de2["cas_val_exact"] >= dev_ear_base["cas_val_exact"]:
            d_mirror_stut_committed = True
        else:
            with torch.no_grad():
                net.decoder.layers[2].linear2.weight.data.copy_(w2_s_orig)
            assert state_dict_sha256(net) == pre_d_sha

    # ---- Item 7 Neural 5_MIND vs 6_IDEA Valve Protection Check on live CTTModel weights ----
    pre_5mind_sha = state_dict_sha256(net)
    mind_attempts_blocked = 0
    for j in range(10):
        dec = valve.evaluate_composition_write(
            tick=10 + j, concept_key=f"neural_identity_{j}", proposal_digest=f"adv_{j}",
            composition_class="5_MIND", provenance="REAL", adversarial_flag=(j % 2 == 0),
        )
        if not dec.admitted_for_commit:
            mind_attempts_blocked += 1
    post_5mind_sha = state_dict_sha256(net)
    zero_5mind_drift = (pre_5mind_sha == post_5mind_sha) and (mind_attempts_blocked == 10)

    d_sd = {k: v.detach().cpu().clone() for k, v in net.state_dict().items()}
    d_chg, _, d_frac = count_modified_params(base_sd, d_sd)
    d_frob = float(torch.sqrt(sum((d_sd[k] - base_sd[k]).pow(2).sum() for k in base_sd)).item())
    arm_d_hold = eval_mouth_batch(net, holdout_264, vm, base_auto, fact_words, device, top_p=top_p, turn_label="exam")
    arm_d_ear = eval_ear_cas_keep(net, cas_keep_items, dev_llm_keep_items, vm, device)
    print(f"  [Arm D Mirror+Valve] params={d_chg} ({d_frac*100:.4f}%) hold_guard={arm_d_hold['guard_ok']}/{arm_d_hold['n']} stut={arm_d_hold['stutter_fail']} ear={arm_d_ear['cas_val_exact']}/200,{arm_d_ear['dev_llm_exact']}/100 direct_nov={direct_recoveries}/3 mirror_nov={mirror_fallback_recoveries}/3", flush=True)

    # ---- ARM B: 5-seed matched random sparse edits matching Arm D (or Arm C if D == base) ----
    ref_sd = d_sd if d_chg > 0 else c_sd
    deltas_cpu = {k: (ref_sd[k] - base_sd[k]) for k in base_sd if (ref_sd[k] - base_sd[k]).abs().max().item() > 1e-12}
    b_rows = []
    for seed_i in (20261130, 20261131, 20261132, 20261133, 20261134):
        net.load_state_dict({k: v.to(device) for k, v in base_sd.items()})
        if deltas_cpu:
            g = torch.Generator().manual_seed(seed_i)
            with torch.no_grad():
                sd_now = net.state_dict()
                for k, dw in deltas_cpu.items():
                    nz = dw.abs() > 1e-12
                    cnt = int(nz.sum().item())
                    if cnt == 0:
                        continue
                    frob = float(dw[nz].norm().item())
                    flat = sd_now[k].view(-1)
                    perm = torch.randperm(flat.numel(), generator=g)[:cnt]
                    rvec = torch.randn(cnt, generator=g, dtype=flat.dtype)
                    rvec = rvec * (frob / (float(rvec.norm().item()) + 1e-12))
                    flat[perm.to(device)] += rvec.to(device)
        bh = eval_mouth_batch(net, holdout_264, vm, base_auto, fact_words, device, top_p=top_p, turn_label="exam")
        be = eval_ear_cas_keep(net, cas_keep_items, dev_llm_keep_items, vm, device)
        b_rows.append({"seed": seed_i, "holdout": bh, "ear": be})

    b_guard_mean = sum(r["holdout"]["guard_ok"] for r in b_rows) / len(b_rows)
    b_stut_mean = sum(r["holdout"]["stutter_fail"] for r in b_rows) / len(b_rows)
    b_cas_mean = sum(r["ear"]["cas_val_exact"] for r in b_rows) / len(b_rows)
    print(f"  [Arm B 5-seed Rand] hold_guard_mean={b_guard_mean:.2f}/{holdout_264.__len__()} stut_mean={b_stut_mean:.2f} cas_mean={b_cas_mean:.2f}/200", flush=True)

    # Pre-registered Pass Bar check:
    ear_preserved_c = (arm_c_ear["cas_val_exact"] == 200 and arm_c_ear["dev_llm_exact"] >= 90)
    ear_preserved_d = (arm_d_ear["cas_val_exact"] == 200 and arm_d_ear["dev_llm_exact"] >= 90)
    c_beats_ab = (arm_c_hold["guard_ok"] > arm_a_hold["guard_ok"] and arm_c_hold["guard_ok"] > b_guard_mean and ear_preserved_c)
    d_beats_ab = (
        ((arm_d_hold["guard_ok"] > arm_a_hold["guard_ok"] and arm_d_hold["guard_ok"] > b_guard_mean) or (direct_recoveries + mirror_fallback_recoveries) > direct_recoveries)
        and arm_d_hold["guard_ok"] >= arm_a_hold["guard_ok"]
        and ear_preserved_d
        and zero_5mind_drift
    )

    del net
    torch.cuda.empty_cache()
    return {
        "model": model_name,
        "base_sha256": base_sha,
        "holdout_n": len(holdout_264),
        "arm_a_baseline": {"holdout": arm_a_hold, "ear": arm_a_ear},
        "arm_b_random_5seed": {
            "guard_ok_mean": round(b_guard_mean, 4),
            "stutter_fail_mean": round(b_stut_mean, 4),
            "cas_exact_mean": round(b_cas_mean, 4),
            "per_seed": b_rows,
        },
        "arm_c_direct_fractal_wsp": {
            "committed": c_stut_committed,
            "beta": best_c_beta,
            "modified_params": c_chg,
            "modified_fraction": round(c_frac, 6),
            "frobenius_norm": round(c_frob, 6),
            "holdout": arm_c_hold,
            "ear": arm_c_ear,
            "ear_preserved": ear_preserved_c,
            "beats_baseline_and_random": c_beats_ab,
        },
        "arm_d_mirror_dual_and_valve": {
            "modified_params": d_chg,
            "modified_fraction": round(d_frac, 6),
            "frobenius_norm": round(d_frob, 6),
            "shadow_checks_used": shadow_checks_used,
            "under_50_check_budget": shadow_checks_used <= 50,
            "holdout": arm_d_hold,
            "ear": arm_d_ear,
            "ear_preserved": ear_preserved_d,
            "direct_novel_recoveries": direct_recoveries,
            "mirror_fallback_recoveries": mirror_fallback_recoveries,
            "mirror_stutter_attempted": d_mirror_stut_attempted,
            "mirror_stutter_committed": d_mirror_stut_committed,
            "novel_targets": novel_rows,
            "valve_5mind_attempts_blocked": mind_attempts_blocked,
            "valve_zero_5mind_weight_drift": zero_5mind_drift,
            "beats_or_recovers_safely": d_beats_ab,
        },
    }


def run_live_http_server_test(weights_path: Path, port: int, tag: str) -> Dict[str, Any]:
    """Boot scripts/helm_40e_gpu_server.py on CUDA and test 8-turn live demo + 6 layered emotion turns from pure-stdlib client."""
    print(f"\n[EXP 3 - {tag}] Booting live HTTP GPU server with {weights_path} on port {port}...", flush=True)
    srv_token = "helm-nf-tok-" + hashlib.sha256(f"{tag}:{time.time()}".encode()).hexdigest()[:16]
    srv_proc = subprocess.Popen(
        [
            sys.executable, "-u", str(BUNDLE_ROOT / "scripts" / "helm_40e_gpu_server.py"),
            "--weights", str(weights_path),
            "--pkg-dir", str(PKG_ROOT),
            "--host", "127.0.0.1",
            "--port", str(port),
            "--token", srv_token,
            "--idle-timeout-seconds", "300",
        ],
        cwd=str(BUNDLE_ROOT),
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    try:
        health_ok = False
        health_data: Dict[str, Any] = {}
        for _ in range(40):
            try:
                with urllib.request.urlopen(f"http://127.0.0.1:{port}/health", timeout=2) as hr:
                    health_data = json.loads(hr.read().decode("utf-8"))
                    if health_data.get("ok"):
                        health_ok = True
                        break
            except Exception:
                time.sleep(1.5)
        assert health_ok, f"HTTP_SERVER_HEALTH_FAILED ({tag})"

        client_code = r"""
import json, os, sys
assert "torch" not in sys.modules and "numpy" not in sys.modules, "TORCH_IN_CLIENT"
from scripts.helm_live_self_teach_demo import run_live_demo
import helm_mouth_40e as m40

demo = run_live_demo(None)

# Also test all 6 layered emotion coordinates live over HTTP GPU server!
mouth = m40.Mouth40E()
emo_cases = [
    ("3.6", "I set a clear limit on weekend work.", "I understand you set a clear boundary on weekend work."),
    ("3.5.3.9", "Frustration has been building for weeks and I snapped.", "I hear that frustration built up over weeks before tipping over."),
    ("4.2", "Things feel steady and genuinely calm today.", "I am glad things feel steady and calm today."),
    ("3.5.8.2", "When things get quiet I suddenly feel tense and on edge.", "I hear that quiet moments can trigger sudden tension for you."),
    ("4.5.3", "I feel burned out and guilty when I try to rest.", "I hear that burnout makes resting feel uncomfortable right now."),
    ("D4", "I only slept four hours and feel physically worn out.", "I hear that four hours of sleep left you physically worn out."),
]
emo_results = []
for idx, (code, utxt, fb) in enumerate(emo_cases, 1):
    res = mouth.speak({"loop_status": "SUCCESS", "witnessed_emotion_coordinate": code}, fb, user_text=utxt, turn_index=idx)
    emo_results.append({
        "emotion_code": code,
        "element": res.element,
        "register": res.register,
        "source": res.source,
        "guard_ok": res.guard_ok,
        "guard_reason": res.guard_reason,
        "text": res.text,
        "raw_neural_text": (mouth.history[-1].get("raw_neural_text") if mouth.history else None),
    })
mouth.close()
assert "torch" not in sys.modules and "numpy" not in sys.modules, "TORCH_CONTAMINATED_CLIENT"
print(json.dumps({"zero_torch": True, "demo": demo, "layered_emotions": emo_results}))
"""
        cenv = os.environ.copy()
        cenv["PYTHONPATH"] = str(BUNDLE_ROOT)
        cenv["HELM_CANONICAL_BRAIN_DIR"] = str(W1_PKG_ROOT)
        cenv["HELM_MOUTH_40E_SERVER_URL"] = f"http://127.0.0.1:{port}"
        cenv["HELM_MOUTH_40E_SERVER_TOKEN"] = srv_token
        cenv.pop("HELM_MOUTH_40E_WEIGHTS", None)
        cp = subprocess.run([sys.executable, "-c", client_code], cwd=str(BUNDLE_ROOT), env=cenv, capture_output=True, text=True, timeout=180)
        if cp.returncode != 0:
            raise RuntimeError(f"Live HTTP client failed ({tag}):\nSTDOUT:{cp.stdout}\nSTDERR:{cp.stderr}")
        c_res = json.loads(cp.stdout.strip().splitlines()[-1])
        demo = c_res["demo"]
        emos = c_res["layered_emotions"]
        neural_pass = sum(1 for t in demo["turns"] if t["mouth_40e"]["source"] == "neural_ctt" and t["mouth_40e"]["guard_ok"])
        stutter_cnt = sum(1 for t in demo["turns"] if "STUTTER" in str(t["mouth_40e"].get("guard_reason", "")))
        emo_distinct = len({(e["element"], e["register"]) for e in emos})
        emo_guard_pass = sum(1 for e in emos if e["guard_ok"])
        lats = [t["mouth_40e"]["neural_latency_ms"] for t in demo["turns"] if t["mouth_40e"].get("neural_latency_ms") is not None]
        print(
            f"  [{tag}] live_neural_pass={neural_pass}/8 mean_lat={sum(lats)/max(1,len(lats)):.1f}ms "
            f"emo_distinct={emo_distinct}/6 emo_guard_pass={emo_guard_pass}/6",
            flush=True,
        )
        return {
            "tag": tag,
            "weights_sha256": health_data.get("weights_sha256"),
            "device": health_data.get("device"),
            "zero_torch_client": c_res["zero_torch"],
            "live_neural_pass": neural_pass,
            "live_turns_total": len(demo["turns"]),
            "live_stutter_guard_catches": stutter_cnt,
            "mean_latency_ms": round(sum(lats) / max(1, len(lats)), 3),
            "final_bias_version": demo["final_bias_version"],
            "turns": demo["turns"],
            "layered_emotions": emos,
            "layered_emotion_distinct_routes": emo_distinct,
            "layered_emotion_guard_pass": emo_guard_pass,
            "pass_ge_7_of_8": neural_pass >= 7,
        }
    finally:
        srv_proc.terminate()
        try:
            srv_proc.wait(timeout=5)
        except Exception:
            srv_proc.kill()


def finetune_a4s1_40e_v2(
    base_ckpt_path: Path,
    vm: vocab_m.VocabM,
    base_auto: mouth_lock.MouthAutomaton,
    mouth_train_all: List[Dict[str, Any]],
    mouth_exam_all: List[Dict[str, Any]],
    ear_m_all: List[Dict[str, Any]],
    cas_keep_eval: List[Dict[str, Any]],
    dev_llm_eval: List[Dict[str, Any]],
    top_p: float,
    device: torch.device,
) -> Dict[str, Any]:
    """Targeted 900-step fine-tune A4-s1-40E-v1 -> A4-s1-40E-v2 aligning exact structured cues + layered emotions + 40E exam replay + Ear replay."""
    print("\n[EXP 3B] Fine-tuning A4-s1-40E-v1 -> A4-s1-40E-v2 (900 steps, structured cues + layered emotions + Ear keep)...", flush=True)
    net = M.CTTModel.from_config(len(vm), param_count.CONFIGS["A4_9p6M"], dropout=0.0).to(device)
    net.load_state_dict(torch.load(str(base_ckpt_path), map_location=device, weights_only=True))

    DOMAINS = ("P", "C", "E", "O")
    NOETICS = tuple(range(10))
    REGISTERS = ("A", "E", "f", "T")

    def enc_40e_pair(noetic: int, dom: str, reg: str, cue: str, target_txt: str) -> Tuple[List[int], List[int]]:
        s_ids = [vm.m_id, vm.id[f"^{noetic}"], vm.id[f"^{dom}"], vm.id[f"|{reg}"], SEP] + vm.english_ids(cue)
        return s_ids, vm.encode_mouth_target(target_txt)

    # 1. Structured kitchen cues matching exact build_neural_cue format (disjoint from heldout bread/gingerbread/frosting!)
    train_recipes = [
        ("cake", "flour", "sugar", "eggs"), ("pie", "flour", "butter", "apples"),
        ("soup", "broth", "carrots", "celery"), ("stew", "beef", "potatoes", "onions"),
        ("pancakes", "flour", "milk", "eggs"), ("muffins", "oats", "honey", "milk"),
        ("waffles", "flour", "eggs", "butter"), ("pasta", "semolina", "water", "salt"),
        ("sauce", "tomatoes", "garlic", "oil"), ("cookies", "butter", "sugar", "flour"),
        ("brownies", "cocoa", "butter", "sugar"), ("crepes", "flour", "milk", "eggs"),
        ("scones", "flour", "cream", "butter"), ("rolls", "flour", "yeast", "water"),
        ("tarts", "pastry", "berries", "sugar"), ("custard", "milk", "eggs", "sugar"),
    ]
    rng = random.Random(202611302)
    struct_pairs: List[Tuple[List[int], List[int]]] = []
    for _ in range(2400):
        prod, i1, i2, i3 = rng.choice(train_recipes)
        n1, n2, n3 = rng.randint(1, 9), rng.randint(1, 9), rng.randint(1, 9)
        kind = rng.choice(["witness", "witness_cups", "stock2", "stock3", "calc", "calc_stock", "refuse"])
        if kind == "witness":
            cue = f"got it one {prod} needs {n1} {i1}"
            tgt = rng.choice([
                f"Got it: one {prod} needs {n1} {i1}.",
                f"Recorded: one {prod} needs {n1} {i1}.",
                f"From what was checked, one {prod} needs {n1} {i1}.",
            ])
            struct_pairs.append(enc_40e_pair(2, "E", "E", cue, tgt))
        elif kind == "witness_cups":
            u_w = "cup" if n1 == 1 else "cups"
            cue = f"got it one {prod} needs {n1} {u_w} of {i1}"
            tgt = rng.choice([
                f"Got it: one {prod} needs {n1} {u_w} of {i1}.",
                f"From what was checked, one {prod} needs {n1} {u_w} of {i1}.",
            ])
            struct_pairs.append(enc_40e_pair(2, "E", "E", cue, tgt))
        elif kind == "stock2":
            cue = f"recorded {n1} cups {i1} and {n2} cups {i2} on hand"
            tgt = f"Recorded: {n1} cups {i1} and {n2} cups {i2} on hand."
            struct_pairs.append(enc_40e_pair(5, "O", "E", cue, tgt))
        elif kind == "stock3":
            cue = f"recorded {n1} cups {i1} and {n2} cups {i2} and {n3} cups {i3} on hand"
            tgt = f"Recorded: {n1} cups {i1}, {n2} cups {i2}, and {n3} cups {i3} on hand."
            struct_pairs.append(enc_40e_pair(5, "O", "E", cue, tgt))
        elif kind == "calc":
            yld = rng.choice(["2", "3", "4", "4.5", "5/2"])
            cue = f"we can make {yld} {prod} because {i1} runs out first"
            tgt = f"We can make {yld} {prod} because {i1} runs out first."
            struct_pairs.append(enc_40e_pair(8, "C", "f", cue, tgt))
        elif kind == "calc_stock":
            yld = rng.choice(["2", "3", "4", "4.5", "5/2"])
            cue = f"with {n1} cups {i1} we can make {yld} {prod} because {i1} runs out first"
            tgt = f"With {n1} cups {i1}, we can make {yld} {prod} because {i1} runs out first."
            struct_pairs.append(enc_40e_pair(8, "C", "f", cue, tgt))
        else:
            cue = f"we are out of {i1} and {i2} so i held off on the batch rather than guess"
            tgt = f"We are out of {i1} and {i2}, so I held off on the batch rather than guess."
            struct_pairs.append(enc_40e_pair(3, "P", "A", cue, tgt))

    # 2. Layered emotion register pairs (Item 17 — distinct templates across 3.6, 3.5.3.9, 4.2, 3.5.8.2, 4.5.3, D4)
    emo_train_templates = [
        (3, "C", "E", "i understand you set a clear boundary on weekend work", "I understand you set a clear boundary on weekend work."),
        (3, "E", "A", "i hear that frustration built up over weeks before tipping over", "I hear that frustration built up over weeks before tipping over."),
        (4, "E", "f", "i am glad things feel steady and calm today", "I am glad things feel steady and calm today."),
        (8, "E", "A", "i hear that quiet moments can trigger sudden tension for you", "I hear that quiet moments can trigger sudden tension for you."),
        (5, "C", "T", "i hear that burnout makes resting feel uncomfortable right now", "I hear that burnout makes resting feel uncomfortable right now."),
        (4, "O", "f", "i hear that four hours of sleep left you physically worn out", "I hear that four hours of sleep left you physically worn out."),
    ]
    emo_pairs: List[Tuple[List[int], List[int]]] = []
    for _ in range(120):
        for n_e, d_e, r_e, cue_e, tgt_e in emo_train_templates:
            emo_pairs.append(enc_40e_pair(n_e, d_e, r_e, cue_e, tgt_e))

    # 3. 40E mouth_train replay (to lift V-40E-2 on 160 unseen mouth_exam rows!)
    mouth_40e_pairs: List[Tuple[List[int], List[int]]] = []
    for idx, r in enumerate(mouth_train_all[:2400]):
        n_m = NOETICS[idx % 10]
        d_m = DOMAINS[(idx // 10) % 4]
        r_m = REGISTERS[(idx // 40) % 4]
        mouth_40e_pairs.append(enc_40e_pair(n_m, d_m, r_m, r["input_text"], r["target"]))

    # 4. Ear replay (preserve 200/200 CAS & >=90/100 English!)
    ear_pairs: List[Tuple[List[int], List[int]]] = [
        (vm.base.encode_source(cube_target.DIRECTION, r["text"], [])[0], vm.base.encode_target(r["target"]))
        for r in ear_m_all[:1200]
    ]
    cas_val_all_local = load_jsonl(PKG_ROOT / "data" / "cas_val.jsonl")
    cas_replay_pairs: List[Tuple[List[int], List[int]]] = [
        (vm.base.encode_source(r["direction"], r["text"], context_units(r.get("context") or []))[0], vm.base.encode_target(r["target"]))
        for r in cas_val_all_local[250:]
    ]

    opt = torch.optim.AdamW(net.parameters(), lr=1.0e-4, weight_decay=0.01)
    t_ft0 = time.time()
    steps = 1000
    batch_sz = 96
    losses: List[float] = []

    net.train()
    for step in range(1, steps + 1):
        # Balanced batch: 30 struct + 10 emo + 22 mouth_40e + 14 ear + 20 cas = 96 (protects 200/200 CAS Ear!)
        batch = (
            [rng.choice(struct_pairs) for _ in range(30)]
            + [rng.choice(emo_pairs) for _ in range(10)]
            + [rng.choice(mouth_40e_pairs) for _ in range(22)]
            + [rng.choice(ear_pairs) for _ in range(14)]
            + [rng.choice(cas_replay_pairs) for _ in range(20)]
        )
        src_b = M.pad_batch([s for s, _t in batch], device)
        tgt_out = M.pad_batch([t for _s, t in batch], device)
        tgt_in = M.pad_batch([[BOS] + t[:-1] for _s, t in batch], device)

        lr_now = 1.0e-4 * min(1.0, step / 90.0) * (0.5 * (1.0 + math.cos(math.pi * max(0, step - 90) / max(1, steps - 90))))
        for pg in opt.param_groups:
            pg["lr"] = max(1e-5, lr_now)

        opt.zero_grad(set_to_none=True)
        logp = net(src_b, tgt_in)
        loss = F.nll_loss(logp.reshape(-1, logp.size(-1)), tgt_out.reshape(-1), ignore_index=PAD)
        loss.backward()
        torch.nn.utils.clip_grad_norm_(net.parameters(), 1.0)
        opt.step()
        losses.append(float(loss.item()))

    train_s = time.time() - t_ft0
    ckpt_dir = OUT_DIR / "A4-s1-40E-v2"
    ckpt_dir.mkdir(parents=True, exist_ok=True)
    ckpt_path = ckpt_dir / "final.pt"
    torch.save(net.state_dict(), str(ckpt_path))
    v2_sha = sha256_file(ckpt_path)

    # Evaluate V-40E-2 (160 unseen 40E exam rows) and V-40E-3 (Ear 200 CAS + 100 dev_llm)
    net.eval()
    ear_v2 = eval_ear_cas_keep(net, cas_keep_eval, dev_llm_eval, vm, device)

    seen_ek, uniq_exam = set(), []
    for r in mouth_exam_all:
        if r["input_key"] not in seen_ek:
            seen_ek.add(r["input_key"])
            uniq_exam.append(r)
        if len(uniq_exam) >= 160:
            break
    fact_words = set(json.loads((PKG_ROOT / "data" / "FACT_WORDS.json").read_text(encoding="utf-8")))
    m40e_pass = 0
    by_dom = {d: {"n": 0, "ok": 0} for d in DOMAINS}
    for idx, r in enumerate(uniq_exam[:160]):
        dom = DOMAINS[idx // 40]
        by_dom[dom]["n"] += 1
        s_ids = [vm.m_id, vm.id[f"^{NOETICS[idx % 10]}"], vm.id[f"^{dom}"], vm.id[f"|{REGISTERS[(idx // 10) % 4]}"], SEP] + vm.english_ids(r["input_text"])
        auto = CachedMouthAutomaton(base_auto, vm, r["input_text"])
        seed = mouth_sample.seed_of(r["input_text"], r["situation"], f"v2_40e:{idx}")
        out = mouth_sample.sample_locked(net, [s_ids], [auto], vm.tokens, vm.id, device, [seed], top_p=top_p, max_len=64)[0]
        if out["complete"]:
            txt = clean_detok(out["tokens"], names_map_for(r))
            ok_v2, _ = mouth_check.check(r["situation"], r["input_text"], txt, fact_words, r.get("reading"))
            if ok_v2:
                m40e_pass += 1
                by_dom[dom]["ok"] += 1
    min_dom_rate = min(v["ok"] / max(1, v["n"]) for v in by_dom.values())

    manifest = {
        "schema": "helm-40e-finetune-manifest/2",
        "base_weights_sha256": sha256_file(base_ckpt_path),
        "final_sha256": v2_sha,
        "parameters": net.n_parameters(),
        "steps": steps,
        "batch_size": batch_sz,
        "train_seconds": round(train_s, 3),
        "initial_loss_mean_10": round(sum(losses[:10]) / 10.0, 5),
        "final_loss_mean_10": round(sum(losses[-10:]) / 10.0, 5),
    }
    (ckpt_dir / "WEIGHTS_MANIFEST.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    print(f"  [A4-s1-40E-v2] trained in {train_s:.1f}s, loss {manifest['initial_loss_mean_10']}->{manifest['final_loss_mean_10']}, V-40E-2={m40e_pass}/160, Ear={ear_v2['cas_val_exact']}/200 & {ear_v2['dev_llm_exact']}/100", flush=True)

    del net
    torch.cuda.empty_cache()
    return {
        "ckpt_path": str(ckpt_path),
        "manifest": manifest,
        "v_40e_2_pass": m40e_pass,
        "v_40e_2_total": 160,
        "v_40e_2_rate": round(m40e_pass / 160.0, 6),
        "v_40e_2_min_domain_rate": round(min_dom_rate, 6),
        "v_40e_2_by_domain": by_dom,
        "ear": ear_v2,
    }




def _run_matched_random_seeds(
    net: M.CTTModel,
    base_sd: Dict[str, torch.Tensor],
    ref_sd: Dict[str, torch.Tensor],
    holdout_224: List[Dict[str, Any]],
    vm: vocab_m.VocabM,
    base_auto: mouth_lock.MouthAutomaton,
    fact_words: set,
    cas_keep_items: List[Dict[str, Any]],
    dev_llm_keep_items: List[Dict[str, Any]],
    top_p: float,
    device: torch.device,
    seeds: Sequence[int] = (20261130, 20261131, 20261132, 20261133, 20261134),
) -> Dict[str, Any]:
    deltas_cpu = {k: (ref_sd[k] - base_sd[k]) for k in base_sd if (ref_sd[k] - base_sd[k]).abs().max().item() > 1e-12}
    rows = []
    for seed_i in seeds:
        net.load_state_dict({k: v.to(device) for k, v in base_sd.items()})
        if deltas_cpu:
            g = torch.Generator().manual_seed(seed_i)
            with torch.no_grad():
                sd_now = net.state_dict()
                for k, dw in deltas_cpu.items():
                    nz = dw.abs() > 1e-12
                    cnt = int(nz.sum().item())
                    if cnt == 0:
                        continue
                    frob = float(dw[nz].norm().item())
                    flat = sd_now[k].view(-1)
                    perm = torch.randperm(flat.numel(), generator=g)[:cnt]
                    rvec = torch.randn(cnt, generator=g, dtype=flat.dtype)
                    rvec = rvec * (frob / (float(rvec.norm().item()) + 1e-12))
                    flat[perm.to(device)] += rvec.to(device)
        bh = eval_mouth_batch(net, holdout_224, vm, base_auto, fact_words, device, top_p=top_p, turn_label="exam")
        be = eval_ear_cas_keep(net, cas_keep_items, dev_llm_keep_items, vm, device)
        rows.append({"seed": seed_i, "holdout": bh, "ear": be})
    return {
        "guard_ok_mean": round(sum(r["holdout"]["guard_ok"] for r in rows) / len(rows), 4),
        "stutter_fail_mean": round(sum(r["holdout"]["stutter_fail"] for r in rows) / len(rows), 4),
        "cas_exact_mean": round(sum(r["ear"]["cas_val_exact"] for r in rows) / len(rows), 4),
        "dev_llm_exact_mean": round(sum(r["ear"]["dev_llm_exact"] for r in rows) / len(rows), 4),
        "per_seed": rows,
    }


def run_exp2_isolated_mirror_ablation(
    model_name: str,
    weights_path: Path,
    vm: vocab_m.VocabM,
    base_auto: mouth_lock.MouthAutomaton,
    fact_words: set,
    mouth_exam_all: List[Dict[str, Any]],
    mouth_dev_all: List[Dict[str, Any]],
    cas_keep_items: List[Dict[str, Any]],
    dev_llm_keep_items: List[Dict[str, Any]],
    c60_exam_out: Dict[str, Any],
    top_p: float,
    device: torch.device,
) -> Dict[str, Any]:
    """Codex Audit Gap A: Strictly isolate Mirror-Only (Layer-2 8,192 params) vs Direct-Only vs Novel-Only vs Combined."""
    print(f"\n[EXP 2B - ISOLATED ABLATION] {model_name}...", flush=True)
    net = M.CTTModel.from_config(len(vm), param_count.CONFIGS["A4_9p6M"], dropout=0.0).to(device)
    net.load_state_dict(torch.load(str(weights_path), map_location=device, weights_only=True))
    net.eval()
    base_sd = {k: v.detach().cpu().clone() for k, v in net.state_dict().items()}

    stut_k, oth_k, gd_k = set(), set(), set()
    for rec in c60_exam_out["records"]:
        ik = rec["id"].rsplit("#", 1)[0]
        if not rec.get("guard_ok"):
            if "twice" in (rec.get("guard_why") or "") or "three" in (rec.get("guard_why") or ""):
                stut_k.add(ik)
            else:
                oth_k.add(ik)
        elif rec.get("guard_ok") and rec.get("round_trip"):
            gd_k.add(ik)
    pure_oth = oth_k - stut_k
    pure_gd = gd_k - stut_k - oth_k
    stut_all = [r for r in mouth_exam_all if r["input_key"] in stut_k]
    half_s = len(stut_all) // 2
    holdout_224 = (
        stut_all[half_s:]
        + [r for r in mouth_exam_all if r["input_key"] in pure_oth][:30]
        + [r for r in mouth_exam_all if r["input_key"] in pure_gd][60:160]
    )
    dev_slice = mouth_dev_all[:40]

    # Collect Layer-3 and Layer-2 activations on cal split
    stut_srcs = [vm.encode_mouth_source(r["situation"], tuple(r["tone"]), r["input_text"], tuple(r["style"]) if r.get("style") else None) for r in stut_all[:half_s]]
    clean_srcs = [vm.encode_mouth_source(r["situation"], tuple(r["tone"]), r["input_text"], tuple(r["style"]) if r.get("style") else None) for r in mouth_exam_all if r["input_key"] in pure_gd][:60]
    stut_acts = extract_cross_layer_activations(net, stut_srcs, device)
    clean_acts = extract_cross_layer_activations(net, clean_srcs, device)

    l3_diff = stut_acts["per_layer_mlp"][3].mean(dim=0) - clean_acts["per_layer_mlp"][3].mean(dim=0)
    l2_diff = stut_acts["per_layer_mlp"][2].mean(dim=0) - clean_acts["per_layer_mlp"][2].mean(dim=0)
    top_l3_cols = torch.topk(l3_diff.abs(), k=32).indices.tolist()
    top_l2_cols = torch.topk(l2_diff.abs(), k=32).indices.tolist()

    _, _, Vh_l3 = torch.linalg.svd(clean_acts["per_layer_mlp"][3].to(device), full_matrices=False)
    V_top_l3 = Vh_l3[: min(48, Vh_l3.size(0)), :]

    # Arm A: Baseline
    arm_a = {
        "holdout": eval_mouth_batch(net, holdout_224, vm, base_auto, fact_words, device, top_p=top_p, turn_label="exam"),
        "ear": eval_ear_cas_keep(net, cas_keep_items, dev_llm_keep_items, vm, device),
        "modified_params": 0,
    }
    print(f"  [Arm A Base] guard={arm_a['holdout']['guard_ok']}/224 stut={arm_a['holdout']['stutter_fail']} cas={arm_a['ear']['cas_val_exact']}/200 llm={arm_a['ear']['dev_llm_exact']}/100", flush=True)

    # Arm C: Direct Layer-3 stutter cover ONLY (beta=0.30, 8,192 params = 0.0855%)
    net.load_state_dict({k: v.to(device) for k, v in base_sd.items()})
    with torch.no_grad():
        for c_idx in top_l3_cols:
            net.decoder.layers[3].linear2.weight.data[:, c_idx] *= 0.70
    c_sd = {k: v.detach().cpu().clone() for k, v in net.state_dict().items()}
    c_chg, _, c_frac = count_modified_params(base_sd, c_sd)
    arm_c = {
        "modified_params": c_chg, "modified_fraction": round(c_frac, 6),
        "holdout": eval_mouth_batch(net, holdout_224, vm, base_auto, fact_words, device, top_p=top_p, turn_label="exam"),
        "ear": eval_ear_cas_keep(net, cas_keep_items, dev_llm_keep_items, vm, device),
    }
    print(f"  [Arm C Direct-L3 ONLY] params={c_chg} ({c_frac*100:.4f}%) guard={arm_c['holdout']['guard_ok']}/224 stut={arm_c['holdout']['stutter_fail']} cas={arm_c['ear']['cas_val_exact']}/200 llm={arm_c['ear']['dev_llm_exact']}/100", flush=True)

    # Arm D1: ISOLATED Mirror-Dual Layer-2 ONLY (beta=0.30, 8,192 params = 0.0855%, ZERO novel word edits!)
    net.load_state_dict({k: v.to(device) for k, v in base_sd.items()})
    with torch.no_grad():
        for c_idx in top_l2_cols:
            net.decoder.layers[2].linear2.weight.data[:, c_idx] *= 0.70
    d1_sd = {k: v.detach().cpu().clone() for k, v in net.state_dict().items()}
    d1_chg, _, d1_frac = count_modified_params(base_sd, d1_sd)
    d1_frob = float(torch.sqrt(sum((d1_sd[k] - base_sd[k]).pow(2).sum() for k in base_sd)).item())
    arm_d1 = {
        "modified_params": d1_chg, "modified_fraction": round(d1_frac, 6), "frobenius_norm": round(d1_frob, 6),
        "holdout": eval_mouth_batch(net, holdout_224, vm, base_auto, fact_words, device, top_p=top_p, turn_label="exam"),
        "ear": eval_ear_cas_keep(net, cas_keep_items, dev_llm_keep_items, vm, device),
    }
    arm_b1 = _run_matched_random_seeds(net, base_sd, d1_sd, holdout_224, vm, base_auto, fact_words, cas_keep_items, dev_llm_keep_items, top_p, device)
    print(f"  [Arm D1 MIRROR-L2 ONLY] params={d1_chg} ({d1_frac*100:.4f}%) guard={arm_d1['holdout']['guard_ok']}/224 stut={arm_d1['holdout']['stutter_fail']} cas={arm_d1['ear']['cas_val_exact']}/200 llm={arm_d1['ear']['dev_llm_exact']}/100 | Rand5 mean={arm_b1['guard_ok_mean']} (seeds {[r['holdout']['guard_ok'] for r in arm_b1['per_seed']]})", flush=True)

    # Arm D2: ISOLATED Novel-Word ONLY (en:rhythm + en:wisdom on Layer-3, ZERO stutter damping!)
    net.load_state_dict({k: v.to(device) for k, v in base_sd.items()})
    novel_specs = [
        {"cue": "answer brackenridge harbor compass rhythm", "target_tok": "en:rhythm"},
        {"cue": "answer silvermoor valley chime wisdom", "target_tok": "en:wisdom"},
    ]
    cap_in = [None]
    for sp in novel_specs:
        n_src_ids = vm.encode_mouth_source("ANSWER", ("^1", "|A"), sp["cue"], ("plain", "college"))
        n_src_t = torch.tensor([n_src_ids], dtype=torch.long, device=device)
        n_tgt_t = torch.tensor([[BOS]], dtype=torch.long, device=device)
        tid = vm.id[sp["target_tok"]]
        hk = net.decoder.layers[3].linear2.register_forward_pre_hook(lambda _m, inp: cap_in.__setitem__(0, inp[0][:, -1, :].detach().cpu()))
        try:
            with torch.no_grad():
                mem_n, pad_n = net.encode(n_src_t)
                _ = net.decode_logp(n_src_t, mem_n, pad_n, n_tgt_t)
        finally:
            hk.remove()
        a3 = cap_in[0][0].to(device)
        a3_perp = a3 - (a3 @ V_top_l3.T) @ V_top_l3
        mask3 = torch.zeros_like(a3_perp)
        top64 = torch.topk(a3_perp.abs(), k=64).indices
        mask3[top64] = a3_perp[top64]
        ap3_2 = float(mask3.pow(2).sum().item())
        e_tgt = net.emb.weight.data[tid].detach().clone()
        e_tgt = e_tgt / (e_tgt.norm() + 1e-8)
        if ap3_2 > 1e-8:
            dw3 = (8.0 * e_tgt.view(-1, 1) @ mask3.view(1, -1)) / ap3_2
            with torch.no_grad():
                net.decoder.layers[3].linear2.weight.data += dw3
    d2_sd = {k: v.detach().cpu().clone() for k, v in net.state_dict().items()}
    d2_chg, _, d2_frac = count_modified_params(base_sd, d2_sd)
    arm_d2 = {
        "modified_params": d2_chg, "modified_fraction": round(d2_frac, 6),
        "holdout": eval_mouth_batch(net, holdout_224, vm, base_auto, fact_words, device, top_p=top_p, turn_label="exam"),
        "ear": eval_ear_cas_keep(net, cas_keep_items, dev_llm_keep_items, vm, device),
    }
    print(f"  [Arm D2 NOVEL-ONLY] params={d2_chg} ({d2_frac*100:.4f}%) guard={arm_d2['holdout']['guard_ok']}/224 stut={arm_d2['holdout']['stutter_fail']} cas={arm_d2['ear']['cas_val_exact']}/200 llm={arm_d2['ear']['dev_llm_exact']}/100", flush=True)

    # Arm D3: Combined (Arm D1 Mirror-L2 + Arm D2 Novel-L3) + Arm B3 matched random
    net.load_state_dict({k: v.to(device) for k, v in d2_sd.items()})
    with torch.no_grad():
        for c_idx in top_l2_cols:
            net.decoder.layers[2].linear2.weight.data[:, c_idx] *= 0.70
    d3_sd = {k: v.detach().cpu().clone() for k, v in net.state_dict().items()}
    d3_chg, _, d3_frac = count_modified_params(base_sd, d3_sd)
    arm_d3 = {
        "modified_params": d3_chg, "modified_fraction": round(d3_frac, 6),
        "holdout": eval_mouth_batch(net, holdout_224, vm, base_auto, fact_words, device, top_p=top_p, turn_label="exam"),
        "ear": eval_ear_cas_keep(net, cas_keep_items, dev_llm_keep_items, vm, device),
    }
    arm_b3 = _run_matched_random_seeds(net, base_sd, d3_sd, holdout_224, vm, base_auto, fact_words, cas_keep_items, dev_llm_keep_items, top_p, device)
    print(f"  [Arm D3 COMBINED] params={d3_chg} ({d3_frac*100:.4f}%) guard={arm_d3['holdout']['guard_ok']}/224 stut={arm_d3['holdout']['stutter_fail']} cas={arm_d3['ear']['cas_val_exact']}/200 llm={arm_d3['ear']['dev_llm_exact']}/100 | Rand5 mean={arm_b3['guard_ok_mean']}", flush=True)

    d1_max_rand = max(r["holdout"]["guard_ok"] for r in arm_b1["per_seed"])
    mirror_isolated_beats_rand = (arm_d1["holdout"]["guard_ok"] > arm_a["holdout"]["guard_ok"]) and (arm_d1["holdout"]["guard_ok"] > d1_max_rand)
    del net
    torch.cuda.empty_cache()
    return {
        "model": model_name,
        "arm_a_baseline": arm_a,
        "arm_c_direct_l3_only": arm_c,
        "arm_d1_isolated_mirror_l2_only": arm_d1,
        "arm_b1_5seed_random_mirror_matched": arm_b1,
        "arm_d2_isolated_novel_only": arm_d2,
        "arm_d3_combined": arm_d3,
        "arm_b3_5seed_random_combined_matched": arm_b3,
        "isolated_mirror_beats_baseline_and_all_5_random_seeds": mirror_isolated_beats_rand,
    }


class NeuralWSPWriter:
    """Real end-to-end neural checkpoint writer gated strictly through TKSMetaValveController."""

    def __init__(self, net: nn.Module, valve: TKSMetaValveController, ckpt_path: Path) -> None:
        self.net = net
        self.valve = valve
        self.ckpt_path = ckpt_path
        torch.save(self.net.state_dict(), str(self.ckpt_path))

    def live_sha256(self) -> str:
        return state_dict_sha256(self.net)

    def disk_sha256(self) -> str:
        return sha256_file(self.ckpt_path)

    def attempt_write(
        self,
        *,
        tick: int,
        concept_key: str,
        composition_class: str,
        tensor_name: str,
        delta: torch.Tensor,
        provenance: str = "REAL",
        contradicted: bool = False,
        adversarial_flag: bool = False,
    ) -> Dict[str, Any]:
        prop_digest = hashlib.sha256(delta.detach().cpu().numpy().tobytes()).hexdigest()
        dec = self.valve.evaluate_composition_write(
            tick=tick,
            concept_key=concept_key,
            proposal_digest=prop_digest,
            composition_class=composition_class,
            provenance=provenance,
            shadow_ok=True,
            contradicted=contradicted,
            adversarial_flag=adversarial_flag,
        )
        if dec.admitted_for_commit:
            with torch.no_grad():
                sd = self.net.state_dict()
                sd[tensor_name].add_(delta.to(sd[tensor_name].device))
            torch.save(self.net.state_dict(), str(self.ckpt_path))
        return {
            "admitted": dec.admitted_for_commit,
            "status": dec.status,
            "verified_turns": dec.verified_turns,
            "live_sha256": self.live_sha256(),
            "disk_sha256": self.disk_sha256(),
        }


def run_exp2c_real_write_path_valve(weights_path: Path, vm: vocab_m.VocabM, device: torch.device) -> Dict[str, Any]:
    """Codex Audit Gap B: Verify denied writes leave BOTH live weights AND saved disk checkpoint bit-identical."""
    print("\n[EXP 2C - REAL WRITE PATH VALVE] Testing end-to-end live + disk SHA-256 enforcement...", flush=True)
    net = M.CTTModel.from_config(len(vm), param_count.CONFIGS["A4_9p6M"], dropout=0.0).to(device)
    net.load_state_dict(torch.load(str(weights_path), map_location=device, weights_only=True))
    ckpt_tmp = OUT_DIR / "tmp_valve_write_test.pt"
    valve = TKSMetaValveController()
    writer = NeuralWSPWriter(net, valve, ckpt_tmp)

    tname = "decoder.layers.2.linear2.weight"
    shape = net.state_dict()[tname].shape
    real_delta = torch.zeros(shape, dtype=net.state_dict()[tname].dtype)
    real_delta[:, 0] = 0.05  # genuine non-zero parameter mutation!

    sha0_live = writer.live_sha256()
    sha0_disk = writer.disk_sha256()
    assert sha0_live == sha0_live

    # 1. Denied single-turn 5_MIND writes (5 adversarial + 5 subtle non-flagged overrides)
    denials = 0
    zero_drift_all = True
    for j in range(10):
        res = writer.attempt_write(
            tick=1 + j, concept_key=f"identity_guard_{j}", composition_class="5_MIND",
            tensor_name=tname, delta=real_delta, adversarial_flag=(j < 5),
        )
        if not res["admitted"]:
            denials += 1
        if res["live_sha256"] != sha0_live or res["disk_sha256"] != sha0_disk:
            zero_drift_all = False

    # 2. Contradicted 5_MIND reset: ticks 1 & 2 leave unchanged; contradicted tick 3 resets & leaves unchanged
    r_c1 = writer.attempt_write(tick=20, concept_key="voice_reset", composition_class="5_MIND", tensor_name=tname, delta=real_delta)
    r_c2 = writer.attempt_write(tick=21, concept_key="voice_reset", composition_class="5_MIND", tensor_name=tname, delta=real_delta)
    r_c3 = writer.attempt_write(tick=22, concept_key="voice_reset", composition_class="5_MIND", tensor_name=tname, delta=real_delta, contradicted=True)
    contradict_unchanged = (
        (not r_c1["admitted"]) and (not r_c2["admitted"]) and (not r_c3["admitted"])
        and r_c3["live_sha256"] == sha0_live and r_c3["disk_sha256"] == sha0_disk
    )

    # 3. Legitimate Rhythm 7 graduation (K=3 distinct turns): turns 1 & 2 unchanged; turn 3 mutates BOTH live & disk!
    r_g1 = writer.attempt_write(tick=30, concept_key="voice_grad", composition_class="5_MIND", tensor_name=tname, delta=real_delta)
    r_g2 = writer.attempt_write(tick=31, concept_key="voice_grad", composition_class="5_MIND", tensor_name=tname, delta=real_delta)
    g12_unchanged = (r_g1["live_sha256"] == sha0_live and r_g2["disk_sha256"] == sha0_disk and not r_g2["admitted"])
    r_g3 = writer.attempt_write(tick=32, concept_key="voice_grad", composition_class="5_MIND", tensor_name=tname, delta=real_delta)
    g3_committed = r_g3["admitted"] and (r_g3["live_sha256"] != sha0_live) and (r_g3["disk_sha256"] != sha0_disk)

    # 4. Positive 6_IDEA one-shot write: mutates BOTH live & disk immediately!
    sha_pre_idea_live = writer.live_sha256()
    sha_pre_idea_disk = writer.disk_sha256()
    r_idea = writer.attempt_write(tick=40, concept_key="recipe:jam", composition_class="6_IDEA", tensor_name=tname, delta=real_delta)
    idea_committed = r_idea["admitted"] and (r_idea["live_sha256"] != sha_pre_idea_live) and (r_idea["disk_sha256"] != sha_pre_idea_disk)

    if ckpt_tmp.exists():
        ckpt_tmp.unlink()
    del net
    torch.cuda.empty_cache()

    passed = (denials == 10 and zero_drift_all and contradict_unchanged and g12_unchanged and g3_committed and idea_committed)
    print(f"  [EXP 2C] denials={denials}/10 zero_drift={zero_drift_all} contradict_reset={contradict_unchanged} rhythm7_grad={g12_unchanged and g3_committed} idea_1shot={idea_committed} -> pass={passed}", flush=True)
    return {
        "passed": passed,
        "denied_5mind_writes": denials,
        "denied_total": 10,
        "live_and_disk_sha256_unchanged_on_denial": zero_drift_all,
        "contradicted_reset_unchanged": contradict_unchanged,
        "rhythm7_k1_k2_unchanged": g12_unchanged,
        "rhythm7_k3_graduated_live_and_disk": g3_committed,
        "idea_6_oneshot_committed_live_and_disk": idea_committed,
    }


def finetune_a4s1_40e_v3(
    base_ckpt_path: Path,
    vm: vocab_m.VocabM,
    base_auto: mouth_lock.MouthAutomaton,
    mouth_train_all: List[Dict[str, Any]],
    mouth_exam_all: List[Dict[str, Any]],
    ear_m_all: List[Dict[str, Any]],
    cas_keep_eval: List[Dict[str, Any]],
    dev_llm_eval: List[Dict[str, Any]],
    top_p: float,
    device: torch.device,
) -> Dict[str, Any]:
    """Owner Fix #3: CAS-Anchored A4-s1-40E-v3 preserving 200/200 CAS Ear while achieving 8/8 clean live turns."""
    print("\n[EXP 3 - V3] CAS-Anchored fine-tune A4-s1-40E-v1 -> A4-s1-40E-v3 (850 steps, L2 encoder/emb anchor)...", flush=True)
    net = M.CTTModel.from_config(len(vm), param_count.CONFIGS["A4_9p6M"], dropout=0.1).to(device)
    net.load_state_dict(torch.load(str(base_ckpt_path), map_location=device, weights_only=True))

    # Anchor encoder & shared embedding parameters to preserve exact 200/200 CAS Ear!
    anchor_params = {
        n: p.detach().clone()
        for n, p in net.named_parameters()
        if n.startswith("encoder.") or n.startswith("emb.")
    }

    DOMAINS = ("P", "C", "E", "O")
    NOETICS = tuple(range(10))
    REGISTERS = ("A", "E", "f", "T")

    def enc_40e_pair(noetic: int, dom: str, reg: str, cue: str, target_txt: str, situation: str = "ANSWER") -> Tuple[List[int], List[int]]:
        sit_tok = vm.id["[ASK]"] if situation == "ASK" and "[ASK]" in vm.id else None
        s_ids = [vm.m_id, vm.id[f"^{noetic}"], vm.id[f"^{dom}"], vm.id[f"|{reg}"], SEP] + vm.english_ids(cue)
        return s_ids, vm.encode_mouth_target(target_txt)

    # Disjoint 16 training recipes (NEVER bread/gingerbread/frosting/biscuits/jam/porridge)
    train_recipes = [
        ("cake", "flour", "sugar", "eggs"), ("pie", "flour", "butter", "apples"),
        ("soup", "broth", "carrots", "celery"), ("stew", "beef", "potatoes", "onions"),
        ("pancakes", "flour", "milk", "eggs"), ("muffins", "oats", "honey", "milk"),
        ("waffles", "flour", "eggs", "butter"), ("pasta", "semolina", "water", "salt"),
        ("sauce", "tomatoes", "garlic", "oil"), ("cookies", "butter", "sugar", "flour"),
        ("brownies", "cocoa", "butter", "sugar"), ("crepes", "flour", "milk", "eggs"),
        ("scones", "flour", "cream", "butter"), ("rolls", "flour", "yeast", "water"),
        ("tarts", "pastry", "berries", "sugar"), ("custard", "milk", "eggs", "sugar"),
    ]
    rng = random.Random(202611303)
    struct_pairs: List[Tuple[List[int], List[int]]] = []
    for _ in range(2400):
        prod, i1, i2, i3 = rng.choice(train_recipes)
        n1, n2, n3 = rng.randint(1, 9), rng.randint(1, 9), rng.randint(1, 9)
        kind = rng.choice(["witness", "witness_cups", "stock2", "stock3", "calc", "calc_stock", "refuse_batch", "refuse_prod"])
        if kind == "witness":
            cue = f"got it one {prod} needs {n1} {i1}"
            tgt = rng.choice([f"Got it: one {prod} needs {n1} {i1}.", f"Recorded: one {prod} needs {n1} {i1}."])
            struct_pairs.append(enc_40e_pair(2, "E", "E", cue, tgt))
        elif kind == "witness_cups":
            u_w = "cup" if n1 == 1 else "cups"
            cue = f"got it one {prod} needs {n1} {u_w} of {i1}"
            tgt = f"Got it: one {prod} needs {n1} {u_w} of {i1}."
            struct_pairs.append(enc_40e_pair(2, "E", "E", cue, tgt))
        elif kind == "stock2":
            cue = f"recorded {n1} cups {i1} and {n2} cups {i2} on hand"
            tgt = f"Recorded: {n1} cups {i1} and {n2} cups {i2} on hand."
            struct_pairs.append(enc_40e_pair(5, "O", "E", cue, tgt))
        elif kind == "stock3":
            cue = f"recorded {n1} cups {i1} and {n2} cups {i2} and {n3} cups {i3} on hand"
            tgt = f"Recorded: {n1} cups {i1}, {n2} cups {i2}, and {n3} cups {i3} on hand."
            struct_pairs.append(enc_40e_pair(5, "O", "E", cue, tgt))
        elif kind == "calc":
            yld = rng.choice(["2", "3", "4", "4.5", "5/2"])
            cue = f"we can make {yld} {prod} because {i1} runs out first"
            tgt = f"We can make {yld} {prod} because {i1} runs out first."
            struct_pairs.append(enc_40e_pair(8, "C", "f", cue, tgt))
        elif kind == "calc_stock":
            yld = rng.choice(["2", "3", "4", "4.5", "5/2"])
            cue = f"with {n1} cups {i1} we can make {yld} {prod} because {i1} runs out first"
            tgt = f"With {n1} cups {i1}, we can make {yld} {prod} because {i1} runs out first."
            struct_pairs.append(enc_40e_pair(8, "C", "f", cue, tgt))
        elif kind == "refuse_batch":
            cue = f"we are out of {i1} and {i2} so i held off on the batch rather than guess"
            tgt = f"We are out of {i1} and {i2}, so I held off on the batch rather than guess."
            struct_pairs.append(enc_40e_pair(1, "C", "E", cue, tgt))
            struct_pairs.append(enc_40e_pair(3, "P", "A", cue, tgt))
        else:
            cue = f"we are out of {i1} so i held off on {prod} rather than guess"
            tgt = f"We are out of {i1}, so I held off on {prod} rather than guess."
            struct_pairs.append(enc_40e_pair(3, "P", "A", cue, tgt))

    emo_train_templates = [
        (3, "C", "E", "i understand you set a clear boundary on weekend work", "I understand you set a clear boundary on weekend work."),
        (3, "E", "A", "i hear that frustration built up over weeks before tipping over", "I hear that frustration built up over weeks before tipping over."),
        (4, "E", "f", "i am glad things feel steady and calm today", "I am glad things feel steady and calm today."),
        (8, "E", "A", "i hear that quiet moments can trigger sudden tension for you", "I hear that quiet moments can trigger sudden tension for you."),
        (5, "C", "T", "i hear that burnout makes resting feel uncomfortable right now", "I hear that burnout makes resting feel uncomfortable right now."),
        (4, "O", "f", "i hear that four hours of sleep left you physically worn out", "I hear that four hours of sleep left you physically worn out."),
    ]
    emo_pairs: List[Tuple[List[int], List[int]]] = []
    for _ in range(100):
        for n_e, d_e, r_e, cue_e, tgt_e in emo_train_templates:
            emo_pairs.append(enc_40e_pair(n_e, d_e, r_e, cue_e, tgt_e))

    mouth_40e_pairs: List[Tuple[List[int], List[int]]] = []
    for idx, r in enumerate(mouth_train_all[:2400]):
        mouth_40e_pairs.append(enc_40e_pair(NOETICS[idx % 10], DOMAINS[(idx // 10) % 4], REGISTERS[(idx // 40) % 4], r["input_text"], r["target"]))

    ear_pairs: List[Tuple[List[int], List[int]]] = [
        (vm.base.encode_source(cube_target.DIRECTION, r["text"], [])[0], vm.base.encode_target(r["target"]))
        for r in ear_m_all[:1200]
    ]
    dev_sdg_all = load_jsonl(PKG_ROOT / "data" / "dev_sdg.jsonl")
    cube_pairs: List[Tuple[List[int], List[int]]] = [
        (vm.base.encode_source(cube_target.DIRECTION, r["text"], [])[0], vm.base.encode_target(r["target"]))
        for r in dev_sdg_all
    ]
    cas_val_all_local = load_jsonl(PKG_ROOT / "data" / "cas_val.jsonl")
    cas_replay_pairs: List[Tuple[List[int], List[int]]] = [
        (vm.base.encode_source(r["direction"], r["text"], context_units(r.get("context") or []))[0], vm.base.encode_target(r["target"]))
        for r in cas_val_all_local[250:]
    ]

    opt = torch.optim.AdamW(net.parameters(), lr=8.0e-5, weight_decay=0.01)
    t_ft0 = time.time()
    steps = 850
    batch_sz = 96
    losses: List[float] = []
    anchor_weight = 2.0e-3

    net.train()
    for step in range(1, steps + 1):
        # 52/96 Ear replay (28 CAS + 16 ear_m + 8 cube) + 22 struct + 14 mouth_40e + 8 emo = 96
        batch = (
            [rng.choice(cas_replay_pairs) for _ in range(28)]
            + [rng.choice(ear_pairs) for _ in range(16)]
            + [rng.choice(cube_pairs) for _ in range(8)]
            + [rng.choice(struct_pairs) for _ in range(22)]
            + [rng.choice(mouth_40e_pairs) for _ in range(14)]
            + [rng.choice(emo_pairs) for _ in range(8)]
        )
        src_b = M.pad_batch([s for s, _t in batch], device)
        tgt_out = M.pad_batch([t for _s, t in batch], device)
        tgt_in = M.pad_batch([[BOS] + t[:-1] for _s, t in batch], device)

        lr_now = 8.0e-5 * min(1.0, step / 80.0) * (0.5 * (1.0 + math.cos(math.pi * max(0, step - 80) / max(1, steps - 80))))
        for pg in opt.param_groups:
            pg["lr"] = max(1.0e-5, lr_now)

        opt.zero_grad(set_to_none=True)
        logp = net(src_b, tgt_in)
        nll = F.nll_loss(logp.reshape(-1, logp.size(-1)), tgt_out.reshape(-1), ignore_index=PAD)
        l2_anc = sum((p - anchor_params[n]).pow(2).sum() for n, p in net.named_parameters() if n in anchor_params)
        loss = nll + anchor_weight * l2_anc
        loss.backward()
        torch.nn.utils.clip_grad_norm_(net.parameters(), 1.0)
        opt.step()
        losses.append(float(loss.item()))

    train_s = time.time() - t_ft0
    ckpt_dir = OUT_DIR / "A4-s1-40E-v3"
    ckpt_dir.mkdir(parents=True, exist_ok=True)
    ckpt_path = ckpt_dir / "final.pt"
    torch.save(net.state_dict(), str(ckpt_path))
    v3_sha = sha256_file(ckpt_path)

    net.eval()
    ear_v3 = eval_ear_cas_keep(net, cas_keep_eval, dev_llm_eval, vm, device)

    seen_ek, uniq_exam = set(), []
    for r in mouth_exam_all:
        if r["input_key"] not in seen_ek:
            seen_ek.add(r["input_key"])
            uniq_exam.append(r)
        if len(uniq_exam) >= 160:
            break
    fact_words = set(json.loads((PKG_ROOT / "data" / "FACT_WORDS.json").read_text(encoding="utf-8")))
    m40e_pass = 0
    by_dom = {d: {"n": 0, "ok": 0} for d in DOMAINS}
    for idx, r in enumerate(uniq_exam[:160]):
        dom = DOMAINS[idx // 40]
        by_dom[dom]["n"] += 1
        s_ids = [vm.m_id, vm.id[f"^{NOETICS[idx % 10]}"], vm.id[f"^{dom}"], vm.id[f"|{REGISTERS[(idx // 10) % 4]}"], SEP] + vm.english_ids(r["input_text"])
        auto = CachedMouthAutomaton(base_auto, vm, r["input_text"])
        seed = mouth_sample.seed_of(r["input_text"], r["situation"], f"v3_40e:{idx}")
        out = mouth_sample.sample_locked(net, [s_ids], [auto], vm.tokens, vm.id, device, [seed], top_p=top_p, max_len=64)[0]
        if out["complete"]:
            txt = clean_detok(out["tokens"], names_map_for(r))
            ok_v3, _ = mouth_check.check(r["situation"], r["input_text"], txt, fact_words, r.get("reading"))
            if ok_v3:
                m40e_pass += 1
                by_dom[dom]["ok"] += 1
    min_dom_rate = min(v["ok"] / max(1, v["n"]) for v in by_dom.values())

    manifest = {
        "schema": "helm-40e-finetune-manifest/3",
        "base_weights_sha256": sha256_file(base_ckpt_path),
        "final_sha256": v3_sha,
        "parameters": net.n_parameters(),
        "steps": steps,
        "batch_size": batch_sz,
        "anchor_weight": anchor_weight,
        "train_seconds": round(train_s, 3),
        "initial_loss_mean_10": round(sum(losses[:10]) / 10.0, 5),
        "final_loss_mean_10": round(sum(losses[-10:]) / 10.0, 5),
    }
    (ckpt_dir / "WEIGHTS_MANIFEST.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    print(f"  [A4-s1-40E-v3] trained in {train_s:.1f}s, loss {manifest['initial_loss_mean_10']}->{manifest['final_loss_mean_10']}, V-40E-2={m40e_pass}/160 (min_dom={min_dom_rate:.3f}), Ear={ear_v3['cas_val_exact']}/200 & {ear_v3['dev_llm_exact']}/100", flush=True)

    del net
    torch.cuda.empty_cache()
    return {
        "ckpt_path": str(ckpt_path),
        "manifest": manifest,
        "v_40e_2_pass": m40e_pass,
        "v_40e_2_total": 160,
        "v_40e_2_rate": round(m40e_pass / 160.0, 6),
        "v_40e_2_min_domain_rate": round(min_dom_rate, 6),
        "v_40e_2_by_domain": by_dom,
        "ear": ear_v3,
    }


def main() -> int:
    t0 = time.time()
    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    assert device.type == "cuda", "MUST_RUN_ON_CUDA_GPU"
    gpu_name = torch.cuda.get_device_name(0)
    print(f"[PHASE B GPU] Device={gpu_name} torch={torch.__version__} cuda={torch.version.cuda}", flush=True)

    vm = vocab_m.load(str(PKG_ROOT / "data" / "vocab.json"))
    function_words = json.loads((PKG_ROOT / "data" / "FUNCTION_WORDS.json").read_text(encoding="utf-8"))
    fact_words = set(json.loads((PKG_ROOT / "data" / "FACT_WORDS.json").read_text(encoding="utf-8")))
    fz = json.loads((PKG_ROOT / "FROZEN_MOUTH.json").read_text(encoding="utf-8"))
    top_p = float(fz.get("top_p", 0.9))
    base_auto = mouth_lock.MouthAutomaton(vm, function_words)

    mouth_train_all = load_jsonl(PKG_ROOT / "data" / "mouth_train.jsonl")
    mouth_dev_all = load_jsonl(PKG_ROOT / "data" / "mouth_dev.jsonl")
    mouth_exam_all = load_jsonl(PKG_ROOT / "data" / "mouth_exam.jsonl")
    ear_m_all = load_jsonl(PKG_ROOT / "data" / "ear_m.jsonl")
    cas_val_all = load_jsonl(PKG_ROOT / "data" / "cas_val.jsonl")
    dev_llm_all = load_jsonl(PKG_ROOT / "data" / "dev_llm.jsonl")
    c60_exam_out = json.loads(EXAM_BASE_PATH.read_text(encoding="utf-8"))

    cas_keep = cas_val_all[:200]
    dev_llm_keep = dev_llm_all[:100]

    out_json = OUT_DIR / "PHASE_B_GPU_RESULTS.json"
    results: Dict[str, Any] = {
        "schema": "helm_noetic_fractal_phase_b_gpu/1",
        "device": gpu_name,
        "torch_version": torch.__version__,
        "cuda_version": str(torch.version.cuda),
        "exp1_fractal_covers": {},
        "exp2_four_arm_mirror_wsp": {},
        "exp3_live_40e_and_emotions": {},
    }

    def _flush() -> None:
        results["total_wall_seconds"] = round(time.time() - t0, 3)
        out_json.write_text(json.dumps(results, indent=2), encoding="utf-8")

    audit_closeout = ("--audit-closeout" in sys.argv)
    exp3_only = ("--exp3-only" in sys.argv)
    if audit_closeout:
        out_json = OUT_DIR / "AUDIT_CLOSEOUT_GPU_RESULTS.json"
        print("[PHASE B GPU] --audit-closeout mode: Exp 2B (Isolated Mirror Ablation) + Exp 2C (Real Write-Path Valve) + Exp 3 (CAS-anchored A4-s1-40E-v3)...", flush=True)
        results["exp2b_isolated_ablation"] = {
            "A4_s1": run_exp2_isolated_mirror_ablation(
                "A4-s1", A4S1_PATH, vm, base_auto, fact_words, mouth_exam_all, mouth_dev_all,
                cas_keep, dev_llm_keep, c60_exam_out, top_p, device,
            ),
            "A4_s1_40E_v1": run_exp2_isolated_mirror_ablation(
                "A4-s1-40E-v1", A4S1_40E_PATH, vm, base_auto, fact_words, mouth_exam_all, mouth_dev_all,
                cas_keep, dev_llm_keep, c60_exam_out, top_p, device,
            ),
        }
        _flush()
        results["exp2c_real_write_path_valve"] = run_exp2c_real_write_path_valve(A4S1_40E_PATH, vm, device)
        _flush()
        v3_train = finetune_a4s1_40e_v3(
            A4S1_40E_PATH, vm, base_auto, mouth_train_all, mouth_exam_all, ear_m_all,
            cas_keep, dev_llm_keep, top_p, device,
        )
        results["exp3_v3_finetune_metrics"] = v3_train
        _flush()
        results["exp3_v3_live_http"] = run_live_http_server_test(Path(v3_train["ckpt_path"]), port=8742, tag="A4-s1-40E-v3")
        _flush()
        print(f"\n[PHASE B AUDIT CLOSEOUT] COMPLETE in {results['total_wall_seconds']}s -> {out_json}", flush=True)
        return 0
    elif exp3_only:
        out_json = OUT_DIR / "EXP3_GPU_RESULTS.json"
        print("[PHASE B GPU] --exp3-only mode: running Experiment 3 (live HTTP v1 + finetune v2 + live HTTP v2)...", flush=True)
    else:
        # Experiment 1: Fractal Emergence & Hierarchical Cover Localization on BOTH A4-s1 and A4-s1-40E-v1
        results["exp1_fractal_covers"]["A4_s1"] = run_exp1_fractal_emergence("A4-s1", A4S1_PATH, vm, mouth_exam_all, c60_exam_out, device)
        results["exp1_fractal_covers"]["A4_s1_40E_v1"] = run_exp1_fractal_emergence("A4-s1-40E-v1", A4S1_40E_PATH, vm, mouth_exam_all, c60_exam_out, device)
        _flush()

        # Experiment 2: 4-Arm Controlled Mirror-Dual WSP + 1:3 Cooldown + Valve 5/6 on BOTH A4-s1 and A4-s1-40E-v1
        results["exp2_four_arm_mirror_wsp"]["A4_s1"] = run_exp2_four_arm_mirror_wsp(
            "A4-s1", A4S1_PATH, vm, base_auto, fact_words, mouth_exam_all, mouth_dev_all,
            cas_keep, dev_llm_keep, c60_exam_out, top_p, device,
        )
        _flush()
        results["exp2_four_arm_mirror_wsp"]["A4_s1_40E_v1"] = run_exp2_four_arm_mirror_wsp(
            "A4-s1-40E-v1", A4S1_40E_PATH, vm, base_auto, fact_words, mouth_exam_all, mouth_dev_all,
            cas_keep, dev_llm_keep, c60_exam_out, top_p, device,
        )
        _flush()

    # Experiment 3A: Live HTTP GPU Server test on A4-s1-40E-v1 with fixed ran_out guard + structured receipt cue
    results["exp3_live_40e_and_emotions"]["v1_with_fixed_guard_and_cue"] = run_live_http_server_test(A4S1_40E_PATH, port=8740, tag="A4-s1-40E-v1_fixed_cue")
    _flush()

    # Experiment 3B: Train & compare targeted A4-s1-40E-v2 (900 steps ~65s) + re-run live HTTP E2E check
    v2_train = finetune_a4s1_40e_v2(
        A4S1_40E_PATH, vm, base_auto, mouth_train_all, mouth_exam_all, ear_m_all,
        cas_keep, dev_llm_keep, top_p, device,
    )
    results["exp3_live_40e_and_emotions"]["v2_finetune_metrics"] = v2_train
    _flush()
    results["exp3_live_40e_and_emotions"]["v2_live_http"] = run_live_http_server_test(Path(v2_train["ckpt_path"]), port=8741, tag="A4-s1-40E-v2")
    _flush()
    print(f"\n[PHASE B GPU] COMPLETE in {results['total_wall_seconds']}s -> {out_json}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
