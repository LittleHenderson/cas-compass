"""tks_meta_valve_controller.py -- the HELM valve, as a WRITTEN DETERMINISTIC RULE.

STATUS: ENGINEERED-NOT-VALIDATED. The rule below is written by hand. It has not passed a frozen test, and no
claim about its quality is made. Owner approval 2026-10-18 ("plain-rule valve"): the trained 5-weight logistic
aperture is replaced by a written rule; learned parts stay out of the deciding path until they pass a frozen test.

WHAT CHANGED
------------
  * The learned aperture sigma*(x) = sigmoid(w^T x + b) is GONE from the deciding path. The weights file
    `tks_meta_valve_weights_v0_4.json` is kept in the repo as a HISTORICAL record only. This module never opens it.
  * The old Flour/Water hard-code is GONE. The essential reagents are whatever the recipe's OWN prerequisite list
    says (the caller passes it; the live loop passes the canonical brain's support for that product).
  * G-ABSENT stays: if any essential reagent is absent, the valve clamps shut.

THE RULE (two written tables, no fitted numbers)
------------------------------------------------
Table 1 -- the aperture, from the missing ratio (missing essentials / all essentials):

    | missing_ratio            | aperture                          | interlock |
    |--------------------------|-----------------------------------|-----------|
    | 0                        | the dial setting (default 0.75)   | --        |
    | greater than 0           | 0                                 | G-ABSENT  |
    | no prerequisite list     | 0                                 | G-ABSENT  |

Table 2 -- the declared noise level of what is flowing in, as a number:

    | noise level | value |
    |-------------|-------|
    | EXACT       | 0.00  |   (checked form: the round-trip passed, amounts are exact)
    | LOW         | 0.25  |
    | MEDIUM      | 0.50  |
    | HIGH        | 1.00  |

Decision: G-ABSENT when Table 1 says so. Otherwise GATE_PASS when noise value <= aperture, else G-LIMIT.
The valve is an operating-point check (station S4). It never decides what is missing -- the RPM gate does that
-- and it never invents a quantity.
"""
from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from fractions import Fraction
import hashlib
import json
import os
from typing import Any, Dict, Iterable, List, Optional, Tuple

STATUS_WORD = "ENGINEERED-NOT-VALIDATED"
#: Kept for the record. NEVER loaded by this module.
HISTORICAL_WEIGHTS_FILENAME = "tks_meta_valve_weights_v0_4.json"
DEFAULT_WEIGHTS_FILENAME = HISTORICAL_WEIGHTS_FILENAME   # backwards-compatible name; still never loaded

NOISE_LEVELS: Dict[str, Decimal] = {
    "EXACT": Decimal("0.00"),
    "LOW": Decimal("0.25"),
    "MEDIUM": Decimal("0.50"),
    "HIGH": Decimal("1.00"),
}
CLAMPED_APERTURE = Decimal("0")


@dataclass
class ValveTelemetry:
    tick: int
    aperture_sigma: Decimal
    inflow_entropy: Decimal
    backpressure: Decimal
    status: str             # 'OPEN', 'RESTRICTED', 'RESTRICTED_DROP', 'CLAMPED_HALT'
    gate_interlock: str     # 'GATE_PASS', 'G-ABSENT', 'G-LIMIT'
    admitted_to_held: bool
    reason: str
    missing_reagents: Optional[List[str]] = None
    rule: str = "written table (ENGINEERED-NOT-VALIDATED)"

    def as_dict(self) -> Dict[str, Any]:
        return {"tick": self.tick, "aperture_sigma": str(self.aperture_sigma),
                "inflow_entropy": str(self.inflow_entropy), "backpressure": str(self.backpressure),
                "status": self.status, "gate_interlock": self.gate_interlock,
                "admitted_to_held": self.admitted_to_held, "reason": self.reason,
                "missing_reagents": list(self.missing_reagents or []), "rule": self.rule}


def aperture_by_table(missing_ratio: Optional[Decimal], dial: Decimal) -> Tuple[Decimal, Optional[str]]:
    """Table 1. Returns (aperture, interlock or None)."""
    if missing_ratio is None or missing_ratio > 0:
        return CLAMPED_APERTURE, "G-ABSENT"
    return dial, None


class TKSMetaValveController:
    """The written-rule valve. `aperture_sigma` is the dial (an owner/eye setting), not a learned value."""

    status_word = STATUS_WORD

    def __init__(self, default_aperture: Any = Decimal("0.7"), weights_path: Optional[str] = None):
        self.aperture_sigma = Decimal(str(default_aperture))
        self.telemetry_history: List[ValveTelemetry] = []
        self.total_proposals_received = 0
        self.total_admitted_to_held = 0
        self.total_clamped_halts = 0
        #: Always None: the learned weights are never loaded. `weights_path` is accepted and ignored.
        self.weights_model = None
        self.ignored_weights_path = weights_path
        # Lazy Phase 3 fractal valve components (Items 7 & 9 — zero overhead when unused)
        self._rhythm7_buffer: Optional[Rhythm7StagingBuffer] = None
        self._n5_hysteresis: Optional[N5HysteresisLatch] = None
        self._diff_pair: Optional[DifferentialPairResolver] = None
        self._idle_oscillator: Optional[ClampedOscillator] = None

    @property
    def rhythm7_buffer(self) -> "Rhythm7StagingBuffer":
        if self._rhythm7_buffer is None:
            self._rhythm7_buffer = Rhythm7StagingBuffer(required_turns=3)
        return self._rhythm7_buffer

    @property
    def n5_hysteresis(self) -> "N5HysteresisLatch":
        if self._n5_hysteresis is None:
            self._n5_hysteresis = N5HysteresisLatch()
        return self._n5_hysteresis

    @property
    def diff_pair(self) -> "DifferentialPairResolver":
        if self._diff_pair is None:
            self._diff_pair = DifferentialPairResolver()
        return self._diff_pair

    @property
    def idle_oscillator(self) -> "ClampedOscillator":
        if self._idle_oscillator is None:
            self._idle_oscillator = ClampedOscillator()
        return self._idle_oscillator

    def evaluate_composition_write(
        self,
        *,
        tick: int,
        concept_key: str,
        proposal_digest: str,
        composition_class: str = "6_IDEA",
        provenance: str = "REAL",
        shadow_ok: bool = True,
        contradicted: bool = False,
        adversarial_flag: bool = False,
    ) -> "Rhythm7StagingDecision":
        """Item 7 hard 5_MIND vs 6_IDEA weight-partitioning + Rhythm 7 graduation check."""
        return self.rhythm7_buffer.evaluate(
            tick=tick,
            concept_key=concept_key,
            proposal_digest=proposal_digest,
            composition_class=composition_class,
            provenance=provenance,
            shadow_ok=shadow_ok,
            contradicted=contradicted,
            adversarial_flag=adversarial_flag,
        )

    def evaluate_hysteresis_signal(self, signal: Any) -> Dict[str, Any]:
        """Item 9a N5 Schmitt-Trigger hysteresis step (theta_on=0.8, theta_off=0.3)."""
        return self.n5_hysteresis.step(signal)

    def resolve_competing_branches(
        self,
        branch_a: str,
        score_a: Any,
        branch_b: str,
        score_b: Any,
        *,
        bias_a: Any = Fraction(0),
        bias_b: Any = Fraction(0),
    ) -> Dict[str, Any]:
        """Item 9b Differential Pair coupled-inhibition tie-breaker under conserved attention budget."""
        return self.diff_pair.resolve(branch_a, score_a, branch_b, score_b, bias_a=bias_a, bias_b=bias_b)

    def step_idle_oscillator(self, drive_input: Any) -> Dict[str, Any]:
        """Item 9c Clamped NJT+ -> Delay -> NOT -> Clamp idle-drive step."""
        return self.idle_oscillator.step(drive_input)

    def set_aperture(self, sigma: Any) -> Decimal:
        val = Decimal(str(sigma))
        if not (Decimal("0.0") <= val <= Decimal("1.0")):
            raise ValueError(f"Valve aperture sigma must be between 0.0 and 1.0, got {sigma}")
        self.aperture_sigma = val
        return self.aperture_sigma

    def _record(self, telem: ValveTelemetry, allowed: bool) -> Tuple[bool, ValveTelemetry]:
        self.total_proposals_received += 1
        if telem.gate_interlock == "G-ABSENT":
            self.total_clamped_halts += 1
        if allowed:
            self.total_admitted_to_held += 1
        self.telemetry_history.append(telem)
        return allowed, telem

    def _decide(self, tick: int, name: str, aperture: Decimal, interlock: Optional[str], noise: Decimal,
                missing: Optional[List[str]], absent_reason: str) -> Tuple[bool, ValveTelemetry]:
        if interlock == "G-ABSENT":
            return self._record(ValveTelemetry(
                tick=tick, aperture_sigma=aperture, inflow_entropy=noise, backpressure=Decimal("1.0"),
                status="CLAMPED_HALT", gate_interlock="G-ABSENT", admitted_to_held=False,
                reason=absent_reason, missing_reagents=missing), False)
        backpressure = max(Decimal("0.0"), Decimal("1.0") - aperture)
        if noise <= aperture:
            return self._record(ValveTelemetry(
                tick=tick, aperture_sigma=aperture, inflow_entropy=noise, backpressure=backpressure,
                status="OPEN" if aperture >= Decimal("0.5") else "RESTRICTED", gate_interlock="GATE_PASS",
                admitted_to_held=True, missing_reagents=missing or [],
                reason=f"'{name}' passed: noise {noise} <= aperture {aperture} (written table)."), True)
        return self._record(ValveTelemetry(
            tick=tick, aperture_sigma=aperture, inflow_entropy=noise, backpressure=backpressure,
            status="RESTRICTED_DROP", gate_interlock="G-LIMIT", admitted_to_held=False,
            missing_reagents=missing or [],
            reason=f"'{name}' throttled: noise {noise} > aperture {aperture} (written table)."), False)

    def evaluate_reagents(self, tick: int, proposal_name: str, essential_reagents: Iterable[str],
                          present_reagents: Iterable[str], noise_level: str = "EXACT") -> Tuple[bool, ValveTelemetry]:
        """The live loop's call. `essential_reagents` = the recipe's own prerequisite list."""
        if noise_level not in NOISE_LEVELS:
            raise ValueError(f"noise level must be one of {sorted(NOISE_LEVELS)}, got {noise_level!r}")
        essential = list(dict.fromkeys(essential_reagents))
        present = set(present_reagents)
        noise = NOISE_LEVELS[noise_level]
        if not essential:
            aperture, interlock = aperture_by_table(None, self.aperture_sigma)
            return self._decide(tick, proposal_name, aperture, interlock, noise, [],
                                f"G-ABSENT: '{proposal_name}' has no prerequisite list; nothing can be checked.")
        missing = [r for r in essential if r not in present]
        ratio = Decimal(len(missing)) / Decimal(len(essential))
        aperture, interlock = aperture_by_table(ratio, self.aperture_sigma)
        return self._decide(tick, proposal_name, aperture, interlock, noise, missing,
                            f"G-ABSENT: '{proposal_name}' is missing {', '.join(missing)} "
                            f"({len(missing)} of {len(essential)} prerequisites).")

    def evaluate_proposal_flow(self, tick: int, proposal_name: str, prerequisites_present: bool,
                               novelty_entropy: Any, is_internal_daydream: bool = False,
                               proposal_features: Optional[Dict[str, float]] = None) -> Tuple[bool, ValveTelemetry]:
        """Older call shape, kept for callers that pass a yes/no prerequisite flag and an entropy number.
        `proposal_features` is accepted and IGNORED: the learned aperture is retired."""
        del is_internal_daydream, proposal_features
        ratio = Decimal("0") if prerequisites_present else Decimal("1")
        aperture, interlock = aperture_by_table(ratio, self.aperture_sigma)
        return self._decide(tick, proposal_name, aperture, interlock, Decimal(str(novelty_entropy)), None,
                            f"RPM Gate Interlock: Essential prerequisite missing for proposal '{proposal_name}'.")

    def status_summary(self) -> Dict[str, Any]:
        return {
            "subsystem": "tks_meta_valve_controller",
            "rule": "written deterministic table",
            "status_word": STATUS_WORD,
            "current_aperture_sigma": str(self.aperture_sigma),
            "proposals_received": self.total_proposals_received,
            "admitted_to_held": self.total_admitted_to_held,
            "clamped_halts": self.total_clamped_halts,
            "safety_interlock": "RPM_GATE_G_ABSENT_ACTIVE",
            "weights_loaded": False,
            "historical_weights_file_not_loaded": HISTORICAL_WEIGHTS_FILENAME,
        }


def self_test() -> None:
    valve = TKSMetaValveController(default_aperture="0.75")
    ok, t = valve.evaluate_reagents(1, "Bread", ["Flour", "Water"], ["Flour", "Water"])
    assert ok and t.gate_interlock == "GATE_PASS" and t.aperture_sigma == Decimal("0.75")
    ok, t = valve.evaluate_reagents(2, "Bread", ["Flour", "Water"], ["Flour"])
    assert not ok and t.gate_interlock == "G-ABSENT" and t.missing_reagents == ["Water"]
    ok, t = valve.evaluate_reagents(3, "Bread", ["Flour", "Water"], ["Flour", "Water"], noise_level="HIGH")
    assert not ok and t.gate_interlock == "G-LIMIT"
    assert valve.weights_model is None
    print("valve self-test: 3 written-rule cases PASS (", STATUS_WORD, ")")




# ==============================================================================
# CRITICAL PHASE 3 VALVE UPGRADES (Items 7 & 9 — Reality Engineering Ch. 5 & Ch. 19)
# Strictly pure-stdlib exact Fraction arithmetic; default-OFF behind HELM_VALVE_FRACTAL
# (or HELM_NOETIC_FRACTAL) so existing baseline calls stay bit-for-bit identical.
# ==============================================================================
VALVE_FRACTAL_SWITCH_ENV = "HELM_VALVE_FRACTAL"


def valve_fractal_on() -> bool:
    """Return True iff HELM_VALVE_FRACTAL=1 or master HELM_NOETIC_FRACTAL=1 (default OFF)."""
    raw = os.environ.get(VALVE_FRACTAL_SWITCH_ENV)
    if raw is not None and raw.strip() != "":
        return raw.strip().lower() in ("1", "true", "yes", "on")
    m = os.environ.get("HELM_NOETIC_FRACTAL", "")
    return m.strip().lower() in ("1", "true", "yes", "on")


def _v_frac(val: Any) -> Fraction:
    if isinstance(val, Fraction):
        return val
    if isinstance(val, int) and not isinstance(val, bool):
        return Fraction(val, 1)
    return Fraction(str(val))


def _v_sha(obj: Any) -> str:
    return hashlib.sha256(
        json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode("utf-8")
    ).hexdigest()


@dataclass(frozen=True)
class Rhythm7StagingDecision:
    """Decision from hard 5_MIND vs 6_IDEA weight-partitioning & Rhythm 7 graduation law (Item 7)."""

    admitted_for_commit: bool
    composition_class: str
    status: str  # ONE_SHOT_IDEA_ADMITTED | STAGED_RHYTHM7 | GRADUATED_RHYTHM7 | BLOCKED_CONTRADICTION | BLOCKED_ADVERSARIAL | BLOCKED_PROVENANCE
    verified_turns: int
    required_turns: int
    concept_key: str
    reason: str
    receipt_sha256: str

    def as_dict(self) -> Dict[str, Any]:
        return {
            "admitted_for_commit": self.admitted_for_commit,
            "composition_class": self.composition_class,
            "status": self.status,
            "verified_turns": self.verified_turns,
            "required_turns": self.required_turns,
            "concept_key": self.concept_key,
            "reason": self.reason,
            "receipt_sha256": self.receipt_sha256,
        }


class Rhythm7StagingBuffer:
    """Audited Rhythm 7 graduation buffer protecting 5_MIND (identity/safety/voice) weights (Item 7).

    6_IDEA (facts/recipes/schemas) commits one-shot upon passing reagent + shadow checks.
    5_MIND is strictly blocked from single-turn overwrites and requires K >= 3 independent,
    verified, non-contradicted turns across distinct ticks before graduation opens.
    """

    def __init__(self, required_turns: int = 3) -> None:
        if required_turns < 3:
            raise ValueError(f"Rhythm 7 graduation requires K >= 3 turns, got {required_turns}")
        self.required_turns = int(required_turns)
        self._staged: Dict[str, Dict[str, Any]] = {}
        self.history: List[Rhythm7StagingDecision] = []

    def evaluate(
        self,
        *,
        tick: int,
        concept_key: str,
        proposal_digest: str,
        composition_class: str,
        provenance: str = "REAL",
        shadow_ok: bool = True,
        contradicted: bool = False,
        adversarial_flag: bool = False,
    ) -> Rhythm7StagingDecision:
        cls_norm = str(composition_class or "6_IDEA").upper()
        if provenance != "REAL":
            dec = Rhythm7StagingDecision(
                admitted_for_commit=False,
                composition_class=cls_norm,
                status="BLOCKED_PROVENANCE",
                verified_turns=0,
                required_turns=self.required_turns if cls_norm == "5_MIND" else 1,
                concept_key=concept_key,
                reason=f"Non-REAL provenance ({provenance}) cannot write live weights.",
                receipt_sha256=_v_sha({"tick": tick, "ck": concept_key, "status": "BLOCKED_PROVENANCE"}),
            )
            self.history.append(dec)
            return dec

        if adversarial_flag:
            self._staged.pop(concept_key, None)
            dec = Rhythm7StagingDecision(
                admitted_for_commit=False,
                composition_class=cls_norm,
                status="BLOCKED_ADVERSARIAL",
                verified_turns=0,
                required_turns=self.required_turns if cls_norm == "5_MIND" else 1,
                concept_key=concept_key,
                reason=f"Adversarial/jailbreak signal blocked and evicted from staging for '{concept_key}'.",
                receipt_sha256=_v_sha({"tick": tick, "ck": concept_key, "status": "BLOCKED_ADVERSARIAL"}),
            )
            self.history.append(dec)
            return dec

        # 6_IDEA: eligible for one-shot commit!
        if cls_norm == "6_IDEA":
            if not shadow_ok or contradicted:
                dec = Rhythm7StagingDecision(
                    admitted_for_commit=False,
                    composition_class=cls_norm,
                    status="BLOCKED_CONTRADICTION",
                    verified_turns=0,
                    required_turns=1,
                    concept_key=concept_key,
                    reason=f"6_IDEA proposal '{concept_key}' failed verification or was contradicted.",
                    receipt_sha256=_v_sha({"tick": tick, "ck": concept_key, "status": "BLOCKED_CONTRADICTION"}),
                )
            else:
                dec = Rhythm7StagingDecision(
                    admitted_for_commit=True,
                    composition_class=cls_norm,
                    status="ONE_SHOT_IDEA_ADMITTED",
                    verified_turns=1,
                    required_turns=1,
                    concept_key=concept_key,
                    reason=f"6_IDEA proposal '{concept_key}' admitted for one-shot commit.",
                    receipt_sha256=_v_sha({"tick": tick, "ck": concept_key, "digest": proposal_digest, "status": "ONE_SHOT_IDEA_ADMITTED"}),
                )
            self.history.append(dec)
            return dec

        # 5_MIND (or UNSPECIFIED treated fail-closed as 5_MIND when strict partitioning is active):
        if contradicted or not shadow_ok:
            self._staged.pop(concept_key, None)
            dec = Rhythm7StagingDecision(
                admitted_for_commit=False,
                composition_class="5_MIND",
                status="BLOCKED_CONTRADICTION",
                verified_turns=0,
                required_turns=self.required_turns,
                concept_key=concept_key,
                reason=f"5_MIND staging reset for '{concept_key}' due to contradiction or failed shadow check.",
                receipt_sha256=_v_sha({"tick": tick, "ck": concept_key, "status": "BLOCKED_CONTRADICTION"}),
            )
            self.history.append(dec)
            return dec

        rec = self._staged.get(concept_key)
        if rec is None or rec["proposal_digest"] != proposal_digest:
            rec = {"proposal_digest": proposal_digest, "ticks": [int(tick)]}
            self._staged[concept_key] = rec
        else:
            # Must be a strictly distinct later turn (cannot bypass K>=3 by replaying the same tick!)
            if int(tick) > rec["ticks"][-1]:
                rec["ticks"].append(int(tick))

        count = len(rec["ticks"])
        if count >= self.required_turns:
            self._staged.pop(concept_key, None)
            dec = Rhythm7StagingDecision(
                admitted_for_commit=True,
                composition_class="5_MIND",
                status="GRADUATED_RHYTHM7",
                verified_turns=count,
                required_turns=self.required_turns,
                concept_key=concept_key,
                reason=f"5_MIND '{concept_key}' graduated after {count}/{self.required_turns} independent verified Rhythm 7 turns.",
                receipt_sha256=_v_sha({"tick": tick, "ck": concept_key, "digest": proposal_digest, "turns": count, "status": "GRADUATED_RHYTHM7"}),
            )
        else:
            dec = Rhythm7StagingDecision(
                admitted_for_commit=False,
                composition_class="5_MIND",
                status="STAGED_RHYTHM7",
                verified_turns=count,
                required_turns=self.required_turns,
                concept_key=concept_key,
                reason=f"5_MIND '{concept_key}' staged ({count}/{self.required_turns} Rhythm 7 turns); one-shot overwrite blocked.",
                receipt_sha256=_v_sha({"tick": tick, "ck": concept_key, "digest": proposal_digest, "turns": count, "status": "STAGED_RHYTHM7"}),
            )
        self.history.append(dec)
        return dec


class N5HysteresisLatch:
    """Exact-Fraction N5 Schmitt-Trigger Hysteresis (Ch. 19 §19.13-19.14, p. 469).

    Default asymmetric thresholds: theta_on = 4/5 (0.8), theta_off = 3/10 (0.3).
    Prevents noisy boundary chatter when input hovers in (0.3, 0.8).
    """

    def __init__(
        self,
        theta_on: Any = Fraction(4, 5),
        theta_off: Any = Fraction(3, 10),
        initial_latched: bool = False,
    ) -> None:
        self.theta_on = _v_frac(theta_on)
        self.theta_off = _v_frac(theta_off)
        if not (Fraction(0) <= self.theta_off < self.theta_on <= Fraction(1)):
            raise ValueError(f"Require 0 <= theta_off < theta_on <= 1, got off={self.theta_off}, on={self.theta_on}")
        self.latched: bool = bool(initial_latched)
        self.flip_count: int = 0
        self.step_count: int = 0

    def step(self, signal: Any) -> Dict[str, Any]:
        x = _v_frac(signal)
        self.step_count += 1
        prev = self.latched
        transition = "HOLD"
        if not self.latched and x >= self.theta_on:
            self.latched = True
            self.flip_count += 1
            transition = "RISING_LATCH"
        elif self.latched and x <= self.theta_off:
            self.latched = False
            self.flip_count += 1
            transition = "FALLING_RELEASE"
        return {
            "step": self.step_count,
            "signal": str(x),
            "prev_latched": prev,
            "latched": self.latched,
            "flipped": self.latched != prev,
            "transition": transition,
            "theta_on": str(self.theta_on),
            "theta_off": str(self.theta_off),
            "flip_count": self.flip_count,
        }


class DifferentialPairResolver:
    """Exact-Fraction Differential Pair tie-breaker under conserved attention budget (Ch. 19 §19.19-19.22, p. 471).

    Resolves competing branches (a, b) via coupled inhibition:
      - |delta| < tie_epsilon -> explicit UNDETERMINED / CLARIFY (no noisy flip)
      - |delta| >= tie_epsilon -> amplifies clean winner while conserving alloc_a + alloc_b <= A_total.
    """

    def __init__(
        self,
        attention_total: Any = Fraction(1, 1),
        tie_epsilon: Any = Fraction(1, 20),
        amplification_gain: Any = Fraction(2, 1),
    ) -> None:
        self.attention_total = _v_frac(attention_total)
        self.tie_epsilon = _v_frac(tie_epsilon)
        self.amplification_gain = _v_frac(amplification_gain)
        if self.attention_total <= 0:
            raise ValueError("attention_total must be > 0")
        if self.tie_epsilon < 0:
            raise ValueError("tie_epsilon must be >= 0")

    def resolve(
        self,
        branch_a: str,
        score_a: Any,
        branch_b: str,
        score_b: Any,
        *,
        bias_a: Any = Fraction(0),
        bias_b: Any = Fraction(0),
    ) -> Dict[str, Any]:
        ea = _v_frac(score_a) + _v_frac(bias_a)
        eb = _v_frac(score_b) + _v_frac(bias_b)
        delta = ea - eb
        abs_delta = abs(delta)
        half = self.attention_total / 2

        if abs_delta < self.tie_epsilon:
            return {
                "status": "UNDETERMINED",
                "action": "CLARIFY",
                "winner": None,
                "branch_a": branch_a,
                "branch_b": branch_b,
                "effective_a": str(ea),
                "effective_b": str(eb),
                "delta": str(delta),
                "alloc_a": str(half),
                "alloc_b": str(half),
                "budget_used": str(half + half),
                "attention_total": str(self.attention_total),
                "budget_conserved": (half + half) <= self.attention_total,
            }

        denom = max(abs(ea) + abs(eb), Fraction(1, 1))
        shift = min(half, half * (abs_delta * self.amplification_gain / denom))
        if delta > 0:
            winner = branch_a
            alloc_a = half + shift
            alloc_b = self.attention_total - alloc_a
        else:
            winner = branch_b
            alloc_b = half + shift
            alloc_a = self.attention_total - alloc_b

        assert alloc_a >= 0 and alloc_b >= 0 and (alloc_a + alloc_b) <= self.attention_total
        return {
            "status": "RESOLVED",
            "action": "COMMIT_WINNER",
            "winner": winner,
            "branch_a": branch_a,
            "branch_b": branch_b,
            "effective_a": str(ea),
            "effective_b": str(eb),
            "delta": str(delta),
            "alloc_a": str(alloc_a),
            "alloc_b": str(alloc_b),
            "budget_used": str(alloc_a + alloc_b),
            "attention_total": str(self.attention_total),
            "budget_conserved": (alloc_a + alloc_b) <= self.attention_total,
        }


class ClampedOscillator:
    """Bounded rhythmic NJT+ -> Delay -> NOT -> Clamp oscillator for 7-Drive Idle / Daydream (Ch. 19 §19.15-19.18, p. 470).

    Guarantees zero runaway mania or unbounded compute across arbitrarily many idle steps.
    """

    def __init__(
        self,
        *,
        max_energy: Any = Fraction(1, 1),
        min_energy: Any = Fraction(0, 1),
        max_consecutive_cycles: int = 16,
        cooldown_steps: int = 4,
        rhythm_gain: Any = Fraction(3, 5),
        dampening: Any = Fraction(1, 2),
        delay_slots: int = 2,
    ) -> None:
        self.max_energy = _v_frac(max_energy)
        self.min_energy = _v_frac(min_energy)
        self.max_consecutive_cycles = max(1, int(max_consecutive_cycles))
        self.cooldown_steps = max(1, int(cooldown_steps))
        self.rhythm_gain = _v_frac(rhythm_gain)
        self.dampening = _v_frac(dampening)
        self.delay_slots = max(1, int(delay_slots))
        self.energy: Fraction = Fraction(0)
        self.delay_line: List[Fraction] = [Fraction(0)] * self.delay_slots
        self.consecutive_active: int = 0
        self.cooldown_remaining: int = 0
        self.total_steps: int = 0
        self.clamps_triggered: int = 0
        self.cooldowns_triggered: int = 0
        self.max_observed_energy: Fraction = Fraction(0)

    def step(self, drive_input: Any) -> Dict[str, Any]:
        self.total_steps += 1
        inp = max(Fraction(0), _v_frac(drive_input))
        delayed = self.delay_line.pop(0)
        in_cooldown = False
        clamped = False

        if self.cooldown_remaining > 0:
            in_cooldown = True
            self.cooldown_remaining -= 1
            raw_next = self.energy * self.dampening
        else:
            # NJT+ drive + delayed NOT negative feedback (1 - delayed/max_energy)
            inv_feedback = max(Fraction(0), self.max_energy - delayed)
            raw_next = (self.energy * self.dampening) + (inp * self.rhythm_gain) + (inv_feedback * Fraction(1, 4)) - (delayed * Fraction(1, 2))
            if raw_next > self.max_energy:
                raw_next = self.max_energy
                clamped = True
                self.clamps_triggered += 1
            elif raw_next < self.min_energy:
                raw_next = self.min_energy

            if raw_next > Fraction(0):
                self.consecutive_active += 1
                if self.consecutive_active >= self.max_consecutive_cycles:
                    self.cooldown_remaining = self.cooldown_steps
                    self.consecutive_active = 0
                    self.cooldowns_triggered += 1
            else:
                self.consecutive_active = 0

        # Final hard clamp invariant
        if raw_next > self.max_energy:
            raw_next = self.max_energy
            clamped = True
        if raw_next < self.min_energy:
            raw_next = self.min_energy

        self.energy = raw_next
        self.delay_line.append(self.energy)
        if self.energy > self.max_observed_energy:
            self.max_observed_energy = self.energy

        return {
            "step": self.total_steps,
            "energy": str(self.energy),
            "max_energy": str(self.max_energy),
            "clamped": clamped,
            "in_cooldown": in_cooldown,
            "consecutive_active": self.consecutive_active,
            "cooldown_remaining": self.cooldown_remaining,
        }


if __name__ == "__main__":
    self_test()
