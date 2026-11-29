"""helm_concept_cover_registry.py -- CAS Harness Concept-to-Weight Cover Registry & Fail-Closed Fragment Receipts.

Bridges CAS Harness Fleet Probes (Stage 9 40E & Stage 27F 28F neuron covers) and Fleet Executive/Verifier
into HELM's zero-pretraining direct weight-adjustment loop (`helm_self_teach.py`).
"""
from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal
import hashlib
import json
import math
from typing import Any, Dict, List, Literal, Optional, Sequence, Tuple

LOCKED_TKS_DEFINITION_SHA256 = "a124302ed93c7b8571b24a5cdf14433adf904eb94fd65895c6fd25fae58e28a0"
COVER_CONFIDENCE_FORMULA = "targeted_drop / clean_margin"
MAX_REPORTABLE_COVER_CONFIDENCE = Decimal("0.95")
SURFACE_BASELINE_THRESHOLD = Decimal("0.60")
MIN_CONTROL_RATIO = Decimal("2.0")

PlasticityState = Literal["PLASTIC", "DAMPED", "CONSOLIDATED", "FROZEN"]
VerifierDecision = Literal["ACCEPT", "SUPPRESS", "FLAG_FOR_HUMAN_REVIEW"]


def _canon_json(obj: Any) -> str:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=True)


def _sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _unit_vec(vec: Sequence[float]) -> Tuple[float, ...]:
    norm = math.sqrt(sum(float(x) * float(x) for x in vec))
    if norm <= 1e-12 or not math.isfinite(norm):
        return tuple(0.0 for _ in vec)
    return tuple(float(x) / norm for x in vec)


@dataclass(frozen=True)
class CoverVerificationResult:
    verified: bool
    status: str
    reason: str
    confidence_score: Optional[str] = None
    confidence_tier: str = "unavailable"


@dataclass
class ConceptCoverEntry:
    """One localized concept-to-weight coordinate record."""
    taxonomy: str
    concept_key: str
    layer: int
    neuron_cover: Tuple[str, ...]
    cover_cols: Tuple[int, ...]
    direction_unit: Tuple[float, ...]
    clean_margin: Decimal
    targeted_drop: Decimal
    random_control_drop: Decimal
    wrong_class_control_drop: Decimal
    text_baseline_acc: Decimal
    hidden_acc: Decimal
    definition_sha256: str = LOCKED_TKS_DEFINITION_SHA256
    plasticity_state: PlasticityState = "PLASTIC"
    bridge_delta_vs_none: Decimal = Decimal("0.0")
    bridge_sign_p: Decimal = Decimal("1.0")
    consolidated_anchor_sha256: Optional[str] = None
    verification: Optional[CoverVerificationResult] = field(default=None, init=False)

    def __post_init__(self) -> None:
        self.clean_margin = Decimal(str(self.clean_margin))
        self.targeted_drop = Decimal(str(self.targeted_drop))
        self.random_control_drop = Decimal(str(self.random_control_drop))
        self.wrong_class_control_drop = Decimal(str(self.wrong_class_control_drop))
        self.text_baseline_acc = Decimal(str(self.text_baseline_acc))
        self.hidden_acc = Decimal(str(self.hidden_acc))
        self.bridge_delta_vs_none = Decimal(str(self.bridge_delta_vs_none))
        self.bridge_sign_p = Decimal(str(self.bridge_sign_p))
        self.direction_unit = _unit_vec(self.direction_unit)
        self.neuron_cover = tuple(self.neuron_cover)
        self.cover_cols = tuple(int(c) for c in self.cover_cols)
        self.verification = verify_cover_entry(self)

    @property
    def full_key(self) -> str:
        return f"{self.taxonomy}:{self.concept_key}"

    @property
    def is_verified(self) -> bool:
        return self.verification is not None and self.verification.verified


def verify_cover_entry(entry: ConceptCoverEntry) -> CoverVerificationResult:
    """Fail-closed validation enforcing CAS Harness definition lock, surface gate, and control ratio."""
    if entry.definition_sha256 != LOCKED_TKS_DEFINITION_SHA256:
        return CoverVerificationResult(False, "rejected", "DEFINITION_HASH_MISMATCH")
    if not entry.cover_cols or not entry.neuron_cover:
        return CoverVerificationResult(False, "rejected", "EMPTY_NEURON_COVER")
    if entry.text_baseline_acc >= SURFACE_BASELINE_THRESHOLD:
        return CoverVerificationResult(False, "rejected", "SURFACE_LEAKAGE_FAILED")
    if entry.clean_margin <= Decimal("0") or entry.targeted_drop <= Decimal("0"):
        return CoverVerificationResult(False, "rejected", "NON_POSITIVE_CAUSAL_MARGIN")

    conf = entry.targeted_drop / entry.clean_margin
    if conf > MAX_REPORTABLE_COVER_CONFIDENCE:
        return CoverVerificationResult(False, "unavailable", "CONFIDENCE_ABOVE_MAX_REPORTABLE_CAP_0_95")

    max_ctrl = max(entry.random_control_drop, entry.wrong_class_control_drop, Decimal("0"))
    if max_ctrl > Decimal("0") and entry.targeted_drop < MIN_CONTROL_RATIO * max_ctrl:
        return CoverVerificationResult(False, "rejected", "FAILED_2X_MATCHED_CONTROL_RATIO")

    if conf > Decimal("0.8"):
        tier = "high"
    elif conf >= Decimal("0.5"):
        tier = "medium"
    else:
        tier = "low"
    return CoverVerificationResult(True, "verified", "OK", confidence_score=str(conf), confidence_tier=tier)


class ConceptCoverRegistry:
    """In-process Concept-to-Weight address book with strict fail-closed lookup."""

    def __init__(self) -> None:
        self._entries: Dict[str, ConceptCoverEntry] = {}

    def register(self, entry: ConceptCoverEntry) -> CoverVerificationResult:
        res = verify_cover_entry(entry)
        entry.verification = res
        self._entries[entry.full_key] = entry
        return res

    def get(self, taxonomy: str, concept_key: str) -> Optional[ConceptCoverEntry]:
        return self._entries.get(f"{taxonomy}:{concept_key}")

    def get_verified(self, taxonomy: str, concept_key: str) -> Optional[ConceptCoverEntry]:
        ent = self.get(taxonomy, concept_key)
        if ent is None or not ent.is_verified:
            return None
        return ent

    def set_plasticity(self, taxonomy: str, concept_key: str, state: PlasticityState, anchor_sha256: Optional[str] = None) -> None:
        ent = self.get(taxonomy, concept_key)
        if ent is None:
            raise KeyError(f"Unknown cover {taxonomy}:{concept_key}")
        ent.plasticity_state = state
        if anchor_sha256 is not None:
            ent.consolidated_anchor_sha256 = anchor_sha256

    def summary(self) -> Dict[str, Any]:
        verified = sum(1 for e in self._entries.values() if e.is_verified)
        return {"total": len(self._entries), "verified": verified, "rejected": len(self._entries) - verified}


@dataclass(frozen=True)
class FleetFragmentReceipt:
    schema_version: str
    audit_id: str
    job_id: str
    worker_id: str
    shard_id: str
    definition_sha256: str
    produced_outputs: Tuple[str, ...]
    missing_outputs: Tuple[str, ...]
    payload_sha256: str
    fragment_ref: str
    verifier_decision: VerifierDecision


class FleetFragmentReceiptLedger:
    """Anti-replay canonical receipt ledger modeled on CAS Harness Fleet Executor & Verifier."""

    SCHEMA = "cas_harness_evidence_fragment.v1"

    def __init__(self) -> None:
        self._seen_refs: set[str] = set()
        self.receipts: List[FleetFragmentReceipt] = []

    def mint_and_verify(
        self,
        *,
        audit_id: str,
        job_id: str,
        worker_id: str,
        shard_id: str,
        definition_sha256: str,
        produced_outputs: Sequence[str],
        missing_outputs: Sequence[str],
        payload: Dict[str, Any],
        worm_retained: bool = True,
    ) -> FleetFragmentReceipt:
        prod = tuple(produced_outputs)
        miss = tuple(missing_outputs)
        if set(prod) & set(miss):
            raise ValueError("PRODUCED_AND_MISSING_OVERLAP")
        canon_payload = _canon_json({"schema_version": self.SCHEMA, "payload": payload})
        p_sha = _sha256_text(canon_payload)
        frag_ref = f"cas-fragment://{audit_id}/{job_id}/{worker_id}/{shard_id}/sha256:{p_sha}"
        if frag_ref in self._seen_refs:
            raise ValueError(f"REPLAYED_FRAGMENT_REF: {frag_ref}")
        self._seen_refs.add(frag_ref)

        if definition_sha256 != LOCKED_TKS_DEFINITION_SHA256 or miss or not worm_retained or not prod:
            decision: VerifierDecision = "FLAG_FOR_HUMAN_REVIEW"
        else:
            decision = "ACCEPT"

        rec = FleetFragmentReceipt(
            schema_version=self.SCHEMA,
            audit_id=audit_id,
            job_id=job_id,
            worker_id=worker_id,
            shard_id=shard_id,
            definition_sha256=definition_sha256,
            produced_outputs=prod,
            missing_outputs=miss,
            payload_sha256=p_sha,
            fragment_ref=frag_ref,
            verifier_decision=decision,
        )
        self.receipts.append(rec)
        return rec
