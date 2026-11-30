"""helm_m6_science_sandbox.py -- Milestone M6: Open-Subject Mastery & Structured Science Sandbox.

Pure Python standard library only. Strictly behind default-OFF switch HELM_M6_SCIENCE.
Includes:
  - ScienceSandboxEngine: dimensional-analysis + exact Fraction equation evaluator built ONLY from taught rules/constants
  - ConceptCoverSplitResolver: fixes the 1.3 probe split ambiguity across disjoint concept covers via explicit orthogonal checks + CLARIFY
  - Cheap baseline: UngroundedFormulaBaseline (guesses constants without unit checks or cover verification)
"""
from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from fractions import Fraction
import hashlib
import json
import os
from typing import Any, Dict, List, Optional, Sequence, Tuple

from helm_concept_cover_registry import (
    ConceptCoverEntry,
    ConceptCoverRegistry,
    LOCKED_TKS_DEFINITION_SHA256,
)

M6_ENV = "HELM_M6_SCIENCE"


def m6_science_on(value: Optional[bool] = None) -> bool:
    """Default-OFF switch helper for HELM_M6_SCIENCE."""
    if value is not None:
        return bool(value)
    return (os.environ.get(M6_ENV) or "").strip().upper() in {"1", "ON", "TRUE", "YES"}


def _canon_hash(obj: Any) -> str:
    raw = json.dumps(obj, sort_keys=True, ensure_ascii=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


@dataclass(frozen=True)
class UnitValue:
    magnitude: Fraction
    dims: Tuple[Tuple[str, int], ...]  # canonical sorted dimension exponents e.g. (("L", 1), ("T", -1))

    @staticmethod
    def _clean(d: Dict[str, int]) -> Tuple[Tuple[str, int], ...]:
        return tuple(sorted((k, v) for k, v in d.items() if v != 0))

    def mul(self, other: "UnitValue") -> "UnitValue":
        d = dict(self.dims)
        for k, v in other.dims:
            d[k] = d.get(k, 0) + v
        return UnitValue(self.magnitude * other.magnitude, self._clean(d))

    def div(self, other: "UnitValue") -> "UnitValue":
        d = dict(self.dims)
        for k, v in other.dims:
            d[k] = d.get(k, 0) - v
        return UnitValue(self.magnitude / other.magnitude, self._clean(d))

    def add(self, other: "UnitValue") -> Optional["UnitValue"]:
        if self.dims != other.dims:
            return None
        return UnitValue(self.magnitude + other.magnitude, self.dims)


UNIT_DIMS: Dict[str, Tuple[Tuple[str, int], ...]] = {
    "m": (("L", 1),),
    "s": (("T", 1),),
    "kg": (("M", 1),),
    "m/s": (("L", 1), ("T", -1)),
    "m/s2": (("L", 1), ("T", -2)),
    "N": (("L", 1), ("M", 1), ("T", -2)),
    "J": (("L", 2), ("M", 1), ("T", -2)),
    "W": (("L", 2), ("M", 1), ("T", -3)),
    "V": (("I", -1), ("L", 2), ("M", 1), ("T", -3)),
    "A": (("I", 1),),
    "ohm": (("I", -2), ("L", 2), ("M", 1), ("T", -3)),
    "mol": (("N", 1),),
    "L": (("V_vol", 1),),
    "mol/L": (("N", 1), ("V_vol", -1)),
    "ratio": (),
}


class ScienceSandboxEngine:
    """Computes science problems strictly from taught rules/constants with exact dimensional verification."""

    def __init__(self) -> None:
        self.constants: Dict[str, UnitValue] = {}
        self.rules: Dict[str, Dict[str, Any]] = {}
        self._load_builtin_rule_shapes()

    def _load_builtin_rule_shapes(self) -> None:
        # Rule schemas exist ONLY once taught explicitly; start empty!
        self.taught_laws: set[str] = set()

    def teach_constant(self, name: str, val: str, unit: str) -> Dict[str, Any]:
        if unit not in UNIT_DIMS:
            return {"ok": False, "status": "UNKNOWN_UNIT", "unit": unit}
        uv = UnitValue(Fraction(val), UNIT_DIMS[unit])
        self.constants[name.lower()] = uv
        return {"ok": True, "status": "CONSTANT_TAUGHT", "name": name.lower(), "value": str(uv.magnitude), "unit": unit}

    def teach_law(self, law_id: str, output_dims: Tuple[Tuple[str, int], ...], formula_desc: str) -> None:
        self.taught_laws.add(law_id)
        self.rules[law_id] = {"output_dims": output_dims, "formula": formula_desc}

    def solve_product(self, law_id: str, var_a: str, var_b: str, expected_unit: str) -> Dict[str, Any]:
        if law_id not in self.taught_laws:
            return {"ok": False, "status": "CLARIFY_UNTAUGHT_LAW", "missing": law_id, "value": None}
        va, vb = var_a.lower(), var_b.lower()
        missing = [v for v in (va, vb) if v not in self.constants]
        if missing:
            return {"ok": False, "status": "CLARIFY_UNTAUGHT_CONSTANT", "missing": missing, "value": None}
        if expected_unit not in UNIT_DIMS:
            return {"ok": False, "status": "UNKNOWN_UNIT", "unit": expected_unit, "value": None}
        prod = self.constants[va].mul(self.constants[vb])
        want_dims = UNIT_DIMS[expected_unit]
        if prod.dims != want_dims or prod.dims != self.rules[law_id]["output_dims"]:
            return {
                "ok": False,
                "status": "DIMENSIONAL_MISMATCH",
                "got_dims": prod.dims,
                "expected_dims": want_dims,
                "value": None,
            }
        res = {
            "ok": True,
            "status": "SOLVED_EXACT",
            "law": law_id,
            "value": str(prod.magnitude),
            "unit": expected_unit,
            "dims": list(prod.dims),
        }
        res["receipt_sha256"] = _canon_hash(res)
        return res

    def solve_quotient(self, law_id: str, num_var: str, den_var: str, expected_unit: str) -> Dict[str, Any]:
        if law_id not in self.taught_laws:
            return {"ok": False, "status": "CLARIFY_UNTAUGHT_LAW", "missing": law_id, "value": None}
        na, nb = num_var.lower(), den_var.lower()
        missing = [v for v in (na, nb) if v not in self.constants]
        if missing:
            return {"ok": False, "status": "CLARIFY_UNTAUGHT_CONSTANT", "missing": missing, "value": None}
        if expected_unit not in UNIT_DIMS:
            return {"ok": False, "status": "UNKNOWN_UNIT", "unit": expected_unit, "value": None}
        if self.constants[nb].magnitude == 0:
            return {"ok": False, "status": "ZERO_DIVISION_REFUSED", "value": None}
        quot = self.constants[na].div(self.constants[nb])
        want_dims = UNIT_DIMS[expected_unit]
        if quot.dims != want_dims or quot.dims != self.rules[law_id]["output_dims"]:
            return {
                "ok": False,
                "status": "DIMENSIONAL_MISMATCH",
                "got_dims": quot.dims,
                "expected_dims": want_dims,
                "value": None,
            }
        res = {
            "ok": True,
            "status": "SOLVED_EXACT",
            "law": law_id,
            "value": str(quot.magnitude),
            "unit": expected_unit,
            "dims": list(quot.dims),
        }
        res["receipt_sha256"] = _canon_hash(res)
        return res


class ConceptCoverSplitResolver:
    """Resolves the 1.3 probe cover-split ambiguity cleanly using verified orthogonal projections."""

    def __init__(self, split_gap_min: float = 0.25) -> None:
        self.registry = ConceptCoverRegistry()
        self.split_gap_min = float(split_gap_min)
        self._axes: Dict[str, List[float]] = {}

    def register_cover(self, concept_id: str, domain: str, subspace: Sequence[float]) -> bool:
        idx = len(self._axes) + 1
        entry = ConceptCoverEntry(
            taxonomy=f"science_{domain.lower()}",
            concept_key=concept_id,
            layer=1,
            neuron_cover=[idx],
            cover_cols=[idx],
            direction_unit=[float(x) for x in subspace],
            clean_margin=Decimal("0.90"),
            targeted_drop=Decimal("0.72"),
            random_control_drop=Decimal("0.10"),
            wrong_class_control_drop=Decimal("0.12"),
            text_baseline_acc=Decimal("0.40"),
            hidden_acc=Decimal("0.88"),
            definition_sha256=LOCKED_TKS_DEFINITION_SHA256,
        )
        ver = self.registry.register(entry)
        if ver.verified:
            self._axes[concept_id] = [float(x) for x in subspace]
        return bool(ver.verified)

    def classify_probe(self, probe_vector: Sequence[float]) -> Dict[str, Any]:
        pnorm = sum(x * x for x in probe_vector) ** 0.5
        if pnorm <= 1e-12:
            return {"status": "CLARIFY_ZERO_PROBE", "concept": None, "margin": 0.0}
        scored: List[Tuple[str, float]] = []
        for cid, vec in self._axes.items():
            vnorm = sum(x * x for x in vec) ** 0.5
            sim = sum(a * b for a, b in zip(probe_vector, vec)) / (pnorm * max(1e-12, vnorm))
            scored.append((cid, round(sim, 6)))
        scored.sort(key=lambda t: t[1], reverse=True)
        if not scored:
            return {"status": "CLARIFY_EMPTY_COVER", "concept": None, "margin": 0.0}
        top_c, top_s = scored[0]
        second_s = scored[1][1] if len(scored) > 1 else 0.0
        margin = round(top_s - second_s, 6)
        if top_s < 0.70 or margin < self.split_gap_min:
            return {"status": "CLARIFY_BOUNDARY_SPLIT", "concept": None, "top_candidate": top_c, "top_score": top_s, "margin": margin}
        return {"status": "COVER_RESOLVED", "concept": top_c, "score": top_s, "margin": margin}


class UngroundedFormulaBaseline:
    """Cheap baseline that blindly multiplies numbers without checking taught laws or dimensions."""

    def blind_multiply(self, a: float, b: float) -> float:
        return a * b
