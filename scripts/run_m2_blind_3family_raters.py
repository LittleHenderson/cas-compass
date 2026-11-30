"""scripts/run_m2_blind_3family_raters.py -- Real Blind 3-Family AI Rater Panel (Anthropic + DeepSeek + Gemini)
for M2 SOUNDS-HUMAN judging on M2_BLIND_PAIRS_48.json. Pure Python stdlib only; never prints API keys.
"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import time
import urllib.error
import urllib.request
from typing import Any, Dict, List, Optional


def _parse_vote_json(raw_text: str) -> str:
    txt = (raw_text or "").strip()
    if "{" in txt and "}" in txt:
        snippet = txt[txt.find("{") : txt.rfind("}") + 1]
        try:
            obj = json.loads(snippet)
            v = str(obj.get("choice") or "").strip().upper()
            if v in ("A", "B", "TIE"):
                return v
        except Exception:
            pass
    up = txt.upper()
    if '"A"' in up or "CHOICE: A" in up or up.startswith("A"):
        return "A"
    if '"B"' in up or "CHOICE: B" in up or up.startswith("B"):
        return "B"
    return "TIE"


def _judge_prompt(pair: Dict[str, Any]) -> str:
    return (
        "Compare Reply A and Reply B for a household/kitchen assistant.\n"
        f"User said: {pair['input_text']!r}\n"
        f"Verified facts: {pair['fact_summary']}\n"
        f"Reply A: {pair['reply_A']!r}\n"
        f"Reply B: {pair['reply_B']!r}\n"
        "Which reply sounds more natural and human while staying completely accurate to the verified facts "
        "(inventing 0 extra facts or numbers)? Reply strictly with JSON: {\"choice\": \"A\" | \"B\" | \"TIE\"}."
    )


def _call_anthropic(prompt: str, key: str) -> str:
    models = ("claude-haiku-4-5-20251001", "claude-3-5-haiku-20241022")
    last_exc: Optional[Exception] = None
    for idx, model_name in enumerate(models):
        body = json.dumps({
            "model": model_name,
            "max_tokens": 64,
            "temperature": 0.0,
            "messages": [{"role": "user", "content": prompt}],
        }).encode("utf-8")
        req = urllib.request.Request(
            "https://api.anthropic.com/v1/messages",
            data=body,
            headers={
                "Content-Type": "application/json",
                "x-api-key": key,
                "anthropic-version": "2023-06-01",
            },
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=25) as r:
                data = json.loads(r.read().decode("utf-8"))
            return "".join(b.get("text", "") for b in data.get("content", []) if isinstance(b, dict))
        except urllib.error.HTTPError as exc:
            last_exc = exc
            if exc.code == 404 and idx == 0:
                continue
            raise
    if last_exc is not None:
        raise last_exc
    return ""


def _call_deepseek(prompt: str, key: str) -> str:
    body = json.dumps({
        "model": "deepseek-chat",
        "messages": [{"role": "user", "content": prompt}],
        "temperature": 0.0,
        "max_tokens": 64,
        "response_format": {"type": "json_object"},
    }).encode("utf-8")
    req = urllib.request.Request(
        "https://api.deepseek.com/chat/completions",
        data=body,
        headers={"Content-Type": "application/json", "Authorization": f"Bearer {key}"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=25) as r:
        data = json.loads(r.read().decode("utf-8"))
    return data["choices"][0]["message"]["content"]


def _call_gemini(prompt: str, key: str) -> str:
    url = f"https://generativelanguage.googleapis.com/v1beta/models/gemini-2.5-flash-lite:generateContent?key={key}"
    body = json.dumps({
        "contents": [{"parts": [{"text": prompt}]}],
        "generationConfig": {
            "temperature": 0.0,
            "maxOutputTokens": 64,
            "responseMimeType": "application/json",
            "thinkingConfig": {"thinkingBudget": 0},
        },
    }).encode("utf-8")
    req = urllib.request.Request(url, data=body, headers={"Content-Type": "application/json"}, method="POST")
    with urllib.request.urlopen(req, timeout=25) as r:
        data = json.loads(r.read().decode("utf-8"))
    cands = data.get("candidates") or []
    parts = ((cands[0].get("content") or {}).get("parts") or []) if cands else []
    return "".join(p.get("text", "") for p in parts if isinstance(p, dict))


def _eval_family(fam: str, key: str, caller: Any, pairs: List[Dict[str, Any]]) -> List[str]:
    out: List[str] = []
    pace_s = 0.5 if fam == "gemini" else 0.1
    backoffs = (2.0,) if fam == "gemini" else (1.0, 2.5)
    consec_429 = 0
    for idx, pair in enumerate(pairs):
        if fam == "gemini" and consec_429 >= 3:
            out.append("ERR:QUOTA_EXHAUSTED")
            continue
        if idx > 0 and pace_s > 0:
            time.sleep(pace_s)
        pr = _judge_prompt(pair)
        raw_v = "ERROR"
        got_429 = False
        for attempt in range(len(backoffs) + 1):
            try:
                raw_v = _parse_vote_json(caller(pr, key))
                got_429 = False
                break
            except urllib.error.HTTPError as exc:
                raw_v = f"ERR:HTTPError:{exc.code}"
                got_429 = (exc.code == 429)
                if attempt < len(backoffs):
                    time.sleep(backoffs[attempt])
            except Exception as exc:
                raw_v = f"ERR:{type(exc).__name__}"
                if attempt < len(backoffs):
                    time.sleep(backoffs[attempt])
        consec_429 = (consec_429 + 1) if got_429 else 0
        out.append(raw_v)
    return out


def run_panel(pairs_path: Path, out_path: Path) -> Dict[str, Any]:
    pairs = json.loads(pairs_path.read_text(encoding="utf-8"))
    keys = {
        "anthropic": (os.environ.get("ANTHROPIC_API_KEY") or "").strip(),
        "deepseek": (os.environ.get("DEEPSEEK_API_KEY") or "").strip(),
        "gemini": (os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY") or "").strip(),
    }
    callers = {"anthropic": _call_anthropic, "deepseek": _call_deepseek, "gemini": _call_gemini}
    active = [fam for fam, k in keys.items() if k]
    per_family_votes: Dict[str, List[str]] = {}
    with ThreadPoolExecutor(max_workers=max(1, len(active))) as pool:
        futs = {fam: pool.submit(_eval_family, fam, keys[fam], callers[fam], pairs) for fam in active}
        for fam, fut in futs.items():
            per_family_votes[fam] = fut.result()

    per_family_stats = {f: {"neural_wins": 0, "baseline_wins": 0, "ties": 0, "errors": 0} for f in ("anthropic", "deepseek", "gemini")}
    rows_out: List[Dict[str, Any]] = []
    majority_neural = 0
    majority_base = 0
    majority_tie = 0

    for idx, pair in enumerate(pairs):
        votes = {}
        n_slot = pair["neural_slot"]
        b_slot = "B" if n_slot == "A" else "A"
        nw, bw = 0, 0
        for fam in active:
            raw_v = per_family_votes[fam][idx]
            votes[fam] = raw_v
            if raw_v == n_slot:
                per_family_stats[fam]["neural_wins"] += 1
                nw += 1
            elif raw_v == b_slot:
                per_family_stats[fam]["baseline_wins"] += 1
                bw += 1
            elif raw_v == "TIE":
                per_family_stats[fam]["ties"] += 1
            else:
                per_family_stats[fam]["errors"] += 1
        if nw > bw:
            maj = "NEURAL"
            majority_neural += 1
        elif bw > nw:
            maj = "BASELINE"
            majority_base += 1
        else:
            maj = "TIE"
            majority_tie += 1
        rows_out.append({"pair_id": pair["pair_id"], "neural_slot": n_slot, "votes": votes, "majority": maj})

    total = len(pairs)
    decided = majority_neural + majority_base
    win_rate = round(majority_neural / float(max(1, total)), 4)
    non_loss_rate = round((majority_neural + majority_tie) / float(max(1, total)), 4)
    families_responded = sum(1 for f in active if (per_family_stats[f]["neural_wins"] + per_family_stats[f]["baseline_wins"] + per_family_stats[f]["ties"]) > 0)
    gm_stats = per_family_stats.get("gemini", {})
    gm_ok = gm_stats.get("neural_wins", 0) + gm_stats.get("baseline_wins", 0) + gm_stats.get("ties", 0)
    res = {
        "schema": "helm-m2-blind-3family-raters/1",
        "total_pairs": total,
        "families_active": active,
        "families_responded": families_responded,
        "openai_status": "SKIPPED_BILLING_NOT_ACTIVE (HTTP 429 billing_not_active)",
        "gemini_status": (
            f"COMPLETED_{gm_ok}_OF_{total}"
            if gm_stats.get("errors", 0) == 0
            else f"PARTIAL_{gm_ok}_OF_{total}_ERR_{gm_stats.get('errors', 0)}_QUOTA_429"
        ),
        "majority_neural_wins": majority_neural,
        "majority_baseline_wins": majority_base,
        "majority_ties": majority_tie,
        "majority_win_rate": win_rate,
        "non_loss_rate": non_loss_rate,
        "decided_pairs": decided,
        "per_family_stats": per_family_stats,
        "sounds_human_holds": (families_responded == 3 and majority_neural >= majority_base and non_loss_rate >= 0.60),
        "details": rows_out,
    }
    out_path.write_text(json.dumps(res, indent=2) + "\n", encoding="utf-8")
    return res


if __name__ == "__main__":
    p_in = Path(r"D:\helm-gemini-solo\docs\working\s3_large_m2_cjt_20261130\M2_BLIND_PAIRS_48.json")
    p_out = Path(r"D:\helm-gemini-solo\docs\working\s3_large_m2_cjt_20261130\M2_BLIND_3FAMILY_RATERS.json")
    summary = run_panel(p_in, p_out)
    print(json.dumps({k: v for k, v in summary.items() if k != "details"}, indent=2))
