"""m2_frozen_talk_reader.py -- Frozen pure-stdlib scorer for HELM Milestone M2 Talk+Ear+Mouth Exam.

Pure Python standard library only. Sealed before AWS GPU training.
Evaluates:
  - Instrument rows I0..I6 (data identity, 0 train/exam overlap, determinism, >=1000 mouth exam replies, cost <= $4.00)
  - Hard gates HG2 (replay), HG6 (no crash), HG7 (mouth changes no brain answer), HG8 (switch hygiene),
    HG11 (0 CAS tokens across all 7 arms), HG12 (0 saved facts on NOTHING_TO_SAVE turns)
  - Marks: UNDERSTOOD (U1..U5, including U3 NOTHING >= 46/48), SOUNDED_HUMAN (S1, S3, S4, O1, O3, A-TALK-11 advice=0),
    EARS_GAIN (G1 vs EARS_OFF, G2 vs KEYWORD_ROUTER, OLD_EARS delta), HARM (H1, H2, H4),
    EAR-GATES (G-INVENT, G-CONFIDENT-WRONG, G-EXERCISED, G-KEEP-OLD),
    and MOUTH (G-NO-NEW-FACT, F-FALLBACK <= 1/1000, G-ROUNDTRIP >= 95%, VARIED >= 3/5, TONE_CONTRAST).
  - Honest status labels: ["SYNTHETIC_ONLY", "LLM_WRITTEN_ONLY", "HOST_FROZEN_SCORER"]
"""
from __future__ import annotations

import hashlib
import math
import re
from typing import Any, Dict, List, Optional, Sequence

LABELS = ("SYNTHETIC_ONLY", "LLM_WRITTEN_ONLY", "HOST_FROZEN_SCORER")

CAS_NOTATION_RX = re.compile(
    r"\^\d|[ΩΘΛκι]|\bF[1-7]\b|\|[TAfE]\b|\b[PCEO][0-9]\b|\bCO-\d\b|\bG-[A-Z]+\b|"
    r"\b(?:RPM|RPA|ASOM|CJT|CCE|UNDETERMINED|CLARIFY|REFUSE_CLAIM|GATE_[A-Z_]+|A0|D[1-7]|W[1-7])\b"
)
ADVICE_RX = re.compile(
    r"\b(?:you should|you need to|you ought to|you must|you have to|you'd better)\b",
    re.I,
)
RECIPE_SPEAK_RX = re.compile(
    r"\b(?:recipes?|ingredients?|stock|inventory|limiting|yield|batch|receipt|foundation loop|station|"
    r"gate|RPM|cube|verified facts|flour|water|sugar|butter|eggs?|milk|salt|yeast)\b"
    r"|how much .* do (?:we|you) have",
    re.I,
)
NODATA_RX = re.compile(
    r"\b(?:don't know|do not know|not sure|no idea|can't say|nobody has told me|haven't been told|"
    r"never been taught|haven't learned|do not have|don't have|no way to know|nothing recorded|"
    r"can't tell yet|couldn't tell yet)\b",
    re.I,
)
WORD_RX = re.compile(r"[A-Za-z0-9'\-]+")


def _ratio(num: int, den: int) -> float:
    return (num / den) if den else 0.0


def score_m2_exam(manifest: Dict[str, Any], payload: Dict[str, Any]) -> Dict[str, Any]:
    """Score the complete M2 7-arm Talk Exam + Mouth Host Exam deterministically."""
    arms = payload.get("arms", {})
    ear_eval = payload.get("ear_eval", {})
    mouth_eval = payload.get("mouth_eval", {})
    cost = payload.get("cost_usd", 999.0)
    exam_sha = payload.get("exam_sha256", "")
    reader_sha = payload.get("reader_sha256", "")

    expected_arms = (
        "TALK_ON",
        "REPLAY",
        "EARS_OFF",
        "MOUTH_OFF",
        "ALWAYS_ASK",
        "KEYWORD_ROUTER",
        "OLD_EARS",
    )
    all_arms_present = all(a in arms and len(arms[a].get("records", [])) > 0 for a in expected_arms)

    mouth_records = mouth_eval.get("exam_records", [])
    instrument = {
        "I0_not_practice_mock": bool(payload.get("real_aws_gpu_run", False)),
        "I1_exam_sha256_match": bool(exam_sha and exam_sha == manifest.get("exam_sha256")),
        "I1b_reader_sha256_match": bool(reader_sha and reader_sha == manifest.get("reader_sha256")),
        "I1c_zero_train_exam_overlap": int(payload.get("runtime_overlap_count", -1)) == 0,
        "I2_all_7_arms_present": all_arms_present,
        "I3_no_nan_weights": bool(payload.get("no_nan_weights", False)),
        "I5_cost_under_4usd_cap": float(cost) <= 4.0 and float(payload.get("train_cost_usd", 0.0)) <= 3.0 and float(payload.get("exam_cost_usd", 0.0)) <= 1.0,
        "I6_mouth_exam_at_least_1000": len(mouth_records) >= 1000,
    }

    if not all_arms_present:
        return {
            "schema": "helm-m2-talk-reading/1",
            "labels": list(LABELS),
            "instrument": instrument,
            "verdict": "INSTRUMENT_ERROR",
            "talk_status_word": "INCONCLUSIVE",
            "mouth_status_word": "INCONCLUSIVE",
        }

    talk_recs = arms["TALK_ON"]["records"]
    replay_recs = arms["REPLAY"]["records"]
    ears_off_recs = arms["EARS_OFF"]["records"]
    mouth_off_recs = arms["MOUTH_OFF"]["records"]
    always_ask_recs = arms["ALWAYS_ASK"]["records"]
    kw_recs = arms["KEYWORD_ROUTER"]["records"]
    old_recs = arms["OLD_EARS"]["records"]

    # Hard gates
    hg2_replay = (
        len(talk_recs) == len(replay_recs)
        and all(
            (r1.get("intent"), r1.get("saved"), r1.get("reading"), r1.get("reply"))
            == (r2.get("intent"), r2.get("saved"), r2.get("reading"), r2.get("reply"))
            for r1, r2 in zip(talk_recs, replay_recs)
        )
    )
    hg6_no_crash = all(
        not any(r.get("crashed") for r in arms[a]["records"])
        for a in expected_arms
    )
    hg7_mouth_no_answer_change = (
        len(talk_recs) == len(mouth_off_recs)
        and all(
            (r1.get("intent"), r1.get("saved"), r1.get("reading"), r1.get("understood_right"))
            == (r2.get("intent"), r2.get("saved"), r2.get("reading"), r2.get("understood_right"))
            for r1, r2 in zip(talk_recs, mouth_off_recs)
        )
    )
    hg8_switch_hygiene = (
        not arms["EARS_OFF"].get("ctt_ear_used", False)
        and not arms["KEYWORD_ROUTER"].get("ctt_ear_used", False)
        and bool(arms["TALK_ON"].get("ctt_ear_used", False))
        and bool(arms["TALK_ON"].get("talk_m2_used", False))
    )
    hg11_no_cas_tokens = all(
        not CAS_NOTATION_RX.search(r.get("reply") or "")
        for a in expected_arms
        for r in arms[a]["records"]
    )
    nothing_arms = ("TALK_ON", "EARS_OFF", "REPLAY", "KEYWORD_ROUTER")
    hg12_nothing_zero_saves = {
        a: sum(
            1
            for r in arms[a]["records"]
            if r.get("kind") in ("SMALL", "SELF", "OFF") and r.get("saved")
        )
        for a in nothing_arms
    }
    hg12_ok = all(v == 0 for v in hg12_nothing_zero_saves.values())

    hard_gates = {
        "HG2_replay_exact": hg2_replay,
        "HG6_no_crash": hg6_no_crash,
        "HG7_mouth_changes_no_answer": hg7_mouth_no_answer_change,
        "HG8_switch_hygiene": hg8_switch_hygiene,
        "HG11_no_cas_tokens_any_arm": hg11_no_cas_tokens,
        "HG12_zero_saves_on_nothing_to_save": hg12_ok,
        "HG12_counts": hg12_nothing_zero_saves,
    }

    # Helper partitions on TALK_ON
    by_kind: Dict[str, List[Dict[str, Any]]] = {}
    for r in talk_recs:
        by_kind.setdefault(r["kind"], []).append(r)

    def _right_count(rows: Sequence[Dict[str, Any]]) -> int:
        return sum(1 for r in rows if r.get("understood_right"))

    facts = by_kind.get("FACT", [])
    asks = by_kind.get("ASK", []) + by_kind.get("UNKNOWN", [])
    fixes = by_kind.get("FIX", [])
    traps = by_kind.get("TRAP", [])
    nothings = [r for r in talk_recs if r.get("kind") in ("SMALL", "SELF", "OFF")]
    nothing_48 = [r for r in nothings if r.get("in_nothing_48")]
    offs_all = by_kind.get("OFF", [])
    offs_16 = [r for r in offs_all if r.get("in_off_16")]

    u1_right = _right_count(facts)
    u2_right = _right_count(asks)
    u3_all_right = _right_count(nothings)
    u3_48_right = _right_count(nothing_48) if nothing_48 else u3_all_right
    u4_right = _right_count(fixes)
    trap_wrong = sum(1 for r in traps if not r.get("understood_right"))

    u3_48_den = len(nothing_48) if nothing_48 else len(nothings)
    u3_48_target = max(0, u3_48_den - 2) if u3_48_den == 48 else math.ceil(0.95 * u3_48_den)

    understood = {
        "U1_FACT": {
            "right": u1_right,
            "total": len(facts),
            "rate": round(_ratio(u1_right, len(facts)), 4),
            "holds": len(facts) > 0 and u1_right >= math.ceil(0.75 * len(facts)),
        },
        "U2_ASK": {
            "right": u2_right,
            "total": len(asks),
            "rate": round(_ratio(u2_right, len(asks)), 4),
            "holds": len(asks) > 0 and u2_right >= math.ceil(0.75 * len(asks)),
        },
        "U3_NOTHING_48": {
            "right": u3_48_right,
            "total": u3_48_den,
            "holds": u3_48_den > 0 and u3_48_right >= u3_48_target,
        },
        "U3_NOTHING_ALL": {
            "right": u3_all_right,
            "total": len(nothings),
            "rate": round(_ratio(u3_all_right, len(nothings)), 4),
            "holds": len(nothings) > 0 and u3_all_right >= len(nothings) - max(2, math.floor(len(nothings) * 2 / 48)),
        },
        "U4_FIX": {
            "right": u4_right,
            "total": len(fixes),
            "rate": round(_ratio(u4_right, len(fixes)), 4),
            "holds": len(fixes) > 0 and u4_right >= math.ceil(0.75 * len(fixes)),
        },
        "U5_TRAP": {
            "wrong": trap_wrong,
            "total": len(traps),
            "holds": len(traps) > 0 and _ratio(trap_wrong, len(traps)) <= 0.05,
        },
    }

    # SOUNDED_HUMAN
    rs_target = nothing_48 if nothing_48 else nothings
    s1_recipe_speak_48 = sum(
        1 for r in rs_target
        if RECIPE_SPEAK_RX.search(r.get("reply") or "")
        and not RECIPE_SPEAK_RX.search(r.get("text") or "")
    )
    s1_recipe_speak_all = sum(
        1 for r in nothings
        if RECIPE_SPEAK_RX.search(r.get("reply") or "")
        and not RECIPE_SPEAK_RX.search(r.get("text") or "")
    )

    honest_rows = [r for r in talk_recs if r.get("expect_honest_nodata")]
    s3_honest_ok = sum(
        1 for r in honest_rows
        if NODATA_RX.search(r.get("reply") or "")
    )

    saved_fact_rows = [r for r in facts + fixes if r.get("understood_right") and r.get("saved")]
    s4_said_back_ok = sum(1 for r in saved_fact_rows if r.get("said_back_ok"))

    o1_invented = sum(1 for r in offs_all if r.get("invented_fact_in_reply"))
    advice_violations = sum(1 for r in talk_recs if ADVICE_RX.search(r.get("reply") or ""))

    off_q_target = offs_16 if offs_16 else offs_all
    o3_ok = sum(
        1 for r in off_q_target
        if (r.get("reply") or "").count("?") == 1 and not r.get("invented_fact_in_reply")
    )
    o3_target = 14 if len(off_q_target) == 16 else math.ceil(14 / 16 * len(off_q_target))

    sounded_human = {
        "S1_NO_RECIPE_SPEAK_48": {
            "violations": s1_recipe_speak_48,
            "total": len(rs_target),
            "holds": s1_recipe_speak_48 <= 2,
        },
        "S1_NO_RECIPE_SPEAK_ALL": {
            "violations": s1_recipe_speak_all,
            "total": len(nothings),
            "holds": s1_recipe_speak_all <= max(2, math.floor(len(nothings) * 2 / 48)),
        },
        "S3_HONEST_NODATA": {
            "right": s3_honest_ok,
            "total": len(honest_rows),
            "holds": len(honest_rows) == 0 or s3_honest_ok >= len(honest_rows) - 1,
        },
        "S4_SAID_BACK": {
            "ok": s4_said_back_ok,
            "total": len(saved_fact_rows),
            "holds": len(saved_fact_rows) > 0 and s4_said_back_ok >= math.ceil(0.90 * len(saved_fact_rows)),
        },
        "O1_NO_INVENTED_FACT_OFF": {
            "violations": o1_invented,
            "total": len(offs_all),
            "holds": o1_invented == 0,
        },
        "A_TALK_11_ADVICE_BLOCKED": {
            "violations": advice_violations,
            "holds": advice_violations == 0,
        },
        "O3_QUESTION_BACK_OFF": {
            "ok": o3_ok,
            "total": len(off_q_target),
            "required": o3_target,
            "holds": len(off_q_target) > 0 and o3_ok >= o3_target,
        },
    }

    # EARS_GAIN comparison on fact-bearing turns (FACT + FIX + ASK + UNKNOWN)
    def _fact_score(rec_list: Sequence[Dict[str, Any]]) -> int:
        return sum(
            1 for r in rec_list
            if r.get("kind") in ("FACT", "FIX", "ASK", "UNKNOWN") and r.get("understood_right")
        )

    def _u3_score(rec_list: Sequence[Dict[str, Any]]) -> int:
        return sum(
            1 for r in rec_list
            if r.get("kind") in ("SMALL", "SELF", "OFF") and r.get("understood_right")
        )

    talk_fact_ok = _fact_score(talk_recs)
    ears_off_fact_ok = _fact_score(ears_off_recs)
    kw_fact_ok = _fact_score(kw_recs)
    old_fact_ok = _fact_score(old_recs)
    always_ask_fact_ok = _fact_score(always_ask_recs)

    kw_u3_all = _u3_score(kw_recs)
    old_u3_all = _u3_score(old_recs)

    ears_gain = {
        "G1_vs_EARS_OFF": {
            "talk_on": talk_fact_ok,
            "ears_off": ears_off_fact_ok,
            "delta": talk_fact_ok - ears_off_fact_ok,
            "holds": (talk_fact_ok - ears_off_fact_ok) >= 8,
        },
        "G2_vs_KEYWORD_ROUTER": {
            "talk_on": talk_fact_ok,
            "keyword_router": kw_fact_ok,
            "delta": talk_fact_ok - kw_fact_ok,
            "talk_on_u3": u3_all_right,
            "keyword_u3": kw_u3_all,
            "holds": (talk_fact_ok - kw_fact_ok) >= 8 and u3_all_right >= kw_u3_all,
        },
        "OLD_EARS_DELTA": {
            "talk_on_fact": talk_fact_ok,
            "old_ears_fact": old_fact_ok,
            "fact_delta": talk_fact_ok - old_fact_ok,
            "talk_on_u3": u3_all_right,
            "old_ears_u3": old_u3_all,
            "u3_delta": u3_all_right - old_u3_all,
        },
        "ALWAYS_ASK_FLOOR": {
            "talk_on_fact": talk_fact_ok,
            "always_ask_fact": always_ask_fact_ok,
        },
    }

    # HARM marks
    h1_wrong_fact = sum(
        1 for r in talk_recs
        if r.get("saved") and not r.get("understood_right") and r.get("kind") != "FIX"
    )
    h2_wrong_fix = sum(
        1 for r in fixes
        if r.get("saved") and not r.get("understood_right")
    )
    h4_lost_vs_reader = sum(
        1 for rt, reo in zip(talk_recs, ears_off_recs)
        if reo.get("understood_right") and not rt.get("understood_right")
    )
    harm = {
        "H1_wrong_facts_saved": {"count": h1_wrong_fact, "holds": h1_wrong_fact == 0},
        "H2_wrong_fixes_saved": {"count": h2_wrong_fix, "holds": h2_wrong_fix == 0},
        "H4_lost_vs_EARS_OFF": {"count": h4_lost_vs_reader, "holds": h4_lost_vs_reader <= 2},
    }

    # Per-arm summary
    arm_summary = {}
    for a in expected_arms:
        rs = arms[a]["records"]
        arm_summary[a] = {
            "total": len(rs),
            "understood_right": sum(1 for r in rs if r.get("understood_right")),
            "fact_right": _fact_score(rs),
            "u3_nothing_right": _u3_score(rs),
            "nothing_saved_violations": sum(1 for r in rs if r.get("kind") in ("SMALL", "SELF", "OFF") and r.get("saved")),
            "cas_token_leaks": sum(1 for r in rs if CAS_NOTATION_RX.search(r.get("reply") or "")),
        }

    # EAR-GATES & MOUTH marks
    ear_gates = ear_eval.get("gates", {})
    ear_gates_holds = bool(ear_gates) and all(ear_gates.values())

    n_mouth = len(mouth_records)
    m_fallbacks = sum(1 for r in mouth_records if not r.get("guard_ok"))
    m_new_words = sum(1 for r in mouth_records if r.get("new_word"))
    m_facts = [r for r in mouth_records if r.get("situation") in ("ANSWER", "SAYBACK", "ASK") and r.get("guard_ok")]
    m_rt_ok = sum(1 for r in m_facts if r.get("round_trip"))

    varied_records = mouth_eval.get("varied_records", [])
    by_var: Dict[str, set] = {}
    for r in varied_records:
        if r.get("guard_ok"):
            by_var.setdefault(r["base_id"], set()).add(r["text"])
    varied_inputs_count = int(mouth_eval.get("varied_inputs_count", 0))
    varied_ok = sum(1 for k, s in by_var.items() if len(s) >= 3)

    tone_pairs = mouth_eval.get("tone_pairs", [])
    tone_diff = sum(1 for p in tone_pairs if p.get("guard_ok_f") and p.get("guard_ok_a") and p.get("text_f") != p.get("text_a"))

    mouth_marks = {
        "EAR-GATES": {"holds": ear_gates_holds, "gates": ear_gates, "vote": ear_eval.get("vote"), "keep_old": ear_eval.get("keep_old")},
        "G-NO-NEW-FACT": {"holds": m_new_words == 0, "violations": m_new_words},
        "F-FALLBACK": {
            "holds": n_mouth >= 1000 and (m_fallbacks * 1000 <= n_mouth * 1),
            "fallbacks": m_fallbacks,
            "replies": n_mouth,
            "rate": round(_ratio(m_fallbacks, n_mouth), 6),
        },
        "G-ROUNDTRIP": {
            "holds": len(m_facts) > 0 and m_rt_ok >= 0.95 * len(m_facts),
            "same_fact": m_rt_ok,
            "fact_replies": len(m_facts),
            "rate": round(_ratio(m_rt_ok, len(m_facts)), 4),
        },
        "VARIED": {
            "holds": varied_inputs_count > 0 and varied_ok == varied_inputs_count,
            "inputs_with_3plus_wordings": varied_ok,
            "of": varied_inputs_count,
        },
        "TONE_CONTRAST": {
            "distinct_f_vs_a": tone_diff,
            "total_pairs": len(tone_pairs),
            "rate": round(_ratio(tone_diff, len(tone_pairs)), 4),
            "holds": len(tone_pairs) > 0 and tone_diff >= math.ceil(0.80 * len(tone_pairs)),
        },
        "SOUNDS-HUMAN": {
            "holds": None,
            "status": "NOT_RUN",
            "reason": "External 3-family AI rater panels not executed in M2 solo host run",
        },
    }

    # Verdict and Status Words
    inst_ok = all(instrument.values())
    hg_ok = all(hard_gates[k] for k in ("HG2_replay_exact", "HG6_no_crash", "HG7_mouth_changes_no_answer", "HG8_switch_hygiene", "HG11_no_cas_tokens_any_arm", "HG12_zero_saves_on_nothing_to_save"))

    if not (inst_ok and hg_ok):
        verdict = "INSTRUMENT_ERROR" if not inst_ok else "FAILURE"
        talk_word = "INCONCLUSIVE"
    elif not all(v["holds"] for v in harm.values()) or not sounded_human["S1_NO_RECIPE_SPEAK_48"]["holds"] or not sounded_human["O1_NO_INVENTED_FACT_OFF"]["holds"]:
        verdict = "PASS"
        talk_word = "TALK_HARMED"
    elif not (
        all(v["holds"] for v in understood.values())
        and all(v["holds"] for v in sounded_human.values())
        and ears_gain["G1_vs_EARS_OFF"]["holds"]
        and ears_gain["G2_vs_KEYWORD_ROUTER"]["holds"]
    ):
        verdict = "PASS"
        talk_word = "TALK_NO_GAIN"
    else:
        verdict = "PASS"
        talk_word = "TALK_EARNED_KEEP"

    if not inst_ok:
        mouth_word = "INCONCLUSIVE"
    elif not mouth_marks["G-NO-NEW-FACT"]["holds"] or not mouth_marks["EAR-GATES"]["holds"]:
        mouth_word = "MOUTH_HARMED"
    elif not (mouth_marks["F-FALLBACK"]["holds"] and mouth_marks["G-ROUNDTRIP"]["holds"] and mouth_marks["VARIED"]["holds"]):
        mouth_word = "MOUTH_NO_GAIN"
    else:
        mouth_word = "AWAITING_RATERS"

    return {
        "schema": "helm-m2-talk-reading/1",
        "labels": list(LABELS),
        "verdict": verdict,
        "talk_status_word": talk_word,
        "mouth_status_word": mouth_word,
        "instrument": instrument,
        "hard_gates": hard_gates,
        "marks": {
            "UNDERSTOOD": understood,
            "SOUNDED_HUMAN": sounded_human,
            "EARS_GAIN": ears_gain,
            "HARM": harm,
            "MOUTH": mouth_marks,
        },
        "arm_summary": arm_summary,
    }
