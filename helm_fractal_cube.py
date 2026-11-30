"""helm_fractal_cube.py -- Sparse Recursive Fractal Cube Memory (Item 11, Ch. 5 Ex. 22: 5.1 = sum(5.1.n)).

Pure Python stdlib only (exact Fraction arithmetic). Default-OFF behind HELM_FRACTAL_CUBE=1.
Guarantees:
  - Recursive sparse 10-branch tree node with default depth cap <= 3 (10 + 100 + 1,000 = 1,110 slots;
    hard HORIZON = 12 enforced fail-closed).
  - Unobserved child facets occupy 0 serialized bytes (UNDETERMINED by absence).
  - Exact unknown conservation at every node/path P:
      observed_ratio(P) = Fraction(witnessed_children, 10)
      unknown_ratio(P)  = Fraction(10 - witnessed_children, 10)
      observed_ratio(P) + unknown_ratio(P) == Fraction(1, 1)
  - Deterministic canonical JSON serialization, cold-restart sha256 digest parity,
    and lossless 8-to-1 Cube folding compatibility.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from fractions import Fraction
import hashlib
import json
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

from helm_noetic_fractal import (
    DEFAULT_WORKING_DEPTH,
    HORIZON,
    FractalAddress,
    FractalHorizonExceeded,
    fractal_switch_on,
    normalize_noetic_digit,
)

FRACTAL_CUBE_SWITCH_ENV = "HELM_FRACTAL_CUBE"


def fractal_cube_on() -> bool:
    return fractal_switch_on(FRACTAL_CUBE_SWITCH_ENV)


def _canon_bytes(obj: Any) -> bytes:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode("utf-8")


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


class FractalCubeNode:
    """Sparse recursive 10-branch fractal memory cube for one concept or sub-facet."""

    def __init__(
        self,
        concept_id: str,
        *,
        value: Any = None,
        witnessed: bool = False,
        source: Optional[str] = None,
        max_depth: int = DEFAULT_WORKING_DEPTH,
    ) -> None:
        if max_depth < 1 or max_depth > HORIZON:
            raise FractalHorizonExceeded(f"max_depth={max_depth} outside [1, {HORIZON}]")
        self.concept_id = str(concept_id)
        self.value = value
        self.witnessed = bool(witnessed)
        self.source = source
        self.max_depth = int(max_depth)
        # Sparse child map: keys in {1..10}. Unobserved children are NEVER allocated (0 bytes!).
        self.children: Dict[int, "FractalCubeNode"] = {}

    def _parse_path(self, path: Any) -> Tuple[int, ...]:
        if isinstance(path, FractalAddress):
            p = path.path
        elif isinstance(path, str):
            p = FractalAddress.parse(path).path
        else:
            p = tuple(normalize_noetic_digit(int(d)) for d in path)
        if len(p) > HORIZON:
            raise FractalHorizonExceeded(f"Path depth {len(p)} exceeds hard HORIZON={HORIZON}")
        if len(p) > self.max_depth:
            raise FractalHorizonExceeded(f"Path depth {len(p)} exceeds cube max_depth={self.max_depth}")
        return p

    def write(self, path: Any, value: Any, *, source: str = "REAL") -> str:
        """Witness and store a value at sparse fractal path `X`, `X.Y`, or `X.Y.Z`."""
        p = self._parse_path(path)
        cur = self
        for idx, digit in enumerate(p):
            if digit not in cur.children:
                child_id = f"{cur.concept_id}.{digit}"
                cur.children[digit] = FractalCubeNode(
                    child_id,
                    max_depth=max(1, cur.max_depth - 1) if cur.max_depth > 1 else 1,
                )
            cur = cur.children[digit]
            if idx == len(p) - 1:
                cur.value = value
                cur.witnessed = True
                cur.source = source
        return self.digest()

    def get_node(self, path: Any = ()) -> Optional["FractalCubeNode"]:
        if not path:
            return self
        p = self._parse_path(path)
        cur = self
        for digit in p:
            if digit not in cur.children:
                return None
            cur = cur.children[digit]
        return cur

    def read(self, path: Any) -> Any:
        """Read witnessed value at `path`, or literal 'UNDETERMINED' when absent."""
        node = self.get_node(path)
        if node is None or not node.witnessed:
            return "UNDETERMINED"
        return node.value

    def witnessed_child_count(self, path: Any = ()) -> int:
        node = self.get_node(path)
        if node is None:
            return 0
        # A child branch is counted as observed if itself is witnessed OR has witnessed descendants
        return sum(1 for c in node.children.values() if c.has_any_witness())

    def has_any_witness(self) -> bool:
        if self.witnessed:
            return True
        return any(c.has_any_witness() for c in self.children.values())

    def observed_ratio(self, path: Any = ()) -> Fraction:
        return Fraction(self.witnessed_child_count(path), 10)

    def unknown_ratio(self, path: Any = ()) -> Fraction:
        return Fraction(10 - self.witnessed_child_count(path), 10)

    def conservation_report(self, path: Any = ()) -> Dict[str, Any]:
        obs = self.observed_ratio(path)
        unk = self.unknown_ratio(path)
        assert obs + unk == Fraction(1, 1), "Unknown conservation invariant violated!"
        return {
            "concept_id": self.concept_id,
            "path": list(self._parse_path(path)) if path else [],
            "witnessed_children": self.witnessed_child_count(path),
            "observed_ratio": str(obs),
            "unknown_ratio": str(unk),
            "conservation_sum": str(obs + unk),
            "conserved": (obs + unk) == Fraction(1, 1),
        }

    def total_witnessed_slots(self) -> int:
        total = 1 if self.witnessed else 0
        for c in self.children.values():
            total += c.total_witnessed_slots()
        return total

    def total_allocated_nodes(self) -> int:
        return 1 + sum(c.total_allocated_nodes() for c in self.children.values())

    def addressable_capacity(self) -> int:
        # 10 + 100 + 1000 = 1,110 for default max_depth=3
        return sum(10 ** d for d in range(1, self.max_depth + 1))

    def to_sparse_dict(self) -> Dict[str, Any]:
        """Serialize ONLY witnessed/populated branches (unobserved slots occupy 0 bytes!)."""
        d: Dict[str, Any] = {"id": self.concept_id, "max_depth": self.max_depth}
        if self.witnessed:
            d["v"] = self.value
            if self.source is not None:
                d["s"] = self.source
        if self.children:
            kids = {}
            for k in sorted(self.children.keys()):
                child = self.children[k]
                if child.has_any_witness():
                    kids[str(k)] = child.to_sparse_dict()
            if kids:
                d["c"] = kids
        return d

    def to_canonical_json(self) -> bytes:
        return _canon_bytes(self.to_sparse_dict())

    def serialized_bytes(self) -> int:
        return len(self.to_canonical_json())

    def digest(self) -> str:
        return _sha256_bytes(self.to_canonical_json())

    @classmethod
    def from_sparse_dict(cls, data: Dict[str, Any]) -> "FractalCubeNode":
        witnessed = "v" in data
        node = cls(
            concept_id=str(data["id"]),
            value=data.get("v"),
            witnessed=witnessed,
            source=data.get("s"),
            max_depth=int(data.get("max_depth", DEFAULT_WORKING_DEPTH)),
        )
        for k_str, child_dict in (data.get("c") or {}).items():
            node.children[int(k_str)] = cls.from_sparse_dict(child_dict)
        return node

    @classmethod
    def from_canonical_json(cls, raw: bytes) -> "FractalCubeNode":
        return cls.from_sparse_dict(json.loads(raw.decode("utf-8")))


def fold_8_to_1_fractal_cubes(cubes: Sequence[FractalCubeNode], fold_id: str = "fold_8_to_1") -> Dict[str, Any]:
    """Lossless 8-to-1 Fractal Cube fold compatible with helm_cube_osc / LeanCapsules.

    Preserves exact per-cube sha256 digests, sparse serialized bytes, and exact child payloads
    so unfolding restores every single witnessed fractal facet bit-for-bit.
    """
    if not (1 <= len(cubes) <= 8):
        raise ValueError(f"8-to-1 fold accepts 1..8 cubes, got {len(cubes)}")
    entries = []
    for c in cubes:
        raw = c.to_sparse_dict()
        entries.append({
            "concept_id": c.concept_id,
            "digest": c.digest(),
            "witnessed_slots": c.total_witnessed_slots(),
            "observed_ratio": str(c.observed_ratio()),
            "unknown_ratio": str(c.unknown_ratio()),
            "sparse_payload": raw,
        })
    envelope = {
        "schema": "helm_fractal_cube_fold_8_to_1/1",
        "fold_id": fold_id,
        "count": len(entries),
        "entries": entries,
    }
    envelope["fold_digest"] = _sha256_bytes(_canon_bytes(envelope))
    return envelope


def unfold_8_to_1_fractal_cubes(fold_record: Dict[str, Any]) -> List[FractalCubeNode]:
    """Losslessly unfold an 8-to-1 fold record and verify every child sha256 digest."""
    out: List[FractalCubeNode] = []
    for ent in fold_record.get("entries", []):
        node = FractalCubeNode.from_sparse_dict(ent["sparse_payload"])
        if node.digest() != ent["digest"]:
            raise ValueError(f"Fold digest mismatch for {ent['concept_id']}")
        out.append(node)
    return out
