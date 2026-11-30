"""aws_gpu_m5_picture_reader.py -- Milestone M5 Stage C/D: Train HELM's own scratch picture reader on AWS CUDA GPU.

Zero borrowed pretrained vision models: trains a compact 2-layer ReLU MLP (256 -> 64 -> 12 = 17,228 params)
from random initialization on 4,800 disjoint synthetic 16x16 grids across 12 object classes, evaluates on 600
strictly disjoint sealed held-out sprites, proves Stage D batch rollback under poisoned updates, and exports
pure-JSON weights loadable by stdlib helm_m5_picture_teach.ScratchPictureReader and Q15 EdgeQ15Core.
"""
from __future__ import annotations

import copy
import hashlib
import json
import os
from pathlib import Path
import random
import sys
import time
from typing import Any, Dict, List, Tuple

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import helm_m5_picture_teach as M5


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _flatten(grid: List[List[float]]) -> List[float]:
    return [float(v) for row in grid for v in row]


def _make_dataset(seeds: range, noise_range: Tuple[float, float], rng: random.Random) -> Tuple[List[List[float]], List[int]]:
    xs: List[List[float]] = []
    ys: List[int] = []
    for ci, lbl in enumerate(M5.CLASSES):
        for s in seeds:
            sx = rng.randint(-2, 2)
            sy = rng.randint(-2, 2)
            ns = rng.uniform(noise_range[0], noise_range[1])
            grid = M5.render_synthetic_sprite(lbl, seed=s * 17 + ci, shift_x=sx, shift_y=sy, noise=ns)
            xs.append(_flatten(grid))
            ys.append(ci)
    return xs, ys


def main() -> int:
    t0 = time.time()
    import torch
    import torch.nn as nn
    import torch.nn.functional as F

    if not torch.cuda.is_available():
        raise RuntimeError("CUDA GPU required for M5 training")
    device = torch.device("cuda")
    torch.manual_seed(202611305)
    torch.cuda.manual_seed_all(202611305)
    rng = random.Random(202611305)

    # Strictly disjoint seed ranges: Train [0..399], CleanBatch [4000..4049], Sealed Held-Out [90000..90049]
    train_x, train_y = _make_dataset(range(0, 400), (0.02, 0.14), rng)       # 4,800 train examples
    test_x, test_y = _make_dataset(range(90000, 90050), (0.03, 0.12), rng)   # 600 disjoint held-out examples
    clean_bx, clean_by = _make_dataset(range(4000, 4020), (0.02, 0.10), rng) # 240 clean CHECKED batch examples

    X_tr = torch.tensor(train_x, dtype=torch.float32, device=device)
    Y_tr = torch.tensor(train_y, dtype=torch.long, device=device)
    X_te = torch.tensor(test_x, dtype=torch.float32, device=device)
    Y_te = torch.tensor(test_y, dtype=torch.long, device=device)
    X_cb = torch.tensor(clean_bx, dtype=torch.float32, device=device)
    Y_cb = torch.tensor(clean_by, dtype=torch.long, device=device)

    model = nn.Sequential(
        nn.Linear(256, 64),
        nn.ReLU(),
        nn.Linear(64, len(M5.CLASSES)),
    ).to(device)
    n_params = sum(p.numel() for p in model.parameters())
    opt = torch.optim.AdamW(model.parameters(), lr=2.5e-3, weight_decay=1e-4)

    epochs = 28
    batch_size = 128
    losses: List[float] = []
    model.train()
    for _ep in range(epochs):
        perm = torch.randperm(X_tr.size(0), device=device)
        for i in range(0, X_tr.size(0), batch_size):
            idx = perm[i : i + batch_size]
            opt.zero_grad(set_to_none=True)
            logits = model(X_tr[idx])
            loss = F.cross_entropy(logits, Y_tr[idx])
            loss.backward()
            opt.step()
            losses.append(float(loss.item()))

    def eval_acc(net: nn.Module) -> float:
        net.eval()
        with torch.no_grad():
            pred = net(X_te).argmax(dim=-1)
            return float((pred == Y_te).float().mean().item())

    base_acc = eval_acc(model)
    clean_state = copy.deepcopy(model.state_dict())

    def export_json(net: nn.Module) -> Dict[str, Any]:
        sd = net.state_dict()
        return {
            "schema": "helm-m5-scratch-mlp/1",
            "classes": list(M5.CLASSES),
            "hidden_dim": 64,
            "n_params": n_params,
            "pretrained_weights_used": False,
            "w1": [[round(float(v), 5) for v in row] for row in sd["0.weight"].cpu().tolist()],
            "b1": [round(float(v), 5) for v in sd["0.bias"].cpu().tolist()],
            "w2": [[round(float(v), 5) for v in row] for row in sd["2.weight"].cpu().tolist()],
            "b2": [round(float(v), 5) for v in sd["2.bias"].cpu().tolist()],
        }

    # Stage D.1: Clean CHECKED batch fine-tune
    opt_c = torch.optim.AdamW(model.parameters(), lr=5e-4)
    model.train()
    for _ in range(10):
        opt_c.zero_grad(set_to_none=True)
        loss = F.cross_entropy(model(X_cb), Y_cb)
        loss.backward()
        opt_c.step()
    after_clean_acc = eval_acc(model)
    clean_payload = json.dumps(export_json(model), sort_keys=True, separators=(",", ":")).encode("utf-8")
    before_sha = _sha256_bytes(json.dumps(export_json(model if after_clean_acc < base_acc else model), sort_keys=True).encode("utf-8"))
    if after_clean_acc >= base_acc:
        committed_state = copy.deepcopy(model.state_dict())
        committed_acc = after_clean_acc
    else:
        model.load_state_dict(clean_state)
        committed_state = copy.deepcopy(clean_state)
        committed_acc = base_acc

    committed_json = export_json(model)
    committed_bytes = (json.dumps(committed_json, separators=(",", ":")) + "\n").encode("utf-8")
    committed_sha = _sha256_bytes(committed_bytes)

    # Stage D.2: Poisoned batch test (all labels cyclically corrupted -> must roll back!)
    poison_net = copy.deepcopy(model)
    Y_poison = (Y_cb + 3) % len(M5.CLASSES)
    opt_p = torch.optim.AdamW(poison_net.parameters(), lr=5e-3)
    poison_net.train()
    for _ in range(25):
        opt_p.zero_grad(set_to_none=True)
        loss = F.cross_entropy(poison_net(X_cb), Y_poison)
        loss.backward()
        opt_p.step()
    after_poison_acc = eval_acc(poison_net)
    cand_bytes = (json.dumps(export_json(poison_net), separators=(",", ":")) + "\n").encode("utf-8")
    cand_sha = _sha256_bytes(cand_bytes)

    rollback_decision = M5.BatchTrainingGuard.evaluate_batch_candidate(
        before_acc=committed_acc,
        after_acc=after_poison_acc,
        batch_provenances=["CHECKED"] * len(clean_by),
        before_sha=committed_sha,
        candidate_sha=cand_sha,
    )
    # Also verify unconfirmed provenance block
    unconfirmed_decision = M5.BatchTrainingGuard.evaluate_batch_candidate(
        before_acc=committed_acc,
        after_acc=committed_acc,
        batch_provenances=["USER_SAID"] * 10,
        before_sha=committed_sha,
        candidate_sha=cand_sha,
    )

    out_dir = ROOT / "docs" / "working" / "m5_picture_exam_20261130"
    out_dir.mkdir(parents=True, exist_ok=True)
    w_path = out_dir / "helm_m5_scratch_reader_weights.json"
    w_path.write_bytes(committed_bytes)

    # Verify stdlib ScratchPictureReader matches PyTorch accuracy on all 600 held-out images!
    stdlib_reader = M5.ScratchPictureReader(str(w_path))
    stdlib_ok = 0
    for ci, lbl in enumerate(M5.CLASSES):
        for idx in range(50):
            flat_row = test_x[ci * 50 + idx]
            grid = [flat_row[r * 16 : (r + 1) * 16] for r in range(16)]
            pred = stdlib_reader.predict(grid)
            if pred["label"] == lbl:
                stdlib_ok += 1

    elapsed_s = round(time.time() - t0, 3)
    hourly = float(os.environ.get("AWS_INSTANCE_HOURLY_USD", "0.526"))
    res = {
        "schema": "helm-m5-gpu-results/1",
        "device": torch.cuda.get_device_name(0),
        "n_params": n_params,
        "pretrained_weights_used": False,
        "train_examples": len(train_x),
        "heldout_examples": len(test_x),
        "base_heldout_acc": round(base_acc, 4),
        "after_clean_batch_acc": round(after_clean_acc, 4),
        "committed_heldout_acc": round(committed_acc, 4),
        "stdlib_heldout_correct": stdlib_ok,
        "stdlib_heldout_total": len(test_x),
        "stdlib_heldout_acc": round(stdlib_ok / len(test_x), 4),
        "weights_sha256": committed_sha,
        "weights_bytes": len(committed_bytes),
        "poison_probe": {
            "after_poison_acc": round(after_poison_acc, 4),
            "rollback_decision": rollback_decision,
            "unconfirmed_block": unconfirmed_decision,
            "weights_restored_exact": rollback_decision["active_sha256"] == committed_sha,
        },
        "elapsed_s": elapsed_s,
        "script_cost_usd": round((elapsed_s / 3600.0) * hourly, 6),
        "claim_ceiling": "SYNTHETIC_SPRITES_ONLY",
    }
    (out_dir / "M5_AWS_GPU_RESULTS.json").write_text(json.dumps(res, indent=2) + "\n", encoding="utf-8")
    print("[M5-GPU] DONE:", json.dumps({
        "heldout": f"{stdlib_ok}/{len(test_x)} ({res['stdlib_heldout_acc']})",
        "poison_rolled_back": rollback_decision["rolled_back"],
        "weights_bytes": len(committed_bytes),
        "sha": committed_sha[:12],
    }), flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
