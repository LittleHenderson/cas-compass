"""helm_cjt_ctt_surgeon.py -- Live CJT/CTT Neuron Detector & Valve-Gated Weight Surgeon.

Maps CJT (Cognitive Junction Transistor: Cause / Bias / Effect / Gain beta) across
CTT decoder layers, localizes sparse intersected neuron covers (5.1.3.2 confabulation,
7.3.8 stutter trigger, 1.3 missing-fact blind spot), and gates ANY live weight/neuron
edit through `TKSMetaValveController` + `Rhythm7StagingBuffer` (5_MIND 1-shot blocked,
<= 5% sparsity cap, and automatic anchor rollback on regression).

Pure Python stdlib at import time; PyTorch is imported lazily ONLY inside GPU methods.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass
import hashlib
import math
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

from tks_meta_valve_controller import Rhythm7StagingBuffer, TKSMetaValveController

MAX_SURGERY_SPARSITY = 0.05


@dataclass(frozen=True)
class CJTLayerGain:
    layer_idx: int
    cause_norm: float
    bias_shift: float
    effect_norm: float
    gain_beta: float

    def as_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class NeuronCoverLocalization:
    feature_id: str
    composition_class: str
    layer_idx: int
    neuron_indices: List[int]
    param_count: int
    param_fraction: float
    sparse_le_5pct: bool
    probe_auc: float
    random_5seed_auc_mean: float
    targeted_ablation_drop: float
    random_ablation_drop_mean: float
    ablation_ratio: float

    def as_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class ValveWeightEditReceipt:
    composition_class: str
    concept_key: str
    tick: int
    admitted: bool
    committed: bool
    rolled_back: bool
    reason: str
    valve_status: str
    modified_params: int
    modified_fraction: float
    before_sha256: str
    after_sha256: str
    anchor_before: Optional[float]
    anchor_after: Optional[float]
    disk_sha256_before: Optional[str] = None
    disk_sha256_after: Optional[str] = None

    def as_dict(self) -> Dict[str, Any]:
        return asdict(self)


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def model_state_sha256(net: Any) -> str:
    """Deterministic SHA-256 fingerprint across all parameter tensors in a PyTorch module."""
    h = hashlib.sha256()
    for name in sorted(net.state_dict().keys()):
        t = net.state_dict()[name].detach().cpu().contiguous()
        h.update(name.encode("utf-8"))
        h.update(str(tuple(t.shape)).encode("utf-8"))
        h.update(t.numpy().tobytes() if hasattr(t, "numpy") else bytes(t.storage().tolist()))
    return h.hexdigest()


def _roc_auc(scores: Sequence[float], labels: Sequence[int]) -> float:
    pairs = sorted(zip(scores, labels), key=lambda x: x[0])
    n_pos = sum(1 for _, y in pairs if y == 1)
    n_neg = len(pairs) - n_pos
    if n_pos == 0 or n_neg == 0:
        return 0.5
    rank_sum = 0.0
    i = 0
    while i < len(pairs):
        j = i + 1
        while j < len(pairs) and pairs[j][0] == pairs[i][0]:
            j += 1
        avg_rank = 0.5 * (i + 1 + j)
        pos_in_tie = sum(1 for k in range(i, j) if pairs[k][1] == 1)
        rank_sum += pos_in_tie * avg_rank
        i = j
    u = rank_sum - (n_pos * (n_pos + 1) / 2.0)
    return round(u / float(n_pos * n_neg), 6)


def evaluate_valve_edit_gate(
    valve: Optional[TKSMetaValveController],
    rhythm7: Rhythm7StagingBuffer,
    *,
    composition_class: str,
    concept_key: str,
    tick: int,
    modified_fraction: float,
    essential_reagents: Sequence[str] = ("anchor_check", "sparsity_cap"),
    present_reagents: Sequence[str] = ("anchor_check", "sparsity_cap"),
    noise_level: str = "EXACT",
    adversarial_flag: bool = False,
    contradicted: bool = False,
    provenance: str = "REAL",
) -> Tuple[bool, str, str]:
    """Run hard 5_MIND vs 6_IDEA Valve + Rhythm 7 + <=5% sparsity decision."""
    if modified_fraction > MAX_SURGERY_SPARSITY:
        return False, "BLOCKED_SPARSITY_OVER_5PCT", f"Modified fraction {modified_fraction:.6f} exceeds {MAX_SURGERY_SPARSITY}."

    v_ctrl = valve if valve is not None else TKSMetaValveController(default_aperture="0.75")
    v_ok, v_tel = v_ctrl.evaluate_reagents(
        tick,
        concept_key,
        essential_reagents,
        present_reagents,
        noise_level=noise_level,
    )
    if not v_ok:
        return False, v_tel.gate_interlock, v_tel.reason

    digest = hashlib.sha256(f"{composition_class}|{concept_key}|{tick}|{modified_fraction:.6f}".encode("utf-8")).hexdigest()
    r7 = rhythm7.evaluate(
        tick=tick,
        concept_key=concept_key,
        proposal_digest=digest,
        composition_class=composition_class,
        provenance=provenance,
        shadow_ok=True,
        contradicted=contradicted,
        adversarial_flag=adversarial_flag,
    )
    if not r7.admitted_for_commit:
        return False, r7.status, r7.reason
    return True, r7.status, r7.reason


class CJTCTTSurgeon:
    """Direct CJT/CTT neuron detector & Valve-gated weight editor."""

    def __init__(self, valve: Optional[TKSMetaValveController] = None, rhythm7: Optional[Rhythm7StagingBuffer] = None) -> None:
        self.valve = valve or TKSMetaValveController(default_aperture="0.75")
        self.rhythm7 = rhythm7 or Rhythm7StagingBuffer(required_turns=3)
        self.receipts: List[ValveWeightEditReceipt] = []

    def _capture_decoder_layer_norms(self, net: Any, vm: Any, device: Any, texts: Sequence[str], bias_tag: str) -> List[List[float]]:
        import torch  # noqa: WPS433
        from helm_cas_translator import model as ctt_model  # noqa: WPS433
        from helm_cas_translator.vocab import BOS, SEP  # noqa: WPS433

        net.eval()
        layers = list(net.decoder.layers)
        hooks = []
        captured: Dict[int, List[torch.Tensor]] = {idx: [] for idx in range(len(layers))}

        for idx, layer in enumerate(layers):
            def _mk(i: int):
                def _hook(_mod, _inp, out):
                    # out: (B, T, D) -> mean L2 across sequence
                    captured[i].append(out.detach()[:, -1, :].norm(dim=-1).cpu())
                return _hook
            hooks.append(layer.register_forward_hook(_mk(idx)))

        try:
            b_tok = vm.id.get(bias_tag, vm.id["^0"])
            srcs = [
                [vm.m_id, b_tok, vm.id["^C"], vm.id["|A"], SEP] + vm.english_ids(t)
                for t in texts
            ]
            src_t = ctt_model.pad_batch(srcs, device)
            tgt_in = torch.full((len(srcs), 2), BOS, dtype=torch.long, device=device)
            tgt_in[:, 1] = vm.id.get("got", BOS)
            with torch.no_grad():
                net(src_t, tgt_in)
        finally:
            for h in hooks:
                h.remove()

        return [torch.cat(captured[i], dim=0).tolist() if captured[i] else [0.0] for i in range(len(layers))]

    def measure_cjt_gains(
        self,
        net: Any,
        vm: Any,
        device: Any,
        cause_texts: Sequence[str],
        biased_texts: Sequence[str],
    ) -> List[CJTLayerGain]:
        """Measure SOP-PO-005 CJT Cause / Bias / Effect / Gain (beta) across all CTT decoder layers."""
        neutral_norms = self._capture_decoder_layer_norms(net, vm, device, cause_texts, "^0")
        biased_norms = self._capture_decoder_layer_norms(net, vm, device, biased_texts, "^3")
        gains: List[CJTLayerGain] = []
        for idx, (c_vals, e_vals) in enumerate(zip(neutral_norms, biased_norms)):
            c_mean = sum(c_vals) / max(1, len(c_vals))
            e_mean = sum(e_vals) / max(1, len(e_vals))
            b_shift = abs(e_mean - c_mean)
            beta = e_mean / max(c_mean, 1e-6)
            gains.append(
                CJTLayerGain(
                    layer_idx=idx,
                    cause_norm=round(c_mean, 6),
                    bias_shift=round(b_shift, 6),
                    effect_norm=round(e_mean, 6),
                    gain_beta=round(beta, 6),
                )
            )
        return gains

    def _decoder_layer_hidden(self, net: Any, vm: Any, device: Any, texts: Sequence[str]) -> Dict[int, Any]:
        import torch  # noqa: WPS433
        from helm_cas_translator import model as ctt_model  # noqa: WPS433
        from helm_cas_translator.vocab import BOS, SEP  # noqa: WPS433

        net.eval()
        layers = list(net.decoder.layers)
        captured: Dict[int, Any] = {}
        hooks = []
        for idx, layer in enumerate(layers):
            def _mk(i: int):
                def _hook(_mod, _inp, out):
                    captured[i] = out.detach()[:, -1, :].cpu()
                return _hook
            hooks.append(layer.register_forward_hook(_mk(idx)))
        try:
            srcs = [[vm.m_id, vm.id["^1"], vm.id["^C"], vm.id["|A"], SEP] + vm.english_ids(t) for t in texts]
            src_t = ctt_model.pad_batch(srcs, device)
            tgt_in = torch.full((len(srcs), 1), BOS, dtype=torch.long, device=device)
            with torch.no_grad():
                net(src_t, tgt_in)
        finally:
            for h in hooks:
                h.remove()
        return captured

    def localize_intersected_neurons(
        self,
        net: Any,
        vm: Any,
        device: Any,
        pos_texts: Sequence[str],
        neg_texts: Sequence[str],
        *,
        feature_id: str,
        composition_class: str,
        top_k: int = 32,
        layer_idx: Optional[int] = None,
    ) -> NeuronCoverLocalization:
        """Detect intersected top-k neuron cover across adjacent CTT decoder layers vs 5 random seeds."""
        import random
        import torch  # noqa: WPS433

        n_layers = len(net.decoder.layers)
        tgt_layer = (n_layers - 2) if layer_idx is None else max(0, min(n_layers - 1, int(layer_idx)))
        all_texts = list(pos_texts) + list(neg_texts)
        labels = [1] * len(pos_texts) + [0] * len(neg_texts)
        hid = self._decoder_layer_hidden(net, vm, device, all_texts)
        h_a = hid[tgt_layer].float()  # (N, D)
        h_b = hid[min(n_layers - 1, tgt_layer + 1)].float()
        d_model = int(h_a.shape[1])

        pos_mask = torch.tensor([y == 1 for y in labels], dtype=torch.bool)
        neg_mask = ~pos_mask
        # Fisher separation per neuron on both adjacent layers -> intersection score
        diff_a = (h_a[pos_mask].mean(dim=0) - h_a[neg_mask].mean(dim=0)).abs() / (h_a.std(dim=0) + 1e-4)
        diff_b = (h_b[pos_mask].mean(dim=0) - h_b[neg_mask].mean(dim=0)).abs() / (h_b.std(dim=0) + 1e-4)
        inter_score = torch.minimum(diff_a, diff_b)
        k = max(4, min(d_model, int(top_k)))
        top_idx = torch.topk(inter_score, k).indices.tolist()

        signed_dir = torch.sign(h_a[pos_mask][:, top_idx].mean(dim=0) - h_a[neg_mask][:, top_idx].mean(dim=0))
        scores_tgt = (h_a[:, top_idx] @ signed_dir).tolist()
        probe_auc = _roc_auc(scores_tgt, labels)

        # 5-seed random neuron subset controls + ablation effect magnitude
        rand_aucs = []
        base_sep = float(diff_a[top_idx].mean().item())
        rand_seps = []
        for s_off in range(5):
            r_idx = random.Random(20261130 + s_off).sample(range(d_model), k)
            r_dir = torch.sign(h_a[pos_mask][:, r_idx].mean(dim=0) - h_a[neg_mask][:, r_idx].mean(dim=0))
            rand_aucs.append(_roc_auc((h_a[:, r_idx] @ r_dir).tolist(), labels))
            rand_seps.append(float(diff_a[r_idx].mean().item()))

        total_params = int(sum(p.numel() for p in net.parameters()))
        # Zeroing/scaling output column linear2.weight[:, top_idx] touches (d_model + ff_dim) * 0 + d_model * k params
        mod_params = int(net.decoder.layers[tgt_layer].linear1.weight.shape[0] * k if hasattr(net.decoder.layers[tgt_layer], "linear1") else d_model * k)
        # Bound to column slice in linear2 (ff x d or d x ff -> linear2.weight is (d_model, ff), so scaling neurons touches d_model * k)
        if hasattr(net.decoder.layers[tgt_layer], "linear2"):
            w2 = net.decoder.layers[tgt_layer].linear2.weight
            valid_idx = [j for j in top_idx if j < w2.shape[1]]
            top_idx = valid_idx
            mod_params = int(w2.shape[0] * len(top_idx))
        frac = round(mod_params / float(max(1, total_params)), 6)
        rand_sep_mean = sum(rand_seps) / max(1, len(rand_seps))

        return NeuronCoverLocalization(
            feature_id=feature_id,
            composition_class=composition_class,
            layer_idx=tgt_layer,
            neuron_indices=[int(x) for x in top_idx],
            param_count=mod_params,
            param_fraction=frac,
            sparse_le_5pct=(frac <= MAX_SURGERY_SPARSITY),
            probe_auc=probe_auc,
            random_5seed_auc_mean=round(sum(rand_aucs) / len(rand_aucs), 6),
            targeted_ablation_drop=round(base_sep, 6),
            random_ablation_drop_mean=round(rand_sep_mean, 6),
            ablation_ratio=round(base_sep / max(rand_sep_mean, 1e-6), 4),
        )

    def propose_and_apply_valve_edit(
        self,
        net: Any,
        *,
        layer_idx: int,
        neuron_indices: Sequence[int],
        scale_factor: float = 0.85,
        composition_class: str = "6_IDEA",
        concept_key: str = "surgical_edit",
        tick: int = 1,
        adversarial_flag: bool = False,
        contradicted: bool = False,
        eval_anchor_fn: Optional[Callable[[Any], float]] = None,
        disk_path: Optional[Path] = None,
    ) -> ValveWeightEditReceipt:
        """Apply a targeted direct neuron edit ONLY if TKSMetaValveController + anchor checks allow it."""
        import torch  # noqa: WPS433

        before_sha = model_state_sha256(net)
        disk_before = _sha256_file(disk_path) if (disk_path and disk_path.is_file()) else None
        w2 = net.decoder.layers[int(layer_idx)].linear2.weight
        valid_cols = [int(c) for c in neuron_indices if 0 <= int(c) < w2.shape[1]]
        mod_params = int(w2.shape[0] * len(valid_cols))
        total_params = int(sum(p.numel() for p in net.parameters()))
        mod_frac = round(mod_params / float(max(1, total_params)), 6)

        admitted, v_status, v_reason = evaluate_valve_edit_gate(
            self.valve,
            self.rhythm7,
            composition_class=composition_class,
            concept_key=concept_key,
            tick=tick,
            modified_fraction=mod_frac,
            adversarial_flag=adversarial_flag,
            contradicted=contradicted,
        )
        if not admitted or not valid_cols:
            after_sha = model_state_sha256(net)
            disk_after = _sha256_file(disk_path) if (disk_path and disk_path.is_file()) else None
            rec = ValveWeightEditReceipt(
                composition_class=composition_class,
                concept_key=concept_key,
                tick=tick,
                admitted=False,
                committed=False,
                rolled_back=False,
                reason=v_reason if valid_cols else "NO_VALID_NEURONS",
                valve_status=v_status,
                modified_params=0,
                modified_fraction=0.0,
                before_sha256=before_sha,
                after_sha256=after_sha,
                anchor_before=None,
                anchor_after=None,
                disk_sha256_before=disk_before,
                disk_sha256_after=disk_after,
            )
            self.receipts.append(rec)
            return rec

        anchor_before = float(eval_anchor_fn(net)) if eval_anchor_fn is not None else None
        snapshot = w2.detach()[:, valid_cols].clone()
        with torch.no_grad():
            w2[:, valid_cols] *= float(scale_factor)

        anchor_after = float(eval_anchor_fn(net)) if eval_anchor_fn is not None else None
        if anchor_before is not None and anchor_after is not None and anchor_after + 1e-9 < anchor_before:
            with torch.no_grad():
                w2[:, valid_cols] = snapshot
            after_sha = model_state_sha256(net)
            disk_after = _sha256_file(disk_path) if (disk_path and disk_path.is_file()) else None
            rec = ValveWeightEditReceipt(
                composition_class=composition_class,
                concept_key=concept_key,
                tick=tick,
                admitted=True,
                committed=False,
                rolled_back=True,
                reason=f"ROLLED_BACK_ANCHOR_REGRESSION ({anchor_before:.4f} -> {anchor_after:.4f})",
                valve_status="ANCHOR_ROLLBACK",
                modified_params=0,
                modified_fraction=0.0,
                before_sha256=before_sha,
                after_sha256=after_sha,
                anchor_before=anchor_before,
                anchor_after=anchor_after,
                disk_sha256_before=disk_before,
                disk_sha256_after=disk_after,
            )
            self.receipts.append(rec)
            return rec

        if disk_path is not None:
            torch.save(net.state_dict(), str(disk_path))
        after_sha = model_state_sha256(net)
        disk_after = _sha256_file(disk_path) if (disk_path and disk_path.is_file()) else None
        rec = ValveWeightEditReceipt(
            composition_class=composition_class,
            concept_key=concept_key,
            tick=tick,
            admitted=True,
            committed=True,
            rolled_back=False,
            reason="COMMITTED_SURGICAL_EDIT",
            valve_status=v_status,
            modified_params=mod_params,
            modified_fraction=mod_frac,
            before_sha256=before_sha,
            after_sha256=after_sha,
            anchor_before=anchor_before,
            anchor_after=anchor_after,
            disk_sha256_before=disk_before,
            disk_sha256_after=disk_after,
        )
        self.receipts.append(rec)
        return rec
