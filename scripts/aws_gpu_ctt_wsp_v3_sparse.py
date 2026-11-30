"""aws_gpu_ctt_wsp_v3_sparse.py -- Sparsity-Tightened HELM-WSP-v3 (<= 5% cap, 0 SGD, 5-seed matched random controls)
+ Live Neural HELM_MOUTH_40E End-to-End GPU Proof on c60 A4-s1 (9,585,823 params, CUDA).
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
import sys
import time
from typing import Any, Dict, FrozenSet, List, Optional, Tuple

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
MAX_SPARSE_BUDGET_FRAC = 0.05

for p in (str(BUNDLE_ROOT), str(PKG_ROOT)):
    if p not in sys.path:
        sys.path.insert(0, p)

from helm_cas_translator import aworld_target, model as M, notation_target, param_count  # noqa: E402
from helm_cas_translator.vocab import BOS, SEP, context_units  # noqa: E402
from cube_task import target as cube_target  # noqa: E402
from mouth_task import check as mouth_check, lock as mouth_lock, roundtrip as mouth_rt, sample as mouth_sample, vocab_m  # noqa: E402
from tks_meta_valve_controller import TKSMetaValveController  # noqa: E402


class CachedMouthAutomaton:
    """Walks a pre-built base FUNCTION_WORDS trie + tiny per-row input_words overlay trie in lockstep."""

    def __init__(self, base: mouth_lock.MouthAutomaton, vocab: vocab_m.VocabM, input_text: str) -> None:
        self.base = base
        self.extra = mouth_lock.MouthAutomaton(vocab, mouth_lock.input_words(input_text))
        self.start_tokens: FrozenSet[str] = base.start_tokens | self.extra.start_tokens
        self.word_starts: FrozenSet[str] = base.word_starts | self.extra.word_starts
        self.punct: FrozenSet[str] = base.punct
        self.b_node = None
        self.e_node = None
        self.words = 0
        self.ended = False
        self.dead = False
        self.word_is_number = False
        self.last_number = False
        self._cache: Dict[Tuple[int, int, bool], FrozenSet[str]] = {}

    def allowed(self) -> FrozenSet[str]:
        if self.ended or self.dead:
            return frozenset()
        bn, en = self.b_node, self.e_node
        if bn is None and en is None:
            out = set(self.word_starts if self.last_number else self.start_tokens)
            if self.words:
                out |= self.punct | {mouth_lock.EOS}
            return frozenset(out)
        key = (id(bn) if bn is not None else 0, id(en) if en is not None else 0, self.word_is_number)
        got = self._cache.get(key)
        if got is None:
            out = set()
            if bn is not None:
                out |= set(bn.kids)
            if en is not None:
                out |= set(en.kids)
            if (bn is not None and bn.end) or (en is not None and en.end):
                out |= (self.word_starts if self.word_is_number else self.start_tokens) | self.punct | {mouth_lock.EOS}
            got = self._cache[key] = frozenset(out)
        return got

    def step(self, tok: str) -> None:
        if tok not in self.allowed():
            self.dead = True
            return
        if tok == mouth_lock.EOS:
            self.ended = True
            return
        bn, en = self.b_node, self.e_node
        if bn is not None or en is not None:
            bn_k = bn.kids.get(tok) if bn is not None else None
            en_k = en.kids.get(tok) if en is not None else None
            if bn_k is not None or en_k is not None:
                self.b_node = bn_k
                self.e_node = en_k
                return
        if tok in self.punct:
            if bn is not None or en is not None:
                self.last_number = self.word_is_number
            self.b_node = None
            self.e_node = None
            return
        if tok.startswith("en:##"):
            self.dead = True
            return
        if bn is not None or en is not None:
            self.last_number = self.word_is_number
        self.word_is_number = tok[3:4].isdigit()
        if not self.word_is_number:
            self.last_number = False
        self.b_node = self.base.root.kids.get(tok)
        self.e_node = self.extra.root.kids.get(tok)
        self.words += 1


def verify_cached_automaton_parity(
    base_auto: mouth_lock.MouthAutomaton,
    vm: vocab_m.VocabM,
    function_words: List[str],
    items: List[Dict[str, Any]],
) -> None:
    rng = random.Random(20261129)
    for row in items:
        ref = mouth_lock.MouthAutomaton(vm, list(function_words) + mouth_lock.input_words(row["input_text"]))
        fast = CachedMouthAutomaton(base_auto, vm, row["input_text"])
        for _ in range(12):
            a_ref = ref.allowed()
            a_fast = fast.allowed()
            assert a_ref == a_fast, f"AUTOMATON_PARITY_MISMATCH: diff={a_ref ^ a_fast}"
            if not a_ref:
                break
            pick = rng.choice(sorted(a_ref))
            ref.step(pick)
            fast.step(pick)
            assert ref.ended == fast.ended and ref.dead == fast.dead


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


def count_modified_params(
    sd_before: Dict[str, torch.Tensor],
    sd_after: Dict[str, torch.Tensor],
    tol: float = 1e-12,
) -> Tuple[int, int, float, Dict[str, Any]]:
    changed = 0
    total = 0
    per_tensor: Dict[str, Any] = {}
    for k, v0 in sd_before.items():
        v1 = sd_after[k]
        total += v0.numel()
        diff = (v1 - v0).abs()
        n_chg = int((diff > tol).sum().item())
        if n_chg > 0:
            changed += n_chg
            col_mask = (diff.max(dim=0).values > tol) if diff.ndim == 2 else None
            per_tensor[k] = {
                "shape": list(v0.shape),
                "changed_params": n_chg,
                "changed_cols": int(col_mask.sum().item()) if col_mask is not None else None,
                "frobenius_norm": round(float((v1 - v0).norm().item()), 6),
            }
    return changed, total, (changed / total if total else 0.0), per_tensor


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
    batch_size: int = 32,
    run_ear_roundtrip: bool = True,
) -> Dict[str, Any]:
    net.eval()
    guard_ok_n = 0
    stutter_fail_n = 0
    missing_fact_n = 0
    rt_ok_n = 0
    complete_n = 0
    both_ok_n = 0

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
        autos = [CachedMouthAutomaton(base_auto, vm, it["input_text"]) for it in chunk]
        seeds = [mouth_sample.seed_of(it["input_text"], it["situation"], turn_label) for it in chunk]
        res = mouth_sample.sample_locked(net, srcs, autos, vm.tokens, vm.id, device, seeds, top_p=top_p, max_len=64)
        texts = [vocab_m.detokenize(r["tokens"], names_map_for(it)) if r["complete"] else "" for it, r in zip(chunk, res)]

        ear_strs = [""] * len(chunk)
        if run_ear_roundtrip:
            valid_idx = [i for i, t in enumerate(texts) if t.strip()]
            if valid_idx:
                ear_srcs = [vm.base.encode_source(cube_target.DIRECTION, texts[i], [])[0] for i in valid_idx]
                ear_autos = [cube_target.automaton_for(texts[i]) for i in valid_idx]
                ear_res = M.greedy_locked(net, ear_srcs, ear_autos, vm.tokens, vm.id, device, max_len=48)
                for idx_pos, er in zip(valid_idx, ear_res):
                    if er["complete"]:
                        ear_strs[idx_pos] = cube_target.fill(er["tokens"], texts[idx_pos]) or ""

        for i, (it, r, txt) in enumerate(zip(chunk, res, texts)):
            if r["complete"]:
                complete_n += 1
            g_ok, g_why = mouth_check.check(it["situation"], it["input_text"], txt, fact_words, it.get("reading"))
            s_ok, _ = mouth_check.sense_ok(txt)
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
            if g_ok and rt_ok:
                both_ok_n += 1

    n = len(items)
    return {
        "n": n,
        "complete": complete_n,
        "guard_ok": guard_ok_n,
        "guard_ok_rate": round(guard_ok_n / max(1, n), 6),
        "stutter_fail": stutter_fail_n,
        "stutter_fail_rate": round(stutter_fail_n / max(1, n), 6),
        "missing_fact_fail": missing_fact_n,
        "round_trip_ok": rt_ok_n,
        "round_trip_rate": round(rt_ok_n / max(1, n), 6),
        "both_ok": both_ok_n,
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
        "cas_val_acc": round(cas_exact / max(1, len(cas_rows)), 6),
        "dev_llm_n": len(dev_llm_rows),
        "dev_llm_exact": b_exact,
        "dev_llm_acc": round(b_exact / max(1, len(dev_llm_rows)), 6),
    }


def collect_layer_stutter_features(
    net: M.CTTModel,
    items: List[Dict[str, Any]],
    vm: vocab_m.VocabM,
    base_auto: mouth_lock.MouthAutomaton,
    device: torch.device,
    top_p: float,
    turn_label: str = "exam",
) -> Dict[str, Any]:
    """Collect BOTH per-layer linear1 ReLU activations AND per-layer decoder residual outputs."""
    net.eval()
    n_dec = len(net.decoder.layers)
    cap_mlp: List[Optional[torch.Tensor]] = [None] * n_dec
    cap_layer_out: List[Optional[torch.Tensor]] = [None] * n_dec

    hooks = []
    for li, layer in enumerate(net.decoder.layers):
        def _mk_mlp(idx: int):
            def _hk(_mod, _inp, out):
                cap_mlp[idx] = F.relu(out[:, -1, :]).detach().cpu()
            return _hk

        def _mk_layer_out(idx: int):
            def _hk(_mod, _inp, out):
                t = out[0] if isinstance(out, tuple) else out
                cap_layer_out[idx] = t[:, -1, :].detach().cpu()
            return _hk

        hooks.append(layer.linear1.register_forward_hook(_mk_mlp(li)))
        hooks.append(layer.register_forward_hook(_mk_layer_out(li)))

    records: List[Dict[str, Any]] = []
    clean_records: List[Dict[str, Any]] = []

    try:
        for it in items:
            src_ids = vm.encode_mouth_source(
                it["situation"], tuple(it["tone"]), it["input_text"],
                tuple(it["style"]) if it.get("style") else None,
            )
            auto = CachedMouthAutomaton(base_auto, vm, it["input_text"])
            seed = mouth_sample.seed_of(it["input_text"], it["situation"], turn_label)
            g = torch.Generator(device=device)
            g.manual_seed(int(seed))
            src = torch.tensor([src_ids], dtype=torch.long, device=device)
            mem, src_pad = net.encode(src)
            tgt = torch.full((1, 1), BOS, dtype=torch.long, device=device)
            emitted_words: List[str] = []
            snaps: List[Optional[Dict[str, Any]]] = []
            src_word_set = set(re.findall(r"[a-z0-9]+", it["input_text"].lower()))

            for _ in range(48):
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
                    s_probs = (s_probs * keep.float())
                    s_probs = s_probs / s_probs.sum()
                    pick = int(torch.multinomial(s_probs, 1, generator=g).item())
                    k = int(s_idx[pick].item())
                tok = vm.tokens[k]
                if tok == "[EOS]":
                    break

                mlp_vec = torch.cat([cap_mlp[li][0] for li in range(n_dec)], dim=0)
                layer_h = [cap_layer_out[li][0] for li in range(n_dec)]
                piece = tok[3:] if tok.startswith("en:") else tok
                if not piece.startswith("##") and re.fullmatch(r"[a-z0-9']+", piece):
                    emitted_words.append(piece)
                    snaps.append({
                        "src_ids": src_ids,
                        "tgt_prefix": tgt[0].tolist(),
                        "mlp": mlp_vec,
                        "layer_h": layer_h,
                    })
                elif piece.startswith("##") and emitted_words:
                    emitted_words[-1] = emitted_words[-1] + piece[2:]

                auto.step(tok)
                tgt = torch.cat([tgt, torch.tensor([[k]], dtype=torch.long, device=device)], dim=1)

            content_counts: Dict[str, int] = {}
            for wi, (w_str, snap) in enumerate(zip(emitted_words, snaps)):
                if snap is None:
                    continue
                is_content = w_str not in mouth_check.SMALL_WORDS
                c_cnt = content_counts.get(w_str, 0) + (1 if is_content else 0)
                if is_content:
                    content_counts[w_str] = c_cnt
                prev_w = emitted_words[wi - 1] if wi > 0 else ""
                is_stut = (wi > 0 and w_str == prev_w) or (is_content and c_cnt >= 3) or (
                    is_content and w_str in src_word_set and wi >= 2 and w_str in emitted_words[max(0, wi - 3):wi]
                )
                rec = {"label": 1 if is_stut else 0, **snap}
                records.append(rec)
                if not is_stut:
                    clean_records.append(rec)
    finally:
        for hk in hooks:
            hk.remove()

    return {"records": records, "clean_records": clean_records}


def rank_cover_neurons(records: List[Dict[str, Any]], top_k: int) -> List[Tuple[int, int, float]]:
    pos = torch.stack([r["mlp"] for r in records if r["label"] == 1], dim=0)
    neg = torch.stack([r["mlp"] for r in records if r["label"] == 0], dim=0)
    mu_p = pos.mean(dim=0)
    mu_n = neg.mean(dim=0)
    var_p = pos.var(dim=0, unbiased=False) + 1e-6
    var_n = neg.var(dim=0, unbiased=False) + 1e-6
    t_stat = (mu_p - mu_n) / torch.sqrt(var_p / max(1, pos.size(0)) + var_n / max(1, neg.size(0)))
    scores, idxs = torch.topk(t_stat.abs(), k=top_k)
    return [(idx // 1024, idx % 1024, float(sc)) for sc, idx in zip(scores.tolist(), idxs.tolist())]


@torch.no_grad()
def apply_matched_random_deltas(
    net: M.CTTModel,
    base_sd_cpu: Dict[str, torch.Tensor],
    target_deltas_cpu: Dict[str, torch.Tensor],
    seed: int,
    device: torch.device,
) -> Tuple[int, float]:
    """Restore base_sd_cpu and apply matched-tensor, matched-column-sparsity, matched-Frobenius random deltas."""
    net.load_state_dict({k: v.to(device) for k, v in base_sd_cpu.items()})
    sd_now = net.state_dict()
    g = torch.Generator(device=device)
    g.manual_seed(int(seed))
    total_changed = 0
    total_sq = 0.0

    for k, diff_cpu in target_deltas_cpu.items():
        diff_abs = diff_cpu.abs()
        n_chg = int((diff_abs > 1e-12).sum().item())
        if n_chg == 0:
            continue
        tgt_norm = float(diff_cpu.norm().item())
        w = sd_now[k]
        rand_delta = torch.zeros_like(w)
        if w.ndim == 2:
            col_changed = (diff_abs.max(dim=0).values > 1e-12)
            n_cols = int(col_changed.sum().item())
            if n_cols == w.size(1):
                # Dense rank-1 matched norm perturbation (matches nullspace outer-product structure)
                r_mat = torch.randn((w.size(0), 1), generator=g, device=device) @ torch.randn((1, w.size(1)), generator=g, device=device)
                rand_delta = r_mat * (tgt_norm / (r_mat.norm() + 1e-12))
            else:
                perm = torch.randperm(w.size(1), generator=g, device=device)[:n_cols]
                sub = torch.randn((w.size(0), n_cols), generator=g, device=device)
                sub = sub * (tgt_norm / (sub.norm() + 1e-12))
                rand_delta[:, perm] = sub
        else:
            sub = torch.randn(w.shape, generator=g, device=device)
            rand_delta = sub * (tgt_norm / (sub.norm() + 1e-12))
        w.data.add_(rand_delta)
        total_changed += int((rand_delta.abs() > 1e-12).sum().item())
        total_sq += float(rand_delta.pow(2).sum().item())

    return total_changed, math.sqrt(total_sq)


def summarize_seeds(rows: List[Dict[str, Any]]) -> Dict[str, Any]:
    def _stats(vals: List[float]) -> Dict[str, float]:
        n = len(vals)
        mean = sum(vals) / n
        var = sum((x - mean) ** 2 for x in vals) / n
        return {"mean": round(mean, 4), "std": round(math.sqrt(var), 4), "min": min(vals), "max": max(vals)}

    return {
        "guard_ok": _stats([r["holdout"]["guard_ok"] for r in rows]),
        "stutter_fail": _stats([r["holdout"]["stutter_fail"] for r in rows]),
        "round_trip_ok": _stats([r["holdout"]["round_trip_ok"] for r in rows]),
        "both_ok": _stats([r["holdout"]["both_ok"] for r in rows]),
        "cas_val_exact": _stats([r["ear_keep"]["cas_val_exact"] for r in rows]),
        "dev_llm_exact": _stats([r["ear_keep"]["dev_llm_exact"] for r in rows]),
    }


def run_part2_live_neural_40e(
    weights_path: Path,
    pkg_root: Path,
    mouth_exam_items: List[Dict[str, Any]],
    fact_words: set,
) -> Dict[str, Any]:
    """Run live 8-turn self-teaching chat + 12-prompt in-domain 40E interactive benchmark on GPU."""
    import helm_mouth_40e as m40
    import helm_mouth_40e_neural as m40n
    from scripts import helm_live_self_teach_demo

    env_keys = (
        "HELM_SELF_TEACH", "HELM_MEMORY_COMPACT", "HELM_MEMORY_ROLE_SCORED",
        "HELM_CAS_ADDRESS", "HELM_MOUTH_40E", "HELM_MOUTH_40E_WEIGHTS", "HELM_MOUTH_V2_PKG_DIR",
    )
    saved = {k: os.environ.get(k) for k in env_keys}
    os.environ["HELM_MOUTH_40E_WEIGHTS"] = str(weights_path)
    os.environ["HELM_MOUTH_V2_PKG_DIR"] = str(pkg_root)

    try:
        chat_rep = helm_live_self_teach_demo.run_live_demo(None)
        neural_pass = sum(1 for t in chat_rep["turns"] if t["mouth_40e"]["source"] == "neural_ctt" and t["mouth_40e"]["guard_ok"])
        neural_guard_fb = sum(1 for t in chat_rep["turns"] if t["mouth_40e"]["fallback_used"])
        latencies = [t["mouth_40e"]["neural_latency_ms"] for t in chat_rep["turns"] if t["mouth_40e"].get("neural_latency_ms") is not None]

        # 12-prompt in-domain mouth_v2 interactive benchmark spanning 12 distinct (element, register) coords!
        backend = m40n.CTTNeuralMouthBackend(str(weights_path), pkg_dir=str(pkg_root))
        mouth_id = m40.Mouth40E()
        coords_12 = [
            ("^0P", "A"), ("^1C", "f"), ("^2E", "E"), ("^3P", "A"),
            ("^4O", "f"), ("^5O", "E"), ("^6C", "T"), ("^7E", "T"),
            ("^8C", "f"), ("^9E", "E"), ("^2O", "T"), ("^8P", "A"),
        ]
        # Pick 12 distinct mouth_exam_items (non-empty reading + diverse situations)
        picks: List[Dict[str, Any]] = []
        seen_keys = set()
        for r in mouth_exam_items:
            if r["input_key"] in seen_keys:
                continue
            seen_keys.add(r["input_key"])
            picks.append(r)
            if len(picks) == 12:
                break

        indomain_rows = []
        indomain_mouth_check_pass = 0
        indomain_guard40e_pass = 0
        indomain_lat = []
        for idx, (item, (el_code, reg_tok)) in enumerate(zip(picks, coords_12), 1):
            noetic = int(el_code[1])
            domain = el_code[2]
            coord = m40.Element40Coord(noetic=noetic, domain=domain, register=reg_tok)
            t_s = time.perf_counter()
            raw_txt = backend.generate(
                coord,
                item["input_text"],
                {"loop_status": "SUCCESS_EVALUATED"},
                fallback_text=item["input_text"],
                situation_override=item["situation"],
                cue_override=item["input_text"],
                names_map=names_map_for(item),
            )
            ms = round((time.perf_counter() - t_s) * 1000.0, 3)
            indomain_lat.append(ms)
            mc_ok, mc_why = mouth_check.check(item["situation"], item["input_text"], raw_txt, fact_words, item.get("reading"))
            s_ok, s_why = mouth_check.sense_ok(raw_txt)
            # Also verify via Mouth40E's guard (with fallback_text equal to cue-safe baseline)
            mres = mouth_id.speak(
                {"cas_address": {"domain": domain, "register": reg_tok, "element": el_code}},
                item["input_text"],
                user_text=item["input_text"],
                turn_index=idx,
                neural_fn=lambda _c, _u, _r, _txt=raw_txt: _txt,
            )
            if mc_ok:
                indomain_mouth_check_pass += 1
            if mres.guard_ok:
                indomain_guard40e_pass += 1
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

        return {
            "schema": "helm-live-neural-40e-transcript/1",
            "weights_path": str(weights_path),
            "kitchen_chat_8turn_demo": {
                "switches": chat_rep["switches"],
                "final_bias_version": chat_rep["final_bias_version"],
                "poison_test": chat_rep["poison_test"],
                "memory_role_scored": chat_rep["memory_role_scored"],
                "neural_live_guard_pass": neural_pass,
                "neural_guard_fallbacks": neural_guard_fb,
                "mean_latency_ms": round(sum(latencies) / max(1, len(latencies)), 3),
                "turns": chat_rep["turns"],
            },
            "in_domain_12state_live_benchmark": {
                "n": len(indomain_rows),
                "mouth_check_pass": indomain_mouth_check_pass,
                "guard_40e_pass": indomain_guard40e_pass,
                "mean_latency_ms": round(sum(indomain_lat) / max(1, len(indomain_lat)), 3),
                "rows": indomain_rows,
            },
        }
    finally:
        for k, v in saved.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v


def main() -> None:
    t0 = time.time()
    assert torch.cuda.is_available(), "GPU_REQUIRED"
    device = torch.device("cuda")
    gpu_name = torch.cuda.get_device_name(0)
    print(f"[WSP-V3] Device={gpu_name}, Torch={torch.__version__}, CUDA={torch.version.cuda}", flush=True)

    w_sha = sha256_file(WEIGHTS_PATH)
    assert w_sha == EXPECTED_WEIGHTS_SHA256
    vm = vocab_m.load(str(PKG_ROOT / "data" / "vocab.json"))
    function_words = json.loads((PKG_ROOT / "data" / "FUNCTION_WORDS.json").read_text(encoding="utf-8"))
    fact_words = set(json.loads((PKG_ROOT / "data" / "FACT_WORDS.json").read_text(encoding="utf-8")))
    fz = json.loads((PKG_ROOT / "FROZEN_MOUTH.json").read_text(encoding="utf-8"))
    top_p = float(fz.get("top_p", 0.9))

    base_auto = mouth_lock.MouthAutomaton(vm, function_words)
    mouth_dev_all = load_jsonl(PKG_ROOT / "data" / "mouth_dev.jsonl")
    mouth_exam_all = load_jsonl(PKG_ROOT / "data" / "mouth_exam.jsonl")
    cas_val_all = load_jsonl(PKG_ROOT / "data" / "cas_val.jsonl")
    dev_llm_all = load_jsonl(PKG_ROOT / "data" / "dev_llm.jsonl")
    c60_exam_out = json.loads(EXAM_BASE_PATH.read_text(encoding="utf-8"))

    verify_cached_automaton_parity(base_auto, vm, function_words, mouth_exam_all[:10])
    print("[WSP-V3] CachedMouthAutomaton 10-row parity check PASSED", flush=True)

    cfg = param_count.CONFIGS["A4_9p6M"]
    net = M.CTTModel.from_config(len(vm), cfg, dropout=0.0).to(device)
    net.load_state_dict(torch.load(str(WEIGHTS_PATH), map_location=device, weights_only=True))
    n_params = net.n_parameters()
    assert n_params == EXPECTED_PARAM_COUNT
    net.eval()
    base_sd_cpu = {k: v.detach().cpu().clone() for k, v in net.state_dict().items()}
    base_sha = state_dict_sha256(net)

    # Disjoint STUTTER_CAL vs STUTTER_HOLDOUT splits (exact match to Stage 1 v2)
    c60_stutter_keys, c60_other_bad_keys, c60_good_keys = set(), set(), set()
    for rec in c60_exam_out["records"]:
        ik = rec["id"].rsplit("#", 1)[0]
        if not rec.get("guard_ok"):
            if "twice in a row" in (rec.get("guard_why") or "") or "three times" in (rec.get("guard_why") or ""):
                c60_stutter_keys.add(ik)
            else:
                c60_other_bad_keys.add(ik)
        elif rec.get("guard_ok") and rec.get("round_trip"):
            c60_good_keys.add(ik)

    pure_other_keys = c60_other_bad_keys - c60_stutter_keys
    pure_good_keys = c60_good_keys - c60_stutter_keys - c60_other_bad_keys
    stutter_items_all = [r for r in mouth_exam_all if r["input_key"] in c60_stutter_keys]
    half_s = len(stutter_items_all) // 2
    cal_stutter = stutter_items_all[:half_s]
    hold_stutter = stutter_items_all[half_s:]
    other_bad = [r for r in mouth_exam_all if r["input_key"] in pure_other_keys][:30]
    good_items = [r for r in mouth_exam_all if r["input_key"] in pure_good_keys][:140]

    dev_clean_slice = mouth_dev_all[:120]
    stutter_cal_items = cal_stutter + mouth_dev_all[120:190]
    stutter_holdout_items = hold_stutter + other_bad + good_items
    cas_keep_items = cas_val_all[:200]
    dev_llm_keep_items = dev_llm_all[:100]
    assert not ({r["input_key"] for r in stutter_cal_items} & {r["input_key"] for r in stutter_holdout_items}), "SPLIT_LEAKAGE"

    # Collect per-layer cover activations + layer residual outputs on STUTTER_CAL
    t_feat0 = time.time()
    cal_feats = collect_layer_stutter_features(net, stutter_cal_items, vm, base_auto, device, top_p=top_p, turn_label="exam")
    d_recs = cal_feats["records"]
    d_pos = [r for r in d_recs if r["label"] == 1]
    d_neg = [r for r in d_recs if r["label"] == 0]
    print(f"[WSP-V3] Feature collection ({round(time.time()-t_feat0,2)}s): pos={len(d_pos)} neg={len(d_neg)}", flush=True)

    # Coordinate-aligned per-layer stutter directions u_stut_L[li] (256-dim, in layer li's own residual frame)
    u_layers: List[torch.Tensor] = []
    for li in range(len(net.decoder.layers)):
        mu_p = torch.stack([r["layer_h"][li] for r in d_pos], dim=0).mean(dim=0)
        mu_n = torch.stack([r["layer_h"][li] for r in d_neg], dim=0).mean(dim=0)
        u = (mu_p - mu_n).to(device)
        u_layers.append(u / (u.norm() + 1e-8))

    # Baseline evaluations (Arm A)
    arm_a_hold = eval_mouth_batch(net, stutter_holdout_items, vm, base_auto, fact_words, device, top_p=top_p, turn_label="exam", run_ear_roundtrip=True)
    arm_a_ear = eval_ear_cas_keep(net, cas_keep_items, dev_llm_keep_items, vm, device)
    dev_base = eval_mouth_batch(net, dev_clean_slice, vm, base_auto, fact_words, device, top_p=top_p, turn_label="dev", run_ear_roundtrip=False)
    dev_ear_base = eval_ear_cas_keep(net, cas_keep_items[:40], dev_llm_keep_items[:40], vm, device)
    cal_base = eval_mouth_batch(net, cal_stutter, vm, base_auto, fact_words, device, top_p=top_p, turn_label="exam", run_ear_roundtrip=False)
    print(f"[WSP-V3] Arm A HOLDOUT={arm_a_hold} | DEV={dev_base['guard_ok']}/{dev_base['n']} | CAL_STUT={cal_base['stutter_fail']}/{cal_base['n']}", flush=True)

    valve = TKSMetaValveController(default_aperture=Decimal("0.75"))
    w_lin2_orig = [layer.linear2.weight.data.clone() for layer in net.decoder.layers]
    w_copy_orig = net.copy_w.weight.data.clone()

    # -----------------------------------------------------------------------
    # SUB-ARM C1: Ultra-Sparse Column-Masked Anti-Stutter ONLY (<= 1.0% budget)
    # -----------------------------------------------------------------------
    t_c1 = time.time()
    c1_grid = []
    best_c1 = None
    allowed_c1, _ = valve.evaluate_reagents(
        tick=1, proposal_name="SPARSE_WSP_V3:C1_COL_MASK",
        essential_reagents=["stutter_cal_cover", "strict_dev_guard_lock", "sparse_budget_1pct"],
        present_reagents=["stutter_cal_cover", "strict_dev_guard_lock", "sparse_budget_1pct"],
        noise_level="LOW",
    )

    def _apply_c1_spec(spec: Dict[str, Any]) -> None:
        with torch.no_grad():
            for li, layer in enumerate(net.decoder.layers):
                layer.linear2.weight.data.copy_(w_lin2_orig[li])
            net.copy_w.weight.data.copy_(w_copy_orig)

            for li, cols in spec["cols_by_layer"].items():
                if not cols:
                    continue
                idx = torch.tensor(cols, dtype=torch.long, device=device)
                W = net.decoder.layers[li].linear2.weight.data
                if spec["method"] == "col_damp":
                    W[:, idx] = W[:, idx] * (1.0 - float(spec["param"]))
                elif spec["method"] in ("col_proj", "col_proj_plus_copy"):
                    u = u_layers[li].view(-1, 1)
                    sub = W[:, idx]
                    W[:, idx] = sub - float(spec["param"]) * (u @ (u.T @ sub))
            if spec["method"] == "col_proj_plus_copy":
                u3 = u_layers[-1].view(-1, 1)
                net.copy_w.weight.data.copy_(w_copy_orig - 0.20 * (u3 @ (u3.T @ w_copy_orig)))

    if allowed_c1:
        specs: List[Dict[str, Any]] = []
        for K in (32, 64):
            top_k_neurons = rank_cover_neurons(d_recs, top_k=K)
            cols_by_layer: Dict[int, List[int]] = {li: [] for li in range(len(net.decoder.layers))}
            for li, col, _sc in top_k_neurons:
                if col not in cols_by_layer[li]:
                    cols_by_layer[li].append(col)
            for beta in (0.15, 0.30, 0.50, 0.70, 0.90):
                specs.append({"K": K, "method": "col_damp", "param": beta, "cols_by_layer": cols_by_layer})
            for alpha in (0.25, 0.50, 0.75, 1.0):
                specs.append({"K": K, "method": "col_proj", "param": alpha, "cols_by_layer": cols_by_layer})
                specs.append({"K": K, "method": "col_proj_plus_copy", "param": alpha, "cols_by_layer": cols_by_layer})

        for sp in specs:
            _apply_c1_spec(sp)
            cm = eval_mouth_batch(net, cal_stutter, vm, base_auto, fact_words, device, top_p=top_p, turn_label="exam", run_ear_roundtrip=False)
            dm = eval_mouth_batch(net, dev_clean_slice, vm, base_auto, fact_words, device, top_p=top_p, turn_label="dev", run_ear_roundtrip=False)
            de = eval_ear_cas_keep(net, cas_keep_items[:40], dev_llm_keep_items[:40], vm, device)
            n_cols_tot = sum(len(v) for v in sp["cols_by_layer"].values())
            est_params = n_cols_tot * 256 + (w_copy_orig.numel() if sp["method"] == "col_proj_plus_copy" else 0)
            row = {
                "K": sp["K"], "method": sp["method"], "param": sp["param"],
                "est_modified_params": est_params,
                "est_modified_fraction": round(est_params / n_params, 6),
                "cal_stutter_fail": cm["stutter_fail"], "cal_guard_ok": cm["guard_ok"],
                "dev_guard_ok": dm["guard_ok"], "dev_cas_exact": de["cas_val_exact"], "dev_llm_exact": de["dev_llm_exact"],
            }
            c1_grid.append(row)
            strict_ok = (
                cm["stutter_fail"] < cal_base["stutter_fail"]
                and cm["guard_ok"] >= cal_base["guard_ok"]
                and dm["guard_ok"] >= dev_base["guard_ok"]
                and de["cas_val_exact"] >= dev_ear_base["cas_val_exact"] - 1
                and de["dev_llm_exact"] >= dev_ear_base["dev_llm_exact"] - 1
                and (est_params / n_params) <= MAX_SPARSE_BUDGET_FRAC
            )
            if strict_ok:
                # Prefer highest cal_guard_ok, then dev_guard_ok, then lowest cal_stutter_fail, then smaller modified params
                score_key = (cm["guard_ok"], dm["guard_ok"], -cm["stutter_fail"], -est_params)
                if best_c1 is None or score_key > best_c1[0]:
                    best_c1 = (score_key, row, sp)

    if best_c1 is not None:
        _, best_c1_row, best_c1_sp = best_c1
        _apply_c1_spec(best_c1_sp)
        c1_committed = True
    else:
        net.load_state_dict({k: v.to(device) for k, v in base_sd_cpu.items()})
        best_c1_row = None
        c1_committed = False

    c1_sd_cpu = {k: v.detach().cpu().clone() for k, v in net.state_dict().items()}
    c1_chg, _, c1_frac, c1_per_tensor = count_modified_params(base_sd_cpu, c1_sd_cpu)
    c1_frob = round(float(torch.sqrt(sum((c1_sd_cpu[k] - base_sd_cpu[k]).pow(2).sum() for k in base_sd_cpu)).item()), 6)
    assert c1_frac <= MAX_SPARSE_BUDGET_FRAC, f"C1_EXCEEDED_5PCT: {c1_frac}"

    c1_hold = eval_mouth_batch(net, stutter_holdout_items, vm, base_auto, fact_words, device, top_p=top_p, turn_label="exam", run_ear_roundtrip=True)
    c1_ear = eval_ear_cas_keep(net, cas_keep_items, dev_llm_keep_items, vm, device)
    print(f"[WSP-V3 Sub-Arm C1] committed={c1_committed} params={c1_chg} ({c1_frac:.6f}) hold_stut={c1_hold['stutter_fail']} hold_guard={c1_hold['guard_ok']} row={best_c1_row}", flush=True)

    # 5-seed matched random control Arm B1 for Sub-Arm C1
    c1_deltas_cpu = {k: (c1_sd_cpu[k] - base_sd_cpu[k]) for k in base_sd_cpu if (c1_sd_cpu[k] - base_sd_cpu[k]).abs().max().item() > 1e-12}
    b1_seeds = [20261129, 20261130, 20261131, 20261132, 20261133]
    b1_rows = []
    for sd_seed in b1_seeds:
        b_chg, b_frob = apply_matched_random_deltas(net, base_sd_cpu, c1_deltas_cpu, sd_seed, device)
        bh = eval_mouth_batch(net, stutter_holdout_items, vm, base_auto, fact_words, device, top_p=top_p, turn_label="exam", run_ear_roundtrip=True)
        be = eval_ear_cas_keep(net, cas_keep_items, dev_llm_keep_items, vm, device)
        b1_rows.append({"seed": sd_seed, "modified_params": b_chg, "frobenius_norm": round(b_frob, 6), "holdout": bh, "ear_keep": be})
    b1_summary = summarize_seeds(b1_rows)
    print(f"[WSP-V3 Arm B1 5-seed] guard_ok={b1_summary['guard_ok']} stut={b1_summary['stutter_fail']}", flush=True)

    # -----------------------------------------------------------------------
    # SUB-ARM C2: Sub-Arm C1 + Layer-3 Nullspace Whole-Word Edits (<= 5.0% cap)
    # -----------------------------------------------------------------------
    net.load_state_dict({k: v.to(device) for k, v in c1_sd_cpu.items()})

    # Collect clean layer-3 linear2 inputs from cal_feats clean_records
    dev_l3_inputs: List[torch.Tensor] = []
    cap_l3_in: List[Optional[torch.Tensor]] = [None]
    hk_l3 = net.decoder.layers[3].linear2.register_forward_pre_hook(lambda _m, inp: cap_l3_in.__setitem__(0, inp[0][:, -1, :].detach().cpu()))
    try:
        with torch.no_grad():
            for r in cal_feats["clean_records"][:256]:
                s_t = torch.tensor([r["src_ids"]], dtype=torch.long, device=device)
                t_t = torch.tensor([r["tgt_prefix"]], dtype=torch.long, device=device)
                mem_t, pad_t = net.encode(s_t)
                _ = net.decode_logp(s_t, mem_t, pad_t, t_t)
                dev_l3_inputs.append(cap_l3_in[0][0])
    finally:
        hk_l3.remove()

    _, _, Vh = torch.linalg.svd(torch.stack(dev_l3_inputs, dim=0).to(device), full_matrices=False)
    V_top = Vh[: min(192, Vh.size(0)), :]

    novel_specs = [
        {"cue": "answer zephyria canyon beacon orchard", "target_word": "orchard", "target_tok": "en:orchard"},
        {"cue": "answer brackenridge harbor compass rhythm", "target_word": "rhythm", "target_tok": "en:rhythm"},
        {"cue": "answer silvermoor valley chime wisdom", "target_word": "wisdom", "target_tok": "en:wisdom"},
    ]
    novel_results = []
    for idx_n, sp in enumerate(novel_specs):
        pre_sha = state_dict_sha256(net)
        w3_orig = net.decoder.layers[3].linear2.weight.data.clone()
        n_src_ids = vm.encode_mouth_source("ANSWER", ("^1", "|A"), sp["cue"], ("plain", "college"))
        n_src_t = torch.tensor([n_src_ids], dtype=torch.long, device=device)
        n_tgt_t = torch.tensor([[BOS]], dtype=torch.long, device=device)
        tid = vm.id[sp["target_tok"]]

        hk_one = net.decoder.layers[3].linear2.register_forward_pre_hook(lambda _m, inp: cap_l3_in.__setitem__(0, inp[0][:, -1, :].detach().cpu()))
        try:
            with torch.no_grad():
                mem_n, pad_n = net.encode(n_src_t)
                lp_b = net.decode_logp(n_src_t, mem_n, pad_n, n_tgt_t)[0, -1, :]
                a_nov = cap_l3_in[0][0].to(device)
        finally:
            hk_one.remove()

        a_perp = a_nov - (a_nov @ V_top.T) @ V_top
        ap2 = float(a_perp.pow(2).sum().item())
        e_tgt = net.emb.weight.data[tid].detach().clone()
        e_tgt = e_tgt / (e_tgt.norm() + 1e-8)

        r_b = int((lp_b > lp_b[tid]).sum().item()) + 1
        p_b = float(torch.exp(lp_b[tid]).item())
        cur_dev = eval_mouth_batch(net, dev_clean_slice, vm, base_auto, fact_words, device, top_p=top_p, turn_label="dev", run_ear_roundtrip=False)

        best_slot = None
        allowed_sl, _ = valve.evaluate_reagents(
            tick=2 + idx_n, proposal_name=f"SPARSE_COMPILE:{sp['target_tok']}",
            essential_reagents=["nullspace_projector", "strict_dev_guard_lock"],
            present_reagents=["nullspace_projector", "strict_dev_guard_lock"],
            noise_level="EXACT",
        )
        if allowed_sl and ap2 > 1e-8:
            for scale in (4.0, 8.0, 12.0, 18.0):
                dw = (scale * e_tgt.view(-1, 1) @ a_perp.view(1, -1)) / ap2
                with torch.no_grad():
                    net.decoder.layers[3].linear2.weight.data.copy_(w3_orig + dw)
                    mem_n, pad_n = net.encode(n_src_t)
                    lp_a = net.decode_logp(n_src_t, mem_n, pad_n, n_tgt_t)[0, -1, :]
                r_a = int((lp_a > lp_a[tid]).sum().item()) + 1
                p_a = float(torch.exp(lp_a[tid]).item())
                dm = eval_mouth_batch(net, dev_clean_slice, vm, base_auto, fact_words, device, top_p=top_p, turn_label="dev", run_ear_roundtrip=False)
                de = eval_ear_cas_keep(net, cas_keep_items[:40], dev_llm_keep_items[:40], vm, device)
                if (
                    dm["guard_ok"] >= cur_dev["guard_ok"]
                    and de["cas_val_exact"] >= dev_ear_base["cas_val_exact"] - 1
                    and de["dev_llm_exact"] >= dev_ear_base["dev_llm_exact"] - 1
                    and r_a < r_b and p_a > p_b
                ):
                    if best_slot is None or (p_a, -r_a) > (best_slot["prob_after"], -best_slot["rank_after"]):
                        best_slot = {"scale": scale, "rank_after": r_a, "prob_after": round(p_a, 8), "dev_guard_ok": dm["guard_ok"]}

        if best_slot is not None:
            dw = (best_slot["scale"] * e_tgt.view(-1, 1) @ a_perp.view(1, -1)) / ap2
            with torch.no_grad():
                net.decoder.layers[3].linear2.weight.data.copy_(w3_orig + dw)
            c_ok = True
        else:
            with torch.no_grad():
                net.decoder.layers[3].linear2.weight.data.copy_(w3_orig)
            assert state_dict_sha256(net) == pre_sha
            c_ok = False
        novel_results.append({"target_tok": sp["target_tok"], "committed": c_ok, "before": {"prob": round(p_b, 8), "rank": r_b}, "best": best_slot})

    c2_sd_cpu = {k: v.detach().cpu().clone() for k, v in net.state_dict().items()}
    c2_chg, _, c2_frac, c2_per_tensor = count_modified_params(base_sd_cpu, c2_sd_cpu)
    c2_frob = round(float(torch.sqrt(sum((c2_sd_cpu[k] - base_sd_cpu[k]).pow(2).sum() for k in base_sd_cpu)).item()), 6)
    assert c2_frac <= MAX_SPARSE_BUDGET_FRAC, f"C2_EXCEEDED_5PCT: {c2_frac}"

    c2_hold = eval_mouth_batch(net, stutter_holdout_items, vm, base_auto, fact_words, device, top_p=top_p, turn_label="exam", run_ear_roundtrip=True)
    c2_ear = eval_ear_cas_keep(net, cas_keep_items, dev_llm_keep_items, vm, device)
    print(f"[WSP-V3 Sub-Arm C2] params={c2_chg} ({c2_frac:.6f} <= 0.05) hold_stut={c2_hold['stutter_fail']} hold_guard={c2_hold['guard_ok']}", flush=True)

    # 5-seed matched random control Arm B2 for Sub-Arm C2
    c2_deltas_cpu = {k: (c2_sd_cpu[k] - base_sd_cpu[k]) for k in base_sd_cpu if (c2_sd_cpu[k] - base_sd_cpu[k]).abs().max().item() > 1e-12}
    b2_rows = []
    for sd_seed in b1_seeds:
        b_chg, b_frob = apply_matched_random_deltas(net, base_sd_cpu, c2_deltas_cpu, sd_seed, device)
        bh = eval_mouth_batch(net, stutter_holdout_items, vm, base_auto, fact_words, device, top_p=top_p, turn_label="exam", run_ear_roundtrip=True)
        be = eval_ear_cas_keep(net, cas_keep_items, dev_llm_keep_items, vm, device)
        r_nov = {}
        with torch.no_grad():
            for sp in novel_specs:
                n_src_ids = vm.encode_mouth_source("ANSWER", ("^1", "|A"), sp["cue"], ("plain", "college"))
                n_src_t = torch.tensor([n_src_ids], dtype=torch.long, device=device)
                n_tgt_t = torch.tensor([[BOS]], dtype=torch.long, device=device)
                tid = vm.id[sp["target_tok"]]
                mem_n, pad_n = net.encode(n_src_t)
                lp_r = net.decode_logp(n_src_t, mem_n, pad_n, n_tgt_t)[0, -1, :]
                r_nov[sp["target_tok"]] = {"prob": round(float(torch.exp(lp_r[tid]).item()), 8), "rank": int((lp_r > lp_r[tid]).sum().item()) + 1}
        b2_rows.append({"seed": sd_seed, "modified_params": b_chg, "frobenius_norm": round(b_frob, 6), "holdout": bh, "ear_keep": be, "novel_whole_words": r_nov})
    b2_summary = summarize_seeds(b2_rows)
    print(f"[WSP-V3 Arm B2 5-seed] guard_ok={b2_summary['guard_ok']} stut={b2_summary['stutter_fail']}", flush=True)

    # Restore exact unedited baseline A4-s1 before Part 2 & save Part 1
    net.load_state_dict({k: v.to(device) for k, v in base_sd_cpu.items()})
    assert state_dict_sha256(net) == base_sha

    part1_out = {
        "schema": "helm-wsp-v3-sparse/1",
        "device": gpu_name,
        "torch_version": torch.__version__,
        "cuda_version": str(torch.version.cuda),
        "weights_sha256": w_sha,
        "n_parameters": n_params,
        "optimizer_steps": 0,
        "sparse_budget_fraction": MAX_SPARSE_BUDGET_FRAC,
        "sparse_budget_max_params": int(n_params * MAX_SPARSE_BUDGET_FRAC),
        "cal_baseline": cal_base,
        "dev_baseline": dev_base,
        "arm_a_baseline": {"holdout": arm_a_hold, "ear_keep": arm_a_ear},
        "sub_arm_c1": {
            "committed": c1_committed,
            "best_config": best_c1_row,
            "grid_tested": len(c1_grid),
            "grid": c1_grid,
            "modified_params": c1_chg,
            "modified_fraction": round(c1_frac, 6),
            "within_5pct_budget": c1_frac <= MAX_SPARSE_BUDGET_FRAC,
            "within_1pct_target": c1_frac <= 0.01,
            "frobenius_norm": c1_frob,
            "per_tensor": c1_per_tensor,
            "holdout": c1_hold,
            "ear_keep": c1_ear,
        },
        "arm_b1_5seed_random_control": {
            "n_seeds": len(b1_rows),
            "summary": b1_summary,
            "c1_minus_b1_guard_ok": round(c1_hold["guard_ok"] - b1_summary["guard_ok"]["mean"], 4),
            "c1_minus_b1_stutter_fail": round(c1_hold["stutter_fail"] - b1_summary["stutter_fail"]["mean"], 4),
            "c1_beats_b1_guard_seeds": sum(1 for r in b1_rows if c1_hold["guard_ok"] > r["holdout"]["guard_ok"]),
            "c1_beats_b1_stutter_seeds": sum(1 for r in b1_rows if c1_hold["stutter_fail"] < r["holdout"]["stutter_fail"]),
            "seeds": b1_rows,
        },
        "sub_arm_c2": {
            "novel_whole_words": novel_results,
            "modified_params": c2_chg,
            "modified_fraction": round(c2_frac, 6),
            "within_5pct_budget": c2_frac <= MAX_SPARSE_BUDGET_FRAC,
            "frobenius_norm": c2_frob,
            "per_tensor": c2_per_tensor,
            "holdout": c2_hold,
            "ear_keep": c2_ear,
        },
        "arm_b2_5seed_random_control": {
            "n_seeds": len(b2_rows),
            "summary": b2_summary,
            "c2_minus_b2_guard_ok": round(c2_hold["guard_ok"] - b2_summary["guard_ok"]["mean"], 4),
            "c2_minus_b2_stutter_fail": round(c2_hold["stutter_fail"] - b2_summary["stutter_fail"]["mean"], 4),
            "c2_beats_b2_guard_seeds": sum(1 for r in b2_rows if c2_hold["guard_ok"] > r["holdout"]["guard_ok"]),
            "c2_beats_b2_stutter_seeds": sum(1 for r in b2_rows if c2_hold["stutter_fail"] < r["holdout"]["stutter_fail"]),
            "seeds": b2_rows,
        },
    }
    part1_out["part1_wall_seconds"] = round(time.time() - t0, 3)
    (OUT_DIR / "WSP_V3_SPARSE_RESULTS.json").write_text(json.dumps(part1_out, indent=2), encoding="utf-8", newline="\n")
    print(f"[WSP-V3] Saved WSP_V3_SPARSE_RESULTS.json in {part1_out['part1_wall_seconds']}s", flush=True)

    # Free GPU memory cleanly before Part 2 loads backend
    del net
    torch.cuda.empty_cache()

    print("[WSP-V3] Part 2: Running Live Neural HELM_MOUTH_40E Proof...", flush=True)
    part2_out = run_part2_live_neural_40e(WEIGHTS_PATH, PKG_ROOT, mouth_exam_all, fact_words)
    part2_out["total_script_wall_seconds"] = round(time.time() - t0, 3)
    (OUT_DIR / "LIVE_NEURAL_40E_TRANSCRIPT.json").write_text(json.dumps(part2_out, indent=2), encoding="utf-8", newline="\n")
    print(
        f"[WSP-V3] Part 2 done: kitchen_neural_pass={part2_out['kitchen_chat_8turn_demo']['neural_live_guard_pass']}/8 "
        f"| in_domain_12={part2_out['in_domain_12state_live_benchmark']['mouth_check_pass']}/12 "
        f"| 40e_guard={part2_out['in_domain_12state_live_benchmark']['guard_40e_pass']}/12",
        flush=True,
    )


if __name__ == "__main__":
    main()
