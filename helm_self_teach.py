"""helm_self_teach.py -- Zero-Pretraining / Zero-Posttraining Importance-Gated Direct Self-Teaching.

HELM decides how important an event or fault is via TKSMetaValveController, practices/tests in a shadow copy
(`<= 50` diagnostic passes, Exp-6 style), directly adjusts its weights (`EXACT_RECIPE_SOLVE`, orthogonal
`COMPILE_NEW_SLOT`, Exp-4 `GRAFT_BYPASS`, Exp-8 `DIRECTIONAL_ABLATE`) using CAS Fleet Probe coordinates, and
cascades verified updates to `CJT`, `Bias`, `RPM`, and `RPA` — with atomic 0-byte rollback on any regression.
"""
from __future__ import annotations

import copy
from dataclasses import dataclass
from decimal import Decimal, getcontext
from fractions import Fraction
import hashlib
import json
import math
import os
from typing import Any, Callable, Dict, List, Literal, Optional, Sequence, Tuple

from helm_brain_wide import WideRecipeBook, WideRefused
from helm_concept_cover_registry import (
    ConceptCoverEntry,
    ConceptCoverRegistry,
    FleetFragmentReceipt,
    FleetFragmentReceiptLedger,
    LOCKED_TKS_DEFINITION_SHA256,
)
from tks_meta_valve_controller import TKSMetaValveController, ValveTelemetry

getcontext().prec = 50

ASOMLabel = Literal["STARVED", "ALIGNED", "OVERSATURATED", "MISALIGNED", "NOT_EMITTED"]
WSPOp = Literal["EXACT_RECIPE_SOLVE", "COMPILE_NEW_SLOT", "GRAFT_BYPASS", "DIRECTIONAL_ABLATE"]

MAX_ROLLOUT_PASSES = 50
MAX_MODIFIED_FRACTION = 0.05
MIN_IMPORTANCE_THRESHOLD = Fraction(2, 5)
DEFAULT_ORTHO_TOL = 0.15
HORIZON_MAX = 12


class ConstitutionError(RuntimeError):
    """Raised when an edit attempts to violate Law 2 (beta_eval == 1) or Domain P protection."""


def self_teach_on(value: Optional[bool] = None) -> bool:
    """Switch helper: reads `HELM_SELF_TEACH`, strictly OFF by default."""
    if value is not None:
        return bool(value)
    raw = os.environ.get("HELM_SELF_TEACH", "").strip().upper()
    return raw in {"1", "ON", "TRUE", "YES"}


def _canon_sha(obj: Any) -> str:
    txt = json.dumps(obj, sort_keys=True, separators=(",", ":"), default=str, ensure_ascii=True)
    return hashlib.sha256(txt.encode("utf-8")).hexdigest()


def _dot(a: Sequence[float], b: Sequence[float]) -> float:
    return sum(float(x) * float(y) for x, y in zip(a, b))


def _norm2(a: Sequence[float]) -> float:
    return math.sqrt(max(0.0, _dot(a, a)))


def fisher_rao_distance(p: Sequence[float], q: Sequence[float]) -> float:
    """Fisher-Rao geodesic distance on open simplex: 2 * arccos(sum(sqrt(p_k * q_k)))."""
    if len(p) != len(q) or not p:
        raise ValueError("Simplex distributions must be non-empty and same length")
    sp = sum(float(x) for x in p)
    sq = sum(float(y) for y in q)
    if sp <= 0.0 or sq <= 0.0:
        raise ValueError("Simplex distributions must have positive mass")
    bc = sum(math.sqrt(max(0.0, float(x) / sp) * max(0.0, float(y) / sq)) for x, y in zip(p, q))
    bc = min(1.0, max(-1.0, bc))
    return 2.0 * math.acos(bc)


@dataclass
class TeachingSignal:
    """Structured event submitted to the Importance-Gated Self-Teacher."""
    event_id: str
    op: WSPOp
    taxonomy: str
    concept_key: str
    cas_address: str
    asom_label: ASOMLabel
    drive_pulls: Tuple[Fraction, ...]
    drive_weights: Tuple[Fraction, ...]
    rpm_cause: str
    unblocked_out_degree: int = 1
    max_out_degree: int = 4
    recursion_depth: int = 1
    lacunarity_norm: Fraction = Fraction(1, 2)
    recurrence_count: int = 0
    owner_pinned: bool = False
    provenance: str = "REAL"
    noise_entropy: Decimal = Decimal("0.10")
    prerequisites: Tuple[str, ...] = ("cover_verified",)
    present_prerequisites: Tuple[str, ...] = ("cover_verified",)
    beta_eval_attempt: Fraction = Fraction(1, 1)
    domain_p_immutable: bool = True
    risk_penalty: Fraction = Fraction(0, 1)
    recipe_witness: Optional[Dict[str, Any]] = None
    slot_key: Optional[Tuple[float, ...]] = None
    slot_target: Optional[Tuple[float, ...]] = None
    bypass_u_hat: Optional[Tuple[float, ...]] = None
    bypass_theta_mid: float = 0.5
    bypass_delta_guard: float = 0.05
    bypass_desired_delta: Optional[Tuple[float, ...]] = None
    ablate_u_bad: Optional[Tuple[float, ...]] = None
    cjt_unit_name: str = "learn_channel"
    target_probes: Tuple[Tuple[Tuple[float, ...], Tuple[float, ...]], ...] = ()


@dataclass(frozen=True)
class ImportanceVerdict:
    admitted: bool
    importance: Fraction
    raw_importance: Fraction
    safety_factor: Fraction
    aperture_sigma: Decimal
    gate_interlock: str
    reason: str
    valve_telemetry: Optional[ValveTelemetry]
    receipt_sha256: str


class ImportanceValveGate:
    """Computes exact Fraction importance I(e) inside TKSMetaValveController."""

    U_GATE_MAP = {
        "G_ABSENT_BLOCK": Fraction(1, 1),
        "REPAIR_SUBGOAL": Fraction(3, 4),
        "LACUNA_UNLEARNED": Fraction(1, 2),
        "ADVISORY": Fraction(1, 4),
        "NONE": Fraction(0, 1),
    }

    def __init__(self, valve: Optional[TKSMetaValveController] = None,
                 min_importance: Fraction = MIN_IMPORTANCE_THRESHOLD) -> None:
        self.valve = valve or TKSMetaValveController(default_aperture=Decimal("0.7"))
        self.min_importance = min_importance

    def evaluate(
        self,
        tick: int,
        sig: TeachingSignal,
        registry: ConceptCoverRegistry,
    ) -> ImportanceVerdict:
        if sig.provenance != "REAL":
            return ImportanceVerdict(False, Fraction(0), Fraction(0), Fraction(0), Decimal("0.0"),
                                     "REFUSE:INTERNAL_WITNESS", "Daydream/INTERNAL witness cannot write live state",
                                     None, _canon_sha({"event": sig.event_id, "gate": "REFUSE:INTERNAL_WITNESS"}))

        if sig.beta_eval_attempt != Fraction(1, 1) or not sig.domain_p_immutable:
            return ImportanceVerdict(False, Fraction(0), Fraction(0), Fraction(0), Decimal("0.0"),
                                     "G-FORBIDDEN", "Constitution lock violation (beta_eval != 1 or domain P tamper)",
                                     None, _canon_sha({"event": sig.event_id, "gate": "G-FORBIDDEN"}))

        needs_cover = sig.op in {"COMPILE_NEW_SLOT", "GRAFT_BYPASS", "DIRECTIONAL_ABLATE"}
        present = list(sig.present_prerequisites)
        essential = list(sig.prerequisites)
        cover_ok = True
        if needs_cover:
            if "cover_verified" not in essential:
                essential.append("cover_verified")
            ent = registry.get_verified(sig.taxonomy, sig.concept_key)
            if ent is None or ent.plasticity_state == "FROZEN":
                cover_ok = False
                if "cover_verified" in present:
                    present.remove("cover_verified")
            elif "cover_verified" not in present:
                present.append("cover_verified")

        noise_lbl = "EXACT"
        if sig.noise_entropy > self.valve.aperture_sigma:
            noise_lbl = "HIGH"
        elif sig.noise_entropy > Decimal("0.25"):
            noise_lbl = "MEDIUM"
        elif sig.noise_entropy > Decimal("0.05"):
            noise_lbl = "LOW"

        allowed_reagents, telem = self.valve.evaluate_reagents(
            tick=tick,
            proposal_name=f"{sig.op}:{sig.concept_key}",
            essential_reagents=essential,
            present_reagents=present,
            noise_level=noise_lbl,
        )
        if not allowed_reagents:
            reason = telem.reason if cover_ok else f"G-ABSENT: unverified/missing cover for {sig.taxonomy}:{sig.concept_key}"
            return ImportanceVerdict(False, Fraction(0), Fraction(0), Fraction(0),
                                     telem.aperture_sigma, telem.gate_interlock, reason, telem,
                                     _canon_sha({"event": sig.event_id, "gate": telem.gate_interlock, "reason": reason}))

        if sig.noise_entropy > self.valve.aperture_sigma:
            return ImportanceVerdict(False, Fraction(0), Fraction(0), Fraction(0), telem.aperture_sigma,
                                     "G-LIMIT", f"Noise entropy {sig.noise_entropy} exceeds valve {self.valve.aperture_sigma}",
                                     telem, _canon_sha({"event": sig.event_id, "gate": "G-LIMIT"}))

        p_drive = sum(w * p for w, p in zip(sig.drive_weights, sig.drive_pulls)) if sig.drive_pulls else Fraction(0)
        p_drive = min(Fraction(1), max(Fraction(0), p_drive))

        if sig.recursion_depth >= HORIZON_MAX:
            l_rpm = Fraction(0)
        else:
            u_g = self.U_GATE_MAP.get(sig.rpm_cause, Fraction(0))
            denom = max(1, 1 + sig.max_out_degree)
            l_rpm = min(Fraction(1), u_g * Fraction(1 + sig.unblocked_out_degree, denom))

        if sig.asom_label == "MISALIGNED":
            m_asom = Fraction(1, 1)
        elif sig.asom_label == "STARVED":
            m_asom = Fraction(4, 5) * (Fraction(1, 2) + Fraction(1, 2) * min(Fraction(1), max(Fraction(0), sig.lacunarity_norm)))
        elif sig.asom_label == "OVERSATURATED":
            m_asom = Fraction(3, 4)
        elif sig.asom_label == "ALIGNED":
            m_asom = Fraction(1, 5)
        else:
            m_asom = Fraction(0)

        pin_term = Fraction(1, 2) if sig.owner_pinned else Fraction(0)
        r_rec = min(Fraction(1), pin_term + Fraction(sig.recurrence_count, sig.recurrence_count + 3))

        raw_i = (
            Fraction(1, 5) * p_drive
            + Fraction(3, 10) * l_rpm
            + Fraction(1, 4) * m_asom
            + Fraction(1, 4) * r_rec
        )
        s_safe = max(Fraction(0), Fraction(1) - min(Fraction(1), sig.risk_penalty))
        imp = s_safe * raw_i

        if imp < self.min_importance:
            return ImportanceVerdict(
                False, imp, raw_i, s_safe, telem.aperture_sigma,
                "BELOW_IMPORTANCE_THRESHOLD",
                f"Importance {float(imp):.4f} < threshold {float(self.min_importance):.4f}; 0 weight churn",
                telem, _canon_sha({"event": sig.event_id, "imp": str(imp), "admitted": False}),
            )

        return ImportanceVerdict(
            True, imp, raw_i, s_safe, telem.aperture_sigma,
            "GATE_PASS", "Admitted to shadow self-teaching", telem,
            _canon_sha({"event": sig.event_id, "imp": str(imp), "admitted": True}),
        )


class AssociativeWSPModule:
    """WSP-by-Construction weight module supporting orthogonal slots, Exp-4 bypasses, & Exp-8 ablation."""

    def __init__(self, dim_in: int = 8, dim_out: int = 8, mlp_cols: int = 64, bypass_pool_size: int = 8) -> None:
        self.dim_in = dim_in
        self.dim_out = dim_out
        self.mlp_cols = mlp_cols
        self.bypass_pool_size = bypass_pool_size
        self.W_slot: List[List[float]] = [[0.0] * dim_in for _ in range(dim_out)]
        self.K_occ: List[Tuple[float, ...]] = []
        self.slot_records: Dict[str, Tuple[Tuple[float, ...], Tuple[float, ...]]] = {}
        self.W_in_bypass: List[List[float]] = [[0.0] * dim_in for _ in range(bypass_pool_size)]
        self.b_in_bypass: List[float] = [0.0] * bypass_pool_size
        self.W_out_bypass: List[List[float]] = [[0.0] * bypass_pool_size for _ in range(dim_out)]
        self.bypass_used: int = 0
        self.W_mlp_out: List[List[float]] = [
            [0.1 if (i == c % dim_out) else (0.05 if c < 4 and i == 0 else 0.0) for c in range(mlp_cols)]
            for i in range(dim_out)
        ]

    def weight_count(self) -> int:
        return (
            self.dim_out * self.dim_in
            + self.bypass_pool_size * self.dim_in
            + self.bypass_pool_size
            + self.dim_out * self.bypass_pool_size
            + self.dim_out * self.mlp_cols
        )

    def digest(self) -> str:
        return _canon_sha({
            "W_slot": [[round(x, 12) for x in r] for r in self.W_slot],
            "K_occ": [[round(x, 12) for x in k] for k in self.K_occ],
            "W_in_b": [[round(x, 12) for x in r] for r in self.W_in_bypass],
            "b_in_b": [round(x, 12) for x in self.b_in_bypass],
            "W_out_b": [[round(x, 12) for x in r] for r in self.W_out_bypass],
            "W_mlp_out": [[round(x, 12) for x in r] for r in self.W_mlp_out],
        })

    def snapshot(self) -> Dict[str, Any]:
        return {
            "W_slot": copy.deepcopy(self.W_slot),
            "K_occ": list(self.K_occ),
            "slot_records": dict(self.slot_records),
            "W_in_bypass": copy.deepcopy(self.W_in_bypass),
            "b_in_bypass": list(self.b_in_bypass),
            "W_out_bypass": copy.deepcopy(self.W_out_bypass),
            "bypass_used": self.bypass_used,
            "W_mlp_out": copy.deepcopy(self.W_mlp_out),
        }

    def restore(self, snap: Dict[str, Any]) -> None:
        self.W_slot = copy.deepcopy(snap["W_slot"])
        self.K_occ = list(snap["K_occ"])
        self.slot_records = dict(snap["slot_records"])
        self.W_in_bypass = copy.deepcopy(snap["W_in_bypass"])
        self.b_in_bypass = list(snap["b_in_bypass"])
        self.W_out_bypass = copy.deepcopy(snap["W_out_bypass"])
        self.bypass_used = int(snap["bypass_used"])
        self.W_mlp_out = copy.deepcopy(snap["W_mlp_out"])

    def forward(self, x: Sequence[float], mlp_acts: Optional[Sequence[float]] = None) -> List[float]:
        out = [sum(self.W_slot[i][j] * float(x[j]) for j in range(self.dim_in)) for i in range(self.dim_out)]
        for r in range(self.bypass_used):
            pre = sum(self.W_in_bypass[r][j] * float(x[j]) for j in range(self.dim_in)) + self.b_in_bypass[r]
            act = max(0.0, pre)
            if act > 0.0:
                for i in range(self.dim_out):
                    out[i] += self.W_out_bypass[i][r] * act
        if mlp_acts is not None:
            for c in range(min(self.mlp_cols, len(mlp_acts))):
                ac = float(mlp_acts[c])
                if ac != 0.0:
                    for i in range(self.dim_out):
                        out[i] += self.W_mlp_out[i][c] * ac
        return out

    def compile_new_slot(self, name: str, key_vec: Sequence[float], target_vec: Sequence[float],
                         ortho_tol: float = DEFAULT_ORTHO_TOL) -> Tuple[bool, str, float]:
        """Gram-Schmidt orthogonal associative write preserving all prior K_occ responses."""
        n_k = _norm2(key_vec)
        if n_k <= 1e-12:
            return False, "ZERO_KEY_VECTOR", 0.0
        k = [float(v) / n_k for v in key_vec]
        k_perp = list(k)
        for prev in self.K_occ:
            proj = _dot(prev, k_perp)
            k_perp = [kp - proj * pj for kp, pj in zip(k_perp, prev)]
        n_perp = _norm2(k_perp)
        if n_perp < ortho_tol:
            return False, f"ORTHO_CAPACITY_EXHAUSTED (norm={n_perp:.4f} < {ortho_tol})", 0.0
        k_hat = tuple(v / n_perp for v in k_perp)

        kh_dot_k = _dot(k_hat, k)
        cur = [sum(self.W_slot[i][j] * k[j] for j in range(self.dim_in)) for i in range(self.dim_out)]
        modified = 0
        for i in range(self.dim_out):
            diff_i = (float(target_vec[i]) - cur[i]) / kh_dot_k
            for j in range(self.dim_in):
                dw = diff_i * k_hat[j]
                if dw != 0.0:
                    self.W_slot[i][j] += dw
                    modified += 1
        self.K_occ.append(k_hat)
        self.slot_records[name] = (tuple(k), tuple(float(v) for v in target_vec))
        return True, "OK", modified / float(max(1, self.weight_count()))

    def graft_bypass(self, u_hat: Sequence[float], theta_mid: float, delta_guard: float,
                     desired_delta: Sequence[float], gamma: float = 10.0) -> Tuple[bool, str, float]:
        """Exp-4 one-shot ReLU conditional bypass circuit into a reserved zeroed unit."""
        if self.bypass_used >= self.bypass_pool_size:
            return False, "BYPASS_POOL_FULL", 0.0
        nu = _norm2(u_hat)
        if nu <= 1e-12:
            return False, "ZERO_BYPASS_DIR", 0.0
        u = [float(v) / nu for v in u_hat]
        r = self.bypass_used
        self.W_in_bypass[r] = [gamma * uj for uj in u]
        self.b_in_bypass[r] = -gamma * (theta_mid + delta_guard)
        # Normalize against typical +0.4 margin above threshold
        scale = 1.0 / max(1e-6, gamma * 0.4)
        for i in range(self.dim_out):
            self.W_out_bypass[i][r] = float(desired_delta[i]) * scale
        self.bypass_used += 1
        mod_count = self.dim_in + 1 + self.dim_out
        return True, "OK", mod_count / float(max(1, self.weight_count()))

    def directional_ablate(self, u_bad: Sequence[float], cover_cols: Sequence[int], lam: float = 1.0) -> Tuple[bool, str, float]:
        """Exp-8 rank-1 orthogonal subtraction restricted strictly to cover_cols."""
        cols = sorted(set(int(c) for c in cover_cols if 0 <= int(c) < self.mlp_cols))
        if not cols:
            return False, "EMPTY_COVER_COLS", 0.0
        mod_frac = (len(cols) * self.dim_out) / float(max(1, self.weight_count()))
        if mod_frac > MAX_MODIFIED_FRACTION:
            return False, f"LOCALITY_BUDGET_EXCEEDED ({mod_frac:.4f} > {MAX_MODIFIED_FRACTION})", mod_frac
        nu = _norm2(u_bad)
        if nu <= 1e-12:
            return False, "ZERO_ABLATE_DIR", 0.0
        u = [float(v) / nu for v in u_bad]
        for c in cols:
            proj = sum(u[i] * self.W_mlp_out[i][c] for i in range(self.dim_out))
            for i in range(self.dim_out):
                self.W_mlp_out[i][c] -= float(lam) * proj * u[i]
        return True, "OK", mod_frac


@dataclass
class CJTUnit:
    name: str
    role: str
    beta: float = 1.0
    cutoff: float = 0.25
    sat: float = 0.85
    g_m: float = 1.0
    r_pi: float = 1.0


class CJTBank:
    """Cognitive Junction Transistor bank enforcing Law 2 (beta_eval == 1.0)."""

    def __init__(self) -> None:
        self.units: Dict[str, CJTUnit] = {
            "decompose_eval": CJTUnit("decompose_eval", "decompose", beta=1.0),
            "infer_eval": CJTUnit("infer_eval", "infer", beta=1.0),
            "learn_channel": CJTUnit("learn_channel", "learn", beta=1.4),
        }

    def adjust(self, unit_name: str, asom: ASOMLabel, importance: Fraction,
               margin_before: float, margin_after: float,
               noise_centroid: float = 0.2, sig_centroid: float = 0.7) -> CJTUnit:
        u = self.units[unit_name]
        if u.role in {"decompose", "infer"}:
            raise ConstitutionError("Law 2 violation: beta_eval must stay 1.0")
        alpha = 0.05 * float(importance)
        new_cutoff = (1.0 - alpha) * u.cutoff + alpha * 0.5 * (noise_centroid + sig_centroid)
        u.cutoff = min(u.sat - 0.05, max(0.05, new_cutoff))
        if asom == "STARVED":
            gain_rel = (margin_before - margin_after) / max(1e-6, abs(margin_before) if margin_before else 1.0)
            u.beta = min(4.0, max(0.25, u.beta * (1.0 + alpha * max(0.0, gain_rel))))
        elif asom in {"OVERSATURATED", "MISALIGNED"}:
            u.beta = max(0.25, u.beta * (1.0 - alpha))
        db = 0.05
        p_plus = [max(1e-6, 1.0 - min(0.9, u.cutoff + db)), max(1e-6, min(0.9, u.cutoff + db) * min(2.0, u.beta) * 0.5)]
        p_minus = [max(1e-6, 1.0 - max(0.01, u.cutoff - db)), max(1e-6, max(0.01, u.cutoff - db) * min(2.0, u.beta) * 0.5)]
        d_fr = fisher_rao_distance(p_plus, p_minus)
        u.g_m = d_fr / (2.0 * db)
        u.r_pi = u.beta / max(1e-4, u.g_m)
        return u


class MonotonicBias:
    """Strictly versioned ^5 working memory (faculties_v2/bias.py compatible semantics)."""

    def __init__(self, coordinator: str = "gemini_solo") -> None:
        self.coordinator = coordinator
        self.version = 0
        self.facts: Dict[str, Any] = {}
        self.digest = self._compute_digest()

    def _compute_digest(self) -> str:
        return _canon_sha({"version": self.version, "facts": self.facts})

    def write(self, key: str, value: Any, coordinator: str = "gemini_solo") -> int:
        if coordinator != self.coordinator:
            raise PermissionError("BIAS_OWNED_BY_ANOTHER_COORDINATOR")
        self.facts[str(key)] = value
        self.version += 1
        self.digest = self._compute_digest()
        return self.version


class RPMState:
    """Tracks RPM mechanisms & exact Fraction resolution lacunarity = 1 - used/4."""

    def __init__(self, mechanisms_used: int = 2) -> None:
        self.mechanisms_used = mechanisms_used
        self.resolved_prerequisites: List[str] = []

    @property
    def lacunarity(self) -> Fraction:
        return Fraction(1, 1) - Fraction(self.mechanisms_used, 4)

    def record_resolution(self, prereq: str, increment_mechanism: bool = False) -> None:
        if prereq not in self.resolved_prerequisites:
            self.resolved_prerequisites.append(prereq)
        if increment_mechanism and self.mechanisms_used < 4:
            self.mechanisms_used += 1


class RPAAtlasState:
    """Explicit Possibility Atlas states: HYPOTHETICAL -> VERIFIED | REJECTED."""

    def __init__(self) -> None:
        self.nodes: Dict[str, Dict[str, Any]] = {}

    def add_hypothetical(self, node_id: str, cas_address: str) -> None:
        self.nodes[node_id] = {"cas_address": cas_address, "status": "HYPOTHETICAL", "receipt": None}

    def promote_verified(self, node_id: str, receipt_sha: str) -> None:
        self.nodes[node_id]["status"] = "VERIFIED"
        self.nodes[node_id]["receipt"] = receipt_sha

    def reject(self, node_id: str, reason: str) -> None:
        self.nodes[node_id]["status"] = "REJECTED"
        self.nodes[node_id]["reason"] = reason


@dataclass(frozen=True)
class ShadowGateReport:
    passed: bool
    target_error_before: float
    target_error_after: float
    reg_passed_before: int
    reg_passed_after: int
    reg_total: int
    modified_fraction: float
    reason: str


@dataclass(frozen=True)
class SelfTeachReceipt:
    event_id: str
    op: WSPOp
    admitted: bool
    committed: bool
    rollback_executed: bool
    pre_weight_sha256: str
    post_weight_sha256: str
    pre_bias_version: int
    post_bias_version: int
    importance_verdict: ImportanceVerdict
    shadow_report: Optional[ShadowGateReport]
    fleet_receipt: Optional[FleetFragmentReceipt]
    rpm_lacunarity_after: str
    rpa_status: str
    receipt_sha256: str


class HELMSelfTeacher:
    """Closed zero-pretraining direct self-teaching executive over HELM weights + CJT/Bias/RPM/RPA."""

    def __init__(
        self,
        *,
        registry: Optional[ConceptCoverRegistry] = None,
        valve_gate: Optional[ImportanceValveGate] = None,
        wsp_module: Optional[AssociativeWSPModule] = None,
        recipe_book: Optional[WideRecipeBook] = None,
        cjt_bank: Optional[CJTBank] = None,
        bias: Optional[MonotonicBias] = None,
        rpm: Optional[RPMState] = None,
        rpa: Optional[RPAAtlasState] = None,
        ledger: Optional[FleetFragmentReceiptLedger] = None,
        loop_bad_direction: Optional[Tuple[float, ...]] = None,
    ) -> None:
        self.registry = registry or ConceptCoverRegistry()
        self.valve_gate = valve_gate or ImportanceValveGate()
        self.wsp = wsp_module or AssociativeWSPModule()
        self.recipe_book = recipe_book or WideRecipeBook()
        self.cjt_bank = cjt_bank or CJTBank()
        self.bias = bias or MonotonicBias()
        self.rpm = rpm or RPMState()
        self.rpa = rpa or RPAAtlasState()
        self.ledger = ledger or FleetFragmentReceiptLedger()
        self.tick = 0
        self.protected_probes: List[Tuple[str, Tuple[float, ...], Tuple[float, ...]]] = []
        self.bad_dir = loop_bad_direction or (1.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0)
        self.receipts: List[SelfTeachReceipt] = []

    def _eval_reg(self, extra_checks: Sequence[Callable[[], bool]] = ()) -> Tuple[int, int]:
        passed = 0
        total = len(self.protected_probes) + len(extra_checks)
        for _, x, y_tgt in self.protected_probes:
            pred = self.wsp.forward(x)
            err = _norm2([a - b for a, b in zip(pred, y_tgt)])
            if err < 1e-4:
                passed += 1
        for chk in extra_checks:
            if chk():
                passed += 1
        return passed, total

    def step(
        self,
        sig: TeachingSignal,
        *,
        extra_reg_checks: Sequence[Callable[[], bool]] = (),
        force_shadow_fail: bool = False,
    ) -> SelfTeachReceipt:
        self.tick += 1
        pre_w_sha = self.wsp.digest() + ":" + self.recipe_book.learned_digest()
        pre_b_ver = self.bias.version

        verdict = self.valve_gate.evaluate(self.tick, sig, self.registry)
        if not verdict.admitted:
            rec = SelfTeachReceipt(
                event_id=sig.event_id,
                op=sig.op,
                admitted=False,
                committed=False,
                rollback_executed=False,
                pre_weight_sha256=pre_w_sha,
                post_weight_sha256=pre_w_sha,
                pre_bias_version=pre_b_ver,
                post_bias_version=pre_b_ver,
                importance_verdict=verdict,
                shadow_report=None,
                fleet_receipt=None,
                rpm_lacunarity_after=str(self.rpm.lacunarity),
                rpa_status="NOT_CREATED",
                receipt_sha256=_canon_sha({"event": sig.event_id, "admitted": False, "gate": verdict.gate_interlock}),
            )
            self.receipts.append(rec)
            return rec

        node_id = f"wsp_{sig.event_id}"
        self.rpa.add_hypothetical(node_id, sig.cas_address)

        w_snap = self.wsp.snapshot()
        r_snap = copy.deepcopy(self.recipe_book)
        reg_before, reg_total = self._eval_reg(extra_reg_checks)

        err_before = 0.0
        if sig.op == "COMPILE_NEW_SLOT" and sig.slot_key is not None and sig.slot_target is not None:
            p0 = self.wsp.forward(sig.slot_key)
            err_before = _norm2([a - b for a, b in zip(p0, sig.slot_target)])
        elif sig.op == "DIRECTIONAL_ABLATE" and sig.target_probes:
            x0, _ = sig.target_probes[0]
            acts = [1.0 if c < 4 else 0.0 for c in range(self.wsp.mlp_cols)]
            p0 = self.wsp.forward(x0, mlp_acts=acts)
            err_before = abs(_dot(p0, self.bad_dir))
        elif sig.op == "GRAFT_BYPASS" and sig.target_probes:
            x0, y0 = sig.target_probes[0]
            p0 = self.wsp.forward(x0)
            err_before = _norm2([a - b for a, b in zip(p0, y0)])

        op_ok = False
        op_msg = "UNHANDLED_OP"
        mod_frac = 0.0
        cover_ent = self.registry.get_verified(sig.taxonomy, sig.concept_key)

        if sig.op == "EXACT_RECIPE_SOLVE" and sig.recipe_witness is not None:
            rw = sig.recipe_witness
            try:
                wres = self.recipe_book.witness(
                    rw["product"], rw["stock_before"], rw["made"], rw["ran_out"]
                )
                op_ok = bool(wres.get("admitted"))
                op_msg = str(wres.get("reason", "UNKNOWN"))
                mod_frac = 0.01
            except WideRefused as exc:
                op_ok = False
                op_msg = exc.code
        elif sig.op == "COMPILE_NEW_SLOT" and sig.slot_key is not None and sig.slot_target is not None:
            op_ok, op_msg, mod_frac = self.wsp.compile_new_slot(sig.concept_key, sig.slot_key, sig.slot_target)
        elif sig.op == "GRAFT_BYPASS" and sig.bypass_u_hat is not None and sig.bypass_desired_delta is not None:
            op_ok, op_msg, mod_frac = self.wsp.graft_bypass(
                sig.bypass_u_hat, sig.bypass_theta_mid, sig.bypass_delta_guard, sig.bypass_desired_delta
            )
        elif sig.op == "DIRECTIONAL_ABLATE" and cover_ent is not None:
            u_b = sig.ablate_u_bad or cover_ent.direction_unit or self.bad_dir
            lam = 1.0 if sig.asom_label in {"OVERSATURATED", "MISALIGNED"} else float(verdict.importance)
            op_ok, op_msg, mod_frac = self.wsp.directional_ablate(u_b, cover_ent.cover_cols, lam=lam)

        err_after = err_before
        if op_ok:
            if sig.op == "COMPILE_NEW_SLOT" and sig.slot_key is not None and sig.slot_target is not None:
                p1 = self.wsp.forward(sig.slot_key)
                err_after = _norm2([a - b for a, b in zip(p1, sig.slot_target)])
            elif sig.op == "DIRECTIONAL_ABLATE" and sig.target_probes:
                x0, _ = sig.target_probes[0]
                acts = [1.0 if c < 4 else 0.0 for c in range(self.wsp.mlp_cols)]
                p1 = self.wsp.forward(x0, mlp_acts=acts)
                err_after = abs(_dot(p1, self.bad_dir))
            elif sig.op == "GRAFT_BYPASS" and sig.target_probes:
                x0, y0 = sig.target_probes[0]
                p1 = self.wsp.forward(x0)
                err_after = _norm2([a - b for a, b in zip(p1, y0)])

        reg_after, _ = self._eval_reg(extra_reg_checks)
        improved = (sig.op == "EXACT_RECIPE_SOLVE" and op_ok) or (op_ok and err_after < err_before - 1e-6)
        no_reg = reg_after >= reg_before
        gate_pass = (not force_shadow_fail) and op_ok and improved and no_reg and (mod_frac <= MAX_MODIFIED_FRACTION)

        reason = "PASS" if gate_pass else (
            "FORCED_SHADOW_FAIL" if force_shadow_fail else
            f"REGRESSION_DETECTED ({reg_after}<{reg_before})" if not no_reg else
            f"OP_FAILED ({op_msg})"
        )
        s_rep = ShadowGateReport(gate_pass, err_before, err_after, reg_before, reg_after, reg_total, mod_frac, reason)

        if not gate_pass:
            self.wsp.restore(w_snap)
            self.recipe_book = r_snap
            self.rpa.reject(node_id, reason)
            post_w_sha = self.wsp.digest() + ":" + self.recipe_book.learned_digest()
            assert post_w_sha == pre_w_sha, "Atomic rollback failed to restore exact bytes!"
            rec = SelfTeachReceipt(
                event_id=sig.event_id,
                op=sig.op,
                admitted=True,
                committed=False,
                rollback_executed=True,
                pre_weight_sha256=pre_w_sha,
                post_weight_sha256=post_w_sha,
                pre_bias_version=pre_b_ver,
                post_bias_version=pre_b_ver,
                importance_verdict=verdict,
                shadow_report=s_rep,
                fleet_receipt=None,
                rpm_lacunarity_after=str(self.rpm.lacunarity),
                rpa_status="REJECTED",
                receipt_sha256=_canon_sha({"event": sig.event_id, "rollback": True, "reason": reason}),
            )
            self.receipts.append(rec)
            return rec

        if sig.op == "COMPILE_NEW_SLOT" and sig.slot_key is not None and sig.slot_target is not None:
            n_k = _norm2(sig.slot_key)
            self.protected_probes.append((sig.concept_key, tuple(v / n_k for v in sig.slot_key), sig.slot_target))

        self.cjt_bank.adjust(
            sig.cjt_unit_name, sig.asom_label, verdict.importance,
            margin_before=err_before, margin_after=err_after,
        )
        post_w_sha = self.wsp.digest() + ":" + self.recipe_book.learned_digest()
        fleet_rec = self.ledger.mint_and_verify(
            audit_id="helm-self-teach-v1",
            job_id=f"tick-{self.tick}-{sig.event_id}",
            worker_id="gemini-solo-cpu",
            shard_id=f"{sig.taxonomy}:{sig.concept_key}",
            definition_sha256=LOCKED_TKS_DEFINITION_SHA256,
            produced_outputs=[sig.op, "shadow_gate", "cjt_adjust"],
            missing_outputs=[],
            payload={"post_weight_sha256": post_w_sha, "importance": str(verdict.importance), "mod_frac": mod_frac},
        )
        self.bias.write(f"wsp:{sig.event_id}", {
            "op": sig.op, "concept": sig.concept_key, "importance": str(verdict.importance),
            "post_weight_sha256": post_w_sha, "fragment_ref": fleet_rec.fragment_ref,
        })
        self.rpm.record_resolution(sig.concept_key, increment_mechanism=(sig.rpm_cause == "REPAIR_SUBGOAL"))
        self.rpa.promote_verified(node_id, fleet_rec.payload_sha256)

        rec = SelfTeachReceipt(
            event_id=sig.event_id,
            op=sig.op,
            admitted=True,
            committed=True,
            rollback_executed=False,
            pre_weight_sha256=pre_w_sha,
            post_weight_sha256=post_w_sha,
            pre_bias_version=pre_b_ver,
            post_bias_version=self.bias.version,
            importance_verdict=verdict,
            shadow_report=s_rep,
            fleet_receipt=fleet_rec,
            rpm_lacunarity_after=str(self.rpm.lacunarity),
            rpa_status="VERIFIED",
            receipt_sha256=_canon_sha({"event": sig.event_id, "committed": True, "post": post_w_sha, "frag": fleet_rec.fragment_ref}),
        )
        self.receipts.append(rec)
        return rec
