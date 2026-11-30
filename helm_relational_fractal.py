"""helm_relational_fractal.py -- Multi-Agent Coupled Relational Fractals Paired With
HELM_MEMORY_ROLE_SCORED (Item 16 — Reality Engineering Ch. 5 §5.29 Ex. 13-15, Ch. 6 p. 210).

Pure Python stdlib only. Default-OFF behind HELM_RELATIONAL_FRACTAL=1 (or master HELM_NOETIC_FRACTAL=1).
Guarantees:
  - Distinct per-speaker FractalCubeNode + DualPolarity + RoleLinkedScoredCapStore records
    strictly respecting the 1,400-byte cap and opposite-outcome non-overwrite invariant.
  - Zero cross-speaker state bleed.
  - Detects:
      1. Complementary / Opposed Loops (e.g. A: 2.5.3 <-> B: 3.5.2)
      2. Cross-Blocking Equations (A(5.1) x B(3.5) = blocked)
      3. Dyadic 8.9.8 Escalation Cascades (A output 9 -> B trigger 8 -> B output 9 -> A trigger 8)
  - 100% deterministic cold-restart export/import sha256 parity.
"""
from __future__ import annotations

from dataclasses import dataclass
from fractions import Fraction
import hashlib
import json
from typing import Any, Dict, List, Optional, Sequence, Tuple

from helm_fractal_cube import FractalCubeNode
from helm_memory_compact import RoleLinkedScoredCapStore
from helm_noetic_fractal import (
    DualPolarity,
    FractalAddress,
    fractal_switch_on,
    invert_polarity_path,
)

RELATIONAL_FRACTAL_SWITCH_ENV = "HELM_RELATIONAL_FRACTAL"


def relational_fractal_on() -> bool:
    return fractal_switch_on(RELATIONAL_FRACTAL_SWITCH_ENV)


def _canon_bytes(obj: Any) -> bytes:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode("utf-8")


def _sha256_bytes(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


@dataclass
class SpeakerTurnRecord:
    tick: int
    speaker_id: str
    fractal_path: str
    polarity: DualPolarity
    trigger_from: Optional[str] = None
    output_to: Optional[str] = None
    intensity: Fraction = Fraction(0)
    summary: str = ""
    importance: float = 0.90
    blocks_prereq: Optional[str] = None
    needs_prereq: Optional[str] = None


class RelationalFractalTracker:
    """Per-speaker fractal memory + coupled dyadic dynamic detector over RoleLinkedScoredCapStore."""

    def __init__(self, cap_bytes: int = 1400) -> None:
        self.cap_bytes = int(cap_bytes)
        self.store = RoleLinkedScoredCapStore(max_bytes=self.cap_bytes)
        self.speaker_cubes: Dict[str, FractalCubeNode] = {}
        self.speaker_polarity: Dict[str, DualPolarity] = {}
        self.speaker_latest_path: Dict[str, Tuple[int, ...]] = {}
        self.speaker_blocks: Dict[str, Dict[str, str]] = {}  # speaker -> {prereq_name: fractal_path}
        self.speaker_needs: Dict[str, Dict[str, str]] = {}   # speaker -> {prereq_name: fractal_path}
        self.exchange_log: List[Dict[str, Any]] = []

    def _ensure_speaker(self, speaker_id: str) -> FractalCubeNode:
        sid = str(speaker_id)
        if sid not in self.speaker_cubes:
            self.speaker_cubes[sid] = FractalCubeNode(f"speaker:{sid}")
            self.speaker_polarity[sid] = DualPolarity(Fraction(0), Fraction(0))
            self.speaker_blocks[sid] = {}
            self.speaker_needs[sid] = {}
        return self.speaker_cubes[sid]

    def record_turn(
        self,
        *,
        tick: int,
        speaker_id: str,
        fractal_path: str,
        polarity: DualPolarity,
        summary: str = "",
        role: str = "relational_state",
        kind: str = "fact",
        importance: float = 0.90,
        trigger_from: Optional[str] = None,
        output_to: Optional[str] = None,
        intensity: Any = 0,
        blocks_prereq: Optional[str] = None,
        needs_prereq: Optional[str] = None,
    ) -> Dict[str, Any]:
        sid = str(speaker_id)
        fa = FractalAddress.parse(fractal_path)
        cube = self._ensure_speaker(sid)
        cube.write(fa.path, {"summary": summary, "p2": str(polarity.p2), "p3": str(polarity.p3)}, source=f"speaker:{sid}")
        self.speaker_polarity[sid] = polarity
        self.speaker_latest_path[sid] = fa.path
        if blocks_prereq:
            self.speaker_blocks[sid][str(blocks_prereq)] = fa.path_str
        if needs_prereq:
            self.speaker_needs[sid][str(needs_prereq)] = fa.path_str

        # Store in RoleLinkedScoredCapStore strictly isolated by target=f"speaker:{sid}" and role
        compact_text = f"{fa.path_str}|{polarity.state_class}|{summary[:60]}"
        self.store.add(
            target=f"speaker:{sid}",
            kind=kind,
            role=role,
            ts=f"t{int(tick)}",
            text=compact_text,
            importance=float(importance),
            turn_id=int(tick),
        )

        inten = intensity if isinstance(intensity, Fraction) else Fraction(str(intensity))
        ev = {
            "tick": int(tick),
            "speaker_id": sid,
            "fractal_path": fa.path_str,
            "path_tuple": list(fa.path),
            "p2": str(polarity.p2),
            "p3": str(polarity.p3),
            "trigger_from": trigger_from,
            "output_to": output_to,
            "intensity": str(inten),
            "blocks_prereq": blocks_prereq,
            "needs_prereq": needs_prereq,
        }
        self.exchange_log.append(ev)
        # Keep exchange_log bounded cleanly
        if len(self.exchange_log) > 32:
            self.exchange_log = self.exchange_log[-32:]
        return ev

    def query_speaker(self, speaker_id: str) -> Dict[str, Any]:
        """Return strictly isolated state for one speaker (zero bleed from any other speaker)."""
        sid = str(speaker_id)
        cube = self.speaker_cubes.get(sid)
        pol = self.speaker_polarity.get(sid)
        mem_items = self.store.query(target=f"speaker:{sid}")
        return {
            "speaker_id": sid,
            "cube_digest": cube.digest() if cube is not None else None,
            "witnessed_slots": cube.total_witnessed_slots() if cube is not None else 0,
            "polarity": pol.as_dict() if pol is not None else None,
            "memory_records": mem_items,
            "store_bytes": self.store.total_bytes(),
        }

    def detect_coupled_dynamics(self, speaker_a: str, speaker_b: str) -> Dict[str, Any]:
        """Detect complementary/opposed loops, cross-blocking equations, and dyadic 8.9.8 escalations."""
        sa, sb = str(speaker_a), str(speaker_b)
        findings: List[Dict[str, Any]] = []

        # 1. Complementary / Opposed Polarity Loop (e.g. A: 2.5.3 <-> B: 3.5.2)
        pa = self.speaker_latest_path.get(sa)
        pb = self.speaker_latest_path.get(sb)
        pol_a = self.speaker_polarity.get(sa)
        pol_b = self.speaker_polarity.get(sb)
        if pa and pb and (invert_polarity_path(pa) == pb and pa != pb):
            findings.append({
                "type": "COMPLEMENTARY_OPPOSED_LOOP",
                "speakers": [sa, sb],
                "path_a": ".".join(str(x) for x in pa),
                "path_b": ".".join(str(x) for x in pb),
                "description": f"{sa} ({'.'.join(map(str, pa))}) <-> {sb} ({'.'.join(map(str, pb))}) exact polarity inversion loop.",
            })
        elif pol_a and pol_b and ((pol_a.net_pull > 0 and pol_b.net_pull < 0) or (pol_a.net_pull < 0 and pol_b.net_pull > 0)):
            if pol_a.charge >= Fraction(1, 2) and pol_b.charge >= Fraction(1, 2):
                findings.append({
                    "type": "OPPOSED_POLARITY_TENSION",
                    "speakers": [sa, sb],
                    "net_pull_a": str(pol_a.net_pull),
                    "net_pull_b": str(pol_b.net_pull),
                    "description": f"Opposite approach/aversion polarity between {sa} and {sb}.",
                })

        # 2. Cross-Blocking Equations: A blocks prerequisite needed by B, or B blocks A
        for blocker, needed_by in ((sa, sb), (sb, sa)):
            b_map = self.speaker_blocks.get(blocker, {})
            n_map = self.speaker_needs.get(needed_by, {})
            for prereq in sorted(set(b_map.keys()) & set(n_map.keys())):
                findings.append({
                    "type": "CROSS_BLOCKING_EQUATION",
                    "blocker": blocker,
                    "blocked_party": needed_by,
                    "prerequisite": prereq,
                    "equation": f"{needed_by}({n_map[prereq]}) x {blocker}({b_map[prereq]}) = {prereq} blocked",
                })

        # 3. Dyadic 8.9.8 Escalation Cascade across alternating turns between sa and sb
        dyad_events = [e for e in self.exchange_log if e["speaker_id"] in (sa, sb)]
        if len(dyad_events) >= 3:
            tail = dyad_events[-4:]
            # Check >= 3 consecutive turns alternating speakers with rising intensity & trigger/output link
            for start in range(len(tail) - 2):
                w = tail[start : start + 3]
                alt = (w[0]["speaker_id"] != w[1]["speaker_id"]) and (w[1]["speaker_id"] != w[2]["speaker_id"])
                i0, i1, i2 = Fraction(w[0]["intensity"]), Fraction(w[1]["intensity"]), Fraction(w[2]["intensity"])
                rising = (i0 > 0) and (i0 < i1 < i2)
                coupled = (
                    (w[1]["trigger_from"] == w[0]["speaker_id"] and w[2]["trigger_from"] == w[1]["speaker_id"])
                    or any(e["fractal_path"] == "8.9.8" for e in w)
                )
                if alt and rising and coupled:
                    findings.append({
                        "type": "DYADIC_8_9_8_ESCALATION",
                        "speakers": [sa, sb],
                        "ticks": [e["tick"] for e in w],
                        "intensities": [str(i0), str(i1), str(i2)],
                        "recommendation": "Insert 1.1 witness pause and de-couple speaker output (9) from partner trigger (8).",
                    })
                    break

        return {
            "speakers": [sa, sb],
            "findings": findings,
            "escalation_detected": any(f["type"] == "DYADIC_8_9_8_ESCALATION" for f in findings),
            "cross_block_detected": any(f["type"] == "CROSS_BLOCKING_EQUATION" for f in findings),
            "opposed_loop_detected": any(f["type"] in ("COMPLEMENTARY_OPPOSED_LOOP", "OPPOSED_POLARITY_TENSION") for f in findings),
            "store_bytes": self.store.total_bytes(),
            "cap_bytes": self.cap_bytes,
            "under_cap": self.store.total_bytes() <= self.cap_bytes,
        }

    def digest(self) -> str:
        obj = {
            "cap_bytes": self.cap_bytes,
            "store_digest": self.store.retrieval_off_digest(),
            "cubes": {sid: c.digest() for sid, c in sorted(self.speaker_cubes.items())},
            "polarities": {sid: p.as_dict() for sid, p in sorted(self.speaker_polarity.items())},
            "blocks": self.speaker_blocks,
            "needs": self.speaker_needs,
            "exchange_log": self.exchange_log,
        }
        return _sha256_bytes(_canon_bytes(obj))

    def export_state(self) -> bytes:
        obj = {
            "cap_bytes": self.cap_bytes,
            "store": json.loads(self.store.export_state().decode("utf-8")),
            "cubes": {sid: c.to_sparse_dict() for sid, c in sorted(self.speaker_cubes.items())},
            "polarities": {sid: [str(p.p2), str(p.p3)] for sid, p in sorted(self.speaker_polarity.items())},
            "latest_paths": {sid: list(pt) for sid, pt in sorted(self.speaker_latest_path.items())},
            "blocks": self.speaker_blocks,
            "needs": self.speaker_needs,
            "exchange_log": self.exchange_log,
        }
        return _canon_bytes(obj)

    @classmethod
    def import_state(cls, raw: bytes) -> "RelationalFractalTracker":
        obj = json.loads(raw.decode("utf-8"))
        tr = cls(cap_bytes=int(obj["cap_bytes"]))
        tr.store = RoleLinkedScoredCapStore.import_state(
            json.dumps(obj["store"], sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
        )
        for sid, cdict in obj.get("cubes", {}).items():
            tr.speaker_cubes[sid] = FractalCubeNode.from_sparse_dict(cdict)
        for sid, pair in obj.get("polarities", {}).items():
            tr.speaker_polarity[sid] = DualPolarity(Fraction(pair[0]), Fraction(pair[1]))
        for sid, pt in obj.get("latest_paths", {}).items():
            tr.speaker_latest_path[sid] = tuple(int(x) for x in pt)
        tr.speaker_blocks = {k: dict(v) for k, v in obj.get("blocks", {}).items()}
        tr.speaker_needs = {k: dict(v) for k, v in obj.get("needs", {}).items()}
        tr.exchange_log = list(obj.get("exchange_log", []))
        return tr
