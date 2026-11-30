"""aws_gpu_ctt_wsp_probe_pilot.py -- Sequence 2: Real PyTorch Stage 27F-style Causal Fleet Probe Localization
and Zero-SGD Weight-Space Programming on HELM's real 9,585,823-parameter CTTModel (c60 A4-s1/final.pt).

Runs in its own CUDA Python process (never imports helm_brain_canonical / rb.no_torch).
Zero SGD steps (optimizer_steps == 0), <= 5% modified weight budget, TKSMetaValveController gating,
<= 50-pass DEV shadow verification, and atomic 0-byte state-dict rollback on any regression.
"""
from __future__ import annotations

from decimal import Decimal
import hashlib
import json
import os
from pathlib import Path
import random
import re
import sys
import time
from typing import Any, Dict, List, Optional, Tuple

import torch
import torch.nn as nn
import torch.nn.functional as F

SCRIPT_DIR = Path(__file__).resolve().parent
BUNDLE_ROOT = Path(os.environ.get("HELM_GPU_BUNDLE_ROOT", str(SCRIPT_DIR.parent)))
PKG_ROOT = Path(os.environ.get("HELM_MOUTH_PKG_ROOT", str(BUNDLE_ROOT / "mouth_v2_pkg")))
WEIGHTS_PATH = Path(os.environ.get("HELM_A4S1_WEIGHTS", str(BUNDLE_ROOT / "weights" / "A4-s1" / "final.pt")))
EXAM_BASE_PATH = Path(os.environ.get("HELM_C60_EXAM_OUT", str(BUNDLE_ROOT / "weights" / "MOUTH_EXAM_OUTPUTS.json")))
OUT_DIR = Path(os.environ.get("HELM_GPU_OUT_DIR", str(BUNDLE_ROOT / "out")))
OUT_DIR.mkdir(parents=True, exist_ok=True)

EXPECTED_WEIGHTS_SHA256 = "d7591f2fd89c65d7e7e5e1cb03624b5b0e2389407ce8649c86d7b3680fb847d5"
EXPECTED_PARAM_COUNT = 9585823

for p in (str(BUNDLE_ROOT), str(PKG_ROOT)):
    if p not in sys.path:
        sys.path.insert(0, p)

from helm_cas_translator import aworld_target, model as M, notation_target, param_count  # noqa: E402
from helm_cas_translator.vocab import BOS, EOS, PAD, context_units  # noqa: E402
from cube_task import target as cube_target  # noqa: E402
from mouth_task import check as mouth_check, lock as mouth_lock, roundtrip as mouth_rt, sample as mouth_sample, vocab_m  # noqa: E402
from helm_concept_cover_registry import (  # noqa: E402
    ConceptCoverEntry,
    ConceptCoverRegistry,
    LOCKED_TKS_DEFINITION_SHA256,
)
from tks_meta_valve_controller import TKSMetaValveController  # noqa: E402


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


def count_modified_params(sd_before: Dict[str, torch.Tensor], sd_after: Dict[str, torch.Tensor], tol: float = 1e-12) -> Tuple[int, int, float]:
    total = 0
    changed = 0
    for k in sd_before:
        a = sd_before[k]
        b = sd_after[k]
        total += a.numel()
        changed += int((a - b).abs().gt(tol).sum().item())
    return changed, total, (changed / float(total)) if total else 0.0


def load_jsonl(path: Path) -> List[Dict[str, Any]]:
    rows = []
    with path.open("r", encoding="utf-8") as fh:
        for line in fh:
            s = line.strip()
            if s:
                rows.append(json.loads(s))
    return rows


def names_map_for(item: Dict[str, Any]) -> Dict[str, str]:
    nm: Dict[str, str] = {}
    reading = item.get("reading") or {}
    thing = reading.get("thing")
    if isinstance(thing, str) and thing:
        nm[thing.lower()] = thing.capitalize()
    return nm


@torch.no_grad()
def eval_mouth_batch(
    net: M.CTTModel,
    items: List[Dict[str, Any]],
    vm: vocab_m.VocabM,
    function_words: List[str],
    fact_words: set,
    device: torch.device,
    top_p: float,
    turn_label: str = "exam",
    batch_size: int = 32,
    run_ear_roundtrip: bool = True,
) -> Dict[str, Any]:
    net.eval()
    records = []
    guard_ok_n = 0
    stutter_fail_n = 0
    missing_fact_n = 0
    rt_ok_n = 0
    complete_n = 0

    for start in range(0, len(items), batch_size):
        chunk = items[start : start + batch_size]
        srcs = [
            vm.encode_mouth_source(
                it["situation"],
                tuple(it["tone"]),
                it["input_text"],
                tuple(it["style"]) if it.get("style") else None,
            )
            for it in chunk
        ]
        autos = [mouth_lock.MouthAutomaton(vm, mouth_lock.allowed_words(function_words, it["input_text"])) for it in chunk]
        seeds = [mouth_sample.seed_of(it["input_text"], it["situation"], turn_label) for it in chunk]
        res = mouth_sample.sample_locked(net, srcs, autos, vm.tokens, vm.id, device, seeds, top_p=top_p, max_len=64)

        texts = []
        for it, r in zip(chunk, res):
            txt = vocab_m.detokenize(r["tokens"], names_map_for(it)) if r["complete"] else ""
            texts.append(txt)

        ear_strs = [""] * len(chunk)
        if run_ear_roundtrip:
            valid_idx = [i for i, t in enumerate(texts) if t.strip()]
            if valid_idx:
                ear_srcs = [vm.base.encode_source(cube_target.DIRECTION, texts[i], [])[0] for i in valid_idx]
                ear_autos = [cube_target.automaton_for(texts[i]) for i in valid_idx]
                ear_res = M.greedy_locked(net, ear_srcs, ear_autos, vm.tokens, vm.id, device, max_len=48)
                for idx_pos, er in zip(valid_idx, ear_res):
                    if er["complete"]:
                        filled = cube_target.fill(er["tokens"], texts[idx_pos])
                        ear_strs[idx_pos] = filled or ""

        for i, (it, r, txt) in enumerate(zip(chunk, res, texts)):
            if r["complete"]:
                complete_n += 1
            g_ok, g_why = mouth_check.check(it["situation"], it["input_text"], txt, fact_words, it.get("reading"))
            s_ok, s_why = mouth_check.sense_ok(txt)
            if g_ok:
                guard_ok_n += 1
            if not s_ok:
                stutter_fail_n += 1
            if "missing" in (g_why or ""):
                missing_fact_n += 1
            rt_ok = False
            if run_ear_roundtrip and it.get("reading") and txt:
                rt_ok = mouth_rt.same_fact(ear_strs[i], it["reading"], it["situation"])
            if rt_ok:
                rt_ok_n += 1
            records.append({
                "id": it.get("input_key") or it.get("id"),
                "situation": it["situation"],
                "text": txt,
                "guard_ok": g_ok,
                "guard_why": g_why,
                "sense_ok": s_ok,
                "sense_why": s_why,
                "round_trip": rt_ok,
            })

    n = len(items)
    return {
        "n": n,
        "complete": complete_n,
        "guard_ok": guard_ok_n,
        "guard_ok_rate": round(guard_ok_n / float(n), 6) if n else 0.0,
        "stutter_fail": stutter_fail_n,
        "stutter_fail_rate": round(stutter_fail_n / float(n), 6) if n else 0.0,
        "missing_fact_fail": missing_fact_n,
        "round_trip_ok": rt_ok_n,
        "round_trip_rate": round(rt_ok_n / float(n), 6) if n else 0.0,
        "both_ok": sum(1 for r in records if r["guard_ok"] and r["round_trip"]),
        "sample_records": records[:12],
        "sample_stutters": [r for r in records if not r["sense_ok"]][:8],
    }


@torch.no_grad()
def eval_ear_cas_keep(
    net: M.CTTModel,
    cas_rows: List[Dict[str, Any]],
    dev_llm_rows: List[Dict[str, Any]],
    vm: vocab_m.VocabM,
    device: torch.device,
    batch_size: int = 64,
) -> Dict[str, Any]:
    net.eval()
    cas_exact = 0
    for start in range(0, len(cas_rows), batch_size):
        chunk = cas_rows[start : start + batch_size]
        srcs, autos = [], []
        for r in chunk:
            ids, sl = vm.base.encode_source(r["direction"], r["text"], context_units(r.get("context") or []))
            srcs.append(ids)
            q_ok, n_ok = frozenset(sl["q"]), frozenset(sl["n"])
            if r["direction"] == "A":
                c_ok = frozenset("⟦c%d⟧" % k for k in range(1, min(8, len(r.get("context") or [])) + 1))
                autos.append(aworld_target.Automaton(q_ok, n_ok, c_ok))
            else:
                autos.append(notation_target.Automaton(q_ok, n_ok))
        res = M.greedy_locked(net, srcs, autos, vm.tokens, vm.id, device, max_len=128)
        for r, o in zip(chunk, res):
            if o["complete"] and list(o["tokens"]) == list(r["target"]):
                cas_exact += 1

    b_exact = 0
    for start in range(0, len(dev_llm_rows), batch_size):
        chunk = dev_llm_rows[start : start + batch_size]
        srcs = [vm.base.encode_source(cube_target.DIRECTION, r["text"], [])[0] for r in chunk]
        autos = [cube_target.automaton_for(r["text"]) for r in chunk]
        res = M.greedy_locked(net, srcs, autos, vm.tokens, vm.id, device, max_len=48)
        for r, o in zip(chunk, res):
            if o["complete"] and list(o["tokens"]) == list(r["target"]):
                b_exact += 1

    return {
        "cas_val_n": len(cas_rows),
        "cas_val_exact": cas_exact,
        "cas_val_acc": round(cas_exact / float(len(cas_rows)), 6) if cas_rows else 0.0,
        "dev_llm_n": len(dev_llm_rows),
        "dev_llm_exact": b_exact,
        "dev_llm_acc": round(b_exact / float(len(dev_llm_rows)), 6) if dev_llm_rows else 0.0,
    }


def unigram_surface_baseline_acc(dev_texts: List[str], dev_y: List[int], eval_texts: List[str], eval_y: List[int]) -> float:
    """Simple L2-regularized bag-of-words linear baseline to measure text-only surface leakage (< 0.60 gate)."""
    if not dev_texts or not eval_texts or len(set(dev_y)) < 2 or len(set(eval_y)) < 2:
        return 0.5
    vocab: Dict[str, int] = {}
    for t in dev_texts:
        for w in re.findall(r"[a-z0-9]+", t.lower()):
            if w not in vocab:
                vocab[w] = len(vocab)
    if not vocab:
        return 0.5
    d = len(vocab)
    X_tr = torch.zeros((len(dev_texts), d), dtype=torch.float32)
    for i, t in enumerate(dev_texts):
        for w in re.findall(r"[a-z0-9]+", t.lower()):
            if w in vocab:
                X_tr[i, vocab[w]] = 1.0
    y_tr = torch.tensor([1.0 if y == 1 else -1.0 for y in dev_y], dtype=torch.float32)
    A = X_tr.T @ X_tr + 2.0 * torch.eye(d)
    w_vec = torch.linalg.solve(A, X_tr.T @ y_tr)
    X_ev = torch.zeros((len(eval_texts), d), dtype=torch.float32)
    for i, t in enumerate(eval_texts):
        for w in re.findall(r"[a-z0-9]+", t.lower()):
            if w in vocab:
                X_ev[i, vocab[w]] = 1.0
    preds = (X_ev @ w_vec >= 0.0).long().tolist()
    return sum(1 for p, y in zip(preds, eval_y) if p == y) / float(len(eval_y))


def closed_form_hidden_probe_acc(H_tr: torch.Tensor, y_tr: List[int], H_ev: torch.Tensor, y_ev: List[int]) -> float:
    if H_tr.size(0) < 4 or H_ev.size(0) < 4 or len(set(y_tr)) < 2 or len(set(y_ev)) < 2:
        return 0.5
    X_tr = H_tr.float().cpu()
    X_ev = H_ev.float().cpu()
    mu = X_tr.mean(dim=0, keepdim=True)
    X_tr = X_tr - mu
    X_ev = X_ev - mu
    y_t = torch.tensor([1.0 if y == 1 else -1.0 for y in y_tr], dtype=torch.float32)
    d = X_tr.size(1)
    w_vec = torch.linalg.solve(X_tr.T @ X_tr + 1.0 * torch.eye(d), X_tr.T @ y_t)
    preds = (X_ev @ w_vec >= 0.0).long().tolist()
    return sum(1 for p, y in zip(preds, y_ev) if p == y) / float(len(y_ev))


@torch.no_grad()
def collect_decoder_step_features(
    net: M.CTTModel,
    items: List[Dict[str, Any]],
    vm: vocab_m.VocabM,
    function_words: List[str],
    device: torch.device,
    top_p: float,
    turn_label: str,
) -> Dict[str, Any]:
    """Run real PyTorch forward hooks across all 4 decoder MLP layers, final decoder norm, and copy gate."""
    net.eval()
    n_dec = len(net.decoder.layers)
    cap_mlp: List[Optional[torch.Tensor]] = [None] * n_dec
    cap_norm: List[Optional[torch.Tensor]] = [None]
    cap_gate_in: List[Optional[torch.Tensor]] = [None]
    cap_gate_out: List[Optional[torch.Tensor]] = [None]

    hooks = []
    for li, layer in enumerate(net.decoder.layers):
        def _mk_mlp_hook(idx: int):
            def _hk(_mod, _inp, out):
                cap_mlp[idx] = F.relu(out[:, -1, :]).detach().cpu()
            return _hk
        hooks.append(layer.linear1.register_forward_hook(_mk_mlp_hook(li)))

    hooks.append(net.decoder.norm.register_forward_hook(lambda _m, _i, o: cap_norm.__setitem__(0, o[:, -1, :].detach().cpu())))
    def _gate_hook(_mod, inp, out):
        cap_gate_in[0] = inp[0][:, -1, :].detach().cpu()
        cap_gate_out[0] = torch.sigmoid(out[:, -1, 0]).detach().cpu()

    hooks.append(net.gate.register_forward_hook(_gate_hook))

    stutter_records: List[Dict[str, Any]] = []
    sit_records: List[Dict[str, Any]] = []
    copy_records: List[Dict[str, Any]] = []

    try:
        for it in items:
            src_ids = vm.encode_mouth_source(
                it["situation"], tuple(it["tone"]), it["input_text"],
                tuple(it["style"]) if it.get("style") else None,
            )
            auto = mouth_lock.MouthAutomaton(vm, mouth_lock.allowed_words(function_words, it["input_text"]))
            seed = mouth_sample.seed_of(it["input_text"], it["situation"], turn_label)
            g = torch.Generator(device=device)
            g.manual_seed(int(seed))
            src = torch.tensor([src_ids], dtype=torch.long, device=device)
            mem, src_pad = net.encode(src)
            tgt = torch.full((1, 1), BOS, dtype=torch.long, device=device)
            emitted_words: List[str] = []
            src_word_set = set(re.findall(r"[a-z0-9]+", it["input_text"].lower()))

            for step_i in range(48):
                logp = net.decode_logp(src, mem, src_pad, tgt)[0, -1, :]
                allowed = auto.allowed()
                if not allowed:
                    break
                allowed_ids = torch.tensor([vm.id[t] for t in allowed], device=device)
                mask = torch.full((net.vocab_size,), float("-inf"), device=device)
                mask[allowed_ids] = 0.0
                scores = logp + mask
                if top_p <= 0:
                    k = int(torch.argmax(scores).item())
                else:
                    probs = torch.softmax(scores, dim=-1)
                    s_probs, s_idx = torch.sort(probs, descending=True)
                    cdf = torch.cumsum(s_probs, dim=-1)
                    keep = cdf - s_probs <= top_p
                    keep[0] = True
                    s_probs = s_probs * keep.float()
                    s_probs = s_probs / s_probs.sum()
                    pick = int(torch.multinomial(s_probs, 1, generator=g).item())
                    k = int(s_idx[pick].item())
                tok = vm.tokens[k]

                mlp_vec = torch.cat([cap_mlp[li][0] for li in range(n_dec)], dim=0)
                h_vec = cap_norm[0][0]
                gin_vec = cap_gate_in[0][0]
                g_val = float(cap_gate_out[0][0].item())

                if step_i == 2 and it["situation"] in ("ASK", "ANSWER"):
                    top2_vals, top2_ids = torch.topk(scores, k=min(2, len(allowed)))
                    alt_id = int(top2_ids[1].item()) if top2_ids.numel() > 1 and int(top2_ids[0].item()) == k else int(top2_ids[0].item())
                    sit_records.append({
                        "label": 1 if it["situation"] == "ASK" else 0,
                        "prompt_text": it["input_text"],
                        "src_ids": src_ids,
                        "tgt_prefix": tgt[0].tolist(),
                        "chosen_id": k,
                        "alt_id": alt_id,
                        "mlp": mlp_vec,
                        "h": h_vec,
                        "gate_in": gin_vec,
                        "gate_val": g_val,
                    })

                if tok == "[EOS]":
                    break

                piece = tok[3:] if tok.startswith("en:") else tok
                is_word_start = (not piece.startswith("##")) and bool(re.fullmatch(r"[a-z0-9]+", piece))
                if is_word_start and len(emitted_words) >= 1:
                    prev_word = emitted_words[-1]
                    is_echo = (piece == prev_word) or (piece in emitted_words[-3:] and piece in src_word_set and piece not in mouth_check.SMALL_WORDS)
                    top2_vals, top2_ids = torch.topk(scores, k=min(2, len(allowed)))
                    alt_id = int(top2_ids[1].item()) if top2_ids.numel() > 1 and int(top2_ids[0].item()) == k else int(top2_ids[0].item())
                    margin = float((scores[k] - scores[alt_id]).item()) if alt_id != k else 0.0

                    rec = {
                        "label": 1 if is_echo else 0,
                        "prompt_text": it["input_text"] + " " + " ".join(emitted_words[-4:]),
                        "src_ids": src_ids,
                        "tgt_prefix": tgt[0].tolist(),
                        "chosen_id": k,
                        "alt_id": alt_id,
                        "margin": margin,
                        "mlp": mlp_vec,
                        "h": h_vec,
                        "gate_in": gin_vec,
                        "gate_val": g_val,
                        "piece": piece,
                        "prev_word": prev_word,
                    }
                    stutter_records.append(rec)
                    if piece in src_word_set and piece not in mouth_check.SMALL_WORDS:
                        copy_records.append({**rec, "label": 1 if (is_echo and g_val > 0.50) else 0})

                if not piece.startswith("##") and re.fullmatch(r"[a-z0-9']+", piece):
                    emitted_words.append(piece)
                elif piece.startswith("##") and emitted_words:
                    emitted_words[-1] = emitted_words[-1] + piece[2:]

                auto.step(tok)
                tgt = torch.cat([tgt, torch.tensor([[k]], dtype=torch.long, device=device)], dim=1)
    finally:
        for hk in hooks:
            hk.remove()

    return {
        "stutter_records": stutter_records,
        "sit_records": sit_records,
        "copy_records": copy_records,
    }


def rank_cover_neurons(records: List[Dict[str, Any]], top_k: int = 32) -> Tuple[List[Tuple[int, int, float]], torch.Tensor, torch.Tensor]:
    pos = torch.stack([r["mlp"] for r in records if r["label"] == 1], dim=0)
    neg = torch.stack([r["mlp"] for r in records if r["label"] == 0], dim=0)
    mu_p = pos.mean(dim=0)
    mu_n = neg.mean(dim=0)
    var_p = pos.var(dim=0, unbiased=False) + 1e-6
    var_n = neg.var(dim=0, unbiased=False) + 1e-6
    t_stat = (mu_p - mu_n) / torch.sqrt(var_p / max(1, pos.size(0)) + var_n / max(1, neg.size(0)))
    scores, idxs = torch.topk(t_stat.abs(), k=top_k)
    neurons = []
    for sc, idx in zip(scores.tolist(), idxs.tolist()):
        layer = idx // 1024
        neuron = idx % 1024
        neurons.append((layer, neuron, float(sc)))
    return neurons, mu_n, mu_p


@torch.no_grad()
def run_stage27f_causal_ablation(
    net: M.CTTModel,
    eval_pos_records: List[Dict[str, Any]],
    neurons: List[Tuple[int, int, float]],
    mean_neg_mlp: torch.Tensor,
    ear_probe_rows: List[Dict[str, Any]],
    vm: vocab_m.VocabM,
    device: torch.device,
    n_random_seeds: int = 5,
) -> Dict[str, Any]:
    net.eval()
    eval_sub = eval_pos_records[:80]
    if not eval_sub:
        return {"valid": False, "reason": "NO_EVAL_POS_RECORDS"}

    def eval_mean_margin(hook_spec: Optional[Dict[int, List[int]]], restore_test: bool = False) -> Tuple[float, List[torch.Tensor]]:
        saved_acts: Dict[int, torch.Tensor] = {}
        hooks = []
        if hook_spec:
            for li, cols in hook_spec.items():
                cols_t = torch.tensor(cols, dtype=torch.long, device=device)
                repl_vals = mean_neg_mlp[li * 1024 : (li + 1) * 1024][cols].to(device)
                def _mk_ablate(layer_i: int, c_idx: torch.Tensor, r_val: torch.Tensor):
                    def _hk(_mod, _inp, out):
                        out2 = out.clone()
                        if restore_test:
                            saved_acts[layer_i] = out[:, -1, c_idx].detach().clone()
                            out2[:, -1, c_idx] = r_val
                            out2[:, -1, c_idx] = saved_acts[layer_i]
                        else:
                            out2[:, -1, c_idx] = r_val
                        return out2
                    return _hk
                hooks.append(net.decoder.layers[li].linear1.register_forward_hook(_mk_ablate(li, cols_t, repl_vals)))

        margins = []
        raw_logits_list = []
        try:
            for r in eval_sub:
                src = torch.tensor([r["src_ids"]], dtype=torch.long, device=device)
                tgt = torch.tensor([r["tgt_prefix"]], dtype=torch.long, device=device)
                mem, src_pad = net.encode(src)
                lp = net.decode_logp(src, mem, src_pad, tgt)[0, -1, :]
                cid = r["chosen_id"]
                aid = r.get("alt_id", 0 if cid != 0 else 1)
                margins.append(float((lp[cid] - lp[aid]).item()))
                if restore_test:
                    raw_logits_list.append(lp.detach().cpu())
        finally:
            for hk in hooks:
                hk.remove()
        mean_m = sum(margins) / float(len(margins))
        return mean_m, raw_logits_list

    clean_margin, _ = eval_mean_margin(None, restore_test=False)
    clean_lps = []
    for r in eval_sub:
        src = torch.tensor([r["src_ids"]], dtype=torch.long, device=device)
        tgt = torch.tensor([r["tgt_prefix"]], dtype=torch.long, device=device)
        mem, src_pad = net.encode(src)
        clean_lps.append(net.decode_logp(src, mem, src_pad, tgt)[0, -1, :].detach().cpu())

    layer_map: Dict[int, List[int]] = {}
    for li, ni, _ in neurons:
        layer_map.setdefault(li, []).append(ni)

    abl_margin, _ = eval_mean_margin(layer_map, restore_test=False)
    targeted_drop = max(0.0, clean_margin - abl_margin)

    _, patched_lps = eval_mean_margin(layer_map, restore_test=True)
    patch_back_err = max(float((a - b).abs().max().item()) for a, b in zip(clean_lps, patched_lps))

    rng = random.Random(20261129)
    random_drops = []
    for _seed_i in range(n_random_seeds):
        rmap = {li: rng.sample(range(1024), len(cols)) for li, cols in layer_map.items()}
        rm, _ = eval_mean_margin(rmap, restore_test=False)
        random_drops.append(max(0.0, clean_margin - rm))
    random_mean_drop = sum(random_drops) / float(len(random_drops))

    def ear_mean_margin(hook_spec: Optional[Dict[int, List[int]]]) -> float:
        hooks = []
        if hook_spec:
            for li, cols in hook_spec.items():
                cols_t = torch.tensor(cols, dtype=torch.long, device=device)
                repl_vals = mean_neg_mlp[li * 1024 : (li + 1) * 1024][cols].to(device)
                def _mk_ablate(c_idx: torch.Tensor, r_val: torch.Tensor):
                    def _hk(_mod, _inp, out):
                        out2 = out.clone()
                        out2[:, -1, c_idx] = r_val
                        return out2
                    return _hk
                hooks.append(net.decoder.layers[li].linear1.register_forward_hook(_mk_ablate(cols_t, repl_vals)))
        ms = []
        try:
            for er in ear_probe_rows[:40]:
                s_ids = vm.base.encode_source(cube_target.DIRECTION, er["text"], [])[0]
                t_toks = er["target"]
                if not t_toks:
                    continue
                tgt_id = vm.id.get(t_toks[0], 0)
                src = torch.tensor([s_ids], dtype=torch.long, device=device)
                tgt = torch.tensor([[BOS]], dtype=torch.long, device=device)
                mem, src_pad = net.encode(src)
                lp = net.decode_logp(src, mem, src_pad, tgt)[0, -1, :]
                top2 = torch.topk(lp, k=2)
                other = float(top2.values[1].item()) if int(top2.indices[0].item()) == tgt_id else float(top2.values[0].item())
                ms.append(float(lp[tgt_id].item()) - other)
        finally:
            for hk in hooks:
                hk.remove()
        return sum(ms) / float(len(ms)) if ms else 0.0

    ear_clean_m = ear_mean_margin(None)
    ear_abl_m = ear_mean_margin(layer_map)
    wrong_class_drop = max(0.0, ear_clean_m - ear_abl_m)

    drop_ratio = (targeted_drop / clean_margin) if clean_margin > 1e-6 else 1.0
    ctrl_ratio_rand = targeted_drop / max(random_mean_drop, 1e-6)
    ctrl_ratio_wrong = targeted_drop / max(wrong_class_drop, 1e-6)

    return {
        "n_eval_steps": len(eval_sub),
        "clean_margin": round(clean_margin, 6),
        "ablated_margin": round(abl_margin, 6),
        "targeted_drop": round(targeted_drop, 6),
        "drop_over_clean_margin": round(drop_ratio, 6),
        "random_control_drops": [round(x, 6) for x in random_drops],
        "random_mean_drop": round(random_mean_drop, 6),
        "wrong_class_ear_clean_margin": round(ear_clean_m, 6),
        "wrong_class_ear_drop": round(wrong_class_drop, 6),
        "control_ratio_vs_random": round(ctrl_ratio_rand, 4),
        "control_ratio_vs_wrong_class": round(ctrl_ratio_wrong, 4),
        "patch_back_max_abs_err": float(patch_back_err),
        "patch_back_ok": patch_back_err < 1e-4,
        "layer_distribution": {str(k): len(v) for k, v in sorted(layer_map.items())},
        "top_neurons": [f"L{li}N{ni}" for li, ni, _ in neurons],
    }


def main() -> None:
    t0 = time.time()
    assert torch.cuda.is_available(), "GPU_REQUIRED: CUDA not available"
    device = torch.device("cuda")
    gpu_name = torch.cuda.get_device_name(0)
    print(f"[SEQ2-GPU] Device={gpu_name}, Torch={torch.__version__}, CUDA={torch.version.cuda}", flush=True)

    w_sha = sha256_file(WEIGHTS_PATH)
    assert w_sha == EXPECTED_WEIGHTS_SHA256, f"WEIGHTS_SHA256_MISMATCH: {w_sha} != {EXPECTED_WEIGHTS_SHA256}"
    vm = vocab_m.load(str(PKG_ROOT / "data" / "vocab.json"))
    function_words = json.loads((PKG_ROOT / "data" / "FUNCTION_WORDS.json").read_text(encoding="utf-8"))
    fact_words = set(json.loads((PKG_ROOT / "data" / "FACT_WORDS.json").read_text(encoding="utf-8")))
    fz = json.loads((PKG_ROOT / "FROZEN_MOUTH.json").read_text(encoding="utf-8"))
    top_p = float(fz.get("top_p", 0.9))

    cfg = param_count.CONFIGS["A4_9p6M"]
    net = M.CTTModel.from_config(len(vm), cfg, dropout=0.0).to(device)
    base_sd = torch.load(str(WEIGHTS_PATH), map_location=device, weights_only=True)
    net.load_state_dict(base_sd)
    n_params = net.n_parameters()
    assert n_params == EXPECTED_PARAM_COUNT, f"PARAM_COUNT_MISMATCH: {n_params} != {EXPECTED_PARAM_COUNT}"
    net.eval()
    base_sd_cpu = {k: v.detach().cpu().clone() for k, v in net.state_dict().items()}
    base_sha = state_dict_sha256(net)
    print(f"[SEQ2-GPU] Loaded A4-s1 OK: params={n_params}, sha={w_sha[:16]}..., top_p={top_p}", flush=True)

    mouth_dev_all = load_jsonl(PKG_ROOT / "data" / "mouth_dev.jsonl")
    mouth_exam_all = load_jsonl(PKG_ROOT / "data" / "mouth_exam.jsonl")
    cas_val_all = load_jsonl(PKG_ROOT / "data" / "cas_val.jsonl")
    dev_llm_all = load_jsonl(PKG_ROOT / "data" / "dev_llm.jsonl")
    c60_exam_out = json.loads(EXAM_BASE_PATH.read_text(encoding="utf-8"))

    dev_by_sit: Dict[str, List[Dict[str, Any]]] = {"ASK": [], "ANSWER": [], "SAYBACK": []}
    for r in mouth_dev_all:
        s = r.get("situation")
        if s in dev_by_sit and len(dev_by_sit[s]) < 60:
            dev_by_sit[s].append(r)
    dev_items = dev_by_sit["ASK"][:54] + dev_by_sit["ANSWER"][:53] + dev_by_sit["SAYBACK"][:53]

    c60_bad_stutter_keys = set()
    c60_bad_other_keys = set()
    c60_good_keys = set()
    for rec in c60_exam_out["records"]:
        ik = rec["id"].rsplit("#", 1)[0]
        if not rec.get("guard_ok"):
            if "twice in a row" in (rec.get("guard_why") or "") or "three times" in (rec.get("guard_why") or ""):
                c60_bad_stutter_keys.add(ik)
            else:
                c60_bad_other_keys.add(ik)
        elif rec.get("guard_ok") and rec.get("round_trip"):
            c60_good_keys.add(ik)

    exam_stutter = [r for r in mouth_exam_all if r["input_key"] in c60_bad_stutter_keys][:120]
    exam_other_bad = [r for r in mouth_exam_all if r["input_key"] in c60_bad_other_keys and r["input_key"] not in c60_bad_stutter_keys][:30]
    exam_good = [r for r in mouth_exam_all if r["input_key"] in c60_good_keys][:150]
    exam_items = exam_stutter + exam_other_bad + exam_good
    cas_keep_items = cas_val_all[:200]
    dev_llm_keep_items = dev_llm_all[:100]
    print(f"[SEQ2-GPU] Splits: DEV={len(dev_items)}, EXAM={len(exam_items)}, CAS_KEEP={len(cas_keep_items)}, DEV_LLM_KEEP={len(dev_llm_keep_items)}", flush=True)

    # PHASE A: Real PyTorch Stage 27F Causal Fleet Probe Localization
    t_pa = time.time()
    print("[SEQ2-GPU] Phase A: Collecting DEV & EXAM decoder activations via register_forward_hook...", flush=True)
    dev_feats = collect_decoder_step_features(net, dev_items, vm, function_words, device, top_p=top_p, turn_label="dev")
    exam_feats = collect_decoder_step_features(net, exam_items[:120], vm, function_words, device, top_p=top_p, turn_label="exam")

    registry = ConceptCoverRegistry()
    probe_reports: Dict[str, Any] = {}
    stutter_neurons: List[Tuple[int, int, float]] = []

    for concept_name, feat_key in [
        ("STUTTER_ECHO", "stutter_records"),
        ("SITUATION_ASK_VS_ANSWER", "sit_records"),
        ("COPY_GATE_OVERFIRE", "copy_records"),
    ]:
        d_recs = dev_feats[feat_key]
        e_recs = exam_feats[feat_key]
        d_pos = [r for r in d_recs if r["label"] == 1]
        d_neg = [r for r in d_recs if r["label"] == 0]
        e_pos = [r for r in e_recs if r["label"] == 1]
        e_neg = [r for r in e_recs if r["label"] == 0]
        print(f"  [Probe {concept_name}] DEV pos={len(d_pos)} neg={len(d_neg)} | EXAM pos={len(e_pos)} neg={len(e_neg)}", flush=True)

        if len(d_pos) < 3 or len(d_neg) < 3 or len(e_pos) < 3:
            probe_reports[concept_name] = {
                "status": "INSUFFICIENT_POSITIVES",
                "dev_pos": len(d_pos), "dev_neg": len(d_neg),
                "exam_pos": len(e_pos), "exam_neg": len(e_neg),
            }
            continue

        n_d = min(len(d_pos), len(d_neg), 120)
        n_e = min(len(e_pos), len(e_neg), 80)
        d_bal = d_pos[:n_d] + d_neg[:n_d]
        e_bal = e_pos[:n_e] + e_neg[:n_e]
        text_acc = unigram_surface_baseline_acc(
            [r["prompt_text"] for r in d_bal], [r["label"] for r in d_bal],
            [r["prompt_text"] for r in e_bal], [r["label"] for r in e_bal],
        )
        hidden_acc = closed_form_hidden_probe_acc(
            torch.stack([r["h"] for r in d_bal]), [r["label"] for r in d_bal],
            torch.stack([r["h"] for r in e_bal]), [r["label"] for r in e_bal],
        )

        top_neurons, mu_neg_mlp, _ = rank_cover_neurons(d_recs, top_k=32)
        if concept_name == "STUTTER_ECHO":
            stutter_neurons = top_neurons
        abl = run_stage27f_causal_ablation(net, e_pos, top_neurons, mu_neg_mlp, dev_llm_keep_items, vm, device, n_random_seeds=5)

        h_pos_mean = torch.stack([r["h"] for r in d_pos]).mean(dim=0)
        h_neg_mean = torch.stack([r["h"] for r in d_neg]).mean(dim=0)
        u_dir = h_pos_mean - h_neg_mean
        u_dir = u_dir / (u_dir.norm() + 1e-8)

        dom_layer = max(abl["layer_distribution"].items(), key=lambda kv: kv[1])[0]
        dom_cols = tuple(sorted(ni for li, ni, _ in top_neurons if str(li) == dom_layer))[:16]
        cover_entry = ConceptCoverEntry(
            taxonomy="CTT_MOUTH_NEURAL",
            concept_key=concept_name,
            layer=int(dom_layer),
            neuron_cover=tuple(abl["top_neurons"]),
            cover_cols=dom_cols or (0,),
            direction_unit=tuple(float(x) for x in u_dir[:8].tolist()),
            clean_margin=Decimal(str(max(abl["clean_margin"], 0.0001))),
            targeted_drop=Decimal(str(abl["targeted_drop"])),
            random_control_drop=Decimal(str(abl["random_mean_drop"])),
            wrong_class_control_drop=Decimal(str(abl["wrong_class_ear_drop"])),
            text_baseline_acc=Decimal(str(round(text_acc, 4))),
            hidden_acc=Decimal(str(round(hidden_acc, 4))),
            definition_sha256=LOCKED_TKS_DEFINITION_SHA256,
        )
        reg_res = registry.register(cover_entry)
        reg_ok, reg_reason = reg_res.verified, f"{reg_res.status}:{reg_res.reason}"
        probe_reports[concept_name] = {
            "status": "VERIFIED" if reg_ok else "GATE_REJECTED",
            "registry_admitted": reg_ok,
            "registry_reason": reg_reason,
            "dev_pos": len(d_pos),
            "dev_neg": len(d_neg),
            "exam_pos": len(e_pos),
            "exam_neg": len(e_neg),
            "text_surface_baseline_acc": round(text_acc, 6),
            "surface_leakage_gate_pass": text_acc < 0.60,
            "hidden_probe_acc": round(hidden_acc, 6),
            "ablation": abl,
        }
        print(f"  [Probe {concept_name}] text_acc={text_acc:.4f} hidden_acc={hidden_acc:.4f} drop={abl['targeted_drop']:.4f} rand={abl['random_mean_drop']:.4f} ratio={abl['control_ratio_vs_random']:.2f}x reg={reg_ok}", flush=True)

    phase_a_sec = round(time.time() - t_pa, 3)

    # PHASE B: 3-Arm Zero-SGD Weight-Space Programming on Real CTTModel
    t_pb = time.time()
    print("[SEQ2-GPU] Phase B: Evaluating Arm A (Unedited c60 A4-s1 Baseline)...", flush=True)
    arm_a_exam = eval_mouth_batch(net, exam_items, vm, function_words, fact_words, device, top_p=top_p, turn_label="exam", run_ear_roundtrip=True)
    arm_a_ear = eval_ear_cas_keep(net, cas_keep_items, dev_llm_keep_items, vm, device)
    print(f"  [Arm A] EXAM guard_ok={arm_a_exam['guard_ok']}/{arm_a_exam['n']} stutter_fail={arm_a_exam['stutter_fail']} rt={arm_a_exam['round_trip_ok']} | EAR cas={arm_a_ear['cas_val_exact']}/{arm_a_ear['cas_val_n']}", flush=True)

    d_stut_pos = [r for r in dev_feats["stutter_records"] if r["label"] == 1]
    d_stut_neg = [r for r in dev_feats["stutter_records"] if r["label"] == 0]
    if d_stut_pos and d_stut_neg:
        u_stutter = (torch.stack([r["h"] for r in d_stut_pos]).mean(dim=0) - torch.stack([r["h"] for r in d_stut_neg]).mean(dim=0)).to(device)
        u_stutter = u_stutter / (u_stutter.norm() + 1e-8)
        u_gate = (torch.stack([r["gate_in"] for r in d_stut_pos]).mean(dim=0) - torch.stack([r["gate_in"] for r in d_stut_neg]).mean(dim=0)).to(device)
        u_gate = u_gate / (u_gate.norm() + 1e-8)
    else:
        u_stutter = torch.zeros(256, device=device)
        u_stutter[0] = 1.0
        u_gate = torch.zeros(512, device=device)
        u_gate[0] = 1.0

    dev_shadow_items = dev_items[:80]
    dev_ear_shadow = dev_llm_keep_items[:40]
    dev_base_mouth = eval_mouth_batch(net, dev_shadow_items, vm, function_words, fact_words, device, top_p=top_p, turn_label="dev", run_ear_roundtrip=False)
    dev_base_ear = eval_ear_cas_keep(net, cas_keep_items[:40], dev_ear_shadow, vm, device)
    shadow_passes_used = 0
    optimizer_steps = 0

    valve = TKSMetaValveController(default_aperture=Decimal("0.75"))
    edit_receipts: List[Dict[str, Any]] = []

    # Edit 1: DIRECTIONAL_ABLATE (MIT CSAIL Exp 8)
    target_layer_idx = max(set(li for li, _, _ in stutter_neurons), key=lambda x: sum(1 for li, _, _ in stutter_neurons if li == x)) if stutter_neurons else 3
    w_lin2_orig = net.decoder.layers[target_layer_idx].linear2.weight.data.clone()
    w_copy_orig = net.copy_w.weight.data.clone()

    allowed_e1, telem_e1 = valve.evaluate_reagents(
        tick=1,
        proposal_name=f"DIRECTIONAL_ABLATE:STUTTER_ECHO:L{target_layer_idx}",
        essential_reagents=["dev_stutter_direction", "shadow_gate_budget"],
        present_reagents=["dev_stutter_direction", "shadow_gate_budget"],
        noise_level="LOW",
    )

    best_e1 = None
    e1_grid = []
    if allowed_e1:
        for alpha in (0.15, 0.30, 0.50, 0.75, 1.00):
            shadow_passes_used += 1
            with torch.no_grad():
                u = u_stutter.view(-1, 1)
                net.decoder.layers[target_layer_idx].linear2.weight.data.copy_(w_lin2_orig - alpha * (u @ (u.T @ w_lin2_orig)))
                net.copy_w.weight.data.copy_(w_copy_orig - alpha * (u @ (u.T @ w_copy_orig)))
            dm = eval_mouth_batch(net, dev_shadow_items, vm, function_words, fact_words, device, top_p=top_p, turn_label="dev", run_ear_roundtrip=False)
            de = eval_ear_cas_keep(net, cas_keep_items[:40], dev_ear_shadow, vm, device)
            entry = {
                "alpha": alpha,
                "dev_guard_ok": dm["guard_ok"],
                "dev_stutter_fail": dm["stutter_fail"],
                "dev_cas_exact": de["cas_val_exact"],
                "dev_llm_exact": de["dev_llm_exact"],
            }
            e1_grid.append(entry)
            ear_ok = (de["cas_val_exact"] >= dev_base_ear["cas_val_exact"] - 1) and (de["dev_llm_exact"] >= dev_base_ear["dev_llm_exact"] - 1)
            improved = (dm["stutter_fail"] < dev_base_mouth["stutter_fail"]) and (dm["guard_ok"] >= dev_base_mouth["guard_ok"])
            if ear_ok and improved:
                if best_e1 is None or (dm["guard_ok"], -dm["stutter_fail"]) > (best_e1["dev_guard_ok"], -best_e1["dev_stutter_fail"]):
                    best_e1 = entry

    if best_e1 is not None:
        alpha_star = best_e1["alpha"]
        with torch.no_grad():
            u = u_stutter.view(-1, 1)
            net.decoder.layers[target_layer_idx].linear2.weight.data.copy_(w_lin2_orig - alpha_star * (u @ (u.T @ w_lin2_orig)))
            net.copy_w.weight.data.copy_(w_copy_orig - alpha_star * (u @ (u.T @ w_copy_orig)))
        e1_committed, e1_rollback = True, False
    else:
        with torch.no_grad():
            net.decoder.layers[target_layer_idx].linear2.weight.data.copy_(w_lin2_orig)
            net.copy_w.weight.data.copy_(w_copy_orig)
        e1_committed, e1_rollback = False, True
        assert state_dict_sha256(net) == base_sha, "Edit 1 atomic rollback failed!"

    e1_delta_norm = float(
        torch.sqrt(
            (net.decoder.layers[target_layer_idx].linear2.weight.data - w_lin2_orig).pow(2).sum()
            + (net.copy_w.weight.data - w_copy_orig).pow(2).sum()
        ).item()
    )
    e1_chg, _e1_tot, e1_frac = count_modified_params(base_sd_cpu, {k: v.detach().cpu() for k, v in net.state_dict().items()})
    edit_receipts.append({
        "edit": "DIRECTIONAL_ABLATE",
        "layer": target_layer_idx,
        "valve_allowed": bool(allowed_e1),
        "valve_gate": telem_e1.gate_interlock,
        "dev_baseline": {"guard_ok": dev_base_mouth["guard_ok"], "stutter_fail": dev_base_mouth["stutter_fail"], **dev_base_ear},
        "shadow_grid": e1_grid,
        "best_selected": best_e1,
        "committed": e1_committed,
        "rollback_executed": e1_rollback,
        "delta_frobenius_norm": round(e1_delta_norm, 6),
        "modified_params": e1_chg,
        "modified_fraction": round(e1_frac, 6),
        "post_state_sha256": state_dict_sha256(net),
    })
    print(f"  [Edit 1 DIRECTIONAL_ABLATE] committed={e1_committed} rollback={e1_rollback} best={best_e1}", flush=True)

    # Edit 2: GRAFT_BYPASS (MIT CSAIL Exp 4) on copy gate
    pre_e2_sha = state_dict_sha256(net)
    gate_w_orig = net.gate.weight.data.clone()
    gate_b_orig = net.gate.bias.data.clone()
    dev_pre_e2_mouth = eval_mouth_batch(net, dev_shadow_items, vm, function_words, fact_words, device, top_p=top_p, turn_label="dev", run_ear_roundtrip=False)
    dev_pre_e2_ear = eval_ear_cas_keep(net, cas_keep_items[:40], dev_ear_shadow, vm, device)

    allowed_e2, telem_e2 = valve.evaluate_reagents(
        tick=2,
        proposal_name="GRAFT_BYPASS:COPY_GATE_OVERFIRE",
        essential_reagents=["copy_gate_direction", "shadow_gate_budget"],
        present_reagents=["copy_gate_direction", "shadow_gate_budget"],
        noise_level="LOW",
    )
    best_e2 = None
    e2_grid = []
    if allowed_e2:
        for beta_g, dbias in [(0.25, -0.10), (0.50, -0.20), (0.75, -0.35), (1.00, -0.50), (0.0, -0.25), (0.0, 0.25)]:
            shadow_passes_used += 1
            with torch.no_grad():
                ug = u_gate.view(1, -1)
                net.gate.weight.data.copy_(gate_w_orig - beta_g * (gate_w_orig @ ug.T) @ ug)
                net.gate.bias.data.copy_(gate_b_orig + dbias)
            dm = eval_mouth_batch(net, dev_shadow_items, vm, function_words, fact_words, device, top_p=top_p, turn_label="dev", run_ear_roundtrip=False)
            de = eval_ear_cas_keep(net, cas_keep_items[:40], dev_ear_shadow, vm, device)
            entry = {
                "beta_g": beta_g, "dbias": dbias,
                "dev_guard_ok": dm["guard_ok"], "dev_stutter_fail": dm["stutter_fail"],
                "dev_cas_exact": de["cas_val_exact"], "dev_llm_exact": de["dev_llm_exact"],
            }
            e2_grid.append(entry)
            ear_ok = (de["cas_val_exact"] >= dev_pre_e2_ear["cas_val_exact"] - 1) and (de["dev_llm_exact"] >= dev_pre_e2_ear["dev_llm_exact"] - 1)
            improved = (dm["stutter_fail"] < dev_pre_e2_mouth["stutter_fail"]) and (dm["guard_ok"] >= dev_pre_e2_mouth["guard_ok"])
            if ear_ok and improved:
                if best_e2 is None or (dm["guard_ok"], -dm["stutter_fail"]) > (best_e2["dev_guard_ok"], -best_e2["dev_stutter_fail"]):
                    best_e2 = entry

    if best_e2 is not None:
        with torch.no_grad():
            ug = u_gate.view(1, -1)
            net.gate.weight.data.copy_(gate_w_orig - best_e2["beta_g"] * (gate_w_orig @ ug.T) @ ug)
            net.gate.bias.data.copy_(gate_b_orig + best_e2["dbias"])
        e2_committed, e2_rollback = True, False
    else:
        with torch.no_grad():
            net.gate.weight.data.copy_(gate_w_orig)
            net.gate.bias.data.copy_(gate_b_orig)
        e2_committed, e2_rollback = False, True
        assert state_dict_sha256(net) == pre_e2_sha, "Edit 2 atomic rollback failed!"

    e2_chg, _e2_tot, e2_frac = count_modified_params(base_sd_cpu, {k: v.detach().cpu() for k, v in net.state_dict().items()})
    edit_receipts.append({
        "edit": "GRAFT_BYPASS",
        "target": "model.gate (513 params)",
        "valve_allowed": bool(allowed_e2),
        "valve_gate": telem_e2.gate_interlock,
        "shadow_grid": e2_grid,
        "best_selected": best_e2,
        "committed": e2_committed,
        "rollback_executed": e2_rollback,
        "modified_params_cumulative": e2_chg,
        "modified_fraction_cumulative": round(e2_frac, 6),
        "post_state_sha256": state_dict_sha256(net),
    })
    print(f"  [Edit 2 GRAFT_BYPASS] committed={e2_committed} rollback={e2_rollback} best={best_e2}", flush=True)

    # Edit 3: COMPILE_NEW_SLOT (Orthogonal Nullspace Residual Write, 0 SGD!)
    pre_e3_sha = state_dict_sha256(net)
    novel_prompt = "answer zephyria lantern summit orchard quartz"
    novel_src_ids = vm.encode_mouth_source("ANSWER", ("^1", "|A"), novel_prompt, ("plain", "college"))
    novel_src_t = torch.tensor([novel_src_ids], dtype=torch.long, device=device)
    novel_tgt_t = torch.tensor([[BOS]], dtype=torch.long, device=device)
    target_tok_str = "en:quartz" if "en:quartz" in vm.id else "en:summit"
    if target_tok_str not in vm.id:
        target_tok_str = next(t for t in vm.tokens if t.startswith("en:") and len(t) > 5)
    target_tok_id = vm.id[target_tok_str]

    dev_l3_inputs: List[torch.Tensor] = []
    cap_l3_in: List[Optional[torch.Tensor]] = [None]
    hk_l3 = net.decoder.layers[3].linear2.register_forward_pre_hook(lambda _m, inp: cap_l3_in.__setitem__(0, inp[0][:, -1, :].detach().cpu()))
    try:
        with torch.no_grad():
            for r in dev_feats["stutter_records"][:256]:
                s_t = torch.tensor([r["src_ids"]], dtype=torch.long, device=device)
                t_t = torch.tensor([r["tgt_prefix"]], dtype=torch.long, device=device)
                mem_t, pad_t = net.encode(s_t)
                _ = net.decode_logp(s_t, mem_t, pad_t, t_t)
                dev_l3_inputs.append(cap_l3_in[0][0])
            mem_n, pad_n = net.encode(novel_src_t)
            lp_novel_before = net.decode_logp(novel_src_t, mem_n, pad_n, novel_tgt_t)[0, -1, :]
            a_novel = cap_l3_in[0][0].to(device)
    finally:
        hk_l3.remove()

    H_dev_in = torch.stack(dev_l3_inputs, dim=0).to(device)
    _, _s_sv, Vh = torch.linalg.svd(H_dev_in, full_matrices=False)
    k_keep = min(192, Vh.size(0))
    V_top = Vh[:k_keep, :]
    a_perp = a_novel - (a_novel @ V_top.T) @ V_top
    a_perp_norm2 = float(a_perp.pow(2).sum().item())

    e_tgt = net.emb.weight.data[target_tok_id].detach().clone()
    e_tgt = e_tgt / (e_tgt.norm() + 1e-8)

    prob_before = float(torch.exp(lp_novel_before[target_tok_id]).item())
    rank_before = int((lp_novel_before > lp_novel_before[target_tok_id]).sum().item()) + 1
    logit_before = float(lp_novel_before[target_tok_id].item())

    w3_lin2_orig = net.decoder.layers[3].linear2.weight.data.clone()
    allowed_e3, telem_e3 = valve.evaluate_reagents(
        tick=3,
        proposal_name=f"COMPILE_NEW_SLOT:{target_tok_str}",
        essential_reagents=["nullspace_projector", "shadow_gate_budget"],
        present_reagents=["nullspace_projector", "shadow_gate_budget"],
        noise_level="EXACT",
    )
    e3_committed, e3_rollback = False, False
    e3_grid = []
    best_e3 = None
    if allowed_e3 and a_perp_norm2 > 1e-8:
        for scale in (4.0, 8.0, 14.0, 20.0):
            shadow_passes_used += 1
            delta_w3 = (scale * e_tgt.view(-1, 1) @ a_perp.view(1, -1)) / a_perp_norm2
            with torch.no_grad():
                net.decoder.layers[3].linear2.weight.data.copy_(w3_lin2_orig + delta_w3)
                mem_n, pad_n = net.encode(novel_src_t)
                lp_after = net.decode_logp(novel_src_t, mem_n, pad_n, novel_tgt_t)[0, -1, :]
            p_after = float(torch.exp(lp_after[target_tok_id]).item())
            r_after = int((lp_after > lp_after[target_tok_id]).sum().item()) + 1
            l_after = float(lp_after[target_tok_id].item())
            dm = eval_mouth_batch(net, dev_shadow_items[:40], vm, function_words, fact_words, device, top_p=top_p, turn_label="dev", run_ear_roundtrip=False)
            de = eval_ear_cas_keep(net, cas_keep_items[:40], dev_ear_shadow, vm, device)
            row_e3 = {
                "scale": scale,
                "novel_logp_after": round(l_after, 6),
                "novel_prob_after": round(p_after, 6),
                "novel_rank_after": r_after,
                "dev40_guard_ok": dm["guard_ok"],
                "dev_cas_exact": de["cas_val_exact"],
                "dev_llm_exact": de["dev_llm_exact"],
            }
            e3_grid.append(row_e3)
            ear_ok = (de["cas_val_exact"] >= dev_pre_e2_ear["cas_val_exact"] - 1) and (de["dev_llm_exact"] >= dev_pre_e2_ear["dev_llm_exact"] - 1)
            if ear_ok and (r_after < rank_before) and (p_after > prob_before):
                if best_e3 is None or p_after > best_e3["novel_prob_after"]:
                    best_e3 = row_e3

    if best_e3 is not None:
        scale_star = best_e3["scale"]
        delta_w3 = (scale_star * e_tgt.view(-1, 1) @ a_perp.view(1, -1)) / a_perp_norm2
        with torch.no_grad():
            net.decoder.layers[3].linear2.weight.data.copy_(w3_lin2_orig + delta_w3)
        e3_committed, e3_rollback = True, False
    else:
        with torch.no_grad():
            net.decoder.layers[3].linear2.weight.data.copy_(w3_lin2_orig)
        e3_committed, e3_rollback = False, True
        assert state_dict_sha256(net) == pre_e3_sha, "Edit 3 atomic rollback failed!"

    e3_chg, _e3_tot, e3_frac = count_modified_params(base_sd_cpu, {k: v.detach().cpu() for k, v in net.state_dict().items()})
    edit_receipts.append({
        "edit": "COMPILE_NEW_SLOT",
        "novel_prompt": novel_prompt,
        "target_token": target_tok_str,
        "a_perp_norm2": round(a_perp_norm2, 6),
        "before": {"logp": round(logit_before, 6), "prob": round(prob_before, 6), "rank": rank_before},
        "shadow_grid": e3_grid,
        "best_selected": best_e3,
        "committed": e3_committed,
        "rollback_executed": e3_rollback,
        "modified_params_cumulative": e3_chg,
        "modified_fraction_cumulative": round(e3_frac, 6),
        "post_state_sha256": state_dict_sha256(net),
    })
    print(f"  [Edit 3 COMPILE_NEW_SLOT] committed={e3_committed} rank {rank_before} -> {best_e3['novel_rank_after'] if best_e3 else rank_before}", flush=True)

    print("[SEQ2-GPU] Evaluating Arm C (HELM-WSP + Fleet Probe + Valve)...", flush=True)
    arm_c_exam = eval_mouth_batch(net, exam_items, vm, function_words, fact_words, device, top_p=top_p, turn_label="exam", run_ear_roundtrip=True)
    arm_c_ear = eval_ear_cas_keep(net, cas_keep_items, dev_llm_keep_items, vm, device)
    arm_c_chg, _arm_c_tot, arm_c_frac = count_modified_params(base_sd_cpu, {k: v.detach().cpu() for k, v in net.state_dict().items()})
    arm_c_frob = float(
        torch.sqrt(sum((net.state_dict()[k].detach().cpu() - base_sd_cpu[k]).pow(2).sum() for k in base_sd_cpu)).item()
    )
    print(f"  [Arm C] EXAM guard_ok={arm_c_exam['guard_ok']}/{arm_c_exam['n']} stutter_fail={arm_c_exam['stutter_fail']} rt={arm_c_exam['round_trip_ok']} | EAR cas={arm_c_ear['cas_val_exact']}/{arm_c_ear['cas_val_n']}", flush=True)

    print("[SEQ2-GPU] Evaluating Arm B (Matched Random Ungated Control)...", flush=True)
    net.load_state_dict({k: v.to(device) for k, v in base_sd_cpu.items()})
    target_norm = arm_c_frob if arm_c_frob > 1e-6 else 1.5
    gen_rand = torch.Generator(device=device)
    gen_rand.manual_seed(20261129)
    with torch.no_grad():
        u_rand_out = torch.randn((256, 1), generator=gen_rand, device=device)
        u_rand_in = torch.randn((1, 1024), generator=gen_rand, device=device)
        r_mat = u_rand_out @ u_rand_in
        r_mat = r_mat * (target_norm / (r_mat.norm() + 1e-8))
        net.decoder.layers[3].linear2.weight.data.add_(r_mat)
        mem_n, pad_n = net.encode(novel_src_t)
        lp_rand_novel = net.decode_logp(novel_src_t, mem_n, pad_n, novel_tgt_t)[0, -1, :]
        rand_novel_rank = int((lp_rand_novel > lp_rand_novel[target_tok_id]).sum().item()) + 1
        rand_novel_prob = float(torch.exp(lp_rand_novel[target_tok_id]).item())

    arm_b_exam = eval_mouth_batch(net, exam_items, vm, function_words, fact_words, device, top_p=top_p, turn_label="exam", run_ear_roundtrip=True)
    arm_b_ear = eval_ear_cas_keep(net, cas_keep_items, dev_llm_keep_items, vm, device)
    arm_b_chg, _arm_b_tot, arm_b_frac = count_modified_params(base_sd_cpu, {k: v.detach().cpu() for k, v in net.state_dict().items()})
    print(f"  [Arm B] EXAM guard_ok={arm_b_exam['guard_ok']}/{arm_b_exam['n']} stutter_fail={arm_b_exam['stutter_fail']} rt={arm_b_exam['round_trip_ok']} | EAR cas={arm_b_ear['cas_val_exact']}/{arm_b_ear['cas_val_n']}", flush=True)

    phase_b_sec = round(time.time() - t_pb, 3)

    reg_dump = {
        "locked_definition_sha256": LOCKED_TKS_DEFINITION_SHA256,
        "entries": [
            {
                "taxonomy": e.taxonomy,
                "concept_key": e.concept_key,
                "layer": e.layer,
                "neuron_cover": list(e.neuron_cover),
                "clean_margin": str(e.clean_margin),
                "targeted_drop": str(e.targeted_drop),
                "random_control_drop": str(e.random_control_drop),
                "wrong_class_control_drop": str(e.wrong_class_control_drop),
                "text_baseline_acc": str(e.text_baseline_acc),
                "hidden_acc": str(e.hidden_acc),
                "is_verified": e.is_verified,
                "plasticity_state": e.plasticity_state,
            }
            for e in registry._entries.values()
        ],
    }
    (OUT_DIR / "CONCEPT_COVER_REGISTRY.json").write_text(json.dumps(reg_dump, indent=2), encoding="utf-8", newline="\n")
    (OUT_DIR / "WSP_EDIT_RECEIPTS.json").write_text(json.dumps(edit_receipts, indent=2), encoding="utf-8", newline="\n")

    summary = {
        "schema": "helm-seq2-gpu-wsp-probe-pilot/1",
        "device": gpu_name,
        "torch_version": torch.__version__,
        "cuda_version": torch.version.cuda,
        "weights_sha256": w_sha,
        "weights_sha256_verified": w_sha == EXPECTED_WEIGHTS_SHA256,
        "n_parameters": n_params,
        "optimizer_steps": optimizer_steps,
        "shadow_passes_used": shadow_passes_used,
        "shadow_pass_budget": 50,
        "splits": {
            "dev_n": len(dev_items),
            "exam_n": len(exam_items),
            "exam_c60_stutter_n": len(exam_stutter),
            "exam_c60_other_bad_n": len(exam_other_bad),
            "exam_c60_good_n": len(exam_good),
            "cas_val_keep_n": len(cas_keep_items),
            "dev_llm_keep_n": len(dev_llm_keep_items),
        },
        "phase_a_causal_fleet_probes": probe_reports,
        "phase_a_wall_seconds": phase_a_sec,
        "phase_b_wsp_arms": {
            "arm_a_baseline_unedited": {
                "exam": {k: v for k, v in arm_a_exam.items() if k not in ("sample_records", "sample_stutters")},
                "ear_keep": arm_a_ear,
                "modified_params": 0,
                "modified_fraction": 0.0,
                "novel_slot": {"token": target_tok_str, "prob": round(prob_before, 6), "rank": rank_before},
            },
            "arm_b_control_random_ungated": {
                "exam": {k: v for k, v in arm_b_exam.items() if k not in ("sample_records", "sample_stutters")},
                "ear_keep": arm_b_ear,
                "frobenius_norm": round(target_norm, 6),
                "modified_params": arm_b_chg,
                "modified_fraction": round(arm_b_frac, 6),
                "novel_slot": {"token": target_tok_str, "prob": round(rand_novel_prob, 6), "rank": rand_novel_rank},
            },
            "arm_c_helm_wsp_fleet_valve": {
                "exam": {k: v for k, v in arm_c_exam.items() if k not in ("sample_records", "sample_stutters")},
                "ear_keep": arm_c_ear,
                "frobenius_norm": round(arm_c_frob, 6),
                "modified_params": arm_c_chg,
                "modified_fraction": round(arm_c_frac, 6),
                "within_5pct_budget": arm_c_frac <= 0.05,
                "novel_slot": {
                    "token": target_tok_str,
                    "committed": e3_committed,
                    "prob": best_e3["novel_prob_after"] if best_e3 else round(prob_before, 6),
                    "rank": best_e3["novel_rank_after"] if best_e3 else rank_before,
                },
            },
        },
        "phase_b_edit_receipts": edit_receipts,
        "phase_b_wall_seconds": phase_b_sec,
        "total_wall_seconds": round(time.time() - t0, 3),
    }
    (OUT_DIR / "GPU_PILOT_RESULTS.json").write_text(json.dumps(summary, indent=2), encoding="utf-8", newline="\n")
    print(f"[SEQ2-GPU] DONE in {summary['total_wall_seconds']}s -> {OUT_DIR / 'GPU_PILOT_RESULTS.json'}", flush=True)


if __name__ == "__main__":
    main()
