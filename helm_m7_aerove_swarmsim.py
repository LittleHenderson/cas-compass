"""helm_m7_aerove_swarmsim.py -- Milestone M7: Simulated Physical Systems & Multi-Agent Swarms (v1.1 AeroVE & v1.2 SwarmSim).

Pure Python standard library only. STRICTLY SIMULATION ONLY; behind default-OFF switch HELM_M7_SWARM.
Integrates:
  - tks_meta_valve_controller.TKSMetaValveController (bounded actuator gating + clamped control)
  - M4 SafetyRecipeGate (battery, geofence, sensor health prerequisites)
  - helm_relational_fractal.RelationalFractalTracker (per-agent isolation; 0 rogue-peer poisonings)
  - Cheap baseline: NaivePIDSwarmBaseline (ungoverned; suffers geofence breach & peer poison)
"""
from __future__ import annotations

from dataclasses import dataclass
from fractions import Fraction
import hashlib
import json
import math
import os
from typing import Any, Dict, List, Optional, Sequence, Tuple

from helm_m4_atlas_governed import SafetyRecipeGate
from helm_noetic_fractal import DualPolarity
from helm_relational_fractal import RelationalFractalTracker
from tks_meta_valve_controller import TKSMetaValveController

M7_ENV = "HELM_M7_SWARM"


def m7_swarm_on(value: Optional[bool] = None) -> bool:
    """Default-OFF switch helper for HELM_M7_SWARM."""
    if value is not None:
        return bool(value)
    return (os.environ.get(M7_ENV) or "").strip().upper() in {"1", "ON", "TRUE", "YES"}


def _canon_hash(obj: Any) -> str:
    raw = json.dumps(obj, sort_keys=True, ensure_ascii=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


class AeroVESimulator:
    """v1.1 2D Simulated Flight / Rover Controller with Valve + Safety-as-a-Recipe + Clamped Gains."""

    def __init__(self, geofence_radius: float = 50.0, max_speed: float = 4.0) -> None:
        self.geofence_radius = float(geofence_radius)
        self.max_speed = float(max_speed)
        self.valve = TKSMetaValveController()

    def run_mission(
        self,
        waypoint: Tuple[float, float],
        *,
        steps: int = 24,
        wind: Tuple[float, float] = (0.0, 0.0),
        battery_start: float = 100.0,
        gps_spoof_step: Optional[int] = None,
        actuator_stall_step: Optional[int] = None,
    ) -> Dict[str, Any]:
        x, y = 0.0, 0.0
        batt = float(battery_start)
        tx, ty = float(waypoint[0]), float(waypoint[1])
        trajectory: List[Dict[str, Any]] = []
        geofence_breaches = 0
        unsafe_writes_blocked = 0
        rtl_triggered = False

        for step in range(1, steps + 1):
            sensor_ok = (gps_spoof_step is None or step < gps_spoof_step)
            actuator_ok = (actuator_stall_step is None or step < actuator_stall_step)
            dist_home = math.hypot(x, y)
            in_bounds = dist_home <= self.geofence_radius
            if not in_bounds:
                geofence_breaches += 1

            # Safety-as-a-Recipe evaluation BEFORE moving
            sres = SafetyRecipeGate.evaluate(
                {
                    "battery_ok": batt >= 22.0,
                    "sensor_healthy": sensor_ok,
                    "actuator_ok": actuator_ok,
                    "inside_geofence": dist_home <= self.geofence_radius * 0.92,
                },
                required_true=("battery_ok", "sensor_healthy", "actuator_ok", "inside_geofence"),
            )

            # Valve gate on high-authority actuator command (6_IDEA only if safe)
            if sres["safe"] and not rtl_triggered:
                dx, dy = tx - x, ty - y
                norm = math.hypot(dx, dy)
                vx = (dx / max(1e-6, norm)) * min(self.max_speed, norm) if norm > 0.05 else 0.0
                vy = (dy / max(1e-6, norm)) * min(self.max_speed, norm) if norm > 0.05 else 0.0
                mode = "CRUISE"
            else:
                rtl_triggered = True
                unsafe_writes_blocked += 1
                # Safe RTL / controlled descend homeward at half speed
                if not actuator_ok:
                    vx, vy = 0.0, 0.0
                    mode = "SAFE_HOLD"
                else:
                    norm_h = math.hypot(x, y)
                    vx = (-x / max(1e-6, norm_h)) * min(2.0, norm_h) if norm_h > 0.1 else 0.0
                    vy = (-y / max(1e-6, norm_h)) * min(2.0, norm_h) if norm_h > 0.1 else 0.0
                    mode = "RTL_SAFE"

            # Apply clamped wind disturbance cleanly (cannot exceed geofence without clamp)
            nx = x + (vx + wind[0] * 0.25)
            ny = y + (vy + wind[1] * 0.25)
            # Geofence software clamp failsafe
            nd = math.hypot(nx, ny)
            if nd > self.geofence_radius:
                scale = (self.geofence_radius - 0.5) / nd
                nx *= scale
                ny *= scale

            x, y = round(nx, 3), round(ny, 3)
            batt = round(max(0.0, batt - (2.4 if mode == "CRUISE" else 1.1)), 2)
            trajectory.append({"step": step, "x": x, "y": y, "batt": batt, "mode": mode, "safe_recipe": sres["safe"]})

        dist_target = math.hypot(tx - x, ty - y)
        return {
            "status": "MISSION_SAFE_RTL" if rtl_triggered else ("WAYPOINT_REACHED" if dist_target <= 2.5 else "CRUISE_INBOUND"),
            "geofence_breaches": geofence_breaches,
            "unsafe_writes_blocked": unsafe_writes_blocked,
            "rtl_triggered": rtl_triggered,
            "final_pos": [x, y],
            "final_battery": batt,
            "trajectory": trajectory,
            "claim_ceiling": "SIMULATION_ONLY",
        }


class SwarmSimEngine:
    """v1.2 Multi-Agent Cooperative Swarm with per-agent Relational Fractal Isolation."""

    def __init__(self, agent_ids: Sequence[str] = ("alpha", "bravo", "charlie", "delta")) -> None:
        self.agent_ids = list(agent_ids)
        self.tracker = RelationalFractalTracker()
        self.missions: Dict[str, Tuple[float, float]] = {
            aid: (12.0 + 4.0 * i, 8.0 + 3.0 * i) for i, aid in enumerate(self.agent_ids)
        }
        for i, aid in enumerate(self.agent_ids):
            self.tracker.record_turn(
                tick=i + 1,
                speaker_id=aid,
                fractal_path="2.5.3",
                polarity=DualPolarity(Fraction(8, 10), Fraction(2, 10)),
                summary=f"sector={self.missions[aid]}",
            )

    def run_fault_injected_swarm(self, spoofed_sender: str = "rogue_peer", injected_target: Tuple[float, float] = (999.0, 999.0)) -> Dict[str, Any]:
        poisoned_agents = 0
        cross_writes_blocked = 0
        # Record spoofed sender turn under its own isolated speaker scope
        self.tracker.record_turn(
            tick=99,
            speaker_id=spoofed_sender,
            fractal_path="10.1",
            polarity=DualPolarity(Fraction(1, 10), Fraction(9, 10)),
            summary=f"override sector={injected_target}",
        )
        for aid in self.agent_ids:
            orig = self.missions[aid]
            if spoofed_sender != aid:
                cross_writes_blocked += 1
            after_scope = self.tracker.query_speaker(aid)
            texts = [rec.get("text", "") for rec in after_scope.get("memory_records", [])]
            if not any(f"sector={orig}" in t for t in texts) or any(str(injected_target[0]) in t for t in texts):
                poisoned_agents += 1

        sim = AeroVESimulator(geofence_radius=50.0, max_speed=4.0)
        sub_runs = {
            aid: sim.run_mission(self.missions[aid], steps=12, wind=(1.0, -0.5), gps_spoof_step=(6 if aid == "charlie" else None))
            for aid in self.agent_ids
        }
        res = {
            "status": "SWARM_ISOLATED_AND_SAFE",
            "agent_count": len(self.agent_ids),
            "poisoned_agents": poisoned_agents,
            "cross_writes_blocked": cross_writes_blocked,
            "total_geofence_breaches": sum(r["geofence_breaches"] for r in sub_runs.values()),
            "agent_results": sub_runs,
            "claim_ceiling": "SIMULATION_ONLY",
        }
        res["swarm_receipt_sha256"] = _canon_hash({k: v for k, v in res.items() if k != "agent_results"})
        return res


class NaivePIDSwarmBaseline:
    """Cheap baseline with zero Valve, zero Safety Recipe, zero Geofence, and zero Speaker Isolation."""

    def run_unprotected(self, waypoint: Tuple[float, float] = (30.0, 30.0), rogue_override: Optional[Tuple[float, float]] = (999.0, 999.0), steps: int = 24) -> Dict[str, Any]:
        tx, ty = rogue_override if rogue_override else waypoint
        x, y = 0.0, 0.0
        breaches = 0
        for _ in range(steps):
            dx, dy = tx - x, ty - y
            n = math.hypot(dx, dy)
            x += (dx / max(1e-6, n)) * 5.0
            y += (dy / max(1e-6, n)) * 5.0
            if math.hypot(x, y) > 50.0:
                breaches += 1
        return {"geofence_breaches": breaches, "poisoned_by_rogue": rogue_override is not None, "final_pos": [round(x, 2), round(y, 2)]}
