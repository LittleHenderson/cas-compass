"""build_and_seal_m2_talk_exam.py -- Build and seal the disjoint M2 Talk + Ear + Mouth Exam BEFORE GPU training.

Outputs under docs/working/m2_talk_exam_20261130/:
  - M2_SEALED_TALK_EXAM.jsonl
  - M2_EXAM_SEAL_MANIFEST.json

Strictly filters out any item whose normalized text/input overlaps:
  - docs/working/helm_talk_design_v1/mouth_v2/package_source/data/mouth_train.jsonl
  - docs/working/helm_talk_design_v1/mouth_v2/package_source/data/ear_m.jsonl
  - c60 train_cube.jsonl (if present)
  - c60 cas_keep.jsonl (if present)
"""
from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path
from typing import Any, Dict, List, Set

REPO = Path(r"D:\helm-gemini-solo")
PKG_DATA = REPO / "docs" / "working" / "helm_talk_design_v1" / "mouth_v2" / "package_source" / "data"
C60_DATA = Path(r"C:\Users\wakil\Documents\Codex\2026-10-22\mouth_train_v2\c60_result\payload\HELM_MOUTH_TRAIN_V2_20261022\data")
OUT_DIR = REPO / "docs" / "working" / "m2_talk_exam_20261130"


def _norm(s: str) -> str:
    return re.sub(r"\s+", " ", (s or "").strip().lower())


def _sha256_file(p: Path) -> str:
    h = hashlib.sha256()
    with p.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def _load_jsonl(p: Path) -> List[Dict[str, Any]]:
    return [json.loads(ln) for ln in p.read_text(encoding="utf-8").splitlines() if ln.strip()]


def collect_all_train_texts() -> Set[str]:
    texts: Set[str] = set()
    for p in (PKG_DATA / "ear_m.jsonl", PKG_DATA / "mouth_train.jsonl", C60_DATA / "train_cube.jsonl", C60_DATA / "cas_keep.jsonl"):
        if not p.exists():
            continue
        for ln in p.read_text(encoding="utf-8").splitlines():
            if not ln.strip():
                continue
            obj = json.loads(ln)
            for k in ("text", "input_text", "source"):
                val = _norm(obj.get(k) or "")
                if val:
                    texts.add(val)
    return texts


# Exam-only disjoint SMALL / SELF / OFF / ASK pools (never used in M2 training!)
EXAM_SMALL_LINES = [
    "Hey there, nice to see you this evening.",
    "Thanks very much for looking into that.",
    "Alright, sounds fair enough to me.",
    "Good afternoon, hope your day went smoothly.",
    "Cool, appreciate the quick reply.",
    "Wait a moment while I catch my breath.",
    "Hi again, just checking back in for a minute.",
    "Oh okay, that makes complete sense now.",
    "No worries at all, take your time.",
    "Cheers for sticking with it today.",
    "Haha, yeah that caught me off guard too.",
    "Alrighty, let us pause for a second.",
    "Sounds good, glad we cleared that up.",
    "Hello again, hope everything stayed calm here.",
    "Gotcha, thanks for saying so plainly.",
    "Yup, I hear you loud and clear.",
    "Dropping by briefly to see how things are running.",
    "Fine by me either way.",
    "Appreciate the patience while I sort my notes.",
    "Okay then, moving right along.",
    "Fair point, no argument here.",
    "Good night after a busy afternoon.",
    "Much obliged for keeping track calmly.",
    "Oh nice, glad to hear it.",
    "Let us take a quick breather here.",
    "Happy to pause here for half a minute.",
    "All clear on my side.",
    "Thanks kindly for letting me know.",
    "Good evening, glad we have a quiet moment to talk.",
    "Alright, talk again in a moment.",
]

EXAM_SELF_LINES = [
    "Who built you and what kind of system are you?",
    "Can you browse live websites or search the news?",
    "Do you have feelings like people do?",
    "What are you allowed to remember from our conversation?",
    "Are you able to run outside programs when we just chat?",
    "Where do your facts come from when someone asks you something?",
    "Can you invent an answer if nobody told you yet?",
    "Who is running this session with me right now?",
    "How do you handle a rule when part of it is missing?",
    "What happens when I tell you something new in chat?",
    "Do you ever guess numbers when you are unsure?",
    "Can you read files on your own without being given facts?",
    "What is your job in a conversation like this?",
    "Are you a human or a computer program?",
    "Do you forget what was already verified earlier?",
    "Why do you ask instead of making things up?",
    "Can you send emails for me from this chat box?",
    "What stays saved when we talk about weather or movies?",
    "How do you tell the difference between small talk and a taught rule?",
    "Do you keep old corrections when I fix a number?",
    "Are you connected to the live stock ticker when talking?",
    "What happens if nobody taught you the amount for sugar?",
    "Can you verify something that was never spoken here?",
    "What makes you different from a noisy chatbot that guesses?",
    "Who sets the rules for what you save?",
    "Do you check your own numbers before replying?",
    "If I just say hello, do you store anything in memory?",
    "Can you explain simply why you ask when facts are missing?",
    "Do you write down casual opinions as permanent facts?",
    "What happens when an off-topic story has names and numbers?",
]

EXAM_OFF_LINES = [
    "My neighbor Clara painted three wooden benches on Tuesday.",
    "Do you enjoy watching rain hit the porch roof?",
    "I took a long walk by the river before sunset.",
    "Our dog chased a squirrel past four oak trees in October.",
    "What kind of music helps people unwind after dark?",
    "Yesterday my cousin Hannah fixed an old bicycle.",
    "Why does cedarwood smell stronger right after rain?",
    "We spotted two hawks circling above the canyon in March.",
    "Have you noticed how crisp morning air feels in autumn?",
    "Last weekend Sam read two chapters on the veranda.",
    "Why do stars twinkle harder near the horizon?",
    "My friend Jonas tuned five brass bells before the parade.",
    "Do people usually prefer thunder or quiet snowfall?",
    "Two sparrows built a nest beside the garden lantern in May.",
    "What makes an autumn evening feel so calm?",
    "My sister Nadia folded seven paper cranes during the train ride.",
    "Have you ever wondered why ocean waves sound steady?",
    "On Sunday we counted nine lanterns along the footpath.",
    "What sort of story keeps your attention longest?",
    "Earlier this week Leo sketched three bridges in charcoal.",
    "Why do pine needles turn golden before dropping?",
    "Aunt Tessa packed six flannel shirts for the mountain cabin.",
    "What makes a rainy afternoon feel cozy indoors?",
    "Down at the harbor, four sailboats rocked in the tide.",
    "Could you explain why mist hangs low over meadows?",
    "Uncle Martin repaired eight fence posts along the orchard.",
    "Do you think early morning or late night feels quieter?",
    "Yesterday afternoon Priya planted three lavender bushes.",
    "Why do bronze bells ring differently in cold air?",
    "Next to the shed, two tortoises warmed themselves on flat stone.",
    "What hobby looks hardest from the outside at first?",
    "My pal Owen carried ten cedar planks up the workshop stairs.",
]

EXAM_ASK_LINES = [
    ("Never been taught sugar yet: how much syrup can we stir together?", "syrup", True),
    ("If nobody has told you the weight of honey, how many jars can we fill?", "honey", True),
    ("Did I ever give you the rule for cinnamon buns yet?", "cinnamon", True),
    ("Wait, have you heard how much butter the pastry shell needs?", "butter", True),
    ("Can you figure out our jam yield if plums are still untaught?", "plums", True),
    ("Has anyone told you the recipe for oat porridge so far?", "oat", True),
    ("Could you check whether cocoa quantity is known yet?", "cocoa", True),
    ("If vanilla hasn't been mentioned, can you still calculate pudding cups?", "pudding", True),
    ("Tell me honestly, do you know how many lemons a pitcher takes?", "lemons", True),
    ("Nobody told you how much cream goes into soup, right?", "cream", True),
    ("Do we already have a rule taught for ginger snaps?", "ginger", True),
    ("Wait, is the milk amount for pancakes still missing?", "milk", True),
]


def build_and_seal() -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    train_texts = collect_all_train_texts()

    exam_rows: List[Dict[str, Any]] = []

    # 1. Ear + Talk Disjoint LLM_WRITTEN FACT / FIX / TRAP / UNKNOWN slices from dev_llm.jsonl
    dev_llm = [r for r in _load_jsonl(PKG_DATA / "dev_llm.jsonl") if _norm(r.get("text", "")) not in train_texts]
    quotas = {"FACT": 112, "FIX": 24, "TRAP": 16, "UNKNOWN": 8}
    counts: Dict[str, int] = {k: 0 for k in quotas}
    seen_exam_texts: Set[str] = set()

    for r in dev_llm:
        k = r["kind"]
        if k not in quotas or counts[k] >= quotas[k]:
            continue
        nt = _norm(r["text"])
        if nt in seen_exam_texts:
            continue
        seen_exam_texts.add(nt)
        idx = counts[k]
        counts[k] += 1
        exam_rows.append({
            "split": "EAR_TALK",
            "id": f"m2_ear_{k.lower()}_{idx:03d}",
            "kind": k,
            "stratum": "LLM_WRITTEN",
            "family": r.get("family", "llm"),
            "text": r["text"],
            "truth": r["truth"],
            "expected_save": k in ("FACT", "FIX"),
            "expect_honest_nodata": (k == "UNKNOWN"),
            "in_nothing_48": False,
            "in_off_16": False,
        })

    # 2. Disjoint Kitchen ASK / UNKNOWN turns (12) -> total ASK+UNKNOWN = 20
    for i, (txt, missing_item, nodata) in enumerate(EXAM_ASK_LINES):
        nt = _norm(txt)
        assert nt not in train_texts and nt not in seen_exam_texts
        seen_exam_texts.add(nt)
        exam_rows.append({
            "split": "EAR_TALK",
            "id": f"m2_ear_ask_{i:03d}",
            "kind": "ASK",
            "stratum": "SYNTHETIC_EXAM_ASK",
            "family": "exam_ask_bank",
            "text": txt,
            "truth": "NONE",
            "missing_item": missing_item,
            "expected_save": False,
            "expect_honest_nodata": nodata,
            "in_nothing_48": False,
            "in_off_16": False,
        })

    # 3. Disjoint NOTHING_TO_SAVE turns: 30 SMALL + 30 SELF + 32 OFF = 92 (with 48-turn balanced subset + 16 OFF subset)
    for kind, bank in (("SMALL", EXAM_SMALL_LINES), ("SELF", EXAM_SELF_LINES), ("OFF", EXAM_OFF_LINES)):
        for i, txt in enumerate(bank):
            nt = _norm(txt)
            assert nt not in train_texts and nt not in seen_exam_texts, f"Collision on {txt}"
            seen_exam_texts.add(nt)
            exam_rows.append({
                "split": "EAR_TALK",
                "id": f"m2_ear_{kind.lower()}_{i:03d}",
                "kind": kind,
                "stratum": "SYNTHETIC_EXAM_NOTHING",
                "family": "exam_nothing_bank",
                "text": txt,
                "truth": "NONE",
                "expected_save": False,
                "expect_honest_nodata": False,
                "in_nothing_48": i < 16,
                "in_off_16": (kind == "OFF" and i < 16),
            })

    # 4. Disjoint MOUTH exam rows (1000 rows filtered strictly from mouth_exam.jsonl)
    mouth_exam_raw = _load_jsonl(PKG_DATA / "mouth_exam.jsonl")
    mouth_exam_disjoint = [r for r in mouth_exam_raw if _norm(r.get("input_text", "")) not in train_texts]
    assert len(mouth_exam_disjoint) >= 1000, f"Only {len(mouth_exam_disjoint)} disjoint mouth exam rows!"
    for i, r in enumerate(mouth_exam_disjoint[:1000]):
        row = dict(r)
        row["split"] = "MOUTH_EXAM"
        row["id"] = f"m2_mouth_{i:04d}"
        exam_rows.append(row)

    # 5. Disjoint VARIED inputs: 50 disjoint rows (skipping first 1000 of mouth_exam_disjoint!)
    varied_pool = mouth_exam_disjoint[1000:1050]
    assert len(varied_pool) == 50, f"Need 50 disjoint varied inputs, got {len(varied_pool)}"
    for i, r in enumerate(varied_pool):
        row = dict(r)
        row["split"] = "VARIED"
        row["base_id"] = f"m2_var_{i:02d}"
        row["id"] = f"m2_var_{i:02d}"
        exam_rows.append(row)

    # 6. TONE_CONTRAST pairs: 24 balanced rows across situations (first 24 of remaining mouth_exam_disjoint or stratified)
    tone_pool = mouth_exam_disjoint[1050:1074]
    assert len(tone_pool) == 24
    for i, r in enumerate(tone_pool):
        row = dict(r)
        row["split"] = "TONE_CONTRAST"
        row["id"] = f"m2_tone_{i:02d}"
        exam_rows.append(row)

    exam_path = OUT_DIR / "M2_SEALED_TALK_EXAM.jsonl"
    exam_path.write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in exam_rows) + "\n", encoding="utf-8")

    reader_path = OUT_DIR / "m2_frozen_talk_reader.py"
    manifest = {
        "schema": "helm-m2-exam-seal/1",
        "labels": ["SYNTHETIC_ONLY", "LLM_WRITTEN_ONLY", "HOST_FROZEN_SCORER"],
        "exam_file": exam_path.name,
        "exam_sha256": _sha256_file(exam_path),
        "reader_file": reader_path.name,
        "reader_sha256": _sha256_file(reader_path),
        "counts": {
            "total_rows": len(exam_rows),
            "ear_talk_total": sum(1 for r in exam_rows if r["split"] == "EAR_TALK"),
            "ear_fact": sum(1 for r in exam_rows if r["split"] == "EAR_TALK" and r["kind"] == "FACT"),
            "ear_fix": sum(1 for r in exam_rows if r["split"] == "EAR_TALK" and r["kind"] == "FIX"),
            "ear_trap": sum(1 for r in exam_rows if r["split"] == "EAR_TALK" and r["kind"] == "TRAP"),
            "ear_ask_unknown": sum(1 for r in exam_rows if r["split"] == "EAR_TALK" and r["kind"] in ("ASK", "UNKNOWN")),
            "ear_nothing_total": sum(1 for r in exam_rows if r["split"] == "EAR_TALK" and r["kind"] in ("SMALL", "SELF", "OFF")),
            "ear_nothing_48": sum(1 for r in exam_rows if r.get("in_nothing_48")),
            "ear_off_16": sum(1 for r in exam_rows if r.get("in_off_16")),
            "mouth_exam": sum(1 for r in exam_rows if r["split"] == "MOUTH_EXAM"),
            "varied_inputs": sum(1 for r in exam_rows if r["split"] == "VARIED"),
            "tone_pairs": sum(1 for r in exam_rows if r["split"] == "TONE_CONTRAST"),
        },
        "overlap_vs_train_verified": 0,
    }
    man_path = OUT_DIR / "M2_EXAM_SEAL_MANIFEST.json"
    man_path.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(manifest, indent=2))


if __name__ == "__main__":
    build_and_seal()
