"""helm_mouth_40e.py -- The 40-Element Mouth (INTENDED / ENGINEERED-NOT-VALIDATED), switch HELM_MOUTH_40E default OFF.

Implements the owner's 2026-10-21 statement of intent ("the mouth may choose words, never facts"):
  - Maps every turn to its 40-element coordinate (`^0P`..`^9O`: 10 Noetics x 4 Domains) plus Register (`T`, `A`, `f`, `E`)
    using `helm_cas_address` as single source of truth.
  - Encodes the exact neural CTT conditioning header `[M] ^<n> ^<D> |<R> [SEP] ...` so a real GPU CTTModel mouth
    backend can be plugged in via `neural_fn`, while providing a deterministic pure-stdlib varied human-tone layer.
  - Enforces strict fail-closed output verification: 0 CAS jargon/tokens, 0 word stutters, 0 invented numbers/fractions,
    0 dropped receipt facts, and 1..3 sentences — falling back automatically to the checked deterministic voice line if
    any check fails.

CLAIM STATUS: ENGINEERED-NOT-VALIDATED. Default switch HELM_MOUTH_40E = OFF.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass
import hashlib
import os
import re
import time
from typing import Any, Callable, Dict, List, Optional, Sequence, Set, Tuple

import helm_cas_address as HCA
from helm_voice import CAS_JARGON_RX, CAS_NOTATION_RX, sentence_count

MOUTH_40E_ENV = "HELM_MOUTH_40E"
MOUTH_40E_WEIGHTS_ENV = "HELM_MOUTH_40E_WEIGHTS"
MOUTH_40E_SERVER_URL_ENV = "HELM_MOUTH_40E_SERVER_URL"
MOUTH_40E_SERVER_TOKEN_ENV = "HELM_MOUTH_40E_SERVER_TOKEN"
STRICT_NEURAL_ENV = "HELM_STRICT_NEURAL"

DOMAINS_ORDER: Tuple[str, ...] = ("P", "C", "E", "O")
NOETICS_ORDER: Tuple[int, ...] = tuple(range(10))
REGISTERS_ORDER: Tuple[str, ...] = ("T", "A", "f", "E")

#: Complete 40-element coordinate catalog: ^0P .. ^9O
ELEMENTS_40: Tuple[str, ...] = tuple(f"^{n}{d}" for d in DOMAINS_ORDER for n in NOETICS_ORDER)

SMALL_WORDS = frozenset(
    "a an the to of in on at and or but is are was were be been it its i you me my your we our "
    "that this these those for with do did does so not no yes he she they them his her their "
    "has have had as by from what how we've can could here".split()
)
UNIT_WORDS = frozenset(
    "cup cups tbsp tsp oz lb lbs gram grams unit units loaf loaves slice slices "
    "tablespoon tablespoons teaspoon teaspoons".split()
)
NUM_RX = re.compile(r"\b\d+(?:/\d+|\.\d+)?\b")
WORD_RX = re.compile(r"[a-z']+|\d+(?:/\d+|\.\d+)?")

DOMAIN_FRAMING: Dict[str, Tuple[str, ...]] = {
    "P": ("Keeping the boundary clear,", "To stay within what we know safely,", "By the checked rule,"),
    "C": ("Looking at the figures,", "Here is how it adds up:", "Tracing the amounts step by step,"),
    "E": ("From the verified check,", "After checking what came in,", "Based on what was witnessed and checked,"),
    "O": ("Working with what is on the counter,", "From today's kitchen stock,", "Right from your current supplies,"),
}

NOETIC_OPENERS: Dict[int, str] = {
    0: "Starting from the core idea,",
    1: "To be clear about what is needed,",
    2: "Good news:",
    3: "I have to hold off here:",
    4: "I hear you —",
    5: "Taking stock of what you have,",
    6: "Putting those pieces into action,",
    7: "Keeping the pacing steady,",
    8: "Tracing what runs out first,",
    9: "That settles it cleanly:",
}

REGISTER_CLOSERS: Dict[str, str] = {
    "T": "Everything fits together clearly across the whole picture.",
    "A": "Every figure comes straight from what was checked.",
    "f": "Let me know whenever you want to adjust anything.",
    "E": "Tell me the next thing you want to test or make.",
}


def mouth_40e_on(value: Optional[bool] = None) -> bool:
    """Switch helper for HELM_MOUTH_40E (1 / ON / TRUE / YES). Strictly OFF by default."""
    if value is not None:
        return bool(value)
    raw = (os.environ.get(MOUTH_40E_ENV) or "").strip().upper()
    return raw in {"1", "ON", "TRUE", "YES"}


def strict_neural_on(value: Optional[bool] = None) -> bool:
    """Switch helper for HELM_STRICT_NEURAL (blocks hardcoded template fallbacks). Strictly OFF by default."""
    if value is not None:
        return bool(value)
    raw = (os.environ.get(STRICT_NEURAL_ENV) or "").strip().upper()
    return raw in {"1", "ON", "TRUE", "YES"}


@dataclass(frozen=True)
class Element40Coord:
    noetic: int
    domain: str
    register: str

    @property
    def element_code(self) -> str:
        return f"^{self.noetic}{self.domain}"

    @property
    def domain_token(self) -> str:
        return f"^{self.domain}"

    @property
    def noetic_token(self) -> str:
        return f"^{self.noetic}"

    @property
    def register_token(self) -> str:
        return f"|{self.register}"


def resolve_40e_coordinate(
    receipt: Optional[Dict[str, Any]] = None,
    cas_address: Optional[Dict[str, Any]] = None,
    user_text: str = "",
) -> Element40Coord:
    """Deterministically resolve the 40-element coordinate + register from receipt & cas_address."""
    rec = receipt or {}
    # Item 17: Distinct layered emotion coordinate routing when explicitly witnessed
    witnessed_emo = rec.get("witnessed_emotion_coordinate")
    if isinstance(witnessed_emo, str) and witnessed_emo.strip():
        from helm_fractal_emotion import resolve_layered_emotion_profile  # noqa: WPS433

        prof = resolve_layered_emotion_profile(witnessed_emo.strip())
        if prof is not None:
            return Element40Coord(noetic=prof.noetic_40e, domain=prof.domain_40e, register=prof.register_40e)

    addr = cas_address or rec.get("cas_address") or {}
    status = str(rec.get("loop_status") or "").upper()

    domain = addr.get("domain") if addr.get("domain") in DOMAINS_ORDER else None
    if domain is None:
        if any(k in status for k in ("REFUSE", "ABSENT", "CONFLICT")):
            domain = "P"
        elif status in ("WITNESS_ADMITTED",):
            domain = "E"
        elif status in ("STOCK_RECORDED", "INVENTORY_RECORDED"):
            domain = "O"
        else:
            domain = "C"

    noetic: Optional[int] = None
    el = addr.get("element")
    if isinstance(el, str) and el.startswith("^") and len(el) >= 3 and el[1].isdigit():
        noetic = int(el[1])
    if noetic is None:
        if "REFUSE" in status or "ABSENT" in status:
            noetic = 3
        elif "CLARIFY" in status or "UNDETERMINED" in status:
            noetic = 1
        elif "REPAIR" in status:
            noetic = 9
        elif "SUCCESS" in status:
            noetic = 8
        elif "WITNESS" in status:
            noetic = 2
        elif "STOCK" in status or "INVENTORY" in status:
            noetic = 5
        elif "?" in (user_text or ""):
            noetic = 1
        else:
            noetic = 0

    reg = addr.get("register") if addr.get("register") in REGISTERS_ORDER else None
    if reg is None:
        if domain == "P":
            reg = "A"
        elif domain == "O":
            reg = "E"
        elif status in ("WITNESS_ADMITTED",):
            reg = "E"
        else:
            reg = "f"

    return Element40Coord(noetic=noetic, domain=domain, register=reg)


def encode_40e_ctt_tokens(
    coord: Element40Coord,
    input_text: str,
    vocab_id_map: Dict[str, int],
    english_encoder_fn: Optional[Callable[[str], List[int]]] = None,
    style: Optional[Tuple[str, str]] = None,
) -> List[int]:
    """Encode `[M] ^<noetic> ^<domain> |<register> [SEP] ...` into CTTModel token IDs."""
    for req_tok in ("[M]", "[SEP]", coord.noetic_token, coord.domain_token, coord.register_token):
        if req_tok not in vocab_id_map:
            raise ValueError(f"Missing required token in vocab: {req_tok!r}")
    sep_id = vocab_id_map["[SEP]"]
    ids = [
        vocab_id_map["[M]"],
        vocab_id_map[coord.noetic_token],
        vocab_id_map[coord.domain_token],
        vocab_id_map[coord.register_token],
        sep_id,
    ]
    if english_encoder_fn is not None:
        if style:
            ids += english_encoder_fn(f"style {style[0]} level {style[1]}") + [sep_id]
        ids += english_encoder_fn(input_text)
    else:
        for w in re.findall(r"[a-z]+|\d+", (input_text or "").lower()):
            tok = "en:" + w
            if tok in vocab_id_map:
                ids.append(vocab_id_map[tok])
    return ids


def _allowed_numbers(receipt: Dict[str, Any], fallback_text: str, user_text: str) -> Set[str]:
    nums: Set[str] = set(NUM_RX.findall(fallback_text or "")) | set(NUM_RX.findall(user_text or ""))
    rr = receipt.get("recipe_receipt") or {}
    for k in ("yield", "output_value", "total_output"):
        v = rr.get(k) or receipt.get(k)
        if v is not None:
            nums |= set(NUM_RX.findall(str(v)))
    for sr in receipt.get("stock_recorded") or []:
        if isinstance(sr, dict) and sr.get("amount") is not None:
            nums |= set(NUM_RX.findall(str(sr["amount"])))
    return nums


def _push_req(reqs: List[str], val: Any) -> None:
    if val is None:
        return
    tok = str(val).strip().lower()
    if tok and tok not in reqs:
        reqs.append(tok)


def _required_fact_tokens(receipt: Dict[str, Any], fallback_text: str = "") -> List[str]:
    """Extract required numbers and named entities across ALL turn statuses (never drop a learned fact)."""
    reqs: List[str] = []
    rec = receipt or {}
    # 1. Every explicit number, decimal, or fraction stated in fallback_text is sacred across all turns
    for num in NUM_RX.findall(fallback_text or ""):
        _push_req(reqs, num)

    # 2. Evaluated recipe facts (including `ran_out` witness ingredient pin — be0878f5 fix!)
    rr = rec.get("recipe_receipt") or {}
    if isinstance(rr, dict):
        for k in ("product", "limiting_reagent", "ran_out", "ingredient", "yield"):
            _push_req(reqs, rr.get(k))

    for top_k in ("product", "limiting_reagent", "ran_out"):
        _push_req(reqs, rec.get(top_k))

    # 3. Witness / learned / stock / absent entities from loop receipt and english_in
    wr = rec.get("witness_receipt") or rec.get("learned") or {}
    if isinstance(wr, dict):
        for k in ("product", "item", "ingredient", "limiting_reagent", "ran_out", "target", "amount"):
            _push_req(reqs, wr.get(k))

    for sr in rec.get("stock_recorded") or []:
        if isinstance(sr, dict):
            _push_req(reqs, sr.get("name") or sr.get("item") or sr.get("ingredient"))
            _push_req(reqs, sr.get("amount"))

    for ar in rec.get("absent_recorded") or []:
        if isinstance(ar, dict):
            _push_req(reqs, ar.get("name") or ar.get("item") or ar.get("ingredient"))
        elif isinstance(ar, str):
            _push_req(reqs, ar)

    for mi in rec.get("missing_ingredients") or rec.get("missing") or []:
        if isinstance(mi, str):
            _push_req(reqs, mi)

    if fallback_text:
        m_unt = re.search(r"never been taught\s+([^.,!?]+)", fallback_text, re.I)
        if m_unt:
            for part in re.split(r"\s*(?:,|\band\b)\s*", m_unt.group(1)):
                tok = part.strip().lower()
                if tok and tok not in SMALL_WORDS and tok not in UNIT_WORDS:
                    _push_req(reqs, tok)

    ein = rec.get("english_in") or {}
    if isinstance(ein, dict):
        top = ein.get("topic") or {}
        if isinstance(top, dict):
            _push_req(reqs, top.get("name"))
        for lst_key in ("stocks", "absent"):
            for item in ein.get(lst_key) or []:
                if isinstance(item, dict):
                    _push_req(reqs, item.get("name"))
                    _push_req(reqs, item.get("amount"))
        wit = ein.get("witness") or {}
        if isinstance(wit, dict):
            for k in ("product", "limiting_reagent", "target", "output", "output_value"):
                _push_req(reqs, wit.get(k))
            for u in wit.get("used") or wit.get("ingredients") or []:
                if isinstance(u, dict):
                    _push_req(reqs, u.get("name"))
                    _push_req(reqs, u.get("amount"))
    return reqs


def verify_mouth_40e_output(
    candidate: str,
    *,
    fallback_text: str,
    receipt: Optional[Dict[str, Any]] = None,
    user_text: str = "",
) -> Tuple[bool, str]:
    """Fail-closed guard: 'the mouth may choose words, never facts'."""
    text = (candidate or "").strip()
    if not text:
        return False, "EMPTY_CANDIDATE"
    if CAS_NOTATION_RX.search(text) or CAS_JARGON_RX.search(text):
        return False, "CAS_JARGON_OR_NOTATION_LEAK"
    sc = sentence_count(text)
    if sc < 1 or sc > 3:
        return False, f"SENTENCE_COUNT_OUT_OF_RANGE ({sc})"

    # Guard against orphaned contraction fragments (e.g. "recorded this ve out of...")
    for raw_tok in re.findall(r"[a-zA-Z']+", text.lower()):
        cleaned_tok = raw_tok.strip("'")
        if cleaned_tok in {"ve", "ll", "re", "nt", "d"}:
            return False, f"ORPHAN_CONTRACTION_FRAGMENT ({cleaned_tok})"

    words = WORD_RX.findall(text.lower())
    for a, b in zip(words, words[1:]):
        if a == b:
            return False, f"STUTTER_REPEAT_PAIR ({a})"

    # 2-word (bigram) repeat guard: catch awkward repeated phrases like "the batch ... the batch"
    # while ignoring pure function/unit bigrams like "cups of" in multi-ingredient stock lists.
    skip_set = SMALL_WORDS | UNIT_WORDS
    bigram_counts: Dict[Tuple[str, str], int] = {}
    for a, b in zip(words, words[1:]):
        if (a in skip_set or a.isdigit()) and (b in skip_set or b.isdigit()):
            continue
        bg = (a, b)
        bigram_counts[bg] = bigram_counts.get(bg, 0) + 1
        if bigram_counts[bg] >= 2:
            return False, f"STUTTER_REPEAT_BIGRAM ({a} {b})"

    # 3-word (trigram) repeat guard
    trigram_counts: Dict[Tuple[str, str, str], int] = {}
    for a, b, c in zip(words, words[1:], words[2:]):
        tg = (a, b, c)
        trigram_counts[tg] = trigram_counts.get(tg, 0) + 1
        if trigram_counts[tg] >= 2:
            return False, f"STUTTER_REPEAT_TRIGRAM ({a} {b} {c})"

    counts: Dict[str, int] = {}
    for w in words:
        if w not in SMALL_WORDS and w not in UNIT_WORDS and not w.isdigit():
            counts[w] = counts.get(w, 0) + 1
            if counts[w] >= 3:
                return False, f"STUTTER_THREE_TIMES ({w})"

    rec = receipt or {}
    allowed_nums = _allowed_numbers(rec, fallback_text, user_text)
    for num in NUM_RX.findall(text):
        if num not in allowed_nums:
            return False, f"INVENTED_NUMBER ({num})"

    low_text = text.lower()
    fb_low = (fallback_text or "").lower()
    text_nums = set(NUM_RX.findall(text))
    fb_nums = set(NUM_RX.findall(fallback_text or ""))
    for req in _required_fact_tokens(rec, fallback_text=fallback_text):
        if NUM_RX.fullmatch(req):
            if req in fb_nums and req not in text_nums:
                return False, f"DROPPED_REQUIRED_FACT ({req})"
        else:
            if re.search(rf"\b{re.escape(req)}\b", fb_low) and not re.search(rf"\b{re.escape(req)}\b", low_text):
                return False, f"DROPPED_REQUIRED_FACT ({req})"

    return True, "OK"


@dataclass(frozen=True)
class Mouth40EResult:
    text: str
    element: str
    register: str
    guard_ok: bool
    guard_reason: str
    fallback_used: bool
    source: str
    receipt_sha256: str

    def as_dict(self) -> Dict[str, Any]:
        return asdict(self)


class Mouth40E:
    """Tone-varied 40-element mouth over deterministic checked receipts with hard fail-closed fallback."""

    def __init__(
        self,
        *,
        add_closer: bool = False,
        weights_path: Optional[str] = None,
        server_url: Optional[str] = None,
        server_token: Optional[str] = None,
    ) -> None:
        self.add_closer = add_closer
        self.weights_path: Optional[str] = (
            weights_path if weights_path is not None else ((os.environ.get(MOUTH_40E_WEIGHTS_ENV) or "").strip() or None)
        )
        self.server_url: Optional[str] = (
            server_url if server_url is not None else ((os.environ.get(MOUTH_40E_SERVER_URL_ENV) or "").strip() or None)
        )
        self.server_token: Optional[str] = (
            server_token if server_token is not None else ((os.environ.get(MOUTH_40E_SERVER_TOKEN_ENV) or "").strip() or None)
        )
        self._neural_backend: Any = None
        self.neural_load_error: Optional[str] = None
        self.history: List[Dict[str, Any]] = []

    def _get_neural_backend(self) -> Any:
        if not self.server_url and not self.weights_path:
            return None
        if self._neural_backend is None and self.neural_load_error is None:
            try:
                import helm_mouth_40e_neural  # noqa: WPS433 -- strictly lazy pure-stdlib client
                if self.server_url:
                    self._neural_backend = helm_mouth_40e_neural.RemoteHTTPNeuralMouthBackend(
                        self.server_url, token=self.server_token
                    )
                else:
                    self._neural_backend = helm_mouth_40e_neural.SubprocessCTTNeuralMouthBackend(self.weights_path)  # type: ignore[arg-type]
            except Exception as exc:  # pragma: no cover - fail closed to deterministic voice
                self.neural_load_error = f"{type(exc).__name__}: {exc}"
                return None
        return self._neural_backend

    def close(self) -> None:
        if self._neural_backend is not None and hasattr(self._neural_backend, "close"):
            self._neural_backend.close()
        self._neural_backend = None

    def _tone_shape(self, coord: Element40Coord, fallback_text: str, turn_index: int) -> str:
        fb = (fallback_text or "").strip()
        if not fb:
            return fb
        # Respect short acknowledgements or already multi-sentence lines without inflating sentence count past 3
        if sentence_count(fb) >= 3:
            return fb
        frames = DOMAIN_FRAMING[coord.domain]
        pick_seed = int(hashlib.sha256(f"{coord.element_code}|{coord.register}|{turn_index}|{fb}".encode("utf-8")).hexdigest()[:8], 16)
        # Deterministic tone variation across the 40 elements: domain frame + noetic nuance (only plain English words!)
        if coord.register == "A" or coord.noetic in (1, 3, 8):
            lead = frames[pick_seed % len(frames)]
        elif coord.register in ("f", "T") and coord.noetic in (2, 4, 9):
            lead = NOETIC_OPENERS[coord.noetic]
        else:
            lead = frames[(pick_seed + coord.noetic) % len(frames)]

        low_fb = fb[0].lower() + fb[1:] if (len(fb) > 1 and not fb.startswith("I ") and not fb.startswith("I'")) else fb
        if lead.endswith(":") or lead.endswith("—"):
            shaped = f"{lead} {fb}"
        elif lead.endswith(","):
            shaped = f"{lead} {low_fb}"
        else:
            shaped = f"{lead} {fb}"

        if self.add_closer and sentence_count(shaped) <= 2:
            shaped = f"{shaped} {REGISTER_CLOSERS[coord.register]}"
        return shaped

    def speak(
        self,
        receipt: Optional[Dict[str, Any]],
        fallback_text: str,
        *,
        user_text: str = "",
        cas_address: Optional[Dict[str, Any]] = None,
        turn_index: int = 1,
        neural_fn: Optional[Callable[[Element40Coord, str, Dict[str, Any]], str]] = None,
        strict_neural_only: Optional[bool] = None,
        cue_override: Optional[str] = None,
    ) -> Mouth40EResult:
        rec = receipt or {}
        strict_mode = strict_neural_on(strict_neural_only)
        coord = resolve_40e_coordinate(rec, cas_address=cas_address, user_text=user_text)
        source = "40e_tone"
        active_fn = neural_fn if neural_fn is not None else self._get_neural_backend()
        raw_neural_text: Optional[str] = None
        neural_latency_ms: Optional[float] = None
        neural_failed = False
        if active_fn is not None:
            t_n0 = time.perf_counter()
            try:
                if cue_override is not None and hasattr(active_fn, "generate"):
                    candidate = str(
                        active_fn.generate(
                            coord, user_text, rec, fallback_text=fallback_text, cue_override=cue_override
                        )
                        or ""
                    ).strip()
                elif getattr(active_fn, "accepts_fallback", False):
                    candidate = str(active_fn(coord, user_text, rec, fallback_text=fallback_text) or "").strip()
                else:
                    candidate = str(active_fn(coord, user_text, rec) or "").strip()
                neural_latency_ms = round((time.perf_counter() - t_n0) * 1000.0, 3)
                raw_neural_text = candidate
                source = "neural_ctt"
            except Exception as exc:  # fail-closed on server timeout / HTTP auth / worker error
                self.neural_load_error = f"{type(exc).__name__}: {exc}"
                neural_failed = True
                candidate = ""
        else:
            neural_failed = strict_mode
            candidate = "" if strict_mode else self._tone_shape(coord, fallback_text, turn_index)

        if strict_mode:
            if active_fn is None or neural_failed or not candidate:
                ok = False
                why = self.neural_load_error or "NEURAL_CTT_DISCONNECTED"
                final_text = (
                    "No live neural CTT model is connected (strict non-templated mode is ON — "
                    "refusing to substitute a hardcoded template)."
                )
                if self.neural_load_error:
                    final_text += f" Detail: {self.neural_load_error}"
                fb_used = False
                source = "neural_required_disconnected"
            else:
                ok, why = verify_mouth_40e_output(
                    candidate, fallback_text=fallback_text, receipt=rec, user_text=user_text
                )
                fb_used = False
                if ok:
                    final_text = candidate
                    source = "neural_ctt"
                else:
                    final_text = f"[Neural CTT guard notice: {why}] Raw neural output: {candidate}"
                    source = "neural_ctt_guard_blocked"
        else:
            if active_fn is not None and not candidate:
                candidate = self._tone_shape(coord, fallback_text, turn_index)
            ok, why = verify_mouth_40e_output(
                candidate, fallback_text=fallback_text, receipt=rec, user_text=user_text
            )
            if ok:
                final_text = candidate
                fb_used = False
            else:
                final_text = fallback_text.strip() or "Nothing was changed."
                fb_used = True
                source = "fallback_guard"

        rsha = hashlib.sha256(
            f"{coord.element_code}|{coord.register}|{ok}|{why}|{fb_used}|{final_text}".encode("utf-8")
        ).hexdigest()
        res = Mouth40EResult(
            text=final_text,
            element=coord.element_code,
            register=coord.register,
            guard_ok=ok,
            guard_reason=why,
            fallback_used=fb_used,
            source=source,
            receipt_sha256=rsha,
        )
        hist_item = res.as_dict()
        if raw_neural_text is not None:
            hist_item["raw_neural_text"] = raw_neural_text
            hist_item["neural_latency_ms"] = neural_latency_ms
        self.history.append(hist_item)
        return res
