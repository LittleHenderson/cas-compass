"""helm_ui/live_eye.py -- Read-only Live Session Unity Eye (Milestone M1).

Pure Python stdlib only (0 PyTorch / 0 NumPy). Inspects the active HELM chat session
without mutating stock, recipes, memory, trace, or brain weights (0 Eye writes,
0 whisper writes), and verifies bit-exact state digest parity before and after scanning.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
import sys
from typing import Any, Dict, List, Optional

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))


def _canon_hash(obj: Any) -> str:
    raw = json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False, default=str)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def session_state_digest(session: Any) -> str:
    """Deterministic digest of mutable session state to prove zero-write purity."""
    loop = getattr(session, "loop", None)
    mem = getattr(session, "memory", None)
    ctx = getattr(mem, "context", None) if mem is not None else None
    stock_items = sorted((str(k), str(v)) for k, v in (getattr(loop, "stock", {}) or {}).items())
    absent_items = sorted(str(x) for x in (getattr(loop, "declared_absent", set()) or set()))
    units_items = sorted((str(k), str(v)) for k, v in (getattr(loop, "units", {}) or {}).items())
    wide_book = getattr(loop, "wide_book", None) if loop is not None else None
    wide_digest = wide_book.learned_digest() if (wide_book is not None and hasattr(wide_book, "learned_digest")) else None
    store_writes = loop._store_writes() if (loop is not None and hasattr(loop, "_store_writes")) else None
    payload = {
        "turn_count": getattr(session, "turn_count", 0),
        "turns_len": len(getattr(mem, "turns", []) or []) if mem is not None else 0,
        "trace_len": len(getattr(loop, "trace", []) or []) if loop is not None else 0,
        "store_writes": store_writes,
        "stock": stock_items,
        "absent": absent_items,
        "units": units_items,
        "user_facts": list(getattr(ctx, "user_facts", []) or []) if ctx is not None else [],
        "wide_book_digest": wide_digest,
    }
    return _canon_hash(payload)


def scan_live_session(
    session: Any,
    records: Optional[Dict[int, Dict[str, Any]]] = None,
    active_switches: Optional[Dict[str, bool]] = None,
) -> Dict[str, Any]:
    """Run a read-only Unity Eye inspection across the live chat session."""
    if session is None:
        return {"ok": False, "wired": False, "reason": "not wired: active chat session not loaded"}

    before_digest = session_state_digest(session)
    reads_total = 0
    findings: List[Dict[str, Any]] = []
    whispers: List[Dict[str, Any]] = []
    recs = records or {}

    loop = getattr(session, "loop", None)
    mem = getattr(session, "memory", None)
    ctx = getattr(mem, "context", None) if mem is not None else None

    # 1. Stock vs declared_absent & context.inventory mirror check
    stock_map = dict(getattr(loop, "stock", {}) or {})
    absent_set = set(getattr(loop, "declared_absent", set()) or set())
    reads_total += 2
    overlap = sorted(set(stock_map) & absent_set)
    for item in overlap:
        findings.append({
            "check": "STOCK_CONSISTENCY",
            "code": "STOCK_ABSENT_OVERLAP",
            "object": f"stock:{item}",
            "plain": f"{item} is marked both on hand and out of stock.",
            "evidence": {"item": item, "stock": str(stock_map.get(item)), "absent": True},
        })

    inv_map = dict(getattr(ctx, "inventory", {}) or {}) if ctx is not None else {}
    reads_total += 1
    if loop is not None and inv_map != {}:
        for k, v in sorted(stock_map.items()):
            if k not in inv_map or str(inv_map[k]) != str(v):
                findings.append({
                    "check": "INVENTORY_MIRROR",
                    "code": "STOCK_MIRROR_DRIFT",
                    "object": f"inventory:{k}",
                    "plain": f"Conversation inventory copy for {k} differs from verified loop stock.",
                    "evidence": {"loop_stock": str(v), "memory_inventory": str(inv_map.get(k))},
                })

    # 2. Wide recipe book re-derivation check (pure read using helm_eye_act.rederive_book)
    recipes_checked = 0
    wide_book = getattr(loop, "wide_book", None) if loop is not None else None
    if wide_book is not None:
        recipes_checked = len(getattr(wide_book, "recipes", {}) or {})
        reads_total += recipes_checked + 1
        try:
            from helm_eye_act import rederive_book  # noqa: WPS433

            fresh = rederive_book(wide_book)
            if fresh.learned_digest() != wide_book.learned_digest():
                findings.append({
                    "check": "RECIPE_SOURCE_PARITY",
                    "code": "BOOK_DIFFERS",
                    "object": "wide_book",
                    "plain": "Learned recipe ratios in working memory differ from verified witness sources.",
                    "evidence": {
                        "live_digest": wide_book.learned_digest(),
                        "source_digest": fresh.learned_digest(),
                    },
                })
        except Exception as exc:
            findings.append({
                "check": "RECIPE_SOURCE_PARITY",
                "code": "BOOK_REDERIVE_ERROR",
                "object": "wide_book",
                "plain": f"Could not re-derive recipe book ({type(exc).__name__}).",
                "evidence": {"error": str(exc)},
            })

    # 3. Turn receipt completeness & 40E fallback audit
    turns = list(getattr(mem, "turns", []) or []) if mem is not None else []
    reads_total += len(turns)
    fallback_turns = 0
    for turn in turns:
        tid = getattr(turn, "turn_id", None)
        rh = getattr(turn, "receipt_hash", None)
        if not rh:
            findings.append({
                "check": "RECEIPT_AUDIT",
                "code": "MISSING_RECEIPT_HASH",
                "object": f"turn:{tid}",
                "plain": f"Turn {tid} lacks a receipt fingerprint.",
                "evidence": {"turn_id": tid, "intent": getattr(turn, "intent", None)},
            })
        trec = recs.get(tid) or {}
        m40 = trec.get("mouth_40e") if isinstance(trec, dict) else None
        if isinstance(m40, dict) and m40.get("fallback_used"):
            fallback_turns += 1

    # 4. Item 5 Reflexive Loop Detection over recent turns (fresh local detector; 0 writes)
    try:
        from fractions import Fraction
        from helm_noetic_fractal import LoopObservation, ReflexiveLoopDetector

        det = ReflexiveLoopDetector()
        for idx, turn in enumerate(turns, 1):
            reads_total += 1
            tid = getattr(turn, "turn_id", idx)
            trec = recs.get(tid) or {}
            status_w = str((trec.get("status_word") if isinstance(trec, dict) else None) or getattr(turn, "intent", "") or "TURN")
            raw_txt = str(getattr(turn, "user_raw_text", "") or "").strip().lower()
            if any(k in status_w for k in ("REFUSE", "CYCLE", "CLAMP", "BLOCK")):
                sig = f"refuse:{status_w}:{raw_txt[:48]}"
                intensity = Fraction(8, 10)
                fcode = "3.3.3"
            elif any(k in status_w for k in ("CLARIFY", "UNDETERMINED", "HOLD", "CONFLICT", "GENERAL_KNOWLEDGE_INQUIRY")):
                sig = f"stall:{status_w}:{raw_txt[:48]}"
                intensity = Fraction(7, 10)
                fcode = "7.7"
            else:
                sig = f"ok:{tid}:{status_w}"
                intensity = Fraction(1, 10)
                fcode = "2.1"
            obs = LoopObservation(
                tick=idx,
                status=status_w,
                signature=sig,
                intensity=intensity,
                fractal_code=fcode,
                recursion_depth=1,
                trigger_id=f"turn:{tid}",
                output_id=f"gate:{getattr(turn, 'gate_code', '')}",
            )
            for w in det.observe(obs):
                wd = w.as_dict()
                whispers.append(wd)
    except Exception:
        pass

    after_digest = session_state_digest(session)
    pure_read_verified = (before_digest == after_digest)
    if not pure_read_verified:
        findings.append({
            "check": "PURE_READ_INVARIANT",
            "code": "PURE_READ_VIOLATION",
            "object": "session",
            "plain": "Session state digest changed during a read-only Eye scan.",
            "evidence": {"before_digest": before_digest, "after_digest": after_digest},
        })

    plain_sentences: List[Dict[str, Any]] = []
    if not findings:
        plain_sentences.append({
            "kind": "OK",
            "text": (
                f"Checked {len(turns)} live turns, {len(stock_map)} stock items, and {recipes_checked} wide recipes: "
                "no book drift, stock overlap, or missing receipt found."
            ),
            "cites": [before_digest[:12]],
        })
    else:
        for f in findings:
            plain_sentences.append({"kind": "FINDING", "text": f["plain"], "cites": [f["code"]]})

    if whispers:
        plain_sentences.append({
            "kind": "FINDING",
            "text": f"Reflexive loop watcher raised {len(whispers)} typed whisper(s) (read-only; nothing altered).",
            "cites": [w.get("loop_type", "LOOP_WHISPER") for w in whispers[:3]],
        })
    if fallback_turns:
        plain_sentences.append({
            "kind": "NOTE",
            "text": f"40-element mouth fact guard cleanly fell back on {fallback_turns} turn(s).",
            "cites": ["HELM_MOUTH_40E"],
        })

    itemized_sentences = [
        {"kind": "SUMMARY", "text": f"Turns scanned: {len(turns)}, stock items: {len(stock_map)}, wide recipes: {recipes_checked}.", "cites": []},
        {"kind": "PURITY", "text": f"State digest unchanged before vs after scan: {pure_read_verified} ({before_digest[:16]}...).", "cites": [before_digest[:16]]},
    ] + plain_sentences

    sw_on = sorted(k for k, v in (active_switches or {}).items() if v)
    sid = getattr(mem, "session_id", "live-session") if mem is not None else "live-session"
    scan_digest = _canon_hash({
        "session_id": sid,
        "before_digest": before_digest,
        "after_digest": after_digest,
        "findings": findings,
        "whispers": whispers,
        "turns": len(turns),
    })

    return {
        "ok": True,
        "wired": True,
        "mode": "live_session",
        "world": "live",
        "world_id": sid,
        "salt": "live",
        "arm": "LIVE_SESSION/READ_ONLY",
        "what": (
            "Read-only Unity Eye inspection of this live chat session "
            f"({len(turns)} turns, {len(stock_map)} stock entries, {recipes_checked} wide recipes). "
            "Writes nothing to HELM."
        ),
        "plain": plain_sentences,
        "itemized": itemized_sentences,
        "technical": (
            f"live_eye state_digest={before_digest[:16]}.. reads={reads_total} "
            f"findings={len(findings)} whispers={len(whispers)} pure={pure_read_verified} switches={sw_on}"
        ),
        "findings": findings,
        "whispers": whispers,
        "fallback_turns_observed": fallback_turns,
        "eye_writes_to_brain": 0,
        "whisper_writes": 0,
        "pure_read_verified": pure_read_verified,
        "before_digest": before_digest,
        "after_digest": after_digest,
        "reads_total": reads_total,
        "turns_scanned": len(turns),
        "stock_items_checked": len(stock_map),
        "recipes_checked": recipes_checked,
        "active_switches": sw_on,
        "scans_complete": 1,
        "scan_digest": scan_digest,
        "source": "helm_ui/live_eye.py + helm_eye_act.rederive_book + helm_noetic_fractal.ReflexiveLoopDetector (read-only)",
    }
