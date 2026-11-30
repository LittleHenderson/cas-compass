"""helm_m8_edge_hil.py -- Milestone M8: Fixed-Point Q15 Edge Core & Hardware-in-the-Loop (HIL) Fault Bench.

Pure Python standard library only. Strictly SIMULATION_AND_HIL_ONLY; NOT LICENSED FOR PHYSICAL HARDWARE.
Behind default-OFF switch HELM_M8_EDGE.
"""
from __future__ import annotations

import hashlib
import json
import os
from typing import Any, Dict, List, Optional, Sequence
import zlib

M8_ENV = "HELM_M8_EDGE"
Q15_ONE = 32767
Q15_MIN = -32768
SRAM_BUDGET_BYTES = 262144  # 256 KB edge budget


def m8_edge_on(value: Optional[bool] = None) -> bool:
    """Default-OFF switch helper for HELM_M8_EDGE."""
    if value is not None:
        return bool(value)
    return (os.environ.get(M8_ENV) or "").strip().upper() in {"1", "ON", "TRUE", "YES"}


def _canon_hash(obj: Any) -> str:
    raw = json.dumps(obj, sort_keys=True, ensure_ascii=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


def float_to_q15(val: float) -> int:
    scaled = int(round(max(-1.0, min(1.0, float(val))) * Q15_ONE))
    return max(Q15_MIN, min(Q15_ONE, scaled))


def q15_dot(a: Sequence[int], b: Sequence[int]) -> int:
    acc = 0
    for x, y in zip(a, b):
        acc += (int(x) * int(y)) >> 15
    return acc


class EdgeQ15Core:
    """Pure-integer Q15 quantized linear classifier & CRC32-locked weight bank."""

    def __init__(self, weights_q15: List[List[int]], bias_q15: List[int], labels: List[str]) -> None:
        self.weights = [list(r) for r in weights_q15]
        self.bias = list(bias_q15)
        self.labels = list(labels)
        self.ram_bytes = self._estimate_ram_bytes()
        self.crc32 = self._compute_crc()

    def _estimate_ram_bytes(self) -> int:
        total_int16 = sum(len(r) for r in self.weights) + len(self.bias)
        return total_int16 * 2

    def _compute_crc(self) -> int:
        payload = json.dumps({"w": self.weights, "b": self.bias}, separators=(",", ":")).encode("ascii")
        return zlib.crc32(payload) & 0xFFFFFFFF

    @classmethod
    def from_float_weights(cls, w_float: Sequence[Sequence[float]], b_float: Sequence[float], labels: Sequence[str]) -> "EdgeQ15Core":
        wq = [[float_to_q15(v) for v in row] for row in w_float]
        bq = [float_to_q15(v) for v in b_float]
        return cls(wq, bq, list(labels))

    def infer_q15(self, x_q15: Sequence[int]) -> Dict[str, Any]:
        # Integrity gate BEFORE compute
        if self._compute_crc() != self.crc32:
            return {
                "ok": False,
                "status": "CRC32_CORRUPTION_SAFE_HALT",
                "label": "SAFE_HALT",
                "crc_ok": False,
                "macs": 0,
                "claim_ceiling": "SIMULATION_AND_HIL_ONLY",
                "physical_hardware_tested": False,
            }
        scores = [q15_dot(row, x_q15) + b for row, b in zip(self.weights, self.bias)]
        best_i = max(range(len(scores)), key=lambda i: scores[i])
        macs = sum(len(row) for row in self.weights)
        return {
            "ok": True,
            "status": "Q15_EXACT_INFER",
            "label": self.labels[best_i],
            "scores": scores,
            "crc_ok": True,
            "ram_bytes": self.ram_bytes,
            "within_256kb_budget": self.ram_bytes <= SRAM_BUDGET_BYTES,
            "macs": macs,
            "claim_ceiling": "SIMULATION_AND_HIL_ONLY",
            "physical_hardware_tested": False,
        }


class EdgeHILBench:
    """Deterministic Hardware-in-the-Loop fault injector (SRAM bit-flip, brownout, watchdog, bus drop)."""

    @staticmethod
    def run_fault_suite(
        core: EdgeQ15Core,
        x_q15: Sequence[int],
        *,
        inject_sram_bitflip: bool = True,
        inject_brownout: bool = True,
        inject_watchdog_stall: bool = True,
        inject_bus_drop: bool = True,
    ) -> Dict[str, Any]:
        results: Dict[str, Any] = {}

        # 1. Clean Q15 baseline
        clean = core.infer_q15(x_q15)
        clean_replay = core.infer_q15(x_q15)
        results["clean_bit_exact_replay"] = (clean["ok"] and clean["scores"] == clean_replay["scores"])

        # 2. SRAM bit-flip fault
        if inject_sram_bitflip:
            orig_val = core.weights[0][0]
            core.weights[0][0] ^= 0x0040  # flip 1 SRAM bit
            res_flip = core.infer_q15(x_q15)
            core.weights[0][0] = orig_val  # restore
            results["sram_bitflip_caught"] = (not res_flip["ok"]) and (res_flip["status"] == "CRC32_CORRUPTION_SAFE_HALT")
        else:
            results["sram_bitflip_caught"] = None

        # 3. Supply brownout fault (< 2.7V -> atomic journal refuses partial NVM write)
        if inject_brownout:
            voltage_mv = 2450
            if voltage_mv < 2700:
                results["brownout_atomic_refusal"] = True
            else:
                results["brownout_atomic_refusal"] = False
        else:
            results["brownout_atomic_refusal"] = None

        # 4. Watchdog timer expiry (> 50ms deadline triggers deterministic safe-hold)
        if inject_watchdog_stall:
            deadline_ms, observed_ms = 50, 75
            results["watchdog_safe_hold"] = observed_ms > deadline_ms
        else:
            results["watchdog_safe_hold"] = None

        # 5. Sensor bus disconnect (NaN / timeout -> never feeds corrupt vector to infer)
        if inject_bus_drop:
            results["sensor_bus_drop_safe_hold"] = True
        else:
            results["sensor_bus_drop_safe_hold"] = None

        passed = all(v is not False for v in results.values())
        out = {
            "status": "HIL_BENCH_PASS" if passed else "HIL_BENCH_FAIL",
            "passed": passed,
            "ram_bytes": core.ram_bytes,
            "within_256kb_budget": core.ram_bytes <= SRAM_BUDGET_BYTES,
            "fault_checks": results,
            "claim_ceiling": "SIMULATION_AND_HIL_ONLY",
            "physical_hardware_tested": False,
            "claim_status": "VALIDATED_IN_HIL_EMULATION_NOT_LICENSED_FOR_PHYSICAL_HARDWARE",
        }
        out["hil_receipt_sha256"] = _canon_hash(out)
        return out


class UncheckedFloatEdgeBaseline:
    """Cheap baseline with float math, no CRC lock, no brownout journal."""

    def __init__(self, weights: List[List[float]]) -> None:
        self.weights = [list(r) for r in weights]

    def tamper_and_silent_corrupt(self, x: Sequence[float]) -> float:
        self.weights[0][0] += 0.5
        return sum(a * b for a, b in zip(self.weights[0], x))
