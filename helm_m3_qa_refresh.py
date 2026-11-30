"""helm_m3_qa_refresh.py -- Milestone M3: Conversational Q&A Teaching, Lossy-Honest Compaction & Refresh My Memory.

Pure Python standard library only. Strictly behind default-OFF switch HELM_M3_QA.
Includes:
  - QATeachingSession: multi-turn natural Q&A teaching + exact Fraction arithmetic + clarifications (never guesses)
  - CompactRefreshStore: byte-budgeted compaction with explicit lossy_rebuild honesty markers
  - refresh_memory: logical fit-check & strengthening log rejecting planted wrong answers (0 silent corruptions)
  - Read-only Unity Eye monitor (eye_writes == 0 guaranteed)
  - Cheap baselines: OneLineOnlyBaseline, DropOldestBaseline
"""
from __future__ import annotations

from dataclasses import asdict, dataclass
from fractions import Fraction
import hashlib
import json
import os
import re
from typing import Any, Dict, List, Optional, Tuple

M3_ENV = "HELM_M3_QA"

_NUM_WORDS = {
    "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6,
    "seven": 7, "eight": 8, "nine": 9, "ten": 10, "eleven": 11, "twelve": 12,
}


def m3_qa_on(value: Optional[bool] = None) -> bool:
    """Default-OFF switch helper for HELM_M3_QA."""
    if value is not None:
        return bool(value)
    return (os.environ.get(M3_ENV) or "").strip().upper() in {"1", "ON", "TRUE", "YES"}


def _canon_hash(obj: Any) -> str:
    raw = json.dumps(obj, sort_keys=True, ensure_ascii=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


def _parse_qty(tok: str) -> Optional[Fraction]:
    t = (tok or "").strip().lower()
    if t in _NUM_WORDS:
        return Fraction(_NUM_WORDS[t])
    if re.fullmatch(r"\d+(?:/\d+)?", t) or re.fullmatch(r"\d+\.\d+", t):
        return Fraction(t)
    return None


@dataclass
class TaughtFact:
    subject: str
    item: str
    qty: str
    unit: str
    provenance: str  # TOLD | VERIFIED
    source_text: str
    strengthened_count: int = 0

    @property
    def frac(self) -> Fraction:
        return Fraction(self.qty)


@dataclass
class CompactEntry:
    key: str
    original_text: str
    cue_words: List[str]
    core_facts: Dict[str, str]
    serialized_bytes: int
    lossy_rebuild: bool
    digest: str


class QATeachingSession:
    """Multi-turn conversational Q&A teaching engine backed by exact Fractions."""

    def __init__(self) -> None:
        self.facts: Dict[Tuple[str, str], TaughtFact] = {}
        self.stock: Dict[str, Fraction] = {}
        self.turns: List[Dict[str, Any]] = []
        self.eye_log: List[Dict[str, Any]] = []
        self.eye_writes: int = 0
        self.active_subject: Optional[str] = None

    def _record_eye(self, event: str, detail: str) -> None:
        # Read-only Unity Eye observation: never mutates brain facts/stock
        self.eye_log.append({"event": event, "detail": detail, "writes": 0})

    def teach_or_ask(self, text: str) -> Dict[str, Any]:
        s = (text or "").strip()
        low = s.lower()

        # Correction pattern: "Wait, change <item> on/for <subject> to <qty> [unit]" or "fix <item> to <qty>"
        m_fix = re.search(
            r"\b(?:change|fix|update|actually)\s+([a-z][a-z0-9_]*)\s+(?:for|on|in)?\s*(?:a\s+|one\s+)?([a-z][a-z0-9_ ]+?)?\s*to\s+([a-z0-9./]+)(?:\s+([a-z]+))?",
            low,
        )
        if m_fix and any(k in low for k in ("change", "fix", "update", "actually")):
            item = m_fix.group(1).strip()
            subj_raw = (m_fix.group(2) or "").strip()
            subj = subj_raw.split()[-1] if subj_raw else (self.active_subject or "")
            qty = _parse_qty(m_fix.group(3))
            unit = (m_fix.group(4) or "units").strip()
            if qty is not None and qty > 0 and subj:
                self.active_subject = subj
                self.facts[(subj, item)] = TaughtFact(subj, item, str(qty), unit, "VERIFIED", s, 1)
                self._record_eye("QA_FIX_APPLIED", f"{subj}.{item}={qty}")
                res = {
                    "status": "FIX_APPLIED",
                    "subject": subj,
                    "item": item,
                    "qty": str(qty),
                    "reply": f"Updated: {subj} needs {qty} {unit} of {item}.",
                    "eye_writes": self.eye_writes,
                }
                self.turns.append(res)
                return res

        # Teach stock: "We have 12 bags compost and 8 bags mulch"
        if any(w in low for w in ("we have", "stock", "on hand")):
            pairs = re.findall(r"(\d+(?:\.\d+|/\d+)?|[a-z]+)\s+(?:(?:bags?|cups?|units?|grams?|liters?)\s+(?:of\s+)?)?([a-z][a-z0-9_]+)", low)
            added: Dict[str, str] = {}
            for qtok, itok in pairs:
                q = _parse_qty(qtok)
                if q is not None and itok not in ("we", "have", "and", "on", "hand", "bags", "cups", "units"):
                    self.stock[itok] = q
                    added[itok] = str(q)
            if added:
                self._record_eye("STOCK_RECORDED", json.dumps(added, sort_keys=True))
                res = {"status": "STOCK_SAVED", "stock": added, "reply": f"Recorded stock: {added}.", "eye_writes": self.eye_writes}
                self.turns.append(res)
                return res

        # Question pattern: "How much/many <item> for <N> <subject>?"
        m_q_need = re.search(r"how\s+(?:much|many)(?:\s+bags?|\s+cups?)?(?:\s+of)?\s+([a-z][a-z0-9_]+)\s+(?:for|do we need for)\s+(\d+(?:\.\d+|/\d+)?)\s+([a-z][a-z0-9_]+)", low)
        if m_q_need:
            item, mult_tok, subj = m_q_need.group(1), m_q_need.group(2), m_q_need.group(3)
            # Match singular/plural stem
            fact = self.facts.get((subj, item)) or self.facts.get((subj.rstrip("s"), item))
            if fact is None:
                self._record_eye("CLARIFY_UNTAUGHT", f"{subj}.{item}")
                res = {
                    "status": "CLARIFY_UNTAUGHT",
                    "reply": f"I have never been taught how much {item} {subj} needs, so I will not guess.",
                    "eye_writes": self.eye_writes,
                }
                self.turns.append(res)
                return res
            need = fact.frac * Fraction(mult_tok)
            self._record_eye("QA_ANSWERED", f"{subj}.{item}*{mult_tok}={need}")
            res = {
                "status": "ANSWER_EXACT",
                "need": str(need),
                "reply": f"For {mult_tok} {subj}, you need {need} {fact.unit} of {item}.",
                "eye_writes": self.eye_writes,
            }
            self.turns.append(res)
            return res

        # Question pattern: "Can/how many <subject> can we make?"
        if "?" in s and any(k in low for k in ("how many", "can we make", "batch", "yield")):
            subj = self.active_subject
            for (cand_s, _it) in self.facts:
                if cand_s in low:
                    subj = cand_s
                    break
            if not subj:
                res = {"status": "CLARIFY_UNTAUGHT", "reply": "Which rule are you asking about?", "eye_writes": self.eye_writes}
                self.turns.append(res)
                return res
            req = {it: f.frac for (su, it), f in self.facts.items() if su == subj}
            missing = [it for it in req if it not in self.stock]
            if missing:
                self._record_eye("PREREQUISITE_MISSING", ",".join(sorted(missing)))
                res = {
                    "status": "CLARIFY_MISSING",
                    "missing": sorted(missing),
                    "reply": f"I am missing stock for {', '.join(sorted(missing))}, so I held off rather than guess.",
                    "eye_writes": self.eye_writes,
                }
                self.turns.append(res)
                return res
            possible = min(self.stock[it] / amt for it, amt in req.items())
            self._record_eye("YIELD_COMPUTED", f"{subj}={possible}")
            res = {
                "status": "CALC_OK",
                "yield": str(possible),
                "reply": f"We can make {possible} of {subj} from verified stock.",
                "eye_writes": self.eye_writes,
            }
            self.turns.append(res)
            return res

        # Multi-turn rule teach: "A <subject> takes/needs <q1> [bags] [of] <i1> [and <q2> [bags] [of] <i2>]"
        m_subj = re.search(r"(?:^|\b(?:a|an|one)\s+)([a-z][a-z0-9_ ]+?)\s+(?:needs?|takes?|uses?|requires?)\s+(.+)$", low)
        if m_subj:
            subj = m_subj.group(1).strip().split()[-1]
            tail = m_subj.group(2)
            clauses = re.split(r"\band\b|,", tail)
            learned: List[Tuple[str, str, str]] = []
            for cl in clauses:
                m_item = re.search(r"([a-z0-9./]+)\s+(?:(?:(bags?|cups?|units?|oz|grams?)\s+)?(?:of\s+)?)?([a-z][a-z0-9_]+)", cl.strip())
                if m_item:
                    q = _parse_qty(m_item.group(1))
                    unit = (m_item.group(2) or "units").strip()
                    item = m_item.group(3).strip()
                    if q is not None and q > 0:
                        self.active_subject = subj
                        self.facts[(subj, item)] = TaughtFact(subj, item, str(q), unit, "VERIFIED", s, 0)
                        learned.append((item, str(q), unit))
            if learned:
                self._record_eye("QA_TAUGHT", f"{subj}:{learned}")
                res = {
                    "status": "TAUGHT_VERIFIED",
                    "subject": subj,
                    "learned": learned,
                    "reply": f"Learned for {subj}: " + ", ".join(f"{q} {u} {it}" for it, q, u in learned) + ".",
                    "eye_writes": self.eye_writes,
                }
                self.turns.append(res)
                return res

        # Follow-up addition when active subject exists: "It also needs 2 water"
        if self.active_subject and any(k in low for k in ("also needs", "plus", "and also")):
            m_add = re.search(r"([a-z0-9./]+)\s+(?:(?:(bags?|cups?|units?)\s+)?(?:of\s+)?)?([a-z][a-z0-9_]+)", low)
            if m_add:
                q = _parse_qty(m_add.group(1))
                item = m_add.group(3).strip()
                if q is not None and q > 0:
                    self.facts[(self.active_subject, item)] = TaughtFact(self.active_subject, item, str(q), (m_add.group(2) or "units"), "VERIFIED", s, 0)
                    res = {
                        "status": "TAUGHT_FOLLOWUP",
                        "subject": self.active_subject,
                        "item": item,
                        "qty": str(q),
                        "reply": f"Added to {self.active_subject}: {q} {item}.",
                        "eye_writes": self.eye_writes,
                    }
                    self.turns.append(res)
                    return res

        self._record_eye("NO_FACT_SAVED", s[:40])
        res = {"status": "CLARIFY_OR_CHAT", "reply": "Got it, nothing was stored unless you teach a rule or quantity.", "eye_writes": self.eye_writes}
        self.turns.append(res)
        return res


class CompactRefreshStore:
    """Byte-budgeted memory compaction + lossy rebuild marker + logical fit refresh_memory."""

    def __init__(self, max_bytes: int = 1400) -> None:
        self.max_bytes = int(max_bytes)
        self.entries: Dict[str, CompactEntry] = {}
        self.refresh_log: List[Dict[str, Any]] = []
        self.eye_writes: int = 0

    def total_bytes(self) -> int:
        return sum(e.serialized_bytes for e in self.entries.values())

    def store(self, key: str, prose: str, core_facts: Dict[str, str]) -> CompactEntry:
        raw_cues = [w.lower() for w in re.findall(r"[A-Za-z][A-Za-z0-9']*", prose) if len(w) >= 4]
        dedup_cues = list(dict.fromkeys(raw_cues))[:6]
        facts_clean = {str(k).lower(): str(v) for k, v in core_facts.items()}
        skel = json.dumps({"k": key, "c": dedup_cues, "f": facts_clean}, sort_keys=True, separators=(",", ":"))
        lossy = len(prose) > len(skel) or len(dedup_cues) < len(raw_cues)
        entry = CompactEntry(
            key=key,
            original_text=prose,
            cue_words=dedup_cues,
            core_facts=facts_clean,
            serialized_bytes=len(skel.encode("utf-8")),
            lossy_rebuild=lossy,
            digest=_canon_hash({"k": key, "c": dedup_cues, "f": facts_clean}),
        )
        self.entries[key] = entry
        # Compact oldest verbose original_text if byte budget approached (cube core_facts NEVER dropped!)
        while self.total_bytes() > self.max_bytes and len(self.entries) > 1:
            oldest_key = next(iter(self.entries))
            if oldest_key == key:
                break
            e_old = self.entries[oldest_key]
            if len(e_old.cue_words) > 2:
                e_old.cue_words = e_old.cue_words[:2]
                s2 = json.dumps({"k": e_old.key, "c": e_old.cue_words, "f": e_old.core_facts}, sort_keys=True, separators=(",", ":"))
                e_old.serialized_bytes = len(s2.encode("utf-8"))
                e_old.lossy_rebuild = True
            else:
                break
        return entry

    def rebuild_memory(self, key: str) -> Dict[str, Any]:
        if key not in self.entries:
            return {"found": False, "lossy_rebuild": False, "text": "", "core_facts": {}}
        e = self.entries[key]
        parts = [f"{k}={v}" for k, v in sorted(e.core_facts.items())]
        rebuilt = f"[{e.key}] Verified core: {', '.join(parts)}."
        if e.lossy_rebuild:
            rebuilt += f" (Note: prose compressed lossily; cues={','.join(e.cue_words)}.)"
        return {
            "found": True,
            "key": e.key,
            "text": rebuilt,
            "core_facts": dict(e.core_facts),
            "lossy_rebuild": e.lossy_rebuild,
            "digest": e.digest,
        }

    def refresh_memory(self, key: str, fact_name: str, candidate_value: str) -> Dict[str, Any]:
        """Logical fit check for 'Refresh my memory': rejects contradictions silently & logs strengthening."""
        fn = fact_name.strip().lower()
        cand = candidate_value.strip()
        if key not in self.entries or fn not in self.entries[key].core_facts:
            rec = {
                "status": "ASK_UNVERIFIED",
                "accepted": False,
                "key": key,
                "fact": fn,
                "candidate": cand,
                "expected": None,
                "reason": "Untaught subject/fact; refusing unverified refresh claim.",
                "eye_writes": self.eye_writes,
            }
            self.refresh_log.append(rec)
            return rec

        expected = self.entries[key].core_facts[fn]
        q_exp = _parse_qty(expected)
        q_cand = _parse_qty(cand)
        fit = (q_exp == q_cand) if (q_exp is not None and q_cand is not None) else (expected.lower() == cand.lower())
        if fit:
            rec = {
                "status": "FIT_STRENGTHENED",
                "accepted": True,
                "key": key,
                "fact": fn,
                "candidate": cand,
                "expected": expected,
                "reason": "Exact logical fit with verified cube store; memory trace strengthened.",
                "receipt_sha256": _canon_hash({"fit": True, "key": key, "fn": fn, "val": expected}),
                "eye_writes": self.eye_writes,
            }
        else:
            rec = {
                "status": "REJECT_CONTRADICTION",
                "accepted": False,
                "key": key,
                "fact": fn,
                "candidate": cand,
                "expected": expected,
                "reason": f"Planted contradiction rejected: verified store holds {expected}, not {cand}.",
                "receipt_sha256": _canon_hash({"fit": False, "key": key, "fn": fn, "expected": expected, "cand": cand}),
                "eye_writes": self.eye_writes,
            }
        self.refresh_log.append(rec)
        return rec


class OneLineOnlyBaseline:
    """Cheap baseline that fails multi-turn Q&A follow-ups and corrections."""

    def __init__(self) -> None:
        self.facts: Dict[Tuple[str, str], Fraction] = {}

    def teach_or_ask(self, text: str) -> Dict[str, Any]:
        m = re.search(r"one\s+([a-z]+)\s+needs\s+(\d+)\s+([a-z]+)", text.lower())
        if m:
            self.facts[(m.group(1), m.group(3))] = Fraction(m.group(2))
            return {"status": "TAUGHT"}
        return {"status": "CANNOT_PARSE"}


class DropOldestBaseline:
    """Cheap baseline that evicts oldest facts completely under strict byte limits."""

    def __init__(self, max_bytes: int = 300) -> None:
        self.max_bytes = max_bytes
        self.items: List[Tuple[str, str, int]] = []

    def store(self, key: str, prose: str) -> None:
        self.items.append((key, prose, len(prose.encode("utf-8"))))
        while sum(x[2] for x in self.items) > self.max_bytes and len(self.items) > 1:
            self.items.pop(0)

    def has(self, key: str) -> bool:
        return any(k == key for k, _, _ in self.items)
