"""helm_noetic_fractal.py -- Canonical 10-Noetic Fractal Algebra, Mirror Involution,
Dual-Channel Polarity, 7-Category Blind-Spot Meter, and Unity Eye Reflexive Loop Detector.

Pure Python standard library only (zero PyTorch, zero NumPy, exact Fraction arithmetic).
All live-loop activations sit behind default-OFF environment switches:
  - Master switch: HELM_NOETIC_FRACTAL=1
  - Module switches: HELM_VALVE_FRACTAL, HELM_FRACTAL_RECIPE, HELM_FRACTAL_CUBE,
    HELM_TRIAD_DYNAMICS, HELM_CONTENT_FIREWALL, HELM_RELATIONAL_FRACTAL,
    HELM_FRACTAL_EMOTION_CLARIFY.

Grounded strictly in the Canon-Lock Table (Reality Engineering, Chapters 3, 4, 5, 17, Appendix H).
Chapter 14 drifted remappings are explicitly forbidden and guarded by self-verification.
"""
from __future__ import annotations

from dataclasses import dataclass
from fractions import Fraction
import hashlib
import json
import math
import os
import re
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

# ==============================================================================
# Environment switches (all default OFF; granular override > master switch)
# ==============================================================================
MASTER_SWITCH_ENV = "HELM_NOETIC_FRACTAL"


def fractal_switch_on(env_name: str = MASTER_SWITCH_ENV) -> bool:
    """Return True iff `env_name` is explicitly truthy, OR unset while master HELM_NOETIC_FRACTAL is truthy."""
    raw = os.environ.get(env_name)
    if raw is not None and raw.strip() != "":
        return raw.strip().lower() in ("1", "true", "yes", "on")
    if env_name == MASTER_SWITCH_ENV:
        return False
    m = os.environ.get(MASTER_SWITCH_ENV, "")
    return m.strip().lower() in ("1", "true", "yes", "on")


# ==============================================================================
# Item 1: Mandatory Canon-Lock Table (10 Universal Noetics, strictly separate from 40 Elements)
# ==============================================================================
HORIZON = 12
DEFAULT_WORKING_DEPTH = 3
VALID_WORLDS = ("A", "B", "C", "D")
WORLD_NAMES: Dict[str, str] = {
    "A": "Spiritual",
    "B": "Mental",
    "C": "Emotional",
    "D": "Physical",
}
WORLD_TO_DOMAIN: Dict[str, str] = {
    "A": "P",  # Purpose / Spiritual -> domain P
    "B": "C",  # Cognitive / Mental -> domain C
    "C": "E",  # Emotional / Feeling -> domain E
    "D": "O",  # Operational / Physical -> domain O
}

# Explicit Chapter 14 drifted names forbidden from ever entering the canonical table
FORBIDDEN_CH14_DRIFT_NAMES = frozenset({"Polarity", "Synthesis", "Structure", "Balance", "Replication"})


@dataclass(frozen=True)
class CanonicalNoetic:
    code: int
    name: str
    role: str
    mirror_code: int
    composition_class: str  # "5_MIND" | "6_IDEA" | "UNIVERSAL"


CANONICAL_NOETICS: Dict[int, CanonicalNoetic] = {
    1: CanonicalNoetic(1, "Mind", "Awareness, attention, witness frame", 8, "UNIVERSAL"),
    2: CanonicalNoetic(2, "Positive", "Attraction, pull, approach, amplification", 7, "UNIVERSAL"),
    3: CanonicalNoetic(3, "Negative", "Aversion, rejection, boundary, inhibition", 6, "UNIVERSAL"),
    4: CanonicalNoetic(4, "Vibration", "Energy, activation charge, arousal, resonance", 5, "UNIVERSAL"),
    5: CanonicalNoetic(5, "Female", "Mind-Composition: identity, conditioning, prior-experience weights, habits", 4, "5_MIND"),
    6: CanonicalNoetic(6, "Male", "Idea-Composition: structure, logical parts, external facts, schemas", 3, "6_IDEA"),
    7: CanonicalNoetic(7, "Rhythm", "Repetition, cadence, timing, consolidation cycles", 2, "UNIVERSAL"),
    8: CanonicalNoetic(8, "Above", "Upstream trigger, stimulus, causal entry point", 1, "UNIVERSAL"),
    9: CanonicalNoetic(9, "Below", "Downstream result, symptom, emitted output", 9, "UNIVERSAL"),
    10: CanonicalNoetic(10, "Idea", "Semantic payload, external message, proposition", 10, "6_IDEA"),
}

# Self-check Canon-Lock at import time (fast, zero side effects)
for _code, _n in CANONICAL_NOETICS.items():
    assert _n.name not in FORBIDDEN_CH14_DRIFT_NAMES, f"Drifted Ch.14 name forbidden: {_n.name}"
    if 1 <= _code <= 8:
        assert _n.mirror_code == 9 - _code
    else:
        assert _n.mirror_code == _code


class InvalidFractalAddress(ValueError):
    """Raised when a fractal path or coordinate is malformed."""


class FractalHorizonExceeded(InvalidFractalAddress):
    """Fail-closed error when fractal depth exceeds HORIZON (12)."""


def normalize_noetic_digit(d: int) -> int:
    """Normalize 0 -> 10 (Ch.5 §5.38 alias); reject anything outside {0..10}."""
    if not isinstance(d, int) or isinstance(d, bool):
        raise InvalidFractalAddress(f"Noetic digit must be int, got {d!r}")
    if d == 0:
        return 10
    if 1 <= d <= 10:
        return d
    raise InvalidFractalAddress(f"Noetic digit out of range 1..10 (alias 0): {d}")


def _canon_json(obj: Any) -> str:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=True)


def _sha256_str(s: str) -> str:
    return hashlib.sha256(s.encode("utf-8")).hexdigest()


# Parse patterns keeping strict 10-Noetic vs 40-Element separation:
# Supports: "5.1", "7.3.8", "0.3", "5.1^C", "(3.5.8)^C", "C5.1", "D6:7.3.8", "B5"
_ELEM_COLON_PATH_RX = re.compile(r"^([ABCD])(10|[0-9]):([0-9]+(?:\.[0-9]+)*)$")
_PAREN_PATH_WORLD_RX = re.compile(r"^\(?([0-9]+(?:\.[0-9]+)*)\)?\^([ABCD])$")
_WORLD_PREFIX_PATH_RX = re.compile(r"^([ABCD])([0-9]+(?:\.[0-9]+)*)$")
_PLAIN_PATH_RX = re.compile(r"^([0-9]+(?:\.[0-9]+)*)$")


@dataclass(frozen=True)
class FractalAddress:
    """Immutable tensor coordinate: (World in {A,B,C,D}, Element in 1..10) ⊗ (Fractal Path X.Y.Z).

    Strictly separates the 10 universal Noetic operators (`path`) from the 40 World-specific
    Elements (`world`, `element`).
    """

    path: Tuple[int, ...]
    world: Optional[str] = None
    element: Optional[int] = None

    def __post_init__(self) -> None:
        if not self.path:
            raise InvalidFractalAddress("FractalAddress path cannot be empty")
        if len(self.path) > HORIZON:
            raise FractalHorizonExceeded(
                f"Fractal depth {len(self.path)} exceeds hard HORIZON={HORIZON}"
            )
        norm_path = tuple(normalize_noetic_digit(int(d)) for d in self.path)
        object.__setattr__(self, "path", norm_path)

        if self.world is not None:
            w = str(self.world).upper()
            if w not in VALID_WORLDS:
                raise InvalidFractalAddress(f"World must be one of {VALID_WORLDS}, got {self.world!r}")
            object.__setattr__(self, "world", w)
        if self.element is not None:
            if self.world is None:
                raise InvalidFractalAddress("Element requires an explicit World (A, B, C, or D)")
            el = normalize_noetic_digit(int(self.element))
            object.__setattr__(self, "element", el)

    @classmethod
    def parse(cls, expr: str) -> "FractalAddress":
        raw = (expr or "").strip()
        if not raw:
            raise InvalidFractalAddress("Empty fractal expression")

        m = _ELEM_COLON_PATH_RX.match(raw)
        if m:
            w, el_s, p_s = m.group(1), m.group(2), m.group(3)
            return cls(
                path=tuple(int(tok) for tok in p_s.split(".")),
                world=w,
                element=int(el_s),
            )

        m = _PAREN_PATH_WORLD_RX.match(raw)
        if m:
            p_s, w = m.group(1), m.group(2)
            return cls(path=tuple(int(tok) for tok in p_s.split(".")), world=w, element=None)

        m = _WORLD_PREFIX_PATH_RX.match(raw)
        if m:
            w, p_s = m.group(1), m.group(2)
            parts = tuple(int(tok) for tok in p_s.split("."))
            if len(parts) == 1:
                return cls(path=parts, world=w, element=parts[0])
            return cls(path=parts, world=w, element=None)

        m = _PLAIN_PATH_RX.match(raw)
        if m:
            parts = tuple(int(tok) for tok in m.group(1).split("."))
            return cls(path=parts, world=None, element=None)

        raise InvalidFractalAddress(f"Cannot parse fractal expression: {expr!r}")

    @property
    def depth(self) -> int:
        return len(self.path)

    @property
    def path_str(self) -> str:
        return ".".join(str(d) for d in self.path)

    @property
    def element_code(self) -> Optional[str]:
        if self.world is not None and self.element is not None:
            return f"{self.world}{self.element}"
        return None

    def canonical_str(self) -> str:
        p = self.path_str
        if self.world is not None and self.element is not None:
            return f"{self.world}{self.element}:{p}"
        if self.world is not None:
            return f"({p})^{self.world}" if len(self.path) > 1 else f"{p}^{self.world}"
        return p

    def mirror(self, mode: str = "full") -> "FractalAddress":
        return FractalAddress(
            path=mirror_path(self.path, mode=mode),
            world=self.world,
            element=self.element,
        )

    def invert_polarity(self) -> "FractalAddress":
        return FractalAddress(
            path=invert_polarity_path(self.path),
            world=self.world,
            element=self.element,
        )

    def categories(self) -> Tuple[str, ...]:
        return categories_of_path(self.path)

    def sha256(self) -> str:
        return _sha256_str(
            _canon_json(
                {
                    "path": list(self.path),
                    "world": self.world,
                    "element": self.element,
                    "canonical": self.canonical_str(),
                }
            )
        )

    def as_dict(self) -> Dict[str, Any]:
        return {
            "canonical": self.canonical_str(),
            "path": list(self.path),
            "path_str": self.path_str,
            "depth": self.depth,
            "world": self.world,
            "element": self.element,
            "element_code": self.element_code,
            "categories": list(self.categories()),
            "sha256": self.sha256(),
        }


# ==============================================================================
# Item 1b: Exact-Fraction Non-Commutative 10x10 Operator Algebra (lifted to 40x40)
# ==============================================================================
FractionMatrix = Tuple[Tuple[Fraction, ...], ...]


def _build_canonical_operators() -> Dict[int, FractionMatrix]:
    """Build 10 exact-Fraction column-stochastic 10x10 matrices {T_1 .. T_10}.

    Design guarantees:
      1. Every entry >= 0; every column sums to exact Fraction(1, 1) (preserves simplex mass).
      2. Each operator T_k encodes distinct canonical dynamics so that ALL 45 unordered pairs
         (1 <= i < j <= 10) strictly fail to commute: T_i @ T_j != T_j @ T_i.
      3. Zero floats anywhere; 100% deterministic.
    """
    specs: Dict[int, Tuple[int, int, Tuple[int, int, int, int]]] = {
        1: (8, 1, (7, 6, 3, 4)),   # Mind: focuses on 1 + links to 8 (Cause), gentle forward witness
        2: (4, 2, (5, 7, 4, 4)),   # Positive: amplifies 2 + 4 (Vibration), step +2
        3: (6, 9, (5, 7, 4, 4)),   # Negative: pulls to 3 + 6 (boundary/structure), step -1 (mod 10)
        4: (7, 3, (4, 6, 5, 5)),   # Vibration: energizes 4 + 7 (Rhythm), step +3
        5: (1, 8, (6, 6, 5, 3)),   # Female (Mind-Comp): retains in 5 + 1 (Mind), inward step -2
        6: (10, 4, (6, 6, 5, 3)),  # Male (Idea-Comp): structures 6 + 10 (Idea), outward step +4
        7: (2, 1, (3, 5, 4, 8)),   # Rhythm: strongest cyclic cadence (+1) anchored at 7 + 2
        8: (9, 7, (5, 6, 6, 3)),   # Above (Cause): maps trigger 8 -> 9 (Effect) with step -3
        9: (10, 6, (5, 7, 4, 4)),  # Below (Effect): emits 9 -> 10 (Idea) with step +6
        10: (5, 5, (4, 7, 5, 4)),  # Idea (Content): deposits payload 10 -> 5 with half-turn +5
    }
    ops: Dict[int, FractionMatrix] = {}
    for k in range(1, 11):
        sec_1b, step, (w_id, w_sink, w_sec, w_shift) = specs[k]
        assert w_id + w_sink + w_sec + w_shift == 20
        sink_idx = k - 1
        sec_idx = sec_1b - 1
        cols: List[List[Fraction]] = [[Fraction(0) for _ in range(10)] for _ in range(10)]
        for j in range(10):
            col = [Fraction(0) for _ in range(10)]
            col[j] += Fraction(w_id, 20)
            col[sink_idx] += Fraction(w_sink, 20)
            col[sec_idx] += Fraction(w_sec, 20)
            col[(j + step) % 10] += Fraction(w_shift, 20)
            if j == (k % 10):
                alt = (k + 3) % 10
                if col[j] >= Fraction(1, 40):
                    col[j] -= Fraction(1, 40)
                    col[alt] += Fraction(1, 40)
            assert sum(col) == Fraction(1, 1)
            assert all(x >= 0 for x in col)
            for i in range(10):
                cols[i][j] = col[i]
        ops[k] = tuple(tuple(row) for row in cols)
    return ops


CANONICAL_OPERATORS_10: Dict[int, FractionMatrix] = _build_canonical_operators()


def matmul_exact(a: FractionMatrix, b: FractionMatrix) -> FractionMatrix:
    """Exact Fraction matrix product A @ B."""
    rows = len(a)
    inner = len(b)
    cols = len(b[0])
    out: List[Tuple[Fraction, ...]] = []
    for i in range(rows):
        ai = a[i]
        row = []
        for j in range(cols):
            s = Fraction(0)
            for t in range(inner):
                if ai[t] and b[t][j]:
                    s += ai[t] * b[t][j]
            row.append(s)
        out.append(tuple(row))
    return tuple(out)


def matvec_exact(a: FractionMatrix, v: Sequence[Fraction]) -> Tuple[Fraction, ...]:
    """Exact Fraction matrix-vector product A @ v."""
    if len(a[0]) != len(v):
        raise ValueError(f"Dimension mismatch: matrix cols {len(a[0])} != vector len {len(v)}")
    out: List[Fraction] = []
    for row in a:
        s = Fraction(0)
        for coeff, val in zip(row, v):
            if coeff and val:
                s += coeff * val
        out.append(s)
    return tuple(out)


def identity_matrix(n: int) -> FractionMatrix:
    return tuple(
        tuple(Fraction(1) if i == j else Fraction(0) for j in range(n))
        for i in range(n)
    )


def lift_to_40x40(mat10: FractionMatrix, world: Optional[str] = None) -> FractionMatrix:
    """Block-diagonal lift of a 10x10 Noetic operator into 40x40 (Worlds A, B, C, D) simplex space."""
    if world is not None and world not in VALID_WORLDS:
        raise InvalidFractalAddress(f"Invalid world: {world!r}")
    rows: List[Tuple[Fraction, ...]] = []
    for w_idx, w_name in enumerate(VALID_WORLDS):
        active = (world is None) or (w_name == world)
        for r in range(10):
            row = [Fraction(0)] * 40
            base = w_idx * 10
            if active:
                for c in range(10):
                    row[base + c] = mat10[r][c]
            else:
                row[base + r] = Fraction(1)
            rows.append(tuple(row))
    return tuple(rows)


def operator_sha256(mat: FractionMatrix) -> str:
    serial = [[f"{x.numerator}/{x.denominator}" for x in row] for row in mat]
    return _sha256_str(_canon_json(serial))


@dataclass(frozen=True)
class ComposedFractalOperator:
    address: FractalAddress
    matrix_10: FractionMatrix
    sha256: str

    def apply_10(self, state: Sequence[Fraction]) -> Tuple[Fraction, ...]:
        return matvec_exact(self.matrix_10, state)

    def matrix_40(self) -> FractionMatrix:
        return lift_to_40x40(self.matrix_10, world=self.address.world)

    def apply_40(self, state: Sequence[Fraction]) -> Tuple[Fraction, ...]:
        return matvec_exact(self.matrix_40(), state)


def compose_fractal(path_or_addr: Any) -> ComposedFractalOperator:
    """Compose outer-to-inner non-commutative operator T_Z @ ... @ T_Y @ T_X."""
    if isinstance(path_or_addr, FractalAddress):
        addr = path_or_addr
    elif isinstance(path_or_addr, str):
        addr = FractalAddress.parse(path_or_addr)
    else:
        addr = FractalAddress(path=tuple(path_or_addr))

    acc = CANONICAL_OPERATORS_10[addr.path[0]]
    for d in addr.path[1:]:
        acc = matmul_exact(CANONICAL_OPERATORS_10[d], acc)
    return ComposedFractalOperator(address=addr, matrix_10=acc, sha256=operator_sha256(acc))


def verify_all_45_non_commutative_pairs() -> Dict[str, Any]:
    """Verify T_i @ T_j != T_j @ T_i across all 45 unordered pairs (1 <= i < j <= 10)."""
    non_commuting = 0
    commuting_pairs: List[Tuple[int, int]] = []
    for i in range(1, 11):
        for j in range(i + 1, 11):
            ij = matmul_exact(CANONICAL_OPERATORS_10[j], CANONICAL_OPERATORS_10[i])
            ji = matmul_exact(CANONICAL_OPERATORS_10[i], CANONICAL_OPERATORS_10[j])
            if ij != ji:
                non_commuting += 1
            else:
                commuting_pairs.append((i, j))
    return {
        "total_pairs": 45,
        "non_commuting": non_commuting,
        "commuting_pairs": commuting_pairs,
        "all_distinct": non_commuting == 45,
    }


# ==============================================================================
# Item 2: Exact Mirror Involution Operator M(k) = 9 - k (fixed 9, 10)
# ==============================================================================
def mirror_digit(k: int) -> int:
    """Exact Z_2 involution: M(k) = 9 - k for k in {1..8}, fixed points 9->9 and 10->10."""
    n = normalize_noetic_digit(k)
    if 1 <= n <= 8:
        return 9 - n
    return n


def mirror_path(path: Sequence[int], mode: str = "full") -> Tuple[int, ...]:
    """Mirror a fractal path ('full', 'outer', or 'inner')."""
    norm = tuple(normalize_noetic_digit(int(d)) for d in path)
    if not norm:
        raise InvalidFractalAddress("Cannot mirror empty path")
    if mode == "full":
        return tuple(mirror_digit(d) for d in norm)
    if mode == "outer":
        return (mirror_digit(norm[0]),) + norm[1:]
    if mode == "inner":
        if len(norm) == 1:
            return (mirror_digit(norm[0]),)
        return (norm[0], mirror_digit(norm[1])) + norm[2:]
    raise ValueError(f"Unknown mirror mode: {mode!r}; expected 'full', 'outer', or 'inner'")


def mirror_candidates(path_or_addr: Any) -> List[FractalAddress]:
    """Deterministic lateral bypass list [outer_mirror, inner_mirror, full_mirror] excluding self."""
    addr = path_or_addr if isinstance(path_or_addr, FractalAddress) else (
        FractalAddress.parse(path_or_addr) if isinstance(path_or_addr, str) else FractalAddress(tuple(path_or_addr))
    )
    out: List[FractalAddress] = []
    seen = {addr.path}
    for mode in ("outer", "inner", "full"):
        cand = addr.mirror(mode=mode)
        if cand.path not in seen:
            seen.add(cand.path)
            out.append(cand)
    return out


# ==============================================================================
# Item 3: Dual-Channel Polarity (p_2, p_3) + Fisher-Rao Seams + Noetic Inversion
# ==============================================================================
def _to_fraction(val: Any) -> Fraction:
    if isinstance(val, Fraction):
        return val
    if isinstance(val, int) and not isinstance(val, bool):
        return Fraction(val, 1)
    return Fraction(str(val))


def invert_polarity_digit(d: int) -> int:
    """Noetic polarity inversion: 2 <-> 3, all other digits unchanged."""
    n = normalize_noetic_digit(d)
    if n == 2:
        return 3
    if n == 3:
        return 2
    return n


def invert_polarity_path(path: Sequence[int]) -> Tuple[int, ...]:
    """Invert polarity digits along a path: (2, 3) -> (3, 2) and (3, 2) -> (2, 3)."""
    return tuple(invert_polarity_digit(int(d)) for d in path)


def fisher_rao_simplex_distance(p: Sequence[Fraction], q: Sequence[Fraction]) -> float:
    """Fisher-Rao geodesic distance 2 * arccos(sum(sqrt(p_i * q_i))) on probability simplex."""
    sp = sum(p)
    sq = sum(q)
    if sp <= 0 or sq <= 0:
        raise ValueError("Simplex vectors must have strictly positive total mass")
    dot = 0.0
    for pi, qi in zip(p, q):
        dot += math.sqrt(max(0.0, float(pi / sp)) * max(0.0, float(qi / sq)))
    dot = min(1.0, max(-1.0, dot))
    return 2.0 * math.acos(dot)


@dataclass(frozen=True)
class DualPolarity:
    """Exact-Fraction dual-channel polarity (p2 = attraction, p3 = aversion).

    NEVER collapses (p2, p3) into a single scalar p2 - p3 so APATHY (0, 0) and
    HIGH_TENSION_AMBIVALENCE (9/10, 9/10) remain mathematically distinct.
    """

    p2: Fraction
    p3: Fraction

    def __post_init__(self) -> None:
        a = _to_fraction(self.p2)
        b = _to_fraction(self.p3)
        if not (Fraction(0) <= a <= Fraction(1)):
            raise ValueError(f"p2 must be in [0, 1], got {a}")
        if not (Fraction(0) <= b <= Fraction(1)):
            raise ValueError(f"p3 must be in [0, 1], got {b}")
        object.__setattr__(self, "p2", a)
        object.__setattr__(self, "p3", b)

    @property
    def ambivalence(self) -> Fraction:
        return min(self.p2, self.p3)

    @property
    def charge(self) -> Fraction:
        return self.p2 + self.p3

    @property
    def net_pull(self) -> Fraction:
        return self.p2 - self.p3

    @property
    def state_class(self) -> str:
        if self.p2 == 0 and self.p3 == 0:
            return "APATHY"
        if self.p2 > 0 and self.p3 == 0:
            return "PURE_PULL"
        if self.p3 > 0 and self.p2 == 0:
            return "PURE_AVERSION"
        if self.ambivalence >= Fraction(1, 2) or self.charge >= Fraction(6, 5):
            return "HIGH_TENSION_AMBIVALENCE"
        return "MIXED_AMBIVALENCE"

    def inverted(self) -> "DualPolarity":
        return DualPolarity(self.p3, self.p2)

    def to_simplex(self) -> Tuple[Fraction, Fraction, Fraction, Fraction]:
        """Exact 4-bin simplex (p2/2, p3/2, (1-p2)/2, (1-p3)/2) summing to exact 1."""
        return (
            self.p2 / 2,
            self.p3 / 2,
            (Fraction(1) - self.p2) / 2,
            (Fraction(1) - self.p3) / 2,
        )

    def fisher_rao_to(self, other: "DualPolarity") -> float:
        return fisher_rao_simplex_distance(self.to_simplex(), other.to_simplex())

    def as_dict(self) -> Dict[str, Any]:
        return {
            "p2": str(self.p2),
            "p3": str(self.p3),
            "ambivalence": str(self.ambivalence),
            "charge": str(self.charge),
            "net_pull": str(self.net_pull),
            "state_class": self.state_class,
        }


def co_present_seam(pole_a: DualPolarity, pole_b: DualPolarity, label: str = "polarity_seam") -> Dict[str, Any]:
    """Preserve opposite/competing polarity poles explicitly via CO_PRESENT seam without averaging."""
    dist = pole_a.fisher_rao_to(pole_b)
    return {
        "seam_type": "CO_PRESENT",
        "label": label,
        "pole_a": pole_a.as_dict(),
        "pole_b": pole_b.as_dict(),
        "fisher_rao_distance": round(dist, 6),
        "merged": False,
    }


# ==============================================================================
# Item 4: 7-Category Fractal Blind-Spot Meter (Exact Fraction Fractal Lacunarity)
# ==============================================================================
FRACTAL_CATEGORIES: Tuple[str, ...] = (
    "MIND",
    "POLARITY",
    "STRUCTURE",
    "DYNAMIC",
    "CAUSATION",
    "CONTENT",
    "REFLEXIVE",
)

CATEGORY_DEFAULT_PROBES: Dict[str, str] = {
    "MIND": "1.3",
    "POLARITY": "2.3",
    "STRUCTURE": "5.6",
    "DYNAMIC": "7.3",
    "CAUSATION": "8.9",
    "CONTENT": "10.6",
    "REFLEXIVE": "1.1",
}


def categories_of_path(path: Sequence[int]) -> Tuple[str, ...]:
    """Map a fractal path onto its active subset of the 7 Diagnostic Categories."""
    norm = tuple(normalize_noetic_digit(int(d)) for d in path)
    cats: List[str] = []
    s = set(norm)
    if 1 in s:
        cats.append("MIND")
    if 2 in s or 3 in s:
        cats.append("POLARITY")
    if 5 in s or 6 in s:
        cats.append("STRUCTURE")
    if 4 in s or 7 in s:
        cats.append("DYNAMIC")
    if 8 in s or 9 in s:
        cats.append("CAUSATION")
    if 10 in s:
        cats.append("CONTENT")
    if len(norm) >= 2 and len(s) < len(norm):
        cats.append("REFLEXIVE")
    return tuple(cats)


class FractalBlindSpotMeter:
    """Tracks coverage across the 7 Diagnostic Categories with exact Fraction lacunarity."""

    def __init__(self) -> None:
        self._checked: set[str] = set()
        self.recorded_paths: List[str] = []

    def record(self, path_or_addr: Any) -> Tuple[str, ...]:
        addr = path_or_addr if isinstance(path_or_addr, FractalAddress) else (
            FractalAddress.parse(path_or_addr) if isinstance(path_or_addr, str) else FractalAddress(tuple(path_or_addr))
        )
        cats = addr.categories()
        self._checked.update(cats)
        self.recorded_paths.append(addr.canonical_str())
        return cats

    @property
    def checked_categories(self) -> Tuple[str, ...]:
        return tuple(c for c in FRACTAL_CATEGORIES if c in self._checked)

    @property
    def unchecked_categories(self) -> Tuple[str, ...]:
        return tuple(c for c in FRACTAL_CATEGORIES if c not in self._checked)

    @property
    def fractal_lacunarity(self) -> Fraction:
        return Fraction(len(FRACTAL_CATEGORIES) - len(self._checked), len(FRACTAL_CATEGORIES))

    @property
    def coverage_ratio(self) -> Fraction:
        return Fraction(len(self._checked), len(FRACTAL_CATEGORIES))

    def report(self) -> Dict[str, Any]:
        unchecked = self.unchecked_categories
        return {
            "checked_categories": list(self.checked_categories),
            "unchecked_categories": list(unchecked),
            "checked_count": len(self._checked),
            "total_categories": len(FRACTAL_CATEGORIES),
            "fractal_lacunarity": str(self.fractal_lacunarity),
            "coverage_ratio": str(self.coverage_ratio),
            "targeted_probes": {cat: CATEGORY_DEFAULT_PROBES[cat] for cat in unchecked},
        }


# ==============================================================================
# Item 5: Reflexive Loop Detector for Unity Eye (0 Direct Writes Preserved)
# ==============================================================================
@dataclass(frozen=True)
class LoopObservation:
    tick: int
    status: str
    signature: str = ""
    intensity: Fraction = Fraction(0)
    fractal_code: str = ""
    recursion_depth: int = 1
    trigger_id: str = ""
    output_id: str = ""


@dataclass(frozen=True)
class LoopWhisper:
    tick: int
    loop_type: str
    fractal_signature: str
    recommendation: str
    mirror_bypasses: Tuple[str, ...]
    evidence_ticks: Tuple[int, ...]
    direct_writes: int = 0

    def as_dict(self) -> Dict[str, Any]:
        return {
            "tick": self.tick,
            "loop_type": self.loop_type,
            "fractal_signature": self.fractal_signature,
            "recommendation": self.recommendation,
            "mirror_bypasses": list(self.mirror_bypasses),
            "evidence_ticks": list(self.evidence_ticks),
            "direct_writes": self.direct_writes,
        }


class ReflexiveLoopDetector:
    """Read-only Unity Eye observer detecting runaway 3.3 / 7.7 / 8.9.8 fractal loops.

    Architectural Invariant: 0 direct writes to brain, stock, memory, or weights.
    Emits non-binding structured LoopWhisper objects only.
    """

    def __init__(self, window: int = 8, default_depth_cap: int = DEFAULT_WORKING_DEPTH) -> None:
        self.window = max(3, int(window))
        self.default_depth_cap = int(default_depth_cap)
        self.history: List[LoopObservation] = []
        self.whispers: List[LoopWhisper] = []
        self.direct_writes_performed: int = 0

    def observe(self, obs: LoopObservation) -> List[LoopWhisper]:
        self.history.append(obs)
        win = self.history[-self.window :]
        emitted: List[LoopWhisper] = []

        if obs.recursion_depth > HORIZON:
            emitted.append(
                LoopWhisper(
                    tick=obs.tick,
                    loop_type="HORIZON_EXCEEDED",
                    fractal_signature=obs.fractal_code or "depth>12",
                    recommendation=f"HALT recursion: depth {obs.recursion_depth} exceeds hard HORIZON={HORIZON}.",
                    mirror_bypasses=("1.1",),
                    evidence_ticks=(obs.tick,),
                    direct_writes=0,
                )
            )
        elif obs.recursion_depth > self.default_depth_cap:
            emitted.append(
                LoopWhisper(
                    tick=obs.tick,
                    loop_type="DEPTH_GUARD_EXCEEDED",
                    fractal_signature=obs.fractal_code or f"depth={obs.recursion_depth}",
                    recommendation=f"Pause descent at depth {obs.recursion_depth} > working cap {self.default_depth_cap}; witness via 1.1.",
                    mirror_bypasses=("1.1",),
                    evidence_ticks=(obs.tick,),
                    direct_writes=0,
                )
            )

        tail3 = win[-3:]
        if len(tail3) == 3:
            aversion_hits = [
                o for o in tail3
                if any(tok in o.status.upper() for tok in ("REFUS", "REJECT", "AVERSION", "BLOCK", "3.3"))
                or o.fractal_code in ("3.3", "3.3.3")
            ]
            if len(aversion_hits) == 3:
                emitted.append(
                    LoopWhisper(
                        tick=obs.tick,
                        loop_type="SELF_FIGHTING_AVERSION",
                        fractal_signature="3.3.3",
                        recommendation="Invert 3.3 -> 2.3.2 + 1.1 (curious inspection + neutral witness) or test Mirror 6.3 / 3.6.",
                        mirror_bypasses=("2.3.2", "1.1", "6.3", "3.6"),
                        evidence_ticks=tuple(o.tick for o in tail3),
                        direct_writes=0,
                    )
                )

        if len(win) >= 3:
            fail_sigs = [
                o for o in win[-4:]
                if (
                    any(tok in o.status.upper() for tok in ("STUTTER", "FAIL", "REPEAT", "ROLLBACK", "7.7", "8.5.7"))
                    or o.fractal_code in ("7.7", "8.5.7")
                )
            ]
            repeated_sig = (
                len(fail_sigs) >= 3
                and len({o.signature for o in fail_sigs[-3:] if o.signature}) == 1
                and bool(fail_sigs[-1].signature)
            )
            retrigger_cycle = (
                len(win) >= 3
                and bool(win[-2].output_id)
                and win[-1].trigger_id == win[-2].output_id
                and bool(win[-3].output_id)
                and win[-2].trigger_id == win[-3].output_id
                and any(tok in win[-1].status.upper() for tok in ("STUTTER", "FAIL", "REPEAT", "LOOP", "7.7", "8.5.7"))
            )
            if repeated_sig or retrigger_cycle:
                ev_ticks = tuple(o.tick for o in (fail_sigs[-3:] if repeated_sig else win[-3:]))
                emitted.append(
                    LoopWhisper(
                        tick=obs.tick,
                        loop_type="FAILURE_STUTTER_RHYTHM",
                        fractal_signature="7.7",
                        recommendation="Interrupt cadence via Mirror 2.7 / 7.2 or damped 7.3.8 breaker.",
                        mirror_bypasses=("2.7", "7.2", "7.3.8"),
                        evidence_ticks=ev_ticks,
                        direct_writes=0,
                    )
                )

        if len(tail3) == 3:
            rising_intensity = (
                tail3[0].intensity > 0
                and tail3[0].intensity < tail3[1].intensity < tail3[2].intensity
            )
            coupled_898 = (
                (bool(tail3[0].output_id) and tail3[1].trigger_id == tail3[0].output_id
                 and bool(tail3[1].output_id) and tail3[2].trigger_id == tail3[1].output_id)
                or any(o.fractal_code == "8.9.8" or "ESCALAT" in o.status.upper() for o in tail3)
            )
            if rising_intensity and coupled_898:
                emitted.append(
                    LoopWhisper(
                        tick=obs.tick,
                        loop_type="ESCALATION_CASCADE",
                        fractal_signature="8.9.8",
                        recommendation="Insert 1.1 witness pause and evaluate cause 8 vs effect 9 separately.",
                        mirror_bypasses=("1.1", "1.9.1", "8.1"),
                        evidence_ticks=tuple(o.tick for o in tail3),
                        direct_writes=0,
                    )
                )

        self.whispers.extend(emitted)
        return emitted
