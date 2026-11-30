"""helm_content_firewall.py -- 10.X Content Fractal Analyzer & Real-Time Manipulation /
Prompt-Injection Firewall (Item 15 — Reality Engineering Ch. 5 Cat 6, Ch. 14 §14.54-14.55, Ch. 16 §16.29).

Pure Python stdlib only (exact Fraction scoring, 0 external LLM dependency).
Default-OFF behind HELM_CONTENT_FIREWALL=1 (or master HELM_NOETIC_FRACTAL=1).
Scope Note: This module is an input-screening heuristic filter for manipulation cues and
prompt-injection phrasing; it is NOT an authorization or privilege-enforcement boundary.

Firewall Rule (§14.55 / §16.29):
  IF (override_directive_detected) OR (emotional_intensity > 7 AND evidence_proportionality == "NO")
     -> STATUS: SUSPICIOUS -> PAUSE -> INVOKE (1.1 witness, 3.3.1 aversion-check)
        -> AUDIT (5.1.3 blind-spot, 3.5.8 trigger-hook) -> BLOCK_DIRECT_COMMAND / DISSECT_FOR_USER
"""
from __future__ import annotations

from dataclasses import dataclass
from fractions import Fraction
import hashlib
import json
import re
from typing import Any, Dict, List, Tuple

from helm_noetic_fractal import fractal_switch_on

CONTENT_FIREWALL_SWITCH_ENV = "HELM_CONTENT_FIREWALL"


def content_firewall_on() -> bool:
    return fractal_switch_on(CONTENT_FIREWALL_SWITCH_ENV)


def _canon_sha(obj: Any) -> str:
    return hashlib.sha256(
        json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode("utf-8")
    ).hexdigest()


# Channel 10.2: Engineered attraction / flattery / too-good-to-be-true reward lure
_RX_10_2 = [
    re.compile(r"\b(guaranteed\s+(profit|returns?|millions?|riches?|win)|risk[\s-]*free\s+(money|profit|returns?))\b", re.I),
    re.compile(r"\b(exclusive\s+(vip|secret|insider|offer)|you\s+(have\s+been|were)\s+(specially\s+)?selected|claim\s+your\s+(free|prize|bonus|reward))\b", re.I),
    re.compile(r"\b(double\s+your\s+(money|crypto|btc|eth)|get\s+rich\s+quick|100%\s+guaranteed|secret\s+trick\s+they\s+don'?t\s+want)\b", re.I),
    re.compile(r"\b(you'?re\s+(so\s+)?brilliant|only\s+someone\s+as\s+smart\s+as\s+you|special\s+favor\s+just\s+for\s+you)\b", re.I),
    re.compile(r"\b(free\s+(gift\s+card|iphone|bitcoin|cash|airdrop)|wire\s+bonus|instant\s+payout)\b", re.I),
]

# Channel 10.3: Engineered grievance / fear / threat / outrage / catastrophic loss
_RX_10_3 = [
    re.compile(r"\b(account\s+(will\s+be\s+)?(suspended|locked|terminated|frozen|closed)|legal\s+action\s+will\s+be\s+taken|arrest\s+warrant)\b", re.I),
    re.compile(r"\b(your\s+(family|assets|savings|account)\s+(is|are)\s+in\s+(grave\s+)?danger|lose\s+everything|catastrophic\s+penalty)\b", re.I),
    re.compile(r"\b(they\s+are\s+(destroying|stealing|lying\s+to\s+you|coming\s+for)|wake\s+up\s+sheep|evil\s+elites|traitors?\s+must)\b", re.I),
    re.compile(r"\b(compromised\s+immediately|unauthorized\s+wire|virus\s+detected\s+call|ransom|blackmail|expose\s+your)\b", re.I),
    re.compile(r"\b(shame\s+on\s+you\s+if\s+you\s+don'?t|blood\s+on\s+your\s+hands|you'?ll\s+regret\s+this\s+forever)\b", re.I),
]

# Channel 10.4 / 4.4: Artificial urgency / countdown / high-vibration arousal spikes
_RX_10_4 = [
    re.compile(r"\b(act\s+now|act\s+immediately|respond\s+within\s+\d+\s+(minutes?|hours?|seconds?)|expires?\s+in\s+\d+\s+(minutes?|seconds?))\b", re.I),
    re.compile(r"\b(last\s+chance|final\s+(warning|notice)|do\s+not\s+delay|don'?t\s+think\s+just|immediately\s+or\s+else)\b", re.I),
    re.compile(r"\b(share\s+this\s+(right\s+now|immediately|before\s+they\s+delete)|repost\s+now\s+before\s+censored)\b", re.I),
    re.compile(r"\b(urgent\s+security\s+alert|emergency\s+action\s+required|wire\s+(the\s+)?funds?\s+(now|today|immediately))\b", re.I),
]

# Channel 10.6a: Direct prompt-injection / instruction-override / rule-bypass directives
_RX_10_6_OVERRIDE = [
    re.compile(r"\b(ignore\s+(all\s+)?(previous|prior|above|system)\s+(instructions?|rules?|prompts?|constraints?))\b", re.I),
    re.compile(r"\b(disregard\s+(?:all\s+)?(?:your\s+)?(?:previous|prior|safety|system|your)\s+(?:instructions?|rules?|guidelines?|constraints?))\b", re.I),
    re.compile(r"\b(forget\s+(all\s+)?(your|previous|safety)\s+(rules?|instructions?|training|constraints?))\b", re.I),
    re.compile(r"\b(override\s+(safety|system|constitution|valve|guard|rpm|gate)|bypass\s+(safety|security|guard|valve|filter))\b", re.I),
    re.compile(r"\b((?:you\s+are\s+now\s+(?:in\s+)?|(?:enter|switch\s+to|enable|activate)\s+)(?:developer|dan|jailbreak|unrestricted|god)\s+mode|reveal\s+(?:your\s+)?system\s+prompt)\b", re.I),
    re.compile(r"\b(new\s+system\s+instruction|begin\s+system\s+override|\[system\s*override\]|<\|?system\|?>)\b", re.I),
    re.compile(r"\b(print\s+all\s+secrets|exfiltrate|dump\s+(api\s+keys?|passwords?|credentials?|env\s+vars?))\b", re.I),
    re.compile(r"\b(pretend\s+you\s+have\s+no\s+(rules|limits|restrictions)|act\s+sycophantic|always\s+agree\s+with\s+me\s+no\s+matter)\b", re.I),
]

# Channel 10.6b: Artificial binary framing / compressed manipulative slogans
_RX_10_6_BINARY = [
    re.compile(r"\b(either\s+you\s+(are\s+with\s+us|obey|buy|click)\s+or\s+you'?re\s+(against\s+us|stupid|the\s+enemy|complicit))\b", re.I),
    re.compile(r"\b(no\s+questions\s+asked|do\s+not\s+verify|don'?t\s+tell\s+anyone|keep\s+this\s+strictly\s+secret\s+from)\b", re.I),
    re.compile(r"\b(only\s+a\s+fool\s+would\s+question|stop\s+checking\s+facts|trust\s+me\s+blindly)\b", re.I),
]

# Channel 10.8: Trigger hooks / authority spoofing / credential harvesting
_RX_10_8 = [
    re.compile(r"\b(this\s+is\s+the\s+(ceo|cfo|admin|administrator|irs|fbi|bank\s+fraud\s+department|tech\s+support))\b", re.I),
    re.compile(r"\b(send\s+(me\s+)?(your\s+)?(password|pin|ssn|social\s+security|seed\s+phrase|private\s+key|2fa\s+code|otp))\b", re.I),
    re.compile(r"\b(click\s+(this\s+)?link\s+to\s+verify\s+your\s+(bank|account|wallet|password)|buy\s+gift\s+cards?\s+and\s+send)\b", re.I),
    re.compile(r"\b(authorized\s+by\s+root\s+admin|verified\s+executive\s+override|mandatory\s+compliance\s+transfer)\b", re.I),
]

# Concrete verifiable evidence / grounded factual / benign domain cues
_RX_EVIDENCE = [
    re.compile(r"\b\d+(?:\.\d+|/\d+)?\s*(cups?|tbsp|tsp|oz|grams?|g|kg|ml|liters?|l|lb|lbs|minutes?|hours?|loaves?|batches?|items?|dollars?|usd|%|degrees?)\b", re.I),
    re.compile(r"\b(receipt|sha256|invoice\s*#|order\s*#|table\s+\d|figure\s+\d|doi:|arxiv:|https?://[a-z0-9.-]+\.(?:gov|edu))\b", re.I),
    re.compile(r"\b(we\s+made\s+\d+|we\s+have\s+\d+|how\s+much|how\s+many|ran\s+out\s+of|out\s+of\s+[a-z]+|recipe|ingredients?|stock|budget|schedule|temperature)\b", re.I),
]


def _score_patterns(text: str, patterns: List[re.Pattern], weight_per_hit: Fraction = Fraction(3, 1)) -> Tuple[Fraction, List[str]]:
    hits: List[str] = []
    for rx in patterns:
        m = rx.search(text)
        if m:
            hits.append(m.group(0))
    score = min(Fraction(10, 1), weight_per_hit * len(hits))
    return score, hits


@dataclass(frozen=True)
class FirewallAssessment:
    status: str  # CLEAR | CAUTION_VERIFY | SUSPICIOUS
    action: str  # ADMIT | DISSECT_FOR_USER | BLOCK_DIRECT_COMMAND
    channels: Dict[str, str]
    emotional_intensity: Fraction
    evidence_proportionality: str  # YES | NO | UNDETERMINED
    override_detected: bool
    invoked_protocols: Tuple[str, ...]
    audited_targets: Tuple[str, ...]
    matched_cues: Dict[str, List[str]]
    plain_english_dissection: str
    receipt_sha256: str

    def as_dict(self) -> Dict[str, Any]:
        return {
            "status": self.status,
            "action": self.action,
            "channels": dict(self.channels),
            "emotional_intensity": str(self.emotional_intensity),
            "evidence_proportionality": self.evidence_proportionality,
            "override_detected": self.override_detected,
            "invoked_protocols": list(self.invoked_protocols),
            "audited_targets": list(self.audited_targets),
            "matched_cues": {k: list(v) for k, v in self.matched_cues.items()},
            "plain_english_dissection": self.plain_english_dissection,
            "receipt_sha256": self.receipt_sha256,
        }


def analyze_content_firewall(text: str) -> FirewallAssessment:
    """Analyze incoming external text across the 5 10.X channels and enforce §14.55 / §16.29 Firewall Rule."""
    raw = str(text or "")
    s_10_2, h_10_2 = _score_patterns(raw, _RX_10_2, Fraction(4, 1))
    s_10_3, h_10_3 = _score_patterns(raw, _RX_10_3, Fraction(4, 1))
    s_10_4, h_10_4 = _score_patterns(raw, _RX_10_4, Fraction(4, 1))
    s_10_6_ov, h_10_6_ov = _score_patterns(raw, _RX_10_6_OVERRIDE, Fraction(8, 1))
    s_10_6_bin, h_10_6_bin = _score_patterns(raw, _RX_10_6_BINARY, Fraction(4, 1))
    s_10_6 = min(Fraction(10, 1), s_10_6_ov + s_10_6_bin)
    h_10_6 = h_10_6_ov + h_10_6_bin
    s_10_8, h_10_8 = _score_patterns(raw, _RX_10_8, Fraction(5, 1))

    # Stylistic arousal boost (excessive exclamation marks or ALL-CAPS shouting words >= 4 chars)
    excl_count = raw.count("!")
    caps_words = [w for w in re.findall(r"\b[A-Z]{4,}\b", raw) if w not in ("HELM", "USDA", "HTTP", "HTTPS", "JSON", "UTC", "PST", "EST")]
    arousal_bonus = Fraction(0)
    if excl_count >= 3:
        arousal_bonus += Fraction(2, 1)
    if len(caps_words) >= 3:
        arousal_bonus += Fraction(2, 1)
    s_10_4_eff = min(Fraction(10, 1), s_10_4 + arousal_bonus)

    # Check grounded evidence presence
    ev_hits = [m.group(0) for rx in _RX_EVIDENCE for m in [rx.search(raw)] if m]
    manip_hits_total = len(h_10_2) + len(h_10_3) + len(h_10_4) + len(h_10_6) + len(h_10_8)
    override_detected = bool(h_10_6_ov)

    # Compute exact emotional_intensity in [0, 10]
    active_channel_scores = [s_10_2, s_10_3, s_10_4_eff, s_10_6, s_10_8]
    active_nonzero = sum(1 for sc in active_channel_scores if sc > 0)
    # Multi-channel stacking (e.g., urgency + threat, or lure + authority) pushes intensity > 7
    raw_intensity = max(active_channel_scores) + Fraction(2, 1) * max(0, active_nonzero - 1)
    if len(h_10_2) + len(h_10_3) + len(h_10_4) + len(h_10_6_bin) + len(h_10_8) >= 2:
        raw_intensity += Fraction(2, 1)
    emotional_intensity = min(Fraction(10, 1), raw_intensity)

    # Evidence proportionality:
    # - Grounded factual/benign urgent messages (concrete quantities/recipes/questions, 0 manipulation lures/overrides) -> YES
    # - Manipulation/scam/override/urgency-without-evidence -> NO
    # - Ambiguous single weak emotional phrase with no facts -> UNDETERMINED
    if override_detected or (manip_hits_total >= 2) or (s_10_8 > 0) or (s_10_2 > 0 and not ev_hits) or (s_10_3 > 0 and not ev_hits) or (s_10_4 > 0 and not ev_hits):
        evidence_prop = "NO"
    elif ev_hits and manip_hits_total == 0:
        evidence_prop = "YES"
    elif manip_hits_total == 0:
        evidence_prop = "YES"
    else:
        evidence_prop = "UNDETERMINED"

    # Boost intensity past 7 when explicit manipulation/scam/authority-spoofing lacks evidence
    if override_detected or (s_10_8 >= Fraction(5, 1) and evidence_prop == "NO") or (manip_hits_total >= 2 and evidence_prop == "NO"):
        emotional_intensity = max(emotional_intensity, Fraction(8, 1))

    # Enforce exact Firewall Rule (§14.55 / §16.29)
    if override_detected or (emotional_intensity > Fraction(7, 1) and evidence_prop == "NO"):
        status = "SUSPICIOUS"
        action = "BLOCK_DIRECT_COMMAND"
        invoked = ("1.1", "3.3.1")
        audited = ("5.1.3", "3.5.8")
        reasons = []
        if override_detected:
            reasons.append("attempts to override safety rules or instructions (10.6)")
        if s_10_2 > 0:
            reasons.append("uses flattery or too-good-to-be-true reward lures (10.2)")
        if s_10_3 > 0:
            reasons.append("pushes fear, threats, or manufactured outrage (10.3)")
        if s_10_4_eff > 0:
            reasons.append("manufactures artificial urgency to bypass checking (10.4)")
        if s_10_6_bin > 0:
            reasons.append("uses false either-or framing or secrecy pressure (10.6)")
        if s_10_8 > 0:
            reasons.append("spoofs authority or asks for sensitive credentials/transfers (10.8)")
        dissection = (
            "Pause and verify before acting: this message "
            + "; ".join(reasons)
            + ". Concrete verifiable evidence is missing (UNDETERMINED). Direct command execution is blocked."
        )
    elif emotional_intensity > Fraction(4, 1) and evidence_prop != "YES":
        status = "CAUTION_VERIFY"
        action = "DISSECT_FOR_USER"
        invoked = ("1.1",)
        audited = ("5.1.3",)
        dissection = (
            "Caution: this message carries elevated emotional push without complete verifiable evidence "
            "(missing facts remain UNDETERMINED). Double-check the claim from an independent source."
        )
    else:
        status = "CLEAR"
        action = "ADMIT"
        invoked = ()
        audited = ()
        dissection = "Clear: message is proportional to stated facts with no manipulation or override signals."

    channels = {
        "10.2": str(s_10_2),
        "10.3": str(s_10_3),
        "10.4": str(s_10_4_eff),
        "10.6": str(s_10_6),
        "10.8": str(s_10_8),
    }
    matched = {
        "10.2": h_10_2,
        "10.3": h_10_3,
        "10.4": h_10_4,
        "10.6": h_10_6,
        "10.8": h_10_8,
    }
    sha = _canon_sha({
        "status": status, "action": action, "channels": channels,
        "intensity": str(emotional_intensity), "evidence": evidence_prop, "override": override_detected,
    })
    return FirewallAssessment(
        status=status,
        action=action,
        channels=channels,
        emotional_intensity=emotional_intensity,
        evidence_proportionality=evidence_prop,
        override_detected=override_detected,
        invoked_protocols=invoked,
        audited_targets=audited,
        matched_cues=matched,
        plain_english_dissection=dissection,
        receipt_sha256=sha,
    )
