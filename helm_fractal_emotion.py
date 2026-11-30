"""helm_fractal_emotion.py -- Layered Emotion Coordinates, Depth-3 CLARIFY Questioning,
and 40-Element Mouth Register Integration (Item 17 — Reality Engineering Ch. 5 pp. 59-60, 88, 93, 100, 142).

Pure Python stdlib only. Default-OFF behind HELM_FRACTAL_EMOTION_CLARIFY=1 (or HELM_NOETIC_FRACTAL=1).
Strictly honors G-ABSENT: surface symptoms (9) NEVER produce unconfirmed psychological diagnoses;
HELM emits 2-3 concise, plain-English, falsifiable CLARIFY questions targeting distinct Level-2/3
hypotheses (3.2 hidden payoff, 5.1.3.8 flip trigger, 3.3 self-punishment fuel) and populates the
FractalCubeNode ONLY from user-confirmed answers.
"""
from __future__ import annotations

from dataclasses import dataclass
import re
from typing import Any, Dict, List, Optional, Tuple

from helm_fractal_cube import FractalCubeNode
from helm_noetic_fractal import FractalAddress, fractal_switch_on

EMOTION_CLARIFY_SWITCH_ENV = "HELM_FRACTAL_EMOTION_CLARIFY"


def fractal_emotion_clarify_on() -> bool:
    return fractal_switch_on(EMOTION_CLARIFY_SWITCH_ENV)


@dataclass(frozen=True)
class LayeredEmotionProfile:
    fractal_code: str
    plain_label: str
    noetic_40e: int
    domain_40e: str  # P, C, E, O
    register_40e: str  # A, E, f, T
    tone_guidance: str


# Strictly distinct coordinates & 40-Element voice registers (NEVER collapsed to flat sentiment!)
LAYERED_EMOTION_REGISTRY: Dict[str, LayeredEmotionProfile] = {
    "3.6": LayeredEmotionProfile(
        fractal_code="3.6",
        plain_label="deliberate healthy boundary",
        noetic_40e=3,
        domain_40e="C",
        register_40e="E",
        tone_guidance="Calm, clear, matter-of-fact respect for a deliberate limit.",
    ),
    "3.5.3.9": LayeredEmotionProfile(
        fractal_code="3.5.3.9",
        plain_label="accumulated suppressed anger under pressure",
        noetic_40e=3,
        domain_40e="E",
        register_40e="A",
        tone_guidance="Urgent, steady decompression without invalidating or escalating pressure.",
    ),
    "4.2": LayeredEmotionProfile(
        fractal_code="4.2",
        plain_label="genuine settled calm",
        noetic_40e=4,
        domain_40e="E",
        register_40e="f",
        tone_guidance="Warm, unhurried, quiet alignment matching genuine calm.",
    ),
    "3.5.8.2": LayeredEmotionProfile(
        fractal_code="3.5.8.2",
        plain_label="unease triggered when things slow down",
        noetic_40e=8,
        domain_40e="E",
        register_40e="A",
        tone_guidance="Careful, grounding, safety-anchored pacing that does not force abrupt stillness.",
    ),
    "4.5.3": LayeredEmotionProfile(
        fractal_code="4.5.3",
        plain_label="burnout resistance to resting",
        noetic_40e=5,
        domain_40e="C",
        register_40e="T",
        tone_guidance="Structured, gentle pacing focused on safe short breaks rather than pushing harder.",
    ),
    "D3": LayeredEmotionProfile(
        fractal_code="D3",
        plain_label="plain physical tiredness",
        noetic_40e=3,
        domain_40e="O",
        register_40e="f",
        tone_guidance="Practical, brief, low-effort support respecting physical fatigue.",
    ),
    "D4": LayeredEmotionProfile(
        fractal_code="D4",
        plain_label="physical low energy or depletion",
        noetic_40e=4,
        domain_40e="O",
        register_40e="f",
        tone_guidance="Practical, brief, low-load recovery focus.",
    ),
}


def resolve_layered_emotion_profile(witnessed_code: str) -> Optional[LayeredEmotionProfile]:
    """Resolve an explicitly witnessed layered emotion coordinate to its distinct 40E profile."""
    key = (witnessed_code or "").strip()
    if key in LAYERED_EMOTION_REGISTRY:
        return LAYERED_EMOTION_REGISTRY[key]
    upper = key.upper()
    if upper in LAYERED_EMOTION_REGISTRY:
        return LAYERED_EMOTION_REGISTRY[upper]
    try:
        canon = FractalAddress.parse(key).path_str
        return LAYERED_EMOTION_REGISTRY.get(canon)
    except Exception:
        return None


_SURFACE_SYMPTOM_PATTERNS: Tuple[Tuple[str, re.Pattern], ...] = (
    ("anger_or_boundary", re.compile(r"\b(angry|furious|fed\s+up|snapped|irritated|pushed\s+back|said\s+no|boundary)\b", re.I)),
    ("calm_or_anxiety_on_calm", re.compile(r"\b(anxious|on\s+edge|restless|uneasy|calm|quiet|slowed\s+down|stillness)\b", re.I)),
    ("fatigue_or_burnout", re.compile(r"\b(exhausted|burned\s+out|burnout|tired|drained|can'?t\s+rest|won'?t\s+let\s+myself\s+rest)\b", re.I)),
    ("stuck_or_procrastinating", re.compile(r"\b(stuck|procrastinat|avoiding|putting\s+it\s+off|frozen)\b", re.I)),
)


def generate_depth3_clarify(
    user_text: str,
    *,
    witnessed_coordinate: Optional[str] = None,
) -> Dict[str, Any]:
    """Generate Depth-3 non-jargon CLARIFY questions for unconfirmed surface symptoms (G-ABSENT).

    NEVER diagnoses an unconfirmed inner root! If `witnessed_coordinate` is already confirmed
    by the user, routes directly to that exact 40E emotion profile instead of guessing.
    """
    if witnessed_coordinate:
        prof = resolve_layered_emotion_profile(witnessed_coordinate)
        if prof is not None:
            return {
                "status": "CONFIRMED_COORDINATE",
                "confirmed_root": prof.fractal_code,
                "unconfirmed_diagnoses": 0,
                "profile": {
                    "fractal_code": prof.fractal_code,
                    "plain_label": prof.plain_label,
                    "noetic_40e": prof.noetic_40e,
                    "domain_40e": prof.domain_40e,
                    "register_40e": prof.register_40e,
                    "tone_guidance": prof.tone_guidance,
                },
                "clarify_questions": [],
            }

    low = (user_text or "").strip()
    symptom_family = "general_surface"
    for fam, rx in _SURFACE_SYMPTOM_PATTERNS:
        if rx.search(low):
            symptom_family = fam
            break

    # 3 concise, plain-English, zero-jargon falsifiable questions targeting:
    #   (1) 3.2 hidden payoff / competing pull
    #   (2) 5.1.3.8 flip trigger / cue
    #   (3) 3.3 self-punishment / aversion-to-aversion fuel
    if symptom_family == "fatigue_or_burnout":
        questions = [
            {"hypothesis": "D4", "question": "Is this mostly plain physical lack of sleep or a long day, where resting would feel good right away?"},
            {"hypothesis": "4.5.3", "question": "Or do you feel uneasy or guilty when you try to stop and rest, like something bad will happen if you slow down?"},
            {"hypothesis": "5.1.3.8", "question": "Did a specific event or deadline right before this make the tiredness flip on suddenly?"},
        ]
    elif symptom_family == "anger_or_boundary":
        questions = [
            {"hypothesis": "3.6", "question": "Does this feel like a clear, deliberate boundary you chose to set in the moment?"},
            {"hypothesis": "3.5.3.9", "question": "Or has frustration been building up quietly over time until one small moment tipped it over?"},
            {"hypothesis": "3.3", "question": "Are you also beating yourself up for feeling this way, adding extra pressure on top?"},
        ]
    elif symptom_family == "calm_or_anxiety_on_calm":
        questions = [
            {"hypothesis": "4.2", "question": "Does the quiet feel genuinely restful and steady right now?"},
            {"hypothesis": "3.5.8.2", "question": "Or does slowing down itself trigger tension, as if calm usually comes right before trouble?"},
            {"hypothesis": "3.2", "question": "Is staying alert doing a protective job for you right now that feels risky to put down?"},
        ]
    else:
        questions = [
            {"hypothesis": "3.2", "question": "Is there something useful or protective that holding back is giving you right now?"},
            {"hypothesis": "5.1.3.8", "question": "What exact moment or cue happened right before this feeling switched on?"},
            {"hypothesis": "3.3", "question": "Does pushing against the feeling make it hit back even harder?"},
        ]

    return {
        "status": "UNDETERMINED_CLARIFY",
        "confirmed_root": "UNDETERMINED",
        "symptom_family": symptom_family,
        "unconfirmed_diagnoses": 0,  # Strict G-ABSENT lock!
        "clarify_questions": questions,
    }


def record_confirmed_emotion_answer(
    cube: FractalCubeNode,
    *,
    confirmed_code: str,
    user_confirmation_text: str,
) -> Dict[str, Any]:
    """Populate the user's FractalCubeNode ONLY from an explicitly user-confirmed answer."""
    prof = resolve_layered_emotion_profile(confirmed_code)
    fa = FractalAddress.parse(confirmed_code)
    digest = cube.write(
        fa.path,
        {
            "confirmed_code": confirmed_code,
            "plain_label": prof.plain_label if prof else "user_confirmed_pattern",
            "user_words": str(user_confirmation_text),
        },
        source="USER_CONFIRMED",
    )
    return {
        "recorded": True,
        "confirmed_code": confirmed_code,
        "cube_digest": digest,
        "profile_40e": (
            {"noetic": prof.noetic_40e, "domain": prof.domain_40e, "register": prof.register_40e}
            if prof
            else None
        ),
    }
