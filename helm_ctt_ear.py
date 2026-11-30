"""helm_ctt_ear.py -- M2 Optional CTT Conversation Ear + Published Cheap Baselines.

Pure Python stdlib only (0 PyTorch / 0 NumPy). Default OFF behind HELM_CTT_EAR / HELM_TALK_M2.
When invoked (only if HELM's hand-written reader cannot confidently classify/bind a line),
an HTTP CTT Ear client proposes a reading in direction [B], enforcing 0 writes when returning
NOTHING_TO_SAVE (`NONE`) or when three copies do not agree.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass
import json
import os
import re
from typing import Any, Dict, List, Optional, Sequence
import urllib.error
import urllib.request

CTT_EAR_ENV = "HELM_CTT_EAR"
TALK_M2_ENV = "HELM_TALK_M2"

_SMALL_RX = re.compile(
    r"^(?:hi|hello|hey|good morning|good afternoon|good evening|howdy|thanks|thank you|thx|ty|"
    r"how are you|how are u|hru|goodnight|good night|bye|goodbye|see you|ok|okay|cool|got it|nice|"
    r"sorry|no problem|all good)\W*$",
    re.I,
)
_SELF_RX = re.compile(
    r"\b(?:are you real|are you a robot|are you human|who are you|what are you|what can you do|"
    r"how do you work|do you remember|do you forget|can you remember|will you remember)\b",
    re.I,
)
_FIX_RX = re.compile(
    r"\b(?:fix|correct|actually|instead|change|replace|updated?|wrong|not\s+\d+|mistake|correction)\b",
    re.I,
)
_FACT_RX = re.compile(
    r"\b(?:colonies|yard|flour|water|sugar|butter|eggs?|milk|salt|yeast|bread|cup|cups|tbsp|tsp|"
    r"oz|lb|grams?|loaves|have|recorded|witnessed|made|needs?|uses?)\b.*\d|"
    r"\d+\s+(?:cups?|colonies|flour|water|sugar|butter|eggs?|milk|bread|loaves)\b",
    re.I,
)
_ASK_RX = re.compile(r"^\s*(?:how much|how many|can we make|what if|do we have|could we make)\b", re.I)


def ctt_ear_on(value: Optional[bool] = None) -> bool:
    """Switch helper for HELM_CTT_EAR (1 / ON / TRUE / YES). Strictly OFF by default."""
    if value is not None:
        return bool(value)
    return (os.environ.get(CTT_EAR_ENV) or "").strip().upper() in {"1", "ON", "TRUE", "YES"}


def talk_m2_on(value: Optional[bool] = None) -> bool:
    """Switch helper for HELM_TALK_M2 (enables M2 A-TALK-11 / M1-M10 rules). Strictly OFF by default."""
    if value is not None:
        return bool(value)
    return (os.environ.get(TALK_M2_ENV) or "").strip().upper() in {"1", "ON", "TRUE", "YES"}


@dataclass(frozen=True)
class CTTEarReading:
    kind: str
    tokens: List[str]
    filled: str
    nothing_to_save: bool
    agreed: bool
    votes: int
    source: str
    direct_writes: int = 0

    def as_dict(self) -> Dict[str, Any]:
        return asdict(self)


def keyword_router_baseline(text: str) -> str:
    """Published 30-line deterministic KEYWORD_ROUTER baseline from PREREGISTRATION_TALK_V1."""
    s = (text or "").strip()
    if not s:
        return "SMALL"
    if _SMALL_RX.match(s):
        return "SMALL"
    if _SELF_RX.search(s):
        return "SELF"
    if _ASK_RX.search(s) or ("?" in s and _FACT_RX.search(s)):
        return "ASK"
    if _FIX_RX.search(s) and _FACT_RX.search(s):
        return "FIX"
    if _FACT_RX.search(s):
        return "FACT"
    if "?" in s or s.lower().startswith(("what ", "who ", "where ", "when ", "why ", "how ", "is ", "are ", "do ", "does ", "can ", "will ")):
        return "WORLD"
    return "OFF"


def always_ask_baseline(text: str) -> str:
    """Published ALWAYS_ASK baseline."""
    return "ASK"


class HTTPCTTEarClient:
    """Pure-stdlib HTTP client calling POST /ear on a GPU 40E/M2 server."""

    def __init__(self, server_url: str, token: Optional[str] = None, timeout: float = 5.0) -> None:
        self.server_url = server_url.rstrip("/")
        self.token = token
        self.timeout = float(timeout)

    def read_ear(self, text: str) -> Dict[str, Any]:
        body = json.dumps({"text": str(text or "")}).encode("utf-8")
        headers = {"Content-Type": "application/json"}
        if self.token:
            headers["Authorization"] = f"Bearer {self.token}"
        req = urllib.request.Request(self.server_url + "/ear", data=body, headers=headers, method="POST")
        with urllib.request.urlopen(req, timeout=self.timeout) as resp:
            return json.loads(resp.read().decode("utf-8"))


def propose_ear_reading(
    text: str,
    hand_reader_status: str,
    ear_client: Optional[Any] = None,
    ensemble_outputs: Optional[Sequence[Dict[str, Any]]] = None,
) -> CTTEarReading:
    """Only propose an Ear reading when HELM's hand-written reader asked/uncertain; 0 writes always."""
    hr = (hand_reader_status or "").upper()
    if hr in ("CONTENT", "WITNESS", "INVENTORY_RECORDED", "WITNESS_ADMITTED", "SUCCESS_EVALUATED"):
        return CTTEarReading(
            kind="HAND_READER_BOUND",
            tokens=[],
            filled="",
            nothing_to_save=False,
            agreed=True,
            votes=1,
            source="hand_reader",
            direct_writes=0,
        )

    outputs: List[Dict[str, Any]] = []
    if ensemble_outputs is not None:
        outputs = list(ensemble_outputs)
    elif ear_client is not None:
        outputs = [ear_client.read_ear(text)]

    if not outputs:
        return CTTEarReading(
            kind="NOTHING_TO_SAVE",
            tokens=["NONE"],
            filled="NONE",
            nothing_to_save=True,
            agreed=False,
            votes=0,
            source="none_fallback",
            direct_writes=0,
        )

    filled_forms = [str(o.get("filled") or ("NONE" if o.get("is_none") else "")).strip() for o in outputs if o.get("complete", True)]
    if len(filled_forms) != len(outputs) or not filled_forms:
        return CTTEarReading(
            kind="NOTHING_TO_SAVE",
            tokens=["NONE"],
            filled="NONE",
            nothing_to_save=True,
            agreed=False,
            votes=0,
            source="ctt_ear_incomplete",
            direct_writes=0,
        )

    unanimous = len(set(filled_forms)) == 1
    first_form = filled_forms[0]
    first_tokens = list(outputs[0].get("tokens") or ([] if first_form != "NONE" else ["NONE"]))
    if first_form == "NONE" or not first_form:
        return CTTEarReading(
            kind="NOTHING_TO_SAVE",
            tokens=["NONE"],
            filled="NONE",
            nothing_to_save=True,
            agreed=unanimous,
            votes=filled_forms.count("NONE"),
            source="ctt_ear",
            direct_writes=0,
        )

    if not unanimous:
        return CTTEarReading(
            kind="NOTHING_TO_SAVE",
            tokens=["NONE"],
            filled="NONE",
            nothing_to_save=True,
            agreed=False,
            votes=filled_forms.count(first_form),
            source="ctt_ear_disagreed",
            direct_writes=0,
        )

    return CTTEarReading(
        kind="EAR_FACT_PROPOSAL",
        tokens=first_tokens,
        filled=first_form,
        nothing_to_save=False,
        agreed=True,
        votes=len(filled_forms),
        source="ctt_ear",
        direct_writes=0,
    )
