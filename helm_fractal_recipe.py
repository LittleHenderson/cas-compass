"""helm_fractal_recipe.py -- Unified Physical + Fractal Limiting-Reagent Recipes (Item 10),
Compositional Logic Gates AND/OR/NOT/XOR + Difficulty-Tiered D/W/P Thresholds (Item 12),
and Exact Feasibility Resistance Factor (Item 14).

Pure Python stdlib only (exact Fraction arithmetic). Default-OFF behind HELM_FRACTAL_RECIPE=1.
Enforces strict G-ABSENT Anti-Mind-Reading Lock: unwitnessed fractal prerequisites remain
UNDETERMINED and generate targeted CLARIFY questions -- never invented psychological diagnoses.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from fractions import Fraction
import hashlib
import json
import os
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple, Union

from helm_noetic_fractal import FractalAddress, fractal_switch_on

FRACTAL_RECIPE_SWITCH_ENV = "HELM_FRACTAL_RECIPE"


def fractal_recipe_on() -> bool:
    return fractal_switch_on(FRACTAL_RECIPE_SWITCH_ENV)


def _frac(val: Any) -> Fraction:
    if isinstance(val, Fraction):
        return val
    if isinstance(val, int) and not isinstance(val, bool):
        return Fraction(val, 1)
    return Fraction(str(val))


def _canon_sha(obj: Any) -> str:
    return hashlib.sha256(
        json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode("utf-8")
    ).hexdigest()


# ==============================================================================
# Item 14: Exact Feasibility Resistance Factor (Ch. 24 §24.6, p. 538)
# ==============================================================================
RESISTANCE_FEASIBLE_MAX = Fraction(30, 1)
RESISTANCE_WARN_MAX = Fraction(50, 1)


@dataclass(frozen=True)
class ResistanceReceipt:
    scope: Fraction
    specificity: Fraction
    speed: Fraction
    resources: Fraction
    resistance: Optional[Fraction]
    status: str  # FEASIBLE | WARN_ADAPT | HALT_BLOCK
    reason: str
    adaptations: Tuple[str, ...]
    receipt_sha256: str

    def as_dict(self) -> Dict[str, Any]:
        return {
            "scope": str(self.scope),
            "specificity": str(self.specificity),
            "speed": str(self.speed),
            "resources": str(self.resources),
            "resistance": "INFINITE_RESISTANCE" if self.resistance is None else str(self.resistance),
            "status": self.status,
            "reason": self.reason,
            "adaptations": list(self.adaptations),
            "receipt_sha256": self.receipt_sha256,
        }


def evaluate_feasibility_resistance(
    *,
    scope: Any,
    specificity: Any,
    speed: Any,
    resources: Any,
) -> ResistanceReceipt:
    """Exact Fraction Resistance = (Scope * Specificity * Speed) / Resources.

    Thresholds:
      - Resources <= 0: fail-closed HALT_BLOCK (INFINITE_RESISTANCE)
      - Resistance <= 30: FEASIBLE
      - 30 < Resistance <= 50: WARN_ADAPT
      - Resistance > 50: HALT_BLOCK
    """
    sc = _frac(scope)
    sp = _frac(specificity)
    sd = _frac(speed)
    rs = _frac(resources)
    if sc < 0 or sp < 0 or sd < 0:
        raise ValueError("scope, specificity, and speed must be non-negative")

    if rs <= 0:
        reason = f"HALT_BLOCK: Resources={rs} <= 0 yields INFINITE_RESISTANCE."
        adapt = ("Build available resources above 0 before attempting execution.",)
        return ResistanceReceipt(
            sc, sp, sd, rs, None, "HALT_BLOCK", reason, adapt,
            _canon_sha({"sc": str(sc), "sp": str(sp), "sd": str(sd), "rs": str(rs), "st": "HALT_BLOCK"}),
        )

    res = (sc * sp * sd) / rs
    if res <= RESISTANCE_FEASIBLE_MAX:
        status = "FEASIBLE"
        reason = f"FEASIBLE: exact Resistance={res} <= {RESISTANCE_FEASIBLE_MAX}."
        adapt: Tuple[str, ...] = ()
    elif res <= RESISTANCE_WARN_MAX:
        status = "WARN_ADAPT"
        reason = f"WARN_ADAPT: exact Resistance={res} is in (30, 50]; adapt plan before committing."
        adapt = (
            "Reduce Scope into smaller milestones.",
            "Slow Speed / widen timeline cadence.",
            "Increase Resources before execution.",
        )
    else:
        status = "HALT_BLOCK"
        reason = f"HALT_BLOCK: exact Resistance={res} > {RESISTANCE_WARN_MAX}; plan infeasible as specified."
        adapt = (
            "Cut Scope or Specificity substantially.",
            "Extend timeline (lower Speed).",
            "Accumulate Resources until Resistance <= 30.",
        )

    return ResistanceReceipt(
        sc, sp, sd, rs, res, status, reason, adapt,
        _canon_sha({"sc": str(sc), "sp": str(sp), "sd": str(sd), "rs": str(rs), "res": str(res), "st": status}),
    )


# ==============================================================================
# Item 12: Compositional Logic Gates (AND / OR / NOT / XOR) + Difficulty D/W/P Thresholds
# ==============================================================================
DIFFICULTY_DWP_THRESHOLDS: Dict[str, Tuple[Fraction, Fraction, Fraction]] = {
    "easy": (Fraction(2, 10), Fraction(3, 10), Fraction(4, 10)),
    "medium": (Fraction(3, 10), Fraction(5, 10), Fraction(7, 10)),
    "hard": (Fraction(5, 10), Fraction(7, 10), Fraction(9, 10)),
}


def evaluate_dwp_difficulty_gate(
    *,
    desire: Any,
    wisdom: Any,
    power: Any,
    difficulty: str = "medium",
) -> Dict[str, Any]:
    """Exact-Fraction difficulty-tiered D/W/P gate (Appendix F p. 739)."""
    diff = str(difficulty).lower()
    if diff not in DIFFICULTY_DWP_THRESHOLDS:
        raise ValueError(f"Unknown difficulty {difficulty!r}; expected one of {sorted(DIFFICULTY_DWP_THRESHOLDS)}")
    t_d, t_w, t_p = DIFFICULTY_DWP_THRESHOLDS[diff]
    d, w, p = _frac(desire), _frac(wisdom), _frac(power)
    deficits = {
        "D": max(Fraction(0), t_d - d),
        "W": max(Fraction(0), t_w - w),
        "P": max(Fraction(0), t_p - p),
    }
    passed = all(v == 0 for v in deficits.values())
    bottleneck = None if passed else max(("D", "W", "P"), key=lambda k: deficits[k])
    return {
        "difficulty": diff,
        "thresholds": {"D": str(t_d), "W": str(t_w), "P": str(t_p)},
        "values": {"D": str(d), "W": str(w), "P": str(p)},
        "deficits": {k: str(v) for k, v in deficits.items()},
        "passed": passed,
        "bottleneck_face": bottleneck,
    }


@dataclass(frozen=True)
class GateEvaluation:
    status: str  # SATISFIED | BLOCKED | UNDETERMINED
    score: Optional[Fraction]
    winning_branch: Optional[str] = None
    blocking_reasons: Tuple[str, ...] = ()
    unknown_keys: Tuple[str, ...] = ()

    def as_dict(self) -> Dict[str, Any]:
        return {
            "status": self.status,
            "score": None if self.score is None else str(self.score),
            "winning_branch": self.winning_branch,
            "blocking_reasons": list(self.blocking_reasons),
            "unknown_keys": list(self.unknown_keys),
        }


@dataclass(frozen=True)
class LeafGate:
    """Single atomic prerequisite checked in `facts` mapping.

    `facts[key]` may be:
      - omitted / None -> UNDETERMINED (never guessed!)
      - bool -> SATISFIED (score 1) if True, BLOCKED (score 0) if False
      - Fraction / int / str -> SATISFIED if >= threshold (score = val / threshold if ratio_mode else val), else BLOCKED.
    """

    key: str
    threshold: Fraction = Fraction(1, 1)
    label: str = ""
    ratio_yield: bool = False

    def evaluate(self, facts: Mapping[str, Any]) -> GateEvaluation:
        name = self.label or self.key
        if self.key not in facts or facts[self.key] is None:
            return GateEvaluation("UNDETERMINED", None, None, (), (self.key,))
        raw = facts[self.key]
        if isinstance(raw, bool):
            if raw:
                return GateEvaluation("SATISFIED", Fraction(1, 1), name, (), ())
            return GateEvaluation("BLOCKED", Fraction(0, 1), None, (f"BLOCKED:{name}",), ())
        val = _frac(raw)
        th = _frac(self.threshold)
        if th <= 0:
            raise ValueError(f"Threshold must be > 0 for {self.key}")
        score = (val / th) if self.ratio_yield else val
        if val >= th:
            return GateEvaluation("SATISFIED", score, name, (), ())
        return GateEvaluation("BLOCKED", score, None, (f"SHORT:{name}({val}<{th})",), ())


@dataclass(frozen=True)
class AndGate:
    children: Tuple[Any, ...]
    label: str = "AND"

    def evaluate(self, facts: Mapping[str, Any]) -> GateEvaluation:
        if not self.children:
            return GateEvaluation("UNDETERMINED", None, None, ("EMPTY_AND",), ())
        evals = [c.evaluate(facts) for c in self.children]
        blocked = [e for e in evals if e.status == "BLOCKED"]
        unknown = [e for e in evals if e.status == "UNDETERMINED"]
        if blocked:
            reasons = tuple(r for e in blocked for r in e.blocking_reasons)
            scores = [e.score for e in blocked if e.score is not None]
            return GateEvaluation("BLOCKED", min(scores) if scores else Fraction(0), None, reasons, tuple(u for e in unknown for u in e.unknown_keys))
        if unknown:
            return GateEvaluation("UNDETERMINED", None, None, (), tuple(u for e in unknown for u in e.unknown_keys))
        # All SATISFIED -> exact limiting bottleneck = minimum score
        best_min = min(evals, key=lambda e: e.score if e.score is not None else Fraction(0))
        return GateEvaluation("SATISFIED", best_min.score, best_min.winning_branch or self.label, (), ())


@dataclass(frozen=True)
class OrGate:
    """Substitute / alternative path gate: wins with maximum exact yield across viable substitutes."""

    children: Tuple[Any, ...]
    label: str = "OR"

    def evaluate(self, facts: Mapping[str, Any]) -> GateEvaluation:
        if not self.children:
            return GateEvaluation("UNDETERMINED", None, None, ("EMPTY_OR",), ())
        evals = [c.evaluate(facts) for c in self.children]
        satisfied = [e for e in evals if e.status == "SATISFIED"]
        if satisfied:
            winner = max(satisfied, key=lambda e: e.score if e.score is not None else Fraction(0))
            return GateEvaluation("SATISFIED", winner.score, winner.winning_branch or self.label, (), ())
        unknown = [e for e in evals if e.status == "UNDETERMINED"]
        if unknown:
            return GateEvaluation("UNDETERMINED", None, None, (), tuple(u for e in unknown for u in e.unknown_keys))
        reasons = tuple(r for e in evals for r in e.blocking_reasons)
        return GateEvaluation("BLOCKED", Fraction(0), None, reasons, ())


@dataclass(frozen=True)
class NotGate:
    """Exclusion / allergy / forbidden precondition gate (fails closed if PRESENT; UNDETERMINED if unchecked)."""

    child: Any
    label: str = "NOT"
    safety_critical: bool = True

    def evaluate(self, facts: Mapping[str, Any]) -> GateEvaluation:
        res = self.child.evaluate(facts)
        if res.status == "SATISFIED":
            # Forbidden element/condition IS present -> fail closed BLOCKED!
            return GateEvaluation("BLOCKED", Fraction(0), None, (f"EXCLUDED_PRESENT:{self.label}",), ())
        if res.status == "UNDETERMINED":
            return GateEvaluation("UNDETERMINED", None, None, (), res.unknown_keys)
        # Child explicitly absent/false -> exclusion satisfied!
        return GateEvaluation("SATISFIED", Fraction(1), self.label, (), ())


@dataclass(frozen=True)
class XorGate:
    """Mutually exclusive choice gate: passes iff strictly 1 branch is SATISFIED and the other is BLOCKED."""

    left: Any
    right: Any
    label: str = "XOR"

    def evaluate(self, facts: Mapping[str, Any]) -> GateEvaluation:
        l_ev = self.left.evaluate(facts)
        r_ev = self.right.evaluate(facts)
        if l_ev.status == "SATISFIED" and r_ev.status == "SATISFIED":
            return GateEvaluation(
                "BLOCKED", Fraction(0), None,
                (f"XOR_CONFLICT_BOTH_ACTIVE:{self.label}",), (),
            )
        if l_ev.status == "UNDETERMINED" or r_ev.status == "UNDETERMINED":
            return GateEvaluation("UNDETERMINED", None, None, (), l_ev.unknown_keys + r_ev.unknown_keys)
        if l_ev.status == "SATISFIED" and r_ev.status == "BLOCKED":
            return GateEvaluation("SATISFIED", l_ev.score, l_ev.winning_branch or f"{self.label}:LEFT", (), ())
        if r_ev.status == "SATISFIED" and l_ev.status == "BLOCKED":
            return GateEvaluation("SATISFIED", r_ev.score, r_ev.winning_branch or f"{self.label}:RIGHT", (), ())
        return GateEvaluation(
            "BLOCKED", Fraction(0), None,
            (f"XOR_NEITHER_ACTIVE:{self.label}",) + l_ev.blocking_reasons + r_ev.blocking_reasons, (),
        )


# ==============================================================================
# Item 10: Unified Physical + Fractal Limiting-Reagent Recipe Solver
# ==============================================================================
@dataclass(frozen=True)
class FractalPrereq:
    fractal_address: str
    label: str
    required_readiness: Fraction = Fraction(1, 1)
    clarify_prompt: str = ""

    def __post_init__(self) -> None:
        # Validate canonical fractal address at construction time
        FractalAddress.parse(self.fractal_address)
        object.__setattr__(self, "required_readiness", _frac(self.required_readiness))


@dataclass(frozen=True)
class UnifiedFractalRecipe:
    goal_name: str
    physical_reagents: Dict[str, Fraction]  # required per 1 unit of goal
    fractal_prereqs: Tuple[FractalPrereq, ...] = ()
    logic_gate: Optional[Any] = None  # optional Item 12 Gate AST over facts
    difficulty: Optional[str] = None


def evaluate_unified_recipe(
    recipe: UnifiedFractalRecipe,
    *,
    physical_stock: Mapping[str, Any],
    witnessed_fractals: Mapping[str, Any],
    gate_facts: Optional[Mapping[str, Any]] = None,
) -> Dict[str, Any]:
    """Unified Physical + Fractal Limiting-Reagent Solver with strict G-ABSENT Anti-Mind-Reading Lock.

    Returns exact limiting_factor in:
      - PHYSICAL_LIMIT
      - FRACTAL_LIMIT
      - COUPLED_LIMIT
      - UNDETERMINED
      - READY
    """
    # 1. Physical stoichiometric reagents (D-world 6)
    phys_missing: List[str] = []
    phys_yields: Dict[str, Fraction] = {}
    phys_blocked_items: List[str] = []
    for ing, req_raw in recipe.physical_reagents.items():
        req = _frac(req_raw)
        if req <= 0:
            raise ValueError(f"Physical reagent requirement must be > 0: {ing}={req}")
        if ing not in physical_stock or physical_stock[ing] is None:
            phys_missing.append(ing)
        else:
            avail = _frac(physical_stock[ing])
            y = avail / req
            phys_yields[ing] = y
            if avail <= 0 or y < Fraction(1, 1):
                phys_blocked_items.append(ing)

    # 2. Witnessed fractal prerequisites (X.Y.Z) -- STRICT G-ABSENT LOCK!
    frac_unwitnessed: List[FractalPrereq] = []
    frac_scores: Dict[str, Fraction] = {}
    frac_blocked: List[str] = []
    for fp in recipe.fractal_prereqs:
        key_canon = FractalAddress.parse(fp.fractal_address).canonical_str()
        val = None
        if fp.fractal_address in witnessed_fractals and witnessed_fractals[fp.fractal_address] is not None:
            val = witnessed_fractals[fp.fractal_address]
        elif key_canon in witnessed_fractals and witnessed_fractals[key_canon] is not None:
            val = witnessed_fractals[key_canon]
        elif fp.label in witnessed_fractals and witnessed_fractals[fp.label] is not None:
            val = witnessed_fractals[fp.label]

        if val is None:
            frac_unwitnessed.append(fp)
        else:
            sc = _frac(1 if val is True else (0 if val is False else val))
            frac_scores[fp.fractal_address] = sc
            if sc < fp.required_readiness:
                frac_blocked.append(fp.fractal_address)

    # 3. Optional Item 12 Logic Gate
    gate_eval: Optional[GateEvaluation] = None
    if recipe.logic_gate is not None:
        merged_facts: Dict[str, Any] = dict(physical_stock)
        merged_facts.update(witnessed_fractals)
        if gate_facts:
            merged_facts.update(gate_facts)
        gate_eval = recipe.logic_gate.evaluate(merged_facts)

    # Generate targeted non-jargon CLARIFY questions ONLY for unwitnessed/missing items (never guess!)
    clarify_questions: List[str] = []
    for ing in phys_missing:
        clarify_questions.append(f"How much {ing} do you currently have on hand?")
    for fp in frac_unwitnessed:
        q = fp.clarify_prompt.strip() if fp.clarify_prompt.strip() else f"Have you confirmed readiness for '{fp.label}'?"
        clarify_questions.append(q)
    if gate_eval is not None and gate_eval.status == "UNDETERMINED":
        for uk in gate_eval.unknown_keys:
            clarify_questions.append(f"Can you confirm the current status of '{uk}'?")

    # Compute exact fractional physical yield and fractal readiness
    phys_yield: Optional[Fraction] = min(phys_yields.values()) if (phys_yields and not phys_missing) else (
        Fraction(0) if phys_blocked_items else None
    )
    phys_limiting_item = min(phys_yields, key=lambda k: phys_yields[k]) if phys_yields else None
    frac_readiness: Optional[Fraction] = min(frac_scores.values()) if (frac_scores and not frac_unwitnessed) else (
        min(frac_scores[k] for k in frac_blocked) if frac_blocked else None
    )
    frac_limiting_item = min(frac_scores, key=lambda k: frac_scores[k]) if frac_scores else None

    phys_is_blocked = bool(phys_blocked_items)
    frac_is_blocked = bool(frac_blocked) or (gate_eval is not None and gate_eval.status == "BLOCKED")
    any_unknown = bool(phys_missing) or bool(frac_unwitnessed) or (gate_eval is not None and gate_eval.status == "UNDETERMINED")

    # Classify exact limiting factor:
    # Hard witnessed blocks take precedence over unknowns ONLY when they already prove impossibility;
    # otherwise missing internal/external facts stay strictly UNDETERMINED (G-ABSENT).
    if phys_is_blocked and frac_is_blocked:
        limiting_factor = "COUPLED_LIMIT"
        status = "BLOCKED"
    elif phys_is_blocked and not any_unknown:
        limiting_factor = "PHYSICAL_LIMIT"
        status = "BLOCKED"
    elif frac_is_blocked and not any_unknown:
        limiting_factor = "FRACTAL_LIMIT"
        status = "BLOCKED"
    elif any_unknown:
        limiting_factor = "UNDETERMINED"
        status = "UNDETERMINED"
    else:
        # Both physical (>= 1) and witnessed fractal (>= required) satisfied
        status = "READY"
        # Identify tighter relative slack if physical yield is finite
        if phys_yield is not None and frac_readiness is not None:
            if phys_yield == Fraction(1, 1) and frac_readiness == Fraction(1, 1):
                limiting_factor = "COUPLED_LIMIT"
            elif phys_yield <= frac_readiness:
                limiting_factor = "PHYSICAL_LIMIT"
            else:
                limiting_factor = "FRACTAL_LIMIT"
        elif phys_yield is not None:
            limiting_factor = "PHYSICAL_LIMIT"
        else:
            limiting_factor = "FRACTAL_LIMIT"

    res = {
        "goal": recipe.goal_name,
        "status": status,
        "limiting_factor": limiting_factor,
        "physical_yield": None if phys_yield is None else str(phys_yield),
        "physical_limiting_reagent": phys_limiting_item,
        "physical_missing": phys_missing,
        "physical_blocked": phys_blocked_items,
        "fractal_readiness": None if frac_readiness is None else str(frac_readiness),
        "fractal_limiting_prereq": frac_limiting_item,
        "fractal_unwitnessed": [fp.fractal_address for fp in frac_unwitnessed],
        "fractal_blocked": frac_blocked,
        "logic_gate": gate_eval.as_dict() if gate_eval is not None else None,
        "clarify_questions": clarify_questions,
        "invented_psychological_assumptions": 0,  # strict G-ABSENT invariant
    }
    res["receipt_sha256"] = _canon_sha(res)
    return res
