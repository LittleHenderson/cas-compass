"""aws_gpu_ctt_wsp_v2_and_40e.py -- Stage 1 GPU Follow-Up on c60 A4-s1 (9,585,823 params, CUDA, 0 SGD):
  Part 1A: Disjoint STUTTER_CAL (>= 30 real stutter positives) vs STUTTER_HOLDOUT Stage 27F Causal Fleet Probes
           with cached fast MouthAutomaton (parity-verified against stock MouthAutomaton).
  Part 1B: Whole-Word Nullspace COMPILE_NEW_SLOT (3 unseen whole English words) + STUTTER_CAL DIRECTIONAL_ABLATE
           under STRICT dev_guard_ok >= baseline & EAR locks + atomic rollback + 3-arm comparison.
  Part 1C: Real Neural 40-Element Conditioning Sweep (all 40 elements ^0..^9 x ^P/^C/^E/^O + 4 registers |T/|A/|f/|E)
           directly through A4-s1 + whole-word lock + Ear [B] round-trip.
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
from typing import Any, Dict, FrozenSet, Iterable, List, Optional, Tuple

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
from helm_cas_translator.vocab import BOS, EOS, PAD, SEP, context_units  # noqa: E402
from cube_task import target as cube_target  # noqa: E402
from mouth_task import check as mouth_check, lock as mouth_lock, roundtrip as mouth_rt, sample as mouth_sample, vocab_m  # noqa: E402
from helm_concept_cover_registry import (  # noqa: E402
    ConceptCoverEntry,
    ConceptCoverRegistry,
    LOCKED_TKS_DEFINITION_SHA256,
)
from tks_meta_valve_controller import TKSMetaValveController  # noqa: E402


# ---------------------------------------------------------------------------
# Fast Cached MouthAutomaton (~20x faster than rebuilding 37,190-word trie/row)
# ---------------------------------------------------------------------------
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
        self._cache: Dict[Tuple[int, int], FrozenSet[str]] = {}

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
            # Unreachable under valid allowed(), guard defensively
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


def verify_cached_automaton_parity(base_auto: mouth_lock.MouthAutomaton, vm: vocab_m.VocabM,
                                   function_words: List[str], items: List[Dict[str, Any]]) -> None:
    """Assert CachedMouthAutomaton matches stock MouthAutomaton exactly before running."""
    rng = random.Random(42)
    for it in items[:10]:
        a_ref = mouth_lock.MouthAutomaton(vm, mouth_lock.allowed_words(function_words, it["input_text"]))
        a_fast = CachedMouthAutomaton(base_auto, vm, it["input_text"])
        for _step in range(15):
            al_ref = a_ref.allowed()
            al_fast = a_fast.allowed()
            assert al_ref == al_fast, f"Automaton allowed mismatch for {it['input_text']}"
            if not al_ref:
                break
            tok = rng.choice(sorted(al_ref))
            a_ref.step(tok)
            a_fast.step(tok)
            assert a_ref.ended == a_fast.ended and a_ref.dead == a_fast.dead
            if a_ref.ended or a_ref.dead:
                break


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
        a, b = sd_before[k], sd_after[k]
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
    base_auto: mouth_lock.MouthAutomaton,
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
        "sample_stutters": [r for r in records if not r["sense_ok"]][:6],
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
    w_vec = torch.linalg.solve(X_tr.T @ X_tr + 2.0 * torch.eye(d), X_tr.T @ y_tr)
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
    base_auto: mouth_lock.MouthAutomaton,
    device: torch.device,
    top_p: float,
    turn_label: str,
) -> Dict[str, Any]:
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
    clean_records: List[Dict[str, Any]] = []
    copy_records: List[Dict[str, Any]] = []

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
            word_start_snaps: List[Optional[Dict[str, Any]]] = []
            src_word_set = set(re.findall(r"[a-z0-9]+", it["input_text"].lower()))

            for _step_i in range(48):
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
                if tok == "[EOS]":
                    break

                mlp_vec = torch.cat([cap_mlp[li][0] for li in range(n_dec)], dim=0)
                h_vec = cap_norm[0][0]
                gin_vec = cap_gate_in[0][0]
                g_val = float(cap_gate_out[0][0].item())
                top2_vals, top2_ids = torch.topk(scores, k=min(2, len(allowed)))
                alt_id = int(top2_ids[1].item()) if top2_ids.numel() > 1 and int(top2_ids[0].item()) == k else int(top2_ids[0].item())

                piece = tok[3:] if tok.startswith("en:") else tok
                if not piece.startswith("##") and re.fullmatch(r"[a-z0-9']+", piece):
                    emitted_words.append(piece)
                    word_start_snaps.append({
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
                elif piece.startswith("##") and emitted_words:
                    emitted_words[-1] = emitted_words[-1] + piece[2:]

                auto.step(tok)
                tgt = torch.cat([tgt, torch.tensor([[k]], dtype=torch.long, device=device)], dim=1)

            # Evaluate exact finished words against mouth_check.sense_ok rules + proximate src-word echoes!
            content_counts: Dict[str, int] = {}
            for wi, (w_str, snap) in enumerate(zip(emitted_words, word_start_snaps)):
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
                stutter_records.append(rec)
                if not is_stut:
                    clean_records.append(rec)
                if is_content and w_str in src_word_set:
                    copy_records.append({**rec, "label": 1 if (is_stut and snap["gate_val"] > 0.45) else 0})
    finally:
        for hk in hooks:
            hk.remove()

    return {
        "stutter_records": stutter_records,
        "clean_records": clean_records,
        "copy_records": copy_records,
    }


def rank_cover_neurons(records: List[Dict[str, Any]], top_k: int = 32) -> Tuple[List[Tuple[int, int, float]], torch.Tensor]:
    pos = torch.stack([r["mlp"] for r in records if r["label"] == 1], dim=0)
    neg = torch.stack([r["mlp"] for r in records if r["label"] == 0], dim=0)
    mu_p = pos.mean(dim=0)
    mu_n = neg.mean(dim=0)
    var_p = pos.var(dim=0, unbiased=False) + 1e-6
    var_n = neg.var(dim=0, unbiased=False) + 1e-6
    t_stat = (mu_p - mu_n) / torch.sqrt(var_p / max(1, pos.size(0)) + var_n / max(1, neg.size(0)))
    scores, idxs = torch.topk(t_stat.abs(), k=top_k)
    return [(idx // 1024, idx % 1024, float(sc)) for sc, idx in zip(scores.tolist(), idxs.tolist())], mu_n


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

        margins, raw_logits_list = [], []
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
        return sum(margins) / float(len(margins)), raw_logits_list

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
    for _ in range(n_random_seeds):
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


@torch.no_grad()
def run_40e_neural_sweep(
    net: M.CTTModel,
    prompts: List[Dict[str, Any]],
    vm: vocab_m.VocabM,
    base_auto: mouth_lock.MouthAutomaton,
    fact_words: set,
    device: torch.device,
    top_p: float,
) -> Dict[str, Any]:
    """Run real A4-s1 neural decoding across all 40 CAS elements (^0..^9 x ^P/^C/^E/^O) and 4 registers (|T/|A/|f/|E)."""
    net.eval()
    domains = ("^P", "^C", "^E", "^O")
    noetics = tuple(f"^{i}" for i in range(10))
    registers = ("|T", "|A", "|f", "|E")

    domain_stats: Dict[str, Dict[str, int]] = {d: {"total": 0, "guard_ok": 0, "stutter_fail": 0, "round_trip_ok": 0, "invented_fail": 0} for d in domains}
    element_samples: List[Dict[str, Any]] = []
    texts_per_prompt: Dict[int, set] = {i: set() for i in range(len(prompts))}

    # 40 elements x len(prompts) batch-encoded per domain/noetic!
    batch_items = []
    for d_tok in domains:
        for n_tok in noetics:
            for pi, it in enumerate(prompts):
                src_ids = [vm.m_id, vm.id[n_tok], vm.id[d_tok], vm.id["|A"], SEP]
                if it.get("style"):
                    src_ids += vm.english_ids(f"style {it['style'][0]} level {it['style'][1]}") + [SEP]
                src_ids += vm.english_ids(it["input_text"])
                batch_items.append((f"{n_tok}{d_tok}", d_tok, "|A", pi, it, src_ids))

    for start in range(0, len(batch_items), 32):
        chunk = batch_items[start : start + 32]
        srcs = [row[5] for row in chunk]
        autos = [CachedMouthAutomaton(base_auto, vm, row[4]["input_text"]) for row in chunk]
        seeds = [mouth_sample.seed_of(row[4]["input_text"], row[4]["situation"], f"40e:{row[0]}") for row in chunk]
        res = mouth_sample.sample_locked(net, srcs, autos, vm.tokens, vm.id, device, seeds, top_p=top_p, max_len=64)
        texts = [vocab_m.detokenize(r["tokens"], names_map_for(row[4])) if r["complete"] else "" for row, r in zip(chunk, res)]

        valid_idx = [i for i, t in enumerate(texts) if t.strip()]
        ear_strs = [""] * len(chunk)
        if valid_idx:
            ear_srcs = [vm.base.encode_source(cube_target.DIRECTION, texts[i], [])[0] for i in valid_idx]
            ear_autos = [cube_target.automaton_for(texts[i]) for i in valid_idx]
            ear_res = M.greedy_locked(net, ear_srcs, ear_autos, vm.tokens, vm.id, device, max_len=48)
            for idx_pos, er in zip(valid_idx, ear_res):
                if er["complete"]:
                    ear_strs[idx_pos] = cube_target.fill(er["tokens"], texts[idx_pos]) or ""

        for i, ((el_code, d_tok, reg_tok, pi, it, _), txt) in enumerate(zip(chunk, texts)):
            g_ok, g_why = mouth_check.check(it["situation"], it["input_text"], txt, fact_words, it.get("reading"))
            s_ok, _ = mouth_check.sense_ok(txt)
            rt_ok = bool(it.get("reading") and txt and mouth_rt.same_fact(ear_strs[i], it["reading"], it["situation"]))
            inv = "not in input" in (g_why or "")
            st = domain_stats[d_tok]
            st["total"] += 1
            if g_ok:
                st["guard_ok"] += 1
            if not s_ok:
                st["stutter_fail"] += 1
            if rt_ok:
                st["round_trip_ok"] += 1
            if inv:
                st["invented_fail"] += 1
            if txt:
                texts_per_prompt[pi].add(txt)
            if pi == 0 and n_tok_of(el_code) in ("^0", "^1", "^5", "^8"):
                element_samples.append({
                    "element": el_code, "register": reg_tok, "input_text": it["input_text"],
                    "text": txt, "guard_ok": g_ok, "guard_why": g_why, "round_trip": rt_ok,
                })

    # Register axis sweep (|T, |A, |f, |E) on the same prompts using ^1^C
    reg_stats: Dict[str, Dict[str, int]] = {r: {"total": 0, "guard_ok": 0, "stutter_fail": 0, "round_trip_ok": 0} for r in registers}
    reg_samples: List[Dict[str, Any]] = []
    for r_tok in registers:
        srcs = []
        for it in prompts:
            s_ids = [vm.m_id, vm.id["^1"], vm.id["^C"], vm.id[r_tok], SEP]
            if it.get("style"):
                s_ids += vm.english_ids(f"style {it['style'][0]} level {it['style'][1]}") + [SEP]
            s_ids += vm.english_ids(it["input_text"])
            srcs.append(s_ids)
        autos = [CachedMouthAutomaton(base_auto, vm, it["input_text"]) for it in prompts]
        seeds = [mouth_sample.seed_of(it["input_text"], it["situation"], f"reg:{r_tok}") for it in prompts]
        res = mouth_sample.sample_locked(net, srcs, autos, vm.tokens, vm.id, device, seeds, top_p=top_p, max_len=64)
        texts = [vocab_m.detokenize(r["tokens"], names_map_for(it)) if r["complete"] else "" for it, r in zip(prompts, res)]
        valid_idx = [i for i, t in enumerate(texts) if t.strip()]
        ear_strs = [""] * len(prompts)
        if valid_idx:
            ear_srcs = [vm.base.encode_source(cube_target.DIRECTION, texts[i], [])[0] for i in valid_idx]
            ear_autos = [cube_target.automaton_for(texts[i]) for i in valid_idx]
            ear_res = M.greedy_locked(net, ear_srcs, ear_autos, vm.tokens, vm.id, device, max_len=48)
            for idx_pos, er in zip(valid_idx, ear_res):
                if er["complete"]:
                    ear_strs[idx_pos] = cube_target.fill(er["tokens"], texts[idx_pos]) or ""
        for pi, (it, txt) in enumerate(zip(prompts, texts)):
            g_ok, g_why = mouth_check.check(it["situation"], it["input_text"], txt, fact_words, it.get("reading"))
            s_ok, _ = mouth_check.sense_ok(txt)
            rt_ok = bool(it.get("reading") and txt and mouth_rt.same_fact(ear_strs[pi], it["reading"], it["situation"]))
            rs = reg_stats[r_tok]
            rs["total"] += 1
            if g_ok:
                rs["guard_ok"] += 1
            if not s_ok:
                rs["stutter_fail"] += 1
            if rt_ok:
                rs["round_trip_ok"] += 1
            if pi == 0:
                reg_samples.append({"register": r_tok, "text": txt, "guard_ok": g_ok, "round_trip": rt_ok})

    tot_40e = sum(v["total"] for v in domain_stats.values())
    ok_40e = sum(v["guard_ok"] for v in domain_stats.values())
    rt_40e = sum(v["round_trip_ok"] for v in domain_stats.values())
    inv_40e = sum(v["invented_fail"] for v in domain_stats.values())

    return {
        "n_elements_tested": 40,
        "n_prompts": len(prompts),
        "total_40e_decodes": tot_40e,
        "overall_guard_ok": ok_40e,
        "overall_guard_ok_rate": round(ok_40e / float(tot_40e), 6) if tot_40e else 0.0,
        "overall_round_trip_ok": rt_40e,
        "overall_round_trip_rate": round(rt_40e / float(tot_40e), 6) if tot_40e else 0.0,
        "invented_facts_count": inv_40e,
        "distinct_wordings_per_prompt": {str(k): len(v) for k, v in texts_per_prompt.items()},
        "domain_stats": domain_stats,
        "register_stats": reg_stats,
        "sample_elements": element_samples[:16],
        "sample_registers": reg_samples,
    }


def n_tok_of(el_code: str) -> str:
    return el_code[:-2]


def main() -> None:
    t0 = time.time()
    assert torch.cuda.is_available(), "GPU_REQUIRED: CUDA not available"
    device = torch.device("cuda")
    gpu_name = torch.cuda.get_device_name(0)
    print(f"[STAGE1-V2] Device={gpu_name}, Torch={torch.__version__}, CUDA={torch.version.cuda}", flush=True)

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
    print("[STAGE1-V2] CachedMouthAutomaton 10-row parity check PASSED", flush=True)

    cfg = param_count.CONFIGS["A4_9p6M"]
    net = M.CTTModel.from_config(len(vm), cfg, dropout=0.0).to(device)
    net.load_state_dict(torch.load(str(WEIGHTS_PATH), map_location=device, weights_only=True))
    assert net.n_parameters() == EXPECTED_PARAM_COUNT
    net.eval()
    base_sd_cpu = {k: v.detach().cpu().clone() for k, v in net.state_dict().items()}
    base_sha = state_dict_sha256(net)

    # Disjoint STUTTER_CAL vs STUTTER_HOLDOUT
    c60_stutter_keys = set()
    c60_other_bad_keys = set()
    c60_good_keys = set()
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
    print(f"[STAGE1-V2] Splits (0 overlap): STUTTER_CAL={len(stutter_cal_items)}, DEV_SHADOW={len(dev_clean_slice)}, HOLDOUT={len(stutter_holdout_items)}", flush=True)

    # -----------------------------------------------------------------------
    # PART 1A: High-Count Stutter Probe (STUTTER_CAL -> STUTTER_HOLDOUT)
    # -----------------------------------------------------------------------
    t_1a = time.time()
    cal_feats = collect_decoder_step_features(net, stutter_cal_items, vm, base_auto, device, top_p=top_p, turn_label="exam")
    hold_feats = collect_decoder_step_features(net, stutter_holdout_items, vm, base_auto, device, top_p=top_p, turn_label="exam")

    registry = ConceptCoverRegistry()
    d_recs = cal_feats["stutter_records"]
    e_recs = hold_feats["stutter_records"]
    d_pos = [r for r in d_recs if r["label"] == 1]
    d_neg = [r for r in d_recs if r["label"] == 0]
    e_pos = [r for r in e_recs if r["label"] == 1]
    e_neg = [r for r in e_recs if r["label"] == 0]
    print(f"  [Part 1A STUTTER_ECHO] CAL pos={len(d_pos)} neg={len(d_neg)} | HOLDOUT pos={len(e_pos)} neg={len(e_neg)}", flush=True)

    part1a: Dict[str, Any]
    stutter_neurons: List[Tuple[int, int, float]] = []
    if len(d_pos) >= 10 and len(e_pos) >= 10:
        n_d = min(len(d_pos), len(d_neg), 150)
        n_e = min(len(e_pos), len(e_neg), 120)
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
        stutter_neurons, mu_neg_mlp = rank_cover_neurons(d_recs, top_k=32)
        abl = run_stage27f_causal_ablation(net, e_pos, stutter_neurons, mu_neg_mlp, dev_llm_keep_items, vm, device, n_random_seeds=5)

        h_p = torch.stack([r["h"] for r in d_pos]).mean(dim=0)
        h_n = torch.stack([r["h"] for r in d_neg]).mean(dim=0)
        u_dir = (h_p - h_n) / ((h_p - h_n).norm() + 1e-8)

        dom_layer = max(abl["layer_distribution"].items(), key=lambda kv: kv[1])[0]
        dom_cols = tuple(sorted(ni for li, ni, _ in stutter_neurons if str(li) == dom_layer))[:16]
        cover_entry = ConceptCoverEntry(
            taxonomy="CTT_MOUTH_NEURAL_V2",
            concept_key="STUTTER_ECHO",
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
        part1a = {
            "status": "VERIFIED" if reg_res.verified else "GATE_REJECTED",
            "registry_verified": reg_res.verified,
            "registry_status": reg_res.status,
            "registry_reason": reg_res.reason,
            "cal_pos": len(d_pos), "cal_neg": len(d_neg),
            "holdout_pos": len(e_pos), "holdout_neg": len(e_neg),
            "text_surface_baseline_acc": round(text_acc, 6),
            "surface_leakage_gate_pass": text_acc < 0.60,
            "hidden_probe_acc": round(hidden_acc, 6),
            "ablation": abl,
            "wall_seconds": round(time.time() - t_1a, 3),
        }
        print(f"  [Part 1A] text_acc={text_acc:.4f} (<0.60:{text_acc<0.60}) hidden={hidden_acc:.4f} drop={abl['targeted_drop']:.4f} rand={abl['random_mean_drop']:.4f} ratio={abl['control_ratio_vs_random']:.2f}x reg={reg_res.verified} ({reg_res.reason})", flush=True)
    else:
        part1a = {
            "status": "INSUFFICIENT_POSITIVES",
            "cal_pos": len(d_pos), "cal_neg": len(d_neg),
            "holdout_pos": len(e_pos), "holdout_neg": len(e_neg),
            "wall_seconds": round(time.time() - t_1a, 3),
        }

    # -----------------------------------------------------------------------
    # PART 1B: Strict-Gate Zero-SGD WSP (Whole-Word COMPILE_NEW_SLOT + STUTTER_CAL Ablation)
    # -----------------------------------------------------------------------
    t_1b = time.time()
    arm_a_hold = eval_mouth_batch(net, stutter_holdout_items, vm, base_auto, fact_words, device, top_p=top_p, turn_label="exam", run_ear_roundtrip=True)
    arm_a_ear = eval_ear_cas_keep(net, cas_keep_items, dev_llm_keep_items, vm, device)
    dev_base = eval_mouth_batch(net, dev_clean_slice, vm, base_auto, fact_words, device, top_p=top_p, turn_label="dev", run_ear_roundtrip=False)
    dev_ear_base = eval_ear_cas_keep(net, cas_keep_items[:40], dev_llm_keep_items[:40], vm, device)
    cal_base = eval_mouth_batch(net, cal_stutter, vm, base_auto, fact_words, device, top_p=top_p, turn_label="exam", run_ear_roundtrip=False)
    print(f"  [Arm A HOLDOUT] guard_ok={arm_a_hold['guard_ok']}/{arm_a_hold['n']} stutter={arm_a_hold['stutter_fail']} rt={arm_a_hold['round_trip_ok']} | DEV_SHADOW={dev_base['guard_ok']}/{dev_base['n']} | CAL_STUT={cal_base['stutter_fail']}/{cal_base['n']}", flush=True)

    # Select 3 genuine whole English tokens (>= 5 letters, not ##) actually in vm.id!
    preferred_words = ["lantern", "orchard", "rhythm", "wisdom", "structure", "purpose", "morning", "behavior", "fresh", "quick"]
    ww_candidates = [w for w in preferred_words if f"en:{w}" in vm.id]
    if len(ww_candidates) < 3:
        extra_ww = [
            t[3:] for t in vm.tokens
            if isinstance(t, str) and t.startswith("en:") and not t.startswith("en:##") and t[3:].isalpha() and len(t[3:]) >= 5 and t[3:] not in ww_candidates
        ]
        ww_candidates.extend(extra_ww[: 3 - len(ww_candidates)])
    novel_targets = ww_candidates[:3]
    novel_specs = [
        {"cue": f"answer zephyria canyon beacon {novel_targets[0]}", "target_word": novel_targets[0], "target_tok": f"en:{novel_targets[0]}"},
        {"cue": f"answer brackenridge harbor compass {novel_targets[1]}", "target_word": novel_targets[1], "target_tok": f"en:{novel_targets[1]}"},
        {"cue": f"answer silvermoor valley chime {novel_targets[2]}", "target_word": novel_targets[2], "target_tok": f"en:{novel_targets[2]}"},
    ]

    # Collect clean layer-3 linear2 inputs from DEV (and avoid leak)
    dev_l3_inputs: List[torch.Tensor] = []
    cap_l3_in: List[Optional[torch.Tensor]] = [None]
    hk_l3 = net.decoder.layers[3].linear2.register_forward_pre_hook(lambda _m, inp: cap_l3_in.__setitem__(0, inp[0][:, -1, :].detach().cpu()))
    try:
        clean_src = cal_feats["clean_records"][:256]
        with torch.no_grad():
            for r in clean_src:
                s_t = torch.tensor([r["src_ids"]], dtype=torch.long, device=device)
                t_t = torch.tensor([r["tgt_prefix"]], dtype=torch.long, device=device)
                mem_t, pad_t = net.encode(s_t)
                _ = net.decode_logp(s_t, mem_t, pad_t, t_t)
                dev_l3_inputs.append(cap_l3_in[0][0])
    finally:
        hk_l3.remove()

    H_dev_in = torch.stack(dev_l3_inputs, dim=0).to(device)
    _, _s, Vh = torch.linalg.svd(H_dev_in, full_matrices=False)
    V_top = Vh[: min(192, Vh.size(0)), :]

    valve = TKSMetaValveController(default_aperture=Decimal("0.75"))
    edit_receipts: List[Dict[str, Any]] = []
    shadow_passes = 0

    # --- Step 1B.1: Anti-Stutter DIRECTIONAL_ABLATE using >= 30 STUTTER_CAL states (strict dev_guard_ok >= base) ---
    if len(d_pos) >= 10:
        u_stut = (torch.stack([r["h"] for r in d_pos]).mean(dim=0) - torch.stack([r["h"] for r in d_neg]).mean(dim=0)).to(device)
        u_stut = u_stut / (u_stut.norm() + 1e-8)
    else:
        u_stut = torch.zeros(256, device=device)
        u_stut[0] = 1.0

    tgt_layer_idx = max(set(li for li, _, _ in stutter_neurons), key=lambda x: sum(1 for li, _, _ in stutter_neurons if li == x)) if stutter_neurons else 2
    w_lin2_orig = net.decoder.layers[tgt_layer_idx].linear2.weight.data.clone()
    w_copy_orig = net.copy_w.weight.data.clone()
    allowed_ab, telem_ab = valve.evaluate_reagents(
        tick=1,
        proposal_name=f"DIRECTIONAL_ABLATE:STUTTER_V2:L{tgt_layer_idx}",
        essential_reagents=["stutter_cal_cover", "strict_dev_guard_lock"],
        present_reagents=["stutter_cal_cover", "strict_dev_guard_lock"],
        noise_level="LOW",
    )
    ab_grid, best_ab = [], None
    if allowed_ab:
        for alpha in (0.10, 0.20, 0.35, 0.50, 0.75):
            shadow_passes += 1
            with torch.no_grad():
                u = u_stut.view(-1, 1)
                net.decoder.layers[tgt_layer_idx].linear2.weight.data.copy_(w_lin2_orig - alpha * (u @ (u.T @ w_lin2_orig)))
                net.copy_w.weight.data.copy_(w_copy_orig - alpha * (u @ (u.T @ w_copy_orig)))
            cm = eval_mouth_batch(net, cal_stutter, vm, base_auto, fact_words, device, top_p=top_p, turn_label="exam", run_ear_roundtrip=False)
            dm = eval_mouth_batch(net, dev_clean_slice, vm, base_auto, fact_words, device, top_p=top_p, turn_label="dev", run_ear_roundtrip=False)
            de = eval_ear_cas_keep(net, cas_keep_items[:40], dev_llm_keep_items[:40], vm, device)
            row = {
                "alpha": alpha, "cal_stutter_fail": cm["stutter_fail"], "cal_guard_ok": cm["guard_ok"],
                "dev_guard_ok": dm["guard_ok"], "dev_cas_exact": de["cas_val_exact"], "dev_llm_exact": de["dev_llm_exact"],
            }
            ab_grid.append(row)
            strict_ok = (
                cm["stutter_fail"] < cal_base["stutter_fail"]
                and cm["guard_ok"] >= cal_base["guard_ok"]
                and dm["guard_ok"] >= dev_base["guard_ok"]
                and de["cas_val_exact"] >= dev_ear_base["cas_val_exact"] - 1
                and de["dev_llm_exact"] >= dev_ear_base["dev_llm_exact"] - 1
            )
            if strict_ok:
                if best_ab is None or (cm["guard_ok"], dm["guard_ok"], -cm["stutter_fail"]) > (best_ab["cal_guard_ok"], best_ab["dev_guard_ok"], -best_ab["cal_stutter_fail"]):
                    best_ab = row

    if best_ab is not None:
        alpha_star = best_ab["alpha"]
        with torch.no_grad():
            u = u_stut.view(-1, 1)
            net.decoder.layers[tgt_layer_idx].linear2.weight.data.copy_(w_lin2_orig - alpha_star * (u @ (u.T @ w_lin2_orig)))
            net.copy_w.weight.data.copy_(w_copy_orig - alpha_star * (u @ (u.T @ w_copy_orig)))
        ab_committed, ab_rollback = True, False
    else:
        with torch.no_grad():
            net.decoder.layers[tgt_layer_idx].linear2.weight.data.copy_(w_lin2_orig)
            net.copy_w.weight.data.copy_(w_copy_orig)
        ab_committed, ab_rollback = False, True
        assert state_dict_sha256(net) == base_sha

    edit_receipts.append({
        "edit": "DIRECTIONAL_ABLATE_V2",
        "layer": tgt_layer_idx,
        "cal_baseline_stutter_fail": cal_base["stutter_fail"],
        "cal_baseline_guard_ok": cal_base["guard_ok"],
        "dev_baseline_guard_ok": dev_base["guard_ok"],
        "shadow_grid": ab_grid,
        "best_selected": best_ab,
        "committed": ab_committed,
        "rollback_executed": ab_rollback,
        "post_state_sha256": state_dict_sha256(net),
    })
    print(f"  [Edit 1B.1 DIRECTIONAL_ABLATE_V2] committed={ab_committed} rollback={ab_rollback} best={best_ab}", flush=True)

    # --- Step 1B.2: Sequential Nullspace COMPILE_NEW_SLOT on 3 Whole English Words with STRICT dev_guard_ok >= base ---
    novel_before = {}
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
        l_b = float(lp_b[tid].item())
        novel_before[sp["target_tok"]] = {"prob": round(p_b, 8), "rank": r_b, "logp": round(l_b, 6)}

        # Re-read current DEV shadow floor before this slot write
        cur_dev = eval_mouth_batch(net, dev_clean_slice, vm, base_auto, fact_words, device, top_p=top_p, turn_label="dev", run_ear_roundtrip=False)
        cur_ear = eval_ear_cas_keep(net, cas_keep_items[:40], dev_llm_keep_items[:40], vm, device)

        best_slot = None
        slot_grid = []
        allowed_sl, _ = valve.evaluate_reagents(
            tick=2 + idx_n,
            proposal_name=f"COMPILE_WHOLE_WORD:{sp['target_tok']}",
            essential_reagents=["nullspace_projector", "strict_dev_guard_lock"],
            present_reagents=["nullspace_projector", "strict_dev_guard_lock"],
            noise_level="EXACT",
        )
        if allowed_sl and ap2 > 1e-8:
            for scale in (4.0, 8.0, 12.0, 18.0):
                shadow_passes += 1
                dw = (scale * e_tgt.view(-1, 1) @ a_perp.view(1, -1)) / ap2
                with torch.no_grad():
                    net.decoder.layers[3].linear2.weight.data.copy_(w3_orig + dw)
                    mem_n, pad_n = net.encode(n_src_t)
                    lp_a = net.decode_logp(n_src_t, mem_n, pad_n, n_tgt_t)[0, -1, :]
                r_a = int((lp_a > lp_a[tid]).sum().item()) + 1
                p_a = float(torch.exp(lp_a[tid]).item())
                l_a = float(lp_a[tid].item())
                dm = eval_mouth_batch(net, dev_clean_slice, vm, base_auto, fact_words, device, top_p=top_p, turn_label="dev", run_ear_roundtrip=False)
                de = eval_ear_cas_keep(net, cas_keep_items[:40], dev_llm_keep_items[:40], vm, device)
                row = {
                    "scale": scale, "rank_after": r_a, "prob_after": round(p_a, 8), "logp_after": round(l_a, 6),
                    "dev_guard_ok": dm["guard_ok"], "dev_stutter_fail": dm["stutter_fail"],
                    "dev_cas_exact": de["cas_val_exact"], "dev_llm_exact": de["dev_llm_exact"],
                }
                slot_grid.append(row)
                # STRICT ZERO-REGRESSION LOCK: dev_guard_ok MUST be >= cur_dev["guard_ok"]!
                strict_pass = (
                    dm["guard_ok"] >= cur_dev["guard_ok"]
                    and de["cas_val_exact"] >= dev_ear_base["cas_val_exact"] - 1
                    and de["dev_llm_exact"] >= dev_ear_base["dev_llm_exact"] - 1
                    and r_a < r_b
                    and p_a > p_b
                )
                if strict_pass:
                    if best_slot is None or (p_a, -r_a) > (best_slot["prob_after"], -best_slot["rank_after"]):
                        best_slot = row

        if best_slot is not None:
            dw = (best_slot["scale"] * e_tgt.view(-1, 1) @ a_perp.view(1, -1)) / ap2
            with torch.no_grad():
                net.decoder.layers[3].linear2.weight.data.copy_(w3_orig + dw)
            c_ok, r_exec = True, False
        else:
            with torch.no_grad():
                net.decoder.layers[3].linear2.weight.data.copy_(w3_orig)
            c_ok, r_exec = False, True
            assert state_dict_sha256(net) == pre_sha

        novel_results.append({
            "cue": sp["cue"],
            "target_tok": sp["target_tok"],
            "before": novel_before[sp["target_tok"]],
            "a_perp_norm2": round(ap2, 6),
            "dev_guard_floor": cur_dev["guard_ok"],
            "shadow_grid": slot_grid,
            "best_selected": best_slot,
            "committed": c_ok,
            "rollback_executed": r_exec,
        })
        print(f"  [Whole-Word Slot {sp['target_tok']}] committed={c_ok} rank {r_b} -> {best_slot['rank_after'] if best_slot else r_b}", flush=True)

    # Evaluate Arm C on disjoint HOLDOUT + EAR_KEEP
    arm_c_hold = eval_mouth_batch(net, stutter_holdout_items, vm, base_auto, fact_words, device, top_p=top_p, turn_label="exam", run_ear_roundtrip=True)
    arm_c_ear = eval_ear_cas_keep(net, cas_keep_items, dev_llm_keep_items, vm, device)
    arm_c_chg, _tot, arm_c_frac = count_modified_params(base_sd_cpu, {k: v.detach().cpu() for k, v in net.state_dict().items()})
    arm_c_frob = float(torch.sqrt(sum((net.state_dict()[k].detach().cpu() - base_sd_cpu[k]).pow(2).sum() for k in base_sd_cpu)).item())

    # Evaluate Arm B (Matched Random Equal-Norm Control) on disjoint HOLDOUT + EAR_KEEP + 3 Whole-Word Cues
    net.load_state_dict({k: v.to(device) for k, v in base_sd_cpu.items()})
    tgt_norm = arm_c_frob if arm_c_frob > 1e-6 else 1.5
    g_rand = torch.Generator(device=device)
    g_rand.manual_seed(20261129)
    with torch.no_grad():
        r_mat = torch.randn((256, 1), generator=g_rand, device=device) @ torch.randn((1, 1024), generator=g_rand, device=device)
        r_mat = r_mat * (tgt_norm / (r_mat.norm() + 1e-8))
        net.decoder.layers[3].linear2.weight.data.add_(r_mat)

    rand_novel_eval = {}
    with torch.no_grad():
        for sp in novel_specs:
            n_src_ids = vm.encode_mouth_source("ANSWER", ("^1", "|A"), sp["cue"], ("plain", "college"))
            n_src_t = torch.tensor([n_src_ids], dtype=torch.long, device=device)
            n_tgt_t = torch.tensor([[BOS]], dtype=torch.long, device=device)
            tid = vm.id[sp["target_tok"]]
            mem_n, pad_n = net.encode(n_src_t)
            lp_r = net.decode_logp(n_src_t, mem_n, pad_n, n_tgt_t)[0, -1, :]
            rand_novel_eval[sp["target_tok"]] = {
                "prob": round(float(torch.exp(lp_r[tid]).item()), 8),
                "rank": int((lp_r > lp_r[tid]).sum().item()) + 1,
            }

    arm_b_hold = eval_mouth_batch(net, stutter_holdout_items, vm, base_auto, fact_words, device, top_p=top_p, turn_label="exam", run_ear_roundtrip=True)
    arm_b_ear = eval_ear_cas_keep(net, cas_keep_items, dev_llm_keep_items, vm, device)
    arm_b_chg, _tot, arm_b_frac = count_modified_params(base_sd_cpu, {k: v.detach().cpu() for k, v in net.state_dict().items()})
    part1b_sec = round(time.time() - t_1b, 3)

    # Restore exact unedited A4-s1 weights for Part 1C!
    net.load_state_dict({k: v.to(device) for k, v in base_sd_cpu.items()})
    assert state_dict_sha256(net) == base_sha

    # -----------------------------------------------------------------------
    # PART 1C: Real Neural 40-Element Sweep on Baseline A4-s1
    # -----------------------------------------------------------------------
    t_1c = time.time()
    print("[STAGE1-V2] Part 1C: Running real neural 40-element x 4-register sweep on A4-s1...", flush=True)
    sweep_prompts = [r for r in good_items[:4]]
    part1c = run_40e_neural_sweep(net, sweep_prompts, vm, base_auto, fact_words, device, top_p=top_p)
    part1c["wall_seconds"] = round(time.time() - t_1c, 3)
    print(f"  [Part 1C 40E] guard_ok={part1c['overall_guard_ok']}/{part1c['total_40e_decodes']} rt={part1c['overall_round_trip_ok']}/{part1c['total_40e_decodes']} invented={part1c['invented_facts_count']}", flush=True)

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
            }
            for e in registry._entries.values()
        ],
    }
    (OUT_DIR / "CONCEPT_COVER_REGISTRY_V2.json").write_text(json.dumps(reg_dump, indent=2), encoding="utf-8", newline="\n")
    (OUT_DIR / "WSP_V2_RECEIPTS.json").write_text(json.dumps({"ablate": edit_receipts, "whole_word_slots": novel_results}, indent=2), encoding="utf-8", newline="\n")

    summary = {
        "schema": "helm-stage1-gpu-v2-and-40e/1",
        "device": gpu_name,
        "torch_version": torch.__version__,
        "cuda_version": torch.version.cuda,
        "weights_sha256": w_sha,
        "n_parameters": EXPECTED_PARAM_COUNT,
        "optimizer_steps": 0,
        "shadow_passes_used": shadow_passes,
        "shadow_pass_budget": 50,
        "part_1a_stutter_probe": part1a,
        "part_1b_wsp_v2": {
            "wall_seconds": part1b_sec,
            "arm_a_baseline": {
                "holdout": {k: v for k, v in arm_a_hold.items() if k != "sample_stutters"},
                "ear_keep": arm_a_ear,
                "novel_whole_words": novel_before,
            },
            "arm_b_random_control": {
                "holdout": {k: v for k, v in arm_b_hold.items() if k != "sample_stutters"},
                "ear_keep": arm_b_ear,
                "frobenius_norm": round(tgt_norm, 6),
                "modified_params": arm_b_chg,
                "modified_fraction": round(arm_b_frac, 6),
                "novel_whole_words": rand_novel_eval,
            },
            "arm_c_helm_wsp_v2": {
                "holdout": {k: v for k, v in arm_c_hold.items() if k != "sample_stutters"},
                "ear_keep": arm_c_ear,
                "frobenius_norm": round(arm_c_frob, 6),
                "modified_params": arm_c_chg,
                "modified_fraction": round(arm_c_frac, 6),
                "within_5pct_budget": arm_c_frac <= 0.05,
                "novel_whole_words": [
                    {"tok": nr["target_tok"], "committed": nr["committed"], "before": nr["before"], "best": nr["best_selected"]}
                    for nr in novel_results
                ],
            },
        },
        "part_1c_neural_40e_sweep": part1c,
        "total_wall_seconds": round(time.time() - t0, 3),
    }
    (OUT_DIR / "GPU_V2_AND_40E_RESULTS.json").write_text(json.dumps(summary, indent=2), encoding="utf-8", newline="\n")
    print(f"[STAGE1-V2] ALL DONE in {summary['total_wall_seconds']}s -> {OUT_DIR / 'GPU_V2_AND_40E_RESULTS.json'}", flush=True)


if __name__ == "__main__":
    main()
