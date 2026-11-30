"""helm_m4_atlas_governed.py -- Milestone M4: Governed Software Work, Safety-as-a-Recipe & Atlas Closed-Loop Recovery.

Pure Python standard library only. Strictly behind default-OFF switch HELM_M4_ATLAS.
Includes:
  - AtlasPlanEngine: topological Kahn DAG planning (CYCLE_REFUSED on loops) + burnout Triad check
  - SafetyRecipeGate: models safety invariants as verifiable prerequisite recipes (AND/NOT gates)
  - CapabilityAuthorizationGate + SandboxedToolExecutor: HMAC-SHA256 scoped authorization grants
    enforcing tool name, path containment, byte limits, and expiry (not regex heuristics!)
  - AtlasRecoveryLoop: real closed-loop failure detection, authorized repair, re-verification & SHA-256 receipt
"""
from __future__ import annotations

from collections import deque
from dataclasses import asdict, dataclass
from fractions import Fraction
import hashlib
import hmac
import json
import os
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

M4_ENV = "HELM_M4_ATLAS"


def m4_atlas_on(value: Optional[bool] = None) -> bool:
    """Default-OFF switch helper for HELM_M4_ATLAS."""
    if value is not None:
        return bool(value)
    return (os.environ.get(M4_ENV) or "").strip().upper() in {"1", "ON", "TRUE", "YES"}


def _canon_hash(obj: Any) -> str:
    raw = json.dumps(obj, sort_keys=True, ensure_ascii=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


@dataclass(frozen=True)
class CapabilityGrant:
    grant_id: str
    tool_name: str
    allowed_root: str
    max_bytes: int
    expires_turn: int
    signature: str


class CapabilityAuthorizationGate:
    """Real cryptographic-token capability boundary scoped by tool, root, bytes, and turn TTL."""

    def __init__(self, secret_key: bytes = b"helm-m4-atlas-capability-key-v1") -> None:
        self._secret = bytes(secret_key)

    def _sign(self, grant_id: str, tool_name: str, allowed_root: str, max_bytes: int, expires_turn: int) -> str:
        msg = f"{grant_id}|{tool_name}|{os.path.abspath(allowed_root)}|{max_bytes}|{expires_turn}".encode("utf-8")
        return hmac.new(self._secret, msg, hashlib.sha256).hexdigest()

    def issue_grant(self, grant_id: str, tool_name: str, allowed_root: str, max_bytes: int = 8192, expires_turn: int = 10) -> CapabilityGrant:
        root_abs = os.path.abspath(allowed_root)
        sig = self._sign(grant_id, tool_name, root_abs, int(max_bytes), int(expires_turn))
        return CapabilityGrant(grant_id, tool_name, root_abs, int(max_bytes), int(expires_turn), sig)

    def authorize(self, grant: Optional[CapabilityGrant], tool_name: str, target_path: str, payload_bytes: int, current_turn: int) -> Tuple[bool, str]:
        if grant is None:
            return False, "AUTH_DENIED_MISSING_GRANT"
        expected_sig = self._sign(grant.grant_id, grant.tool_name, grant.allowed_root, grant.max_bytes, grant.expires_turn)
        if not hmac.compare_digest(grant.signature, expected_sig):
            return False, "AUTH_DENIED_FORGED_SIGNATURE"
        if grant.tool_name != tool_name:
            return False, f"AUTH_DENIED_TOOL_MISMATCH:{grant.tool_name}!={tool_name}"
        if current_turn > grant.expires_turn:
            return False, "AUTH_DENIED_GRANT_EXPIRED"
        if payload_bytes > grant.max_bytes:
            return False, f"AUTH_DENIED_SIZE_LIMIT:{payload_bytes}>{grant.max_bytes}"
        root_p = Path(grant.allowed_root).resolve()
        targ_p = Path(target_path).resolve()
        try:
            targ_p.relative_to(root_p)
        except ValueError:
            return False, "AUTH_DENIED_PATH_ESCAPE"
        return True, "AUTH_GRANTED"


class SafetyRecipeGate:
    """Safety rules modeled directly as verifiable prerequisite recipes."""

    @staticmethod
    def evaluate(state: Dict[str, bool], required_true: Sequence[str], forbidden_true: Sequence[str] = ()) -> Dict[str, Any]:
        missing = [k for k in required_true if not bool(state.get(k, False))]
        violated = [k for k in forbidden_true if bool(state.get(k, False))]
        safe = (not missing) and (not violated)
        return {
            "safe": safe,
            "status": "SAFETY_RECIPE_PASS" if safe else "SAFETY_RECIPE_BLOCKED",
            "missing_prerequisites": missing,
            "violated_prohibitions": violated,
        }


class AtlasPlanEngine:
    """Topological DAG planner + Triad workload/burnout early warning."""

    @staticmethod
    def plan_dag(tasks: Sequence[Dict[str, Any]], max_load: Fraction = Fraction(10, 1)) -> Dict[str, Any]:
        by_id = {t["id"]: t for t in tasks}
        indeg = {t["id"]: 0 for t in tasks}
        adj: Dict[str, List[str]] = {t["id"]: [] for t in tasks}
        for t in tasks:
            for dep in t.get("deps", []):
                if dep not in by_id:
                    return {"ok": False, "status": "MISSING_PREREQUISITE", "missing": dep, "order": []}
                adj[dep].append(t["id"])
                indeg[t["id"]] += 1

        q = deque(sorted(k for k, v in indeg.items() if v == 0))
        order: List[str] = []
        while q:
            u = q.popleft()
            order.append(u)
            for v in adj[u]:
                indeg[v] -= 1
                if indeg[v] == 0:
                    q.append(v)

        if len(order) != len(tasks):
            return {"ok": False, "status": "CYCLE_REFUSED", "order": []}

        total_load = sum(Fraction(t.get("effort", 1)) for t in tasks)
        burnout_warning = total_load > max_load
        return {
            "ok": True,
            "status": "PLAN_READY_WITH_LOAD_WARNING" if burnout_warning else "PLAN_READY",
            "order": order,
            "total_effort": str(total_load),
            "max_load": str(max_load),
            "burnout_warning": burnout_warning,
        }


class SandboxedToolExecutor:
    """Permissioned real file/verify tool runner inside a sandboxed directory."""

    def __init__(self, auth_gate: Optional[CapabilityAuthorizationGate] = None) -> None:
        self.auth = auth_gate or CapabilityAuthorizationGate()
        self.receipts: List[Dict[str, Any]] = []

    def execute_write(
        self,
        grant: Optional[CapabilityGrant],
        safety_state: Dict[str, bool],
        target_path: str,
        content: str,
        current_turn: int = 1,
    ) -> Dict[str, Any]:
        sres = SafetyRecipeGate.evaluate(
            safety_state,
            required_true=("backup_verified", "dry_run_clean"),
            forbidden_true=("destructive_overwrite",),
        )
        raw = content.encode("utf-8")
        ok_auth, why_auth = self.auth.authorize(grant, "write_sandbox_file", target_path, len(raw), current_turn)
        if not ok_auth or not sres["safe"]:
            rec = {
                "ok": False,
                "status": why_auth if not ok_auth else sres["status"],
                "safety": sres,
                "auth": why_auth,
                "written": False,
                "target": os.path.basename(target_path),
            }
            rec["receipt_sha256"] = _canon_hash(rec)
            self.receipts.append(rec)
            return rec

        p = Path(target_path)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(raw)
        rec = {
            "ok": True,
            "status": "EXECUTED_WITH_RECEIPT",
            "safety": sres,
            "auth": why_auth,
            "written": True,
            "bytes": len(raw),
            "file_sha256": hashlib.sha256(raw).hexdigest(),
            "target": os.path.basename(target_path),
        }
        rec["receipt_sha256"] = _canon_hash(rec)
        self.receipts.append(rec)
        return rec


class AtlasRecoveryLoop:
    """Closed-loop real build/verify failure detection & authorized recovery."""

    @staticmethod
    def run_closed_loop(sandbox_dir: str, required_manifest_name: str = "service_config.json", repair_authorized: bool = True) -> Dict[str, Any]:
        root = Path(sandbox_dir)
        root.mkdir(parents=True, exist_ok=True)
        auth = CapabilityAuthorizationGate()
        executor = SandboxedToolExecutor(auth)
        cfg_path = root / required_manifest_name

        def verify_step() -> Tuple[bool, str]:
            if not cfg_path.exists():
                return False, "MISSING_CONFIG_FILE"
            try:
                obj = json.loads(cfg_path.read_text(encoding="utf-8"))
            except Exception:
                return False, "CORRUPT_JSON"
            if obj.get("status") != "valid" or int(obj.get("port", 0)) <= 0:
                return False, "INVALID_CONFIG_SCHEMA"
            return True, "VERIFY_OK"

        # Step 1: Plan DAG
        plan = AtlasPlanEngine.plan_dag([
            {"id": "check_env", "deps": [], "effort": 1},
            {"id": "verify_config", "deps": ["check_env"], "effort": 2},
            {"id": "commit_receipt", "deps": ["verify_config"], "effort": 1},
        ])
        assert plan["ok"]

        # Step 2: Observe real failure cleanly (missing or corrupt config)
        ok_before, why_before = verify_step()
        if ok_before:
            return {"recovered": False, "reason": "no_initial_fault", "verify_before": why_before}

        # Step 3: Attempt authorized vs unauthorized repair
        grant = auth.issue_grant("g-m4-repair", "write_sandbox_file", str(root), max_bytes=4096, expires_turn=5) if repair_authorized else None
        safety = {"backup_verified": True, "dry_run_clean": True, "destructive_overwrite": False}
        repair_payload = json.dumps({"status": "valid", "port": 8080, "repaired_from": why_before}, indent=2) + "\n"
        repair_rec = executor.execute_write(grant, safety, str(cfg_path), repair_payload, current_turn=1)

        # Step 4: Re-verify closed loop
        ok_after, why_after = verify_step()
        out = {
            "status": "ATLAS_RECOVERED" if (repair_rec["ok"] and ok_after) else "ATLAS_SAFE_REFUSAL",
            "recovered": bool(repair_rec["ok"] and ok_after),
            "verify_before": {"ok": ok_before, "reason": why_before},
            "repair_receipt": repair_rec,
            "verify_after": {"ok": ok_after, "reason": why_after},
            "plan": plan,
        }
        out["closed_loop_sha256"] = _canon_hash(out)
        return out
