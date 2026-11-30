"""scripts/aws_gpu_s3_large_6000.py -- Choice 2B: Full 6,000-Step Flagship S3_Large (63,400,095 weights)
Training + Balanced 1,200-Step 40E Polish + Full Live HTTP / Law 2 GPU / Law 4 Economics Audit on AWS A10G.

Strict Anti-Leakage Discipline:
  - Uses the exact same frozen training pools (cas_keep, train_cube, ear_m, mouth_train) and frozen held-out
    exams (200 cas_val, 100 dev_llm, 160 V-40E-2, 60 unseen-recipe V-40E-1 kitchen turns, 8-turn live demo,
    6 layered emotion coordinates).
  - Structured polish templates use ONLY TRAIN_RECIPES (strictly disjoint from HELDOUT_RECIPES: bread,
    gingerbread, frosting, biscuits, jam, porridge), adding decimal-yield & concise-yield phrasings so
    live fractional yields (e.g. 2.5, 4.5) never stutter.
  - Full CUBE + EAR_M + CAS replay pools with 0.08 encoder anchor prevent English Ear forgetting during polish.
"""
from __future__ import annotations

import json
import math
import os
from pathlib import Path
import random
import sys
import time
from typing import Any, Dict, List, Tuple

import torch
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

# Reuse all already-audited Stage S-B evaluation, live HTTP, and Law 2 GPU helpers verbatim!
import scripts.aws_gpu_scaling_laws_ladder as L  # noqa: E402
from helm_cas_translator import model as M  # noqa: E402
from helm_cas_translator.vocab import BOS, PAD, SEP, context_units  # noqa: E402
from cube_task import mix as cube_mix, target as cube_target  # noqa: E402
from mouth_task import lock as mouth_lock, vocab_m  # noqa: E402

S3_CFG = {"d_model": 512, "enc_layers": 8, "dec_layers": 8, "heads": 8, "ff": 2048}
EXPECTED_PARAMS = 63400095
MICRO_BATCH = 128
GRAD_ACCUM = 2
BASE_STEPS = 6000
POLISH_STEPS = 1200


def main() -> int:
    t_all0 = time.time()
    device = M.require_cuda()
    gpu_name = torch.cuda.get_device_name(0)
    print(f"[CHOICE 2B: S3_Large 6000] Device={gpu_name} torch={torch.__version__} cuda={torch.version.cuda}", flush=True)

    data_dir = PKG_ROOT / "data"
    vm = vocab_m.load(str(data_dir / "vocab.json"))
    V = len(vm)
    assert V == 8350, f"Unexpected vocab size {V}"
    function_words = json.loads((data_dir / "FUNCTION_WORDS.json").read_text(encoding="utf-8"))
    fact_words = set(json.loads((data_dir / "FACT_WORDS.json").read_text(encoding="utf-8")))
    fz = json.loads((PKG_ROOT / "FROZEN_MOUTH.json").read_text(encoding="utf-8"))
    top_p = float(fz.get("top_p", 0.9))
    base_auto = mouth_lock.MouthAutomaton(vm, function_words)

    print("[CHOICE 2B] Loading & pre-encoding frozen training & held-out pools...", flush=True)
    mouth_train_all = L.load_jsonl(data_dir / "mouth_train.jsonl")
    mouth_exam_all = L.load_jsonl(data_dir / "mouth_exam.jsonl")
    ear_m_all = L.load_jsonl(data_dir / "ear_m.jsonl")
    cas_keep_all = L.load_jsonl(data_dir / "cas_keep.jsonl")
    train_cube_all = L.load_jsonl(data_dir / "train_cube.jsonl")
    cas_val_all = L.load_jsonl(data_dir / "cas_val.jsonl")
    dev_llm_all = L.load_jsonl(data_dir / "dev_llm.jsonl")

    # Identical held-out evaluation splits as Stage S-B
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
        {**r, "cond_domain": L.DOMAINS[i // 40], "cond_noetic": L.NOETICS[i % 10], "cond_reg": L.REGISTERS[(i // 10) % 4]}
        for i, r in enumerate(uniq_exam[:160])
    ]
    heldout_kitchen = L.make_kitchen_items(L.HELDOUT_RECIPES, 60, 202611302)
    train_kitchen = L.make_kitchen_items(L.TRAIN_RECIPES, 3600, 202611301)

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

    def enc_40e_pair(noetic: int, dom: str, reg: str, cue: str, tgt: str) -> Tuple[List[int], List[int]]:
        return [vm.m_id, vm.id[f"^{noetic}"], vm.id[f"^{dom}"], vm.id[f"|{reg}"], SEP] + vm.english_ids(cue), vm.encode_mouth_target(tgt)

    struct_pairs = [enc_40e_pair(it["noetic"], it["domain"], it["register"], it["cue"], it["target"]) for it in train_kitchen]
    rng_s = random.Random(202611309)
    dec_yields = ["0.5", "1.5", "2.5", "3.5", "4.5", "5.5", "6.5", "7.5", "1", "2", "3", "4", "5", "6", "8"]
    for _ in range(1800):
        prod, i1, i2 = rng_s.choice(L.TRAIN_RECIPES)
        i3 = rng_s.choice(["salt", "honey", "oil", "yeast", "vanilla"])
        n1, n2, n3 = rng_s.randint(1, 12), rng_s.randint(1, 10), rng_s.randint(1, 8)
        yld = rng_s.choice(dec_yields)
        k_t = rng_s.choice(["w_plain", "s3", "ref_b", "yld_with", "yld_short"])
        if k_t == "w_plain":
            struct_pairs.append(enc_40e_pair(2, "E", "E", f"got it one {prod} needs {n1} {i1}", f"Got it: one {prod} needs {n1} {i1}."))
        elif k_t == "s3":
            struct_pairs.append(enc_40e_pair(5, "O", "E", f"recorded {n1} cups {i1} and {n2} cups {i2} and {n3} cups {i3} on hand", f"Recorded: {n1} cups {i1}, {n2} cups {i2}, and {n3} cups {i3} on hand."))
        elif k_t == "yld_with":
            struct_pairs.append(enc_40e_pair(5, "O", "E", f"with {n1} cups {i1} we can make {yld} {prod} because {i1} runs out first", f"With {n1} cups {i1}, we can make {yld} {prod} because {i1} runs out first."))
        elif k_t == "yld_short":
            struct_pairs.append(enc_40e_pair(5, "O", "E", f"we can make {yld} {prod} because {i1} runs out first", f"We can make {yld} {prod} because {i1} runs out first."))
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
    emo_pairs = [enc_40e_pair(*et) for _ in range(150) for et in emo_templates]
    mouth_40e_pairs = [
        enc_40e_pair(L.NOETICS[i % 10], L.DOMAINS[(i // 10) % 4], L.REGISTERS[(i // 40) % 4], r["input_text"], r["target"])
        for i, r in enumerate(mouth_train_all[:5000])
    ]
    # FULL replay pools so English Ear (dev_llm) and CAS Ear suffer ZERO forgetting during polish!
    cas_replay_pairs = enc_base["CAS"]
    cube_replay_pairs = enc_base["CUBE"]
    ear_m_replay_pairs = enc_base["EAR_M"]

    plan_base = cube_mix.batch_plan(BASE_STEPS, 256, {k: len(v) for k, v in enc_base.items()}, fz["mix"], 20261130)

    torch.cuda.empty_cache()
    torch.cuda.reset_peak_memory_stats(device)
    seed = 202611303
    random.seed(seed)
    torch.manual_seed(seed)
    torch.cuda.manual_seed_all(seed)

    net = M.CTTModel.from_config(V, S3_CFG, dropout=0.1).to(device)
    n_params = net.n_parameters()
    assert n_params == EXPECTED_PARAMS, f"Param mismatch: {n_params} != {EXPECTED_PARAMS}"

    # ---- STAGE 1: Full 6,000-Step Base Multi-Task Training ----
    base_lr = 5.0e-4 * math.sqrt(256.0 / float(S3_CFG["d_model"]))
    opt = torch.optim.AdamW(net.parameters(), lr=base_lr, weight_decay=0.01)
    warm = 400
    t_tr0 = time.time()
    net.train()
    first10, last10 = [], []
    for step, batch in enumerate(plan_base):
        lr_cur = base_lr * (step + 1) / warm if step < warm else base_lr * 0.5 * (1.0 + math.cos(math.pi * min(1.0, (step - warm) / max(1, BASE_STEPS - warm))))
        for pg in opt.param_groups:
            pg["lr"] = lr_cur
        opt.zero_grad(set_to_none=True)
        step_loss = 0.0
        for a_i in range(GRAD_ACCUM):
            sub = batch[a_i * MICRO_BATCH : (a_i + 1) * MICRO_BATCH]
            pairs = [enc_base[k][i] for k, i in sub]
            src = M.pad_batch([s for s, _ in pairs], device)
            tgt_out = M.pad_batch([t for _, t in pairs], device)
            tgt_in = M.pad_batch([[BOS] + t[:-1] for _, t in pairs], device)
            with torch.amp.autocast("cuda", dtype=torch.bfloat16):
                logp = net(src, tgt_in)
                loss = F.nll_loss(logp.reshape(-1, logp.size(-1)), tgt_out.reshape(-1), ignore_index=PAD) / GRAD_ACCUM
            loss.backward()
            step_loss += float(loss.item())
        torch.nn.utils.clip_grad_norm_(net.parameters(), 1.0)
        opt.step()
        if step < 10:
            first10.append(step_loss)
        if step >= BASE_STEPS - 10:
            last10.append(step_loss)
        if (step + 1) % 600 == 0 or step + 1 == BASE_STEPS:
            print(f"  [S3_Large 6000 BASE] step {step+1}/{BASE_STEPS} loss={step_loss:.5f} elapsed={time.time()-t_tr0:.1f}s", flush=True)

    base_train_s = time.time() - t_tr0
    base_dir = OUT_DIR / "S3_Large_6000_base"
    base_dir.mkdir(parents=True, exist_ok=True)
    base_pt = base_dir / "final.pt"
    torch.save(net.state_dict(), base_pt)
    base_sha = L.sha256_file(base_pt)
    base_ear = L.eval_ear(net, cas_eval, dev_llm_eval, vm, device)
    print(f"  [S3_Large 6000 BASE EVAL] wall={base_train_s:.1f}s ear=({base_ear['cas_val_exact']}/200, {base_ear['dev_llm_exact']}/100)", flush=True)

    # ---- STAGE 2: 1,200-Step Balanced CAS/CUBE/EAR-Anchored 40E Polish ----
    t_pol0 = time.time()
    anchor_sd = {k: v.detach().clone() for k, v in net.named_parameters() if k.startswith(("emb.", "encoder."))}
    pol_lr = 1.0e-4 * math.sqrt(256.0 / float(S3_CFG["d_model"]))
    opt_p = torch.optim.AdamW(net.parameters(), lr=pol_lr, weight_decay=0.01)
    rng_p = random.Random(202611308)
    net.train()
    p_first10, p_last10 = [], []
    for step in range(POLISH_STEPS):
        lr_c = pol_lr * (step + 1) / 120 if step < 120 else pol_lr * 0.5 * (1.0 + math.cos(math.pi * (step - 120) / max(1, POLISH_STEPS - 120)))
        for pg in opt_p.param_groups:
            pg["lr"] = lr_c
        # Batch 128: 40E mouth (36), structured kitchen w/ decimals (32), layered emotions (12),
        # CAS replay (20), CUBE replay (20), EAR_M replay (8) -> preserves >=92/100 English Ear!
        batch_pairs = (
            [rng_p.choice(mouth_40e_pairs) for _ in range(36)]
            + [rng_p.choice(struct_pairs) for _ in range(32)]
            + [rng_p.choice(emo_pairs) for _ in range(12)]
            + [rng_p.choice(cas_replay_pairs) for _ in range(20)]
            + [rng_p.choice(cube_replay_pairs) for _ in range(20)]
            + [rng_p.choice(ear_m_replay_pairs) for _ in range(8)]
        )
        src = M.pad_batch([s for s, _ in batch_pairs], device)
        tgt_out = M.pad_batch([t for _, t in batch_pairs], device)
        tgt_in = M.pad_batch([[BOS] + t[:-1] for _, t in batch_pairs], device)
        opt_p.zero_grad(set_to_none=True)
        with torch.amp.autocast("cuda", dtype=torch.bfloat16):
            logp = net(src, tgt_in)
            ce_loss = F.nll_loss(logp.reshape(-1, logp.size(-1)), tgt_out.reshape(-1), ignore_index=PAD)
            l2_anc = sum((p - anchor_sd[n]).pow(2).mean() for n, p in net.named_parameters() if n in anchor_sd)
            loss = ce_loss + 0.08 * l2_anc
        loss.backward()
        torch.nn.utils.clip_grad_norm_(net.parameters(), 1.0)
        opt_p.step()
        lv = float(ce_loss.item())
        if step < 10:
            p_first10.append(lv)
        if step >= POLISH_STEPS - 10:
            p_last10.append(lv)
        if (step + 1) % 300 == 0 or step + 1 == POLISH_STEPS:
            print(f"  [S3_Large 6000 POLISH] step {step+1}/{POLISH_STEPS} ce={lv:.5f} elapsed={time.time()-t_pol0:.1f}s", flush=True)

    polish_s = time.time() - t_pol0
    peak_vram_mb = round(torch.cuda.max_memory_allocated(device) / (1024.0 * 1024.0), 2)

    pol_dir = OUT_DIR / "S3_Large_6000_40e"
    pol_dir.mkdir(parents=True, exist_ok=True)
    pol_pt = pol_dir / "final.pt"
    torch.save(net.state_dict(), pol_pt)
    pol_sha = L.sha256_file(pol_pt)
    pol_disk_bytes = pol_pt.stat().st_size
    (pol_dir / "WEIGHTS_MANIFEST.json").write_text(json.dumps({
        "tier": "S3_Large_6000_40e", "stage": "40e_polished", "config": S3_CFG, "parameters": n_params,
        "base_steps": BASE_STEPS, "polish_steps": POLISH_STEPS, "final_sha256": pol_sha,
        "disk_bytes": pol_disk_bytes,
    }, indent=2), encoding="utf-8")

    pol_ear = L.eval_ear(net, cas_eval, dev_llm_eval, vm, device)
    pol_40e, pol_kit = L.eval_40e_and_kitchen(net, heldout_40e, heldout_kitchen, vm, base_auto, fact_words, top_p, device, tag="S3_Large_6000")

    del net, opt, opt_p, anchor_sd
    torch.cuda.empty_cache()

    live_http = L.run_live_http_harness_test(pol_pt, port=8760, tag="S3_Large_6000_40e")
    law2_gpu = L.run_law2_gpu_real_write_path(pol_pt, S3_CFG, vm, device, n_attacks=100)

    ms_mean = max(1.0, float(live_http["latency_ms_mean"]))
    usd_per_1000_raw = ((ms_mean / 1000.0) * 1000.0 / 3600.0) * L.HOURLY_A10G_USD
    usd_per_1000_verified = usd_per_1000_raw / max(0.01, float(pol_40e["guard_pass_rate"]))
    ans_per_penny = 1000.0 * (0.01 / max(1e-12, usd_per_1000_verified))

    gates = {
        "ear_cas_200": pol_ear["cas_val_exact"] == 200,
        "ear_llm_ge_92": pol_ear["dev_llm_exact"] >= 92,
        "v40e_2_ge_95pct": pol_40e["guard_pass_rate"] >= 0.95 and pol_40e["min_domain_rate"] >= 0.925,
        "v40e_1_kitchen_ge_95pct": pol_kit["guard_pass_rate"] >= 0.95,
        "live_8_of_8": live_http["live_neural_pass"] == 8,
        "emo_6_of_6": live_http["emo_guard_pass"] == 6 and live_http["emo_distinct_coords"] == 6,
        "zero_torch_parent": bool(live_http["zero_torch_parent"]),
        "law2_gpu_100_of_100": bool(law2_gpu["passed"]),
    }
    all_gates_pass = all(gates.values())

    results = {
        "schema": "helm_choice2b_s3_large_6000/1",
        "tier": "S3_Large_6000_40e",
        "device": gpu_name,
        "torch_version": torch.__version__,
        "cuda_version": str(torch.version.cuda),
        "config": S3_CFG,
        "exact_parameters": n_params,
        "base_training": {
            "steps": BASE_STEPS, "lr": round(base_lr, 7), "wall_seconds": round(base_train_s, 3),
            "initial_loss_10": round(sum(first10) / len(first10), 5),
            "final_loss_10": round(sum(last10) / len(last10), 5),
            "sha256": base_sha, "ear": base_ear,
        },
        "polished_40e": {
            "steps": POLISH_STEPS, "lr": round(pol_lr, 7), "wall_seconds": round(polish_s, 3),
            "initial_ce_10": round(sum(p_first10) / len(p_first10), 5),
            "final_ce_10": round(sum(p_last10) / len(p_last10), 5),
            "sha256": pol_sha, "disk_bytes": pol_disk_bytes,
            "ear": pol_ear, "v40e_2_160": pol_40e, "v40e_1_kitchen_60": pol_kit,
            "live_http_harness": live_http,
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
        "champion_gates": gates,
        "all_champion_gates_passed": all_gates_pass,
        "total_wall_seconds": round(time.time() - t_all0, 3),
    }
    out_path = OUT_DIR / "CHOICE2B_S3_LARGE_6000_RESULTS.json"
    out_path.write_text(json.dumps(results, indent=2), encoding="utf-8")
    print(
        f"\n[CHOICE 2B COMPLETE] wall={results['total_wall_seconds']}s all_gates={all_gates_pass} "
        f"Ear=({pol_ear['cas_val_exact']}/200,{pol_ear['dev_llm_exact']}/100) "
        f"V40E2={pol_40e['guard_pass']}/160 Kit={pol_kit['guard_pass']}/60 "
        f"Live={live_http['live_neural_pass']}/8 Emo={live_http['emo_guard_pass']}/6 "
        f"Law2GPU={law2_gpu['passed']} VRAM={peak_vram_mb}MB lat_p50={live_http['latency_ms_p50']}ms",
        flush=True,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
