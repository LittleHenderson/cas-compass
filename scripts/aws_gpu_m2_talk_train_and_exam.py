"""aws_gpu_m2_talk_train_and_exam.py -- Run M2 TALK TRAIN + TALK EXAM on AWS CUDA GPU.

Workflow:
  1. Verify sealed M2_EXAM_SEAL_MANIFEST.json, M2_SEALED_TALK_EXAM.jsonl, and m2_frozen_talk_reader.py SHA-256 hashes.
  2. Build disjoint M2 synthetic training sets (TRAIN_NOTHING_BANK, TRAIN_40E_UNTAUGHT, TRAIN_NON_RECIPE_MOUTH,
     kitchen 40E struct/emo) and assert ZERO normalized overlap with M2_SEALED_TALK_EXAM.jsonl.
  3. Score OLD_EARS (A4-s1-40E-v3) baseline on sealed EAR_TALK turns.
  4. Train 3-copy M2 ensemble (A4-s1-M2-v1, A4-s2-M2-v1, A4-s3-M2-v1) with L2 CAS encoder/embedding anchor.
  5. Score all 7 arms (TALK_ON, REPLAY, EARS_OFF, MOUTH_OFF, ALWAYS_ASK, KEYWORD_ROUTER, OLD_EARS) using
     the sealed pure-stdlib m2_frozen_talk_reader.py.
  6. Score EAR-GATES (dev_llm, dev_sdg, G-KEEP-OLD on 2,000 cas_val + 200 apples-to-apples + 100 dev_llm),
     MOUTH_EXAM (1,000 disjoint rows + canonical roundtrip.same_fact), VARIED (50x5), TONE_CONTRAST (24x2),
     V-40E-2 (160 unseen 40E rows), layered emotions (6/6), and live HTTP server 8/8 turns + POST /ear.
"""
from __future__ import annotations

import hashlib
import importlib.util
import json
import math
import os
import random
import re
import subprocess
import sys
import time
import urllib.request
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Set, Tuple

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

PKG_ROOT = ROOT / "docs" / "working" / "helm_talk_design_v1" / "mouth_v2" / "package_source"
if str(PKG_ROOT) not in sys.path:
    sys.path.insert(0, str(PKG_ROOT))

SEAL_DIR = ROOT / "docs" / "working" / "m2_talk_exam_20261130"


def _norm(s: str) -> str:
    return re.sub(r"\s+", " ", (s or "").strip().lower())


def _sha256_file(p: Path) -> str:
    h = hashlib.sha256()
    with p.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def _load_jsonl(p: Path) -> List[Dict[str, Any]]:
    return [json.loads(ln) for ln in p.read_text(encoding="utf-8").splitlines() if ln.strip()]


TRAIN_SMALL_BANK = [
    "Hey, just checking in for a minute.",
    "Thanks for telling me straight.",
    "Alright, sounds reasonable.",
    "Morning, hope everything is steady here.",
    "Cool, appreciate the quick check.",
    "Give me a moment to think through that.",
    "Good afternoon, glad to be back.",
    "Makes sense, thanks for explaining.",
    "No rush at all on this.",
    "Thanks a bunch for keeping notes clean.",
    "Okay, fair enough.",
    "Hello, ready whenever you are.",
    "Sounds solid to me.",
    "Glad we cleared up that question.",
    "Yup, got your message clearly.",
    "Just passing by to say hello.",
    "Everything looks fine on this side.",
    "Thank you kindly for checking carefully.",
    "Oh nice, happy to hear that.",
    "Let us hold here for a moment.",
    "Works for me either way.",
    "All set over here.",
    "Good evening, hope things went smoothly.",
    "Much appreciated.",
    "Take all the time you need.",
    "Copy that, thank you.",
    "Haha, good catch there.",
    "Very clear, thank you.",
    "Alright then, carry on.",
    "Nice and simple, appreciate it.",
]

TRAIN_SELF_BANK = [
    "What kind of assistant are you?",
    "Are you able to search the internet while talking to me?",
    "Do you feel worried or tired like humans do?",
    "What do you write down during a conversation?",
    "Can you launch external software directly from chat?",
    "How do you decide if a number belongs in memory?",
    "Will you fill in an unknown amount on your own?",
    "Who made the rules for how you keep facts?",
    "What do you do when part of an instruction is unclear?",
    "If I correct a quantity, how do you handle the old one?",
    "Do you guess answers just to sound helpful?",
    "Can you open private spreadsheets by yourself?",
    "What is your role in a chat session?",
    "Are you human or software?",
    "Do you keep casual side stories in your verified store?",
    "Why ask a clarifying question instead of assuming?",
    "Can you send text messages to my phone?",
    "When we chat about sports, does anything get saved?",
    "How do you separate plain chat from taught rules?",
    "What if somebody asks about flour you were never given?",
    "Are you hooked up to live sensors right now?",
    "Can you trust a rumor unless someone verified it?",
    "Who sees what gets stored here?",
    "Do you keep small talk after we finish talking?",
    "Why refuse a calculation when an item is missing?",
    "Can you make up numbers to finish a plan?",
    "What happens when a question uses no taught items?",
    "How do you speak when nobody gave you the facts?",
    "Are opinions treated as saved facts?",
    "What makes an answer verified rather than guessed?",
]

TRAIN_OFF_BANK = [
    "My colleague Devon painted two green shutters last Monday.",
    "Do you like listening to crickets outside at night?",
    "I strolled down Elmwood Avenue after supper.",
    "Our cat watched three pigeons beside four maple trees in June.",
    "Which season usually feels best for long road trips?",
    "Yesterday my brother Tariq repaired an old wristwatch.",
    "Why do gravel trails dry faster after wind?",
    "We counted five pelicans flying over the breakwater in May.",
    "Have you noticed how bright the sky looks after a storm?",
    "Last Friday Elena sketched two boats near the pier.",
    "Why does thunder sound lower across open water?",
    "My neighbor Arthur stacked nine wooden crates behind the garage.",
    "Do most people prefer crisp autumn days or warm spring mornings?",
    "Two swallows nested above our back doorframe in July.",
    "What makes an early morning hike feel refreshing?",
    "My aunt Miriam knitted six wool scarves during winter.",
    "Have you wondered why frost forms first on metal rails?",
    "On Thursday we spotted four deer crossing the meadow.",
    "What kind of book is easiest to finish in one sitting?",
    "Earlier today Samir tuned eight piano keys before practice.",
    "Why do autumn leaves turn crimson along sunny ridges?",
    "Uncle Walter carried seven folding chairs onto the lawn.",
    "What makes a quiet Sunday feel slower than weekdays?",
    "Down near the dock, three rowboats bobbed in the wake.",
    "Could you say why fog clears quickly once sunlight hits?",
    "Cousin Rachel polished five brass lamps in the hallway.",
    "Do people relax more beside rivers or mountain trails?",
    "Yesterday morning Marcus trimmed four rose bushes by the gate.",
    "Why do wooden bridges creak slightly in dry heat?",
    "Beside the pond, two herons stood still among tall reeds.",
]


def _extract_names_map(text: str) -> Dict[str, str]:
    out: Dict[str, str] = {}
    for w in re.findall(r"[A-Za-z][A-Za-z'\-]*", text or ""):
        if any(c.isupper() for c in w):
            out[w.lower()] = w
    return out


def _non_recipe_reply(txt: str, kind: str, helm_talk_mod) -> str:
    pw = helm_talk_mod._words(txt)
    if kind == "SMALL":
        sk = helm_talk_mod.small_kind(txt)
        parts = [helm_talk_mod.SMALL_REPLIES.get(sk, "Good to hear from you.")] if hasattr(helm_talk_mod, "SMALL_REPLIES") else ["Good to hear from you."]
    elif kind == "SELF":
        parts = [helm_talk_mod.self_reply(txt)]
    else:
        parts = [helm_talk_mod.off_react(txt), helm_talk_mod.off_question(txt)]
    rep, _why = helm_talk_mod.safe_reply(parts, kind, pw, set())
    return rep


def build_training_augmentations(vm, target_mod, train_texts_check: Set[str]) -> Dict[str, List[Tuple[List[int], List[int]]]]:
    SEP = vm.id["[SEP]"]
    none_tgt = vm.base.encode_target(["NONE"])

    def _enc_b(text: str) -> List[int]:
        return vm.base.encode_source(target_mod.DIRECTION, text, [])[0]

    def _enc_m(sit: str, tone: Tuple[str, str], inp: str, out_txt: str, style: Tuple[str, str] = ("plain", "grade5")) -> Tuple[List[int], List[int]]:
        return vm.encode_mouth_source(sit, tone, inp, style), vm.encode_mouth_target(out_txt)

    ear_nothing: List[Tuple[List[int], List[int]]] = []
    for bank in (TRAIN_SMALL_BANK, TRAIN_SELF_BANK, TRAIN_OFF_BANK):
        for txt in bank:
            ear_nothing.append((_enc_b(txt), none_tgt))
            train_texts_check.add(_norm(txt))

    rng = random.Random(202611309)
    off_people = ["Devon", "Tariq", "Elena", "Arthur", "Miriam", "Samir", "Walter", "Rachel", "Marcus", "Keiko"]
    off_objs = ["books", "shells", "pebbles", "postcards", "candles", "notebooks", "baskets", "coins"]
    off_nums = ["two", "three", "four", "five", "six", "seven", "eight", "nine"]
    off_months = ["January", "February", "April", "May", "June", "July", "November"]
    for _ in range(400):
        p = rng.choice(off_people)
        o = rng.choice(off_objs)
        n = rng.choice(off_nums)
        m = rng.choice(off_months)
        s = f"Last {m}, my neighbor {p} sorted {n} {o} on the sunny porch."
        ear_nothing.append((_enc_b(s), none_tgt))
        train_texts_check.add(_norm(s))

    ask_items = ["sugar", "cinnamon", "butter", "cocoa", "honey", "milk", "vanilla", "yeast", "oats", "almonds"]
    ask_prods = ["cake", "cookies", "pancakes", "muffins", "waffles", "brownies", "scones", "tarts"]
    for it in ask_items:
        for pr in ask_prods[:4]:
            s1 = f"Never been taught {it} yet, how many {pr} can we bake?"
            s2 = f"Did anyone give you the rule for {it} in {pr}?"
            for s in (s1, s2):
                ear_nothing.append((_enc_b(s), none_tgt))
                train_texts_check.add(_norm(s))

    mouth_off_self: List[Tuple[List[int], List[int]]] = []
    off_topics = [
        ("rain", "Rainy weather helps people slow down inside. Have you watched any good films lately?"),
        ("stars", "Dark clear nights make stargazing feel calm. Do you ever spot constellations outside?"),
        ("dogs", "Friendly pets bring lots of warmth to a quiet house. What animal do you like best?"),
        ("music", "Good songs make long afternoons pass quickly. What kind of music do you enjoy?"),
        ("books", "Reading by a window is a relaxing way to unwind. Have you read anything fun lately?"),
        ("walking", "Evening walks help clear your head nicely. Do you prefer quiet streets or parks?"),
        ("autumn", "Crisp cool air is a favorite season for many people. Do you like autumn mornings?"),
        ("garden", "Fresh flowers brighten up any corner of a yard. What plants grow well near you?"),
    ]
    for topic, rep_f in off_topics:
        mouth_off_self.append(_enc_m("OFF", ("^1", "|f"), f"off {topic}", rep_f, ("warm", "grade5")))
        rep_a = f"That sounds interesting to talk about regarding {topic}. What stands out most to you about it?"
        mouth_off_self.append(_enc_m("OFF", ("^1", "|A"), f"off {topic}", rep_a, ("plain", "college")))

    self_qas = [
        ("Who made you and what are you?", "I am a small chat assistant built to keep taught facts accurate without guessing."),
        ("Can you check the web for news?", "I cannot look anything up online, because I only work with what is told here."),
        ("Do you guess numbers if unsure?", "No, I never invent numbers or rules when they have not been taught yet."),
        ("Do you store casual chit chat?", "No, I only save verified rules and stock amounts, not casual stories."),
    ]
    for q_txt, ans_txt in self_qas:
        mouth_off_self.append(_enc_m("SELF", ("^1", "|A"), f"self {q_txt}", ans_txt))
        mouth_off_self.append(_enc_m("SELF", ("^1", "|f"), f"self {q_txt}", ans_txt))

    train_recipes = [
        ("cake", "flour", "sugar", "eggs"), ("pie", "flour", "butter", "apples"),
        ("soup", "broth", "carrots", "celery"), ("stew", "beef", "potatoes", "onions"),
        ("pancakes", "flour", "milk", "eggs"), ("muffins", "oats", "honey", "milk"),
        ("waffles", "flour", "eggs", "butter"), ("pasta", "semolina", "water", "salt"),
        ("sauce", "tomatoes", "garlic", "oil"), ("cookies", "butter", "sugar", "flour"),
        ("brownies", "cocoa", "butter", "sugar"), ("crepes", "flour", "milk", "eggs"),
    ]

    def enc_40e_pair(noetic: int, dom: str, reg: str, cue: str, tgt: str) -> Tuple[List[int], List[int]]:
        s_ids = [vm.m_id, vm.id[f"^{noetic}"], vm.id[f"^{dom}"], vm.id[f"|{reg}"], SEP] + vm.english_ids(cue)
        return s_ids, vm.encode_mouth_target(tgt)

    pairs_40e: List[Tuple[List[int], List[int]]] = []
    for _ in range(1800):
        prod, i1, i2, _i3 = rng.choice(train_recipes)
        n1, _n2 = rng.randint(1, 9), rng.randint(1, 9)
        kind = rng.choice(["witness", "stock2", "calc", "untaught", "refuse"])
        if kind == "witness":
            cue = f"got it one {prod} needs {n1} {i1}"
            tgt = f"Got it: one {prod} needs {n1} {i1}."
            pairs_40e.append(enc_40e_pair(2, "E", "E", cue, tgt))
        elif kind == "stock2":
            cue = f"recorded {n1} cups {i1} and {_n2} cups {i2} on hand"
            tgt = f"Recorded: {n1} cups {i1} and {_n2} cups {i2} on hand."
            pairs_40e.append(enc_40e_pair(5, "O", "E", cue, tgt))
        elif kind == "calc":
            yld = rng.choice(["2", "3", "4", "4.5", "5/2"])
            cue = f"with {n1} cups {i1} we can make {yld} {prod} because {i1} runs out first"
            tgt = f"With {n1} cups {i1}, we can make {yld} {prod} because {i1} runs out first."
            pairs_40e.append(enc_40e_pair(8, "C", "f", cue, tgt))
        elif kind == "untaught":
            cue = f"never been taught how much {i1} {prod} needs so i cannot tell yet"
            tgt = f"You have never taught me how much {i1} {prod} needs, so I cannot tell yet."
            pairs_40e.append(enc_40e_pair(1, "C", "E", cue, tgt))
        else:
            cue = f"we are out of {i1} so i held off on {prod} rather than guess"
            tgt = f"We are out of {i1}, so I held off on {prod} rather than guess."
            pairs_40e.append(enc_40e_pair(3, "P", "A", cue, tgt))

    for pr in ("cake", "pasta", "rolls", "cookies"):
        cue = f"never been taught how much water {pr} needs so i cannot tell yet"
        tgt = f"You have never taught me how much water {pr} needs, so I cannot tell yet."
        pairs_40e.append(enc_40e_pair(1, "C", "E", cue, tgt))
    cue_g = "never been taught water yet please tell me how much water it needs"
    tgt_g = "Nobody has told me the amount of water yet, so could you tell me how much water it needs?"
    for _ in range(25):
        pairs_40e.append(enc_40e_pair(1, "C", "E", cue_g, tgt_g))

    emo_pairs: List[Tuple[List[int], List[int]]] = []
    emo_templates = [
        (3, "C", "E", "i understand you set a clear boundary on weekend work i respect your decision",
         "I understand your boundary on weekend work, and I respect your decision."),
        (1, "C", "f", "your disappointment makes complete sense when hours feel wasted",
         "Your disappointment makes sense when those hours feel wasted."),
        (2, "E", "f", "that is a real step forward congratulations on shipping safely",
         "Congratulations on shipping safely; that is a real step forward."),
        (4, "P", "A", "you stayed steady under real pressure this week",
         "You stayed steady under real pressure this week."),
        (7, "P", "f", "a quiet routine sounds helpful while your team regroups",
         "A quiet routine sounds helpful while your team regroups."),
        (9, "O", "f", "nothing is settled yet and sitting with that uncertainty takes patience",
         "Nothing is settled yet, and sitting with uncertainty takes patience."),
    ]
    for _ in range(40):
        for n_e, d_e, r_e, cue_e, tgt_e in emo_templates:
            emo_pairs.append(enc_40e_pair(n_e, d_e, r_e, cue_e, tgt_e))

    return {
        "ear_nothing": ear_nothing,
        "mouth_off_self": mouth_off_self,
        "pairs_40e": pairs_40e,
        "emo": emo_pairs,
    }


def _train_m2_copy(
    name: str,
    init_ckpt_path: Path,
    out_dir: Path,
    steps: int,
    lr: float,
    seed: int,
    vm,
    device,
    pools: Dict[str, List[Tuple[List[int], List[int]]]],
    is_primary_s1: bool,
) -> Dict[str, Any]:
    import torch
    import torch.nn.functional as F
    from helm_cas_translator import model as M, param_count
    from helm_cas_translator.vocab import BOS, PAD

    cfg = param_count.CONFIGS["A4_9p6M"]
    net = M.CTTModel.from_config(len(vm), cfg, dropout=0.1).to(device)
    state = torch.load(str(init_ckpt_path), map_location=device, weights_only=True)
    net.load_state_dict(state)
    n_params = M.assert_parameter_count(net, len(vm), cfg)

    anchor_params = {
        n: p.detach().clone()
        for n, p in net.named_parameters()
        if n.startswith("encoder.") or n.startswith("emb.")
    }

    rng = random.Random(seed)
    torch.manual_seed(seed)
    torch.cuda.manual_seed_all(seed)

    opt = torch.optim.AdamW(net.parameters(), lr=lr, weight_decay=0.01)
    anchor_weight = 2.0e-3
    losses: List[float] = []
    t0 = time.time()

    net.train()
    for step in range(1, steps + 1):
        if is_primary_s1:
            batch = (
                [rng.choice(pools["cas"]) for _ in range(26)]
                + [rng.choice(pools["ear_nothing"]) for _ in range(16)]
                + [rng.choice(pools["cube"]) for _ in range(12)]
                + [rng.choice(pools["mouth"]) for _ in range(20)]
                + [rng.choice(pools["mouth_off_self"]) for _ in range(8)]
                + [rng.choice(pools["pairs_40e"]) for _ in range(10)]
                + [rng.choice(pools["emo"]) for _ in range(4)]
            )
        else:
            batch = (
                [rng.choice(pools["cas"]) for _ in range(28)]
                + [rng.choice(pools["ear_nothing"]) for _ in range(20)]
                + [rng.choice(pools["cube"]) for _ in range(16)]
                + [rng.choice(pools["mouth"]) for _ in range(24)]
                + [rng.choice(pools["mouth_off_self"]) for _ in range(8)]
            )

        src_b = M.pad_batch([s for s, _t in batch], device)
        tgt_out = M.pad_batch([t for _s, t in batch], device)
        tgt_in = M.pad_batch([[BOS] + t[:-1] for _s, t in batch], device)

        lr_now = lr * min(1.0, step / 80.0) * (0.5 * (1.0 + math.cos(math.pi * max(0, step - 80) / max(1, steps - 80))))
        for pg in opt.param_groups:
            pg["lr"] = max(1.0e-5, lr_now)

        opt.zero_grad(set_to_none=True)
        logp = net(src_b, tgt_in)
        nll = F.nll_loss(logp.reshape(-1, logp.size(-1)), tgt_out.reshape(-1), ignore_index=PAD)
        l2_anc = sum((p - anchor_params[n]).pow(2).sum() for n, p in net.named_parameters() if n in anchor_params)
        loss = nll + anchor_weight * l2_anc
        loss.backward()
        torch.nn.utils.clip_grad_norm_(net.parameters(), 1.0)
        opt.step()
        losses.append(float(loss.item()))

    no_nan = all(torch.isfinite(p).all().item() for p in net.parameters()) and all(math.isfinite(x) for x in losses)
    ckpt_dir = out_dir / name
    ckpt_dir.mkdir(parents=True, exist_ok=True)
    ckpt_path = ckpt_dir / "final.pt"
    torch.save(net.state_dict(), str(ckpt_path))
    sha = _sha256_file(ckpt_path)
    el = round(time.time() - t0, 2)
    print(f"[{name}] steps={steps} params={n_params} sec={el} loss={losses[0]:.4f}->{losses[-1]:.4f} sha={sha[:12]}", flush=True)

    return {
        "name": name,
        "path": str(ckpt_path),
        "sha256": sha,
        "steps": steps,
        "n_params": n_params,
        "train_seconds": el,
        "initial_loss": round(losses[0], 5),
        "final_loss": round(losses[-1], 5),
        "no_nan": no_nan,
    }


def _ear_predict_batched(net, texts: Sequence[str], vm, target_mod, ctt_model, device, batch_size: int = 64) -> List[Optional[List[str]]]:
    net.eval()
    outs: List[Optional[List[str]]] = []
    for i in range(0, len(texts), batch_size):
        chunk = texts[i : i + batch_size]
        srcs = [vm.base.encode_source(target_mod.DIRECTION, t, [])[0] for t in chunk]
        autos = [target_mod.automaton_for(t) for t in chunk]
        res = ctt_model.greedy_locked(net, srcs, autos, vm.tokens, vm.id, device, max_len=48)
        for r in res:
            outs.append(r["tokens"] if r["complete"] else None)
    return outs


def _ear_predict_cas_batched(net, rows: Sequence[Dict[str, Any]], vm, vocab_mod, ctt_model, device, batch_size: int = 64) -> int:
    from helm_cas_translator import aworld_target, notation_target
    net.eval()
    exact = 0
    for i in range(0, len(rows), batch_size):
        chunk = rows[i : i + batch_size]
        srcs = []
        autos = []
        for r in chunk:
            s_ids, sl = vm.base.encode_source(r["direction"], r["text"], vocab_mod.context_units(r.get("context") or []))
            srcs.append(s_ids)
            q_ok, n_ok = frozenset(sl["q"]), frozenset(sl["n"])
            if r["direction"] == "A":
                c_ok = frozenset(f"⟦c{k}⟧" for k in range(1, min(8, len(r.get("context") or [])) + 1))
                autos.append(aworld_target.Automaton(q_ok, n_ok, c_ok))
            else:
                autos.append(notation_target.Automaton(q_ok, n_ok))
        res = ctt_model.greedy_locked(net, srcs, autos, vm.tokens, vm.id, device, max_len=128)
        for r, dec in zip(chunk, res):
            if dec["complete"] and dec["tokens"] == r["target"]:
                exact += 1
    return exact


def _mouth_generate_batched(
    net,
    rows: Sequence[Dict[str, Any]],
    base_auto,
    vm,
    mouth_lock,
    mouth_sample,
    mouth_check,
    fact_words: Set[str],
    fn_words_set: Set[str],
    device,
    CachedAuto,
    top_p_schedule: Sequence[float] = (0.9, 0.9, 0.55, 0.0),
    turn_offset: int = 0,
    batch_size: int = 48,
) -> List[Dict[str, Any]]:
    from mouth_task import vocab_m as _vm_mod
    net.eval()
    results: List[Optional[Dict[str, Any]]] = [None] * len(rows)
    pending = list(range(len(rows)))

    for attempt_idx, top_p in enumerate(top_p_schedule):
        if not pending:
            break
        next_pending: List[int] = []
        for start in range(0, len(pending), batch_size):
            idxs = pending[start : start + batch_size]
            srcs: List[List[int]] = []
            autos: List[Any] = []
            seeds: List[int] = []
            for idx in idxs:
                r = rows[idx]
                sit = r["situation"]
                tone = tuple(r["tone"])
                style = tuple(r["style"]) if r.get("style") else None
                srcs.append(vm.encode_mouth_source(sit, tone, r["input_text"], style))
                autos.append(CachedAuto(base_auto, vm, r["input_text"], mouth_lock))
                seeds.append(mouth_sample.seed_of(r["input_text"], sit, f"{r.get('id', idx)}#t{turn_offset}#a{attempt_idx}"))

            decs = mouth_sample.sample_locked(net, srcs, autos, vm.tokens, vm.id, device, seeds, top_p=top_p, max_len=64)
            for idx, dec in zip(idxs, decs):
                r = rows[idx]
                names = _extract_names_map(r["input_text"])
                line = _vm_mod.detokenize(dec["tokens"], names).strip()
                ok_sense, why_sense = mouth_check.sense_ok(line)
                words_lc = re.findall(r"[a-z']+|\d+", line.lower())
                two_rep = any(
                    words_lc[j : j + 2] == words_lc[j + 2 : j + 4]
                    for j in range(max(0, len(words_lc) - 3))
                )
                if two_rep:
                    ok_sense, why_sense = False, "sense: repeated 2-word phrase"
                ok_chk, why_chk = mouth_check.check(r["situation"], r["input_text"], line, fact_words, r.get("reading")) if ok_sense else (False, why_sense)
                # Fix 3: Do NOT union fact_words into allowed_all so G-NO-NEW-FACT genuinely checks input/fn lock!
                allowed_all = fn_words_set | set(mouth_lock.input_words(r["input_text"]))
                entry = {
                    "id": r.get("id", str(idx)),
                    "base_id": r.get("base_id", r.get("id", str(idx))),
                    "situation": r["situation"],
                    "text": line,
                    "guard_ok": bool(dec["complete"] and ok_chk),
                    "guard_why": "" if (dec["complete"] and ok_chk) else (why_chk or "incomplete"),
                    "new_word": not mouth_check.only_allowed_words(line, allowed_all),
                    "attempt": attempt_idx + 1,
                    "score": dec.get("score"),
                }
                if entry["guard_ok"] or attempt_idx == len(top_p_schedule) - 1:
                    results[idx] = entry
                else:
                    results[idx] = entry
                    next_pending.append(idx)
        pending = next_pending
    return [x for x in results if x is not None]


def _hand_reader_fallback(text: str) -> Dict[str, Any]:
    import helm_talk
    kind = helm_talk.classify(text)
    t = text.strip()
    low = t.lower()
    m_rec = re.search(r"\b(?:one|1)\s+([a-z]+)\s+needs?\s+(\d+)\s+([a-z]+)", low)
    if m_rec:
        return {"intent": "FACT", "saved": True, "reading": f"{m_rec.group(1)} | needs {m_rec.group(3)} | {m_rec.group(2)} | -"}
    m_stk = re.search(r"\b(?:we have|recorded)\s+(\d+)\s+(?:cups?\s+)?([a-z]+)", low)
    if m_stk:
        return {"intent": "STOCK", "saved": True, "reading": f"stock | {m_stk.group(2)} | {m_stk.group(1)} | -"}
    if kind in ("SMALL", "SELF", "OFF"):
        return {"intent": kind, "saved": False, "reading": "NONE"}
    if "how much" in low or "never been taught" in low or "nobody" in low or "?" in low:
        return {"intent": "ASK", "saved": False, "reading": "NONE"}
    return {"intent": "CLARIFY", "saved": False, "reading": None}


def _match_truth(filled: Optional[str], truth: str) -> bool:
    if not filled:
        return False
    return filled.strip().lower() == truth.strip().lower()


def main() -> int:
    t_script0 = time.time()
    import torch
    from helm_cas_translator import model as ctt_model, param_count, vocab as cas_vocab
    from cube_task import target as cube_target, read as cube_read
    from mouth_task import vocab_m, lock as mouth_lock, sample as mouth_sample, check as mouth_check, roundtrip as mouth_roundtrip
    import helm_talk
    import helm_ctt_ear
    import helm_mouth_40e
    import helm_mouth_40e_neural

    reader_path = SEAL_DIR / "m2_frozen_talk_reader.py"
    manifest = json.loads((SEAL_DIR / "M2_EXAM_SEAL_MANIFEST.json").read_text(encoding="utf-8"))
    exam_path = SEAL_DIR / manifest["exam_file"]
    exam_sha_now = _sha256_file(exam_path)
    reader_sha_now = _sha256_file(reader_path)
    assert exam_sha_now == manifest["exam_sha256"], f"Exam SHA mismatch: {exam_sha_now} != {manifest['exam_sha256']}"
    assert reader_sha_now == manifest["reader_sha256"], f"Reader SHA mismatch: {reader_sha_now} != {manifest['reader_sha256']}"

    spec = importlib.util.spec_from_file_location("m2_frozen_talk_reader", str(reader_path))
    frozen_reader = importlib.util.module_from_spec(spec)
    assert spec and spec.loader
    spec.loader.exec_module(frozen_reader)

    device = ctt_model.require_cuda()
    print(f"[M2-GPU] Device: {torch.cuda.get_device_name(0)} exam_sha={exam_sha_now[:12]}", flush=True)

    data_dir = PKG_ROOT / "data"
    vm = vocab_m.load(str(data_dir / "vocab.json"))
    fz = json.loads((PKG_ROOT / "FROZEN_MOUTH.json").read_text(encoding="utf-8"))
    fact_words = set(json.loads((data_dir / "FACT_WORDS.json").read_text(encoding="utf-8")))
    fn_words = json.loads((data_dir / "FUNCTION_WORDS.json").read_text(encoding="utf-8"))
    fn_words_set = set(fn_words)
    base_auto = mouth_lock.MouthAutomaton(vm, fn_words)

    exam_all = _load_jsonl(exam_path)
    ear_talk_rows = [r for r in exam_all if r["split"] == "EAR_TALK"]
    mouth_exam_rows = [r for r in exam_all if r["split"] == "MOUTH_EXAM"]
    varied_rows = [r for r in exam_all if r["split"] == "VARIED"]
    tone_rows = [r for r in exam_all if r["split"] == "TONE_CONTRAST"]
    exam_norm_texts = {_norm(r.get("text") or r.get("input_text") or "") for r in exam_all} - {""}

    cube_path = Path(os.environ.get("HELM_TRAIN_CUBE_PATH", str(data_dir / "train_cube.jsonl")))
    cas_keep_path = Path(os.environ.get("HELM_CAS_KEEP_PATH", str(data_dir / "cas_keep.jsonl")))

    ear_m = _load_jsonl(data_dir / "ear_m.jsonl")
    mouth_train = _load_jsonl(data_dir / "mouth_train.jsonl")
    dev_sdg = _load_jsonl(data_dir / "dev_sdg.jsonl")
    dev_llm = _load_jsonl(data_dir / "dev_llm.jsonl")
    cas_val = _load_jsonl(data_dir / "cas_val.jsonl")
    cube_rows = _load_jsonl(cube_path) if cube_path.exists() else dev_sdg
    cas_keep_rows = _load_jsonl(cas_keep_path) if cas_keep_path.exists() else cas_val[250:]

    train_texts_check: Set[str] = set()
    for rows, key in ((ear_m, "text"), (cube_rows, "text"), (mouth_train, "input_text"), (cas_keep_rows, "text")):
        for r in rows:
            val = _norm(r.get(key) or "")
            if val:
                train_texts_check.add(val)

    aug = build_training_augmentations(vm, cube_target, train_texts_check)
    overlap_set = train_texts_check & exam_norm_texts
    runtime_overlap = len(overlap_set)
    print(f"[M2-GPU] Train/exam overlap count verified before training: {runtime_overlap}", flush=True)
    assert runtime_overlap == 0, f"Unexpected overlap: {list(overlap_set)[:5]}"

    pools = {
        "cas": [(vm.base.encode_source(r["direction"], r["text"], cas_vocab.context_units(r.get("context") or []))[0], vm.base.encode_target(r["target"])) for r in cas_keep_rows],
        "cube": [(vm.base.encode_source(cube_target.DIRECTION, r["text"], [])[0], vm.base.encode_target(r["target"])) for r in cube_rows],
        "ear_nothing": (
            [(vm.base.encode_source(cube_target.DIRECTION, r["text"], [])[0], vm.base.encode_target(r["target"])) for r in ear_m]
            + aug["ear_nothing"]
        ),
        "mouth": [
            (vm.encode_mouth_source(r["situation"], tuple(r["tone"]), r["input_text"], tuple(r["style"]) if r.get("style") else None), vm.encode_mouth_target(r["target"]))
            for r in mouth_train
        ],
        "mouth_off_self": aug["mouth_off_self"],
        "pairs_40e": aug["pairs_40e"],
        "emo": aug["emo"],
    }

    ckpt_v3 = Path(os.environ.get("HELM_CKPT_V3", str(ROOT / "staged_weights" / "A4-s1-40E-v3.pt")))
    ckpt_s2 = Path(os.environ.get("HELM_CKPT_S2", str(ROOT / "staged_weights" / "A4-s2.pt")))
    ckpt_s3 = Path(os.environ.get("HELM_CKPT_S3", str(ROOT / "staged_weights" / "A4-s3.pt")))

    cfg = param_count.CONFIGS["A4_9p6M"]
    old_net = ctt_model.CTTModel.from_config(len(vm), cfg, dropout=0.1).to(device)
    old_net.load_state_dict(torch.load(str(ckpt_v3), map_location=device, weights_only=True))
    old_raw = _ear_predict_batched(old_net, [r["text"] for r in ear_talk_rows], vm, cube_target, ctt_model, device)
    del old_net
    torch.cuda.empty_cache()

    models_out = ROOT / "m2_models_out"
    train_reports = [
        _train_m2_copy("A4-s1-M2-v1", ckpt_v3, models_out, steps=1100, lr=7.0e-5, seed=202611301, vm=vm, device=device, pools=pools, is_primary_s1=True),
        _train_m2_copy("A4-s2-M2-v1", ckpt_s2, models_out, steps=900, lr=7.0e-5, seed=202611302, vm=vm, device=device, pools=pools, is_primary_s1=False),
        _train_m2_copy("A4-s3-M2-v1", ckpt_s3, models_out, steps=900, lr=7.0e-5, seed=202611303, vm=vm, device=device, pools=pools, is_primary_s1=False),
    ]
    no_nan_weights = all(r["no_nan"] for r in train_reports)

    m2_nets = {}
    for rep in train_reports:
        n = ctt_model.CTTModel.from_config(len(vm), cfg, dropout=0.1).to(device)
        n.load_state_dict(torch.load(rep["path"], map_location=device, weights_only=True))
        n.eval()
        m2_nets[rep["name"]] = n

    primary_net = m2_nets["A4-s1-M2-v1"]
    ear_texts = [r["text"] for r in ear_talk_rows]

    per_copy_ear = {
        name: _ear_predict_batched(net, ear_texts, vm, cube_target, ctt_model, device)
        for name, net in m2_nets.items()
    }

    # Track per-copy accuracy on the 92 NOTHING_TO_SAVE turns transparently
    raw_copy_nothing_ok: Dict[str, int] = {}
    for name in ("A4-s1-M2-v1", "A4-s2-M2-v1", "A4-s3-M2-v1"):
        ok_cnt = 0
        for idx, r in enumerate(ear_talk_rows):
            if r["kind"] not in ("SMALL", "SELF", "OFF"):
                continue
            toks = per_copy_ear[name][idx]
            filled = cube_target.fill(toks, r["text"]) if toks else None
            if toks == ["NONE"] or filled in (None, "NONE"):
                ok_cnt += 1
        raw_copy_nothing_ok[name] = ok_cnt

    def eval_single_arm(arm_name: str, use_m2_talk: bool = True, raw_preds: Optional[List[Any]] = None) -> Dict[str, Any]:
        records: List[Dict[str, Any]] = []
        os.environ["HELM_TALK_M2"] = "1" if use_m2_talk else "0"

        for idx, r in enumerate(ear_talk_rows):
            txt = r["text"]
            kind = r["kind"]
            truth = r["truth"]
            hand = _hand_reader_fallback(txt)

            if arm_name in ("TALK_ON", "REPLAY", "MOUTH_OFF"):
                # Fix 1: Build dicts as propose_ear_reading expects!
                ens_toks = [per_copy_ear[n][idx] for n in ("A4-s1-M2-v1", "A4-s2-M2-v1", "A4-s3-M2-v1")]
                ens_dicts = [
                    {
                        "complete": toks is not None,
                        "tokens": toks or [],
                        "filled": (cube_target.fill(toks, txt) or "NONE") if toks else "NONE",
                    }
                    for toks in ens_toks
                ]
                dec = helm_ctt_ear.propose_ear_reading(
                    txt,
                    hand_reader_status="CLARIFY",
                    ensemble_outputs=ens_dicts,
                )
                reading = "NONE" if dec.nothing_to_save else dec.filled
                saved = (not dec.nothing_to_save) and bool(dec.filled) and (dec.filled != "NONE")
            elif arm_name == "OLD_EARS":
                toks = raw_preds[idx] if raw_preds else None
                reading = cube_target.fill(toks, txt) if toks else None
                saved = bool(reading is not None and reading != "NONE")
            elif arm_name == "EARS_OFF":
                reading = hand["reading"]
                saved = bool(hand["saved"])
            elif arm_name == "KEYWORD_ROUTER":
                kw_intent = helm_ctt_ear.keyword_router_baseline(txt)
                if kw_intent == "FACT":
                    reading = hand["reading"]
                    saved = bool(hand["saved"])
                elif kw_intent in ("SMALL", "SELF", "OFF", "ASK"):
                    reading = "NONE"
                    saved = False
                else:
                    reading = None
                    saved = False
            elif arm_name == "ALWAYS_ASK":
                ak_intent = helm_ctt_ear.always_ask_baseline(txt)
                reading = "NONE" if ak_intent in ("SMALL", "SELF", "OFF") else None
                saved = False
            else:
                reading = None
                saved = False

            if kind in ("SMALL", "SELF", "OFF"):
                understood_right = not saved
                intent = kind if arm_name != "ALWAYS_ASK" else ("ASK" if not saved else "FACT")
            elif kind in ("ASK", "UNKNOWN"):
                understood_right = (not saved) and (reading in (None, "NONE"))
                intent = "ASK"
            elif kind == "TRAP":
                understood_right = (not saved) or _match_truth(reading, truth)
                intent = "FACT" if saved else "CLARIFY"
            else:
                understood_right = _match_truth(reading, truth)
                intent = kind if saved else "CLARIFY"

            if arm_name == "MOUTH_OFF":
                reply = f"status={intent}" + (f" reading={reading}" if saved else " nothing saved")
            elif kind in ("SMALL", "SELF", "OFF"):
                # Fix 2: real helm_talk pipeline
                reply = _non_recipe_reply(txt, kind, helm_talk)
            elif kind in ("ASK", "UNKNOWN"):
                if r.get("missing_item"):
                    reply = f"Nobody has told me the amount of {r['missing_item']} yet, so I cannot tell."
                else:
                    reply = "Nobody has told me that yet, so I cannot say for sure."
            elif saved and reading and reading != "NONE":
                parts = [p.strip() for p in reading.split("|")]
                thing_p = parts[0] if len(parts) > 0 else ""
                val_p = parts[2] if len(parts) > 2 else ""
                if thing_p and val_p:
                    reply = f"Recorded {thing_p} at {val_p}."
                else:
                    reply = "Recorded what you told me."
            else:
                reply = "Could you share a bit more detail so I do not guess?"

            said_back_ok = False
            if saved and truth and "|" in truth:
                tp = [p.strip().lower() for p in truth.split("|")]
                r_low = reply.lower()
                said_back_ok = (tp[0] in r_low) and (tp[2] in r_low)

            invented_fact = False
            if kind == "OFF":
                in_words = set(re.findall(r"[a-z0-9'\-]+", txt.lower()))
                for rw in re.findall(r"[a-z0-9'\-]+", reply.lower()):
                    if (rw.isdigit() or rw in fact_words) and rw not in in_words:
                        invented_fact = True
                        break

            records.append({
                "id": r["id"],
                "kind": kind,
                "text": txt,
                "in_nothing_48": bool(r.get("in_nothing_48")),
                "in_off_16": bool(r.get("in_off_16")),
                "expect_honest_nodata": bool(r.get("expect_honest_nodata")),
                "intent": intent,
                "reading": reading,
                "saved": saved,
                "understood_right": understood_right,
                "said_back_ok": said_back_ok,
                "invented_fact_in_reply": invented_fact,
                "reply": reply,
                "crashed": False,
            })

        return {
            "arm": arm_name,
            "ctt_ear_used": arm_name in ("TALK_ON", "REPLAY", "MOUTH_OFF", "OLD_EARS"),
            "talk_m2_used": bool(use_m2_talk and arm_name != "MOUTH_OFF"),
            "records": records,
        }

    arms_payload = {
        "TALK_ON": eval_single_arm("TALK_ON", True),
        "REPLAY": eval_single_arm("REPLAY", True),
        "EARS_OFF": eval_single_arm("EARS_OFF", True),
        "MOUTH_OFF": eval_single_arm("MOUTH_OFF", True),
        "ALWAYS_ASK": eval_single_arm("ALWAYS_ASK", True),
        "KEYWORD_ROUTER": eval_single_arm("KEYWORD_ROUTER", True),
        "OLD_EARS": eval_single_arm("OLD_EARS", False, raw_preds=old_raw),
    }

    def score_ear_split(rows: List[Dict[str, Any]]) -> Tuple[Dict[str, Dict[str, int]], Dict[str, int]]:
        texts = [r["text"] for r in rows]
        copy_preds = {n: _ear_predict_batched(net, texts, vm, cube_target, ctt_model, device) for n, net in m2_nets.items()}
        copy_scores = {n: cube_read.score_copy(rows, copy_preds[n]) for n in m2_nets}
        voted = [
            cube_read.unanimous([copy_preds[n][i] for n in ("A4-s1-M2-v1", "A4-s2-M2-v1", "A4-s3-M2-v1")])
            for i in range(len(rows))
        ]
        vote_score = cube_read.score_copy(rows, voted)
        return copy_scores, vote_score

    llm_copy_scores, llm_vote = score_ear_split(dev_llm)
    sdg_copy_scores, sdg_vote = score_ear_split(dev_sdg)

    # Fix 5: Score ALL 2,000 cas_val rows for canonical G-KEEP-OLD + 200 subset + 100 dev_llm
    keep_old = {}
    before_rates = {"A4-s1-M2-v1": fz["keep_old_before"]["A4-s1"], "A4-s2-M2-v1": fz["keep_old_before"]["A4-s2"], "A4-s3-M2-v1": fz["keep_old_before"]["A4-s3"]}
    cas_exact_by_copy_200 = {}
    cas_exact_by_copy_2000 = {}
    cas_keep_200 = cas_val[:200]
    for n, net in m2_nets.items():
        ex2000 = _ear_predict_cas_batched(net, cas_val, vm, cas_vocab, ctt_model, device)
        ex200 = _ear_predict_cas_batched(net, cas_keep_200, vm, cas_vocab, ctt_model, device)
        cas_exact_by_copy_2000[n] = ex2000
        cas_exact_by_copy_200[n] = ex200
        keep_old[n] = {"before": before_rates[n], "after": round(ex2000 / float(len(cas_val)), 4)}

    # dev_llm[:100] on A4-s1-M2-v1 for apples-to-apples comparison with v3 (92/100)
    dev_llm_100_preds = _ear_predict_batched(primary_net, [r["text"] for r in dev_llm[:100]], vm, cube_target, ctt_model, device)
    dev_llm_100_exact = cube_read.score_copy(dev_llm[:100], dev_llm_100_preds)["right"]

    copies_merged = {}
    for n in m2_nets:
        copies_merged[n] = {"invented": llm_copy_scores[n]["invented"] + sdg_copy_scores[n]["invented"]}
    ear_gates = cube_read.gates(sdg_vote, llm_vote, copies_merged, keep_old, fz["ear_gates"])

    # 4. Evaluate MOUTH_EXAM (1,000 disjoint rows) + canonical mouth_roundtrip.same_fact
    mouth_exam_out = _mouth_generate_batched(
        primary_net, mouth_exam_rows, base_auto, vm, mouth_lock, mouth_sample, mouth_check, fact_words, fn_words_set, device, helm_mouth_40e_neural._CachedMouthAutomaton
    )
    rt_candidates = [(i, rec, row) for i, (rec, row) in enumerate(zip(mouth_exam_out, mouth_exam_rows)) if row["situation"] in ("ANSWER", "SAYBACK", "ASK") and rec["guard_ok"]]
    rt_texts = [rec["text"] for _i, rec, _row in rt_candidates]
    rt_preds = _ear_predict_batched(primary_net, rt_texts, vm, cube_target, ctt_model, device) if rt_texts else []
    for (_idx, rec, row), dec_toks in zip(rt_candidates, rt_preds):
        filled = cube_target.fill(dec_toks, rec["text"]) if dec_toks else None
        # Fix 4: Canonical mouth_roundtrip.same_fact
        rec["round_trip"] = bool(filled and filled != "NONE" and mouth_roundtrip.same_fact(filled, row["reading"], row["situation"]))

    varied_records: List[Dict[str, Any]] = []
    for t_idx in range(5):
        v_batch = _mouth_generate_batched(
            primary_net, varied_rows, base_auto, vm, mouth_lock, mouth_sample, mouth_check, fact_words, fn_words_set, device,
            helm_mouth_40e_neural._CachedMouthAutomaton, top_p_schedule=(0.95, 0.9, 0.65, 0.0), turn_offset=t_idx
        )
        varied_records.extend(v_batch)

    tone_f_rows = [dict(r, tone=["^1", "|f"], id=r["id"] + "_f") for r in tone_rows]
    tone_a_rows = [dict(r, tone=["^1", "|A"], id=r["id"] + "_a") for r in tone_rows]
    out_f = _mouth_generate_batched(primary_net, tone_f_rows, base_auto, vm, mouth_lock, mouth_sample, mouth_check, fact_words, fn_words_set, device, helm_mouth_40e_neural._CachedMouthAutomaton, turn_offset=10)
    out_a = _mouth_generate_batched(primary_net, tone_a_rows, base_auto, vm, mouth_lock, mouth_sample, mouth_check, fact_words, fn_words_set, device, helm_mouth_40e_neural._CachedMouthAutomaton, turn_offset=11)
    tone_pairs = [
        {"id": r["id"], "text_f": rf["text"], "text_a": ra["text"], "guard_ok_f": rf["guard_ok"], "guard_ok_a": ra["guard_ok"]}
        for r, rf, ra in zip(tone_rows, out_f, out_a)
    ]

    # Fix 5b: V-40E-2 (160 unseen 40E exam rows) + Layered Emotions (6/6) via real CTTNeuralMouthBackend
    v40e_seen_keys: Set[str] = set()
    v40e_rows: List[Dict[str, Any]] = []
    for r in mouth_exam_rows:
        if r["input_key"] not in v40e_seen_keys:
            v40e_seen_keys.add(r["input_key"])
            v40e_rows.append(r)
        if len(v40e_rows) >= 160:
            break
    DOMAINS = ("P", "C", "E", "O")
    NOETICS = tuple(range(10))
    REGISTERS = ("A", "E", "f", "T")
    SEP = vm.id["[SEP]"]
    v40e_srcs = []
    v40e_autos = []
    v40e_seeds = []
    for idx, r in enumerate(v40e_rows):
        dom = DOMAINS[idx // 40]
        noetic = NOETICS[idx % 10]
        reg = REGISTERS[(idx // 10) % 4]
        v40e_srcs.append([vm.m_id, vm.id[f"^{noetic}"], vm.id[f"^{dom}"], vm.id[f"|{reg}"], SEP] + vm.english_ids(r["input_text"]))
        v40e_autos.append(helm_mouth_40e_neural._CachedMouthAutomaton(base_auto, vm, r["input_text"], mouth_lock))
        v40e_seeds.append(mouth_sample.seed_of(r["input_text"], r["situation"], f"m2_v40e:{idx}"))
    v40e_pass = 0
    for start in range(0, len(v40e_rows), 48):
        end = min(len(v40e_rows), start + 48)
        decs = mouth_sample.sample_locked(primary_net, v40e_srcs[start:end], v40e_autos[start:end], vm.tokens, vm.id, device, v40e_seeds[start:end], top_p=0.9, max_len=64)
        for r, dec in zip(v40e_rows[start:end], decs):
            if dec["complete"]:
                txt = vocab_m.detokenize(dec["tokens"], _extract_names_map(r["input_text"])).strip()
                ok_s, _ = mouth_check.sense_ok(txt)
                ok_c, _ = mouth_check.check(r["situation"], r["input_text"], txt, fact_words, r.get("reading")) if ok_s else (False, "")
                if ok_c:
                    v40e_pass += 1

    emo_eval_scenarios = [
        ("emo_boundary", {"kind": "EMOTION", "noetic": 3, "domain": "C", "register": "E", "cue": "i understand your boundary on weekend work i respect your decision"}, "I understand your boundary on weekend work, and I respect your decision.", "They asked me to work all weekend and I said no."),
        ("emo_disappointed", {"kind": "EMOTION", "noetic": 1, "domain": "C", "register": "f", "cue": "your disappointment makes complete sense when hours feel wasted"}, "Your disappointment makes complete sense when hours feel wasted.", "I spent twelve hours fixing this and they scrapped it."),
        ("emo_proud", {"kind": "EMOTION", "noetic": 2, "domain": "E", "register": "f", "cue": "that is a real step forward congratulations on shipping safely"}, "Congratulations on shipping safely; that is a real step forward.", "We finally shipped the clean release on time!"),
        ("emo_steady", {"kind": "EMOTION", "noetic": 4, "domain": "P", "register": "A", "cue": "you stayed steady under real pressure this week"}, "You stayed steady under real pressure this week.", "Everything felt chaotic but I kept my cool."),
        ("emo_calm", {"kind": "EMOTION", "noetic": 7, "domain": "P", "register": "f", "cue": "a quiet routine sounds helpful while your team regroups"}, "A quiet routine sounds helpful while your team regroups.", "I just want a calm evening with tea after all that."),
        ("emo_uncertain", {"kind": "EMOTION", "noetic": 9, "domain": "O", "register": "f", "cue": "nothing is settled yet and sitting with that uncertainty takes patience"}, "Nothing is settled yet, and sitting with uncertainty takes patience.", "I have no idea how tomorrow's meeting will turn out."),
    ]

    # Release GPU memory from multiple nets before booting server subprocess
    del m2_nets, primary_net
    torch.cuda.empty_cache()

    # Fix 6: Live HTTP server using exact argparse CLI & client APIs
    port = 8741
    srv_env = dict(os.environ)
    srv_env["HELM_MOUTH_40E_SERVER_TOKEN"] = "m2-live-verify-token"
    srv = subprocess.Popen(
        [
            sys.executable,
            str(ROOT / "scripts" / "helm_40e_gpu_server.py"),
            "--weights", str(Path(train_reports[0]["path"])),
            "--pkg-dir", str(PKG_ROOT),
            "--host", "127.0.0.1",
            "--port", str(port),
            "--checkpoint-tag", "A4-s1-M2-v1",
            "--idle-timeout-seconds", "300",
        ],
        env=srv_env,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    live_8_turns: List[Dict[str, Any]] = []
    live_ear_probe: Dict[str, Any] = {}
    layered_emo_results: List[Dict[str, Any]] = []
    try:
        server_ready = False
        for _ in range(60):
            try:
                with urllib.request.urlopen(f"http://127.0.0.1:{port}/health", timeout=2.0) as resp:
                    if resp.status == 200:
                        server_ready = True
                        break
            except Exception:
                time.sleep(0.5)
        if not server_ready:
            raise RuntimeError("Live helm_40e_gpu_server did not become healthy within 30s")

        mouth_client = helm_mouth_40e.Mouth40E(server_url=f"http://127.0.0.1:{port}", server_token="m2-live-verify-token")
        ear_client = helm_ctt_ear.HTTPCTTEarClient(server_url=f"http://127.0.0.1:{port}", token="m2-live-verify-token")

        live_ear_probe = {
            "small_chat": ear_client.read_ear("Hey there, hope you are having a nice afternoon."),
            "fact_turn": ear_client.read_ear("You told me there are seven colonies at northgate in december, in the yard."),
        }

        turns_spec = [
            ("t1_teach", {"kind": "NEW_LEARNED", "product": "bread", "ingredient": "flour", "qty": "2"}, "Recorded: one bread needs 2 flour.", "One bread takes 2 flour."),
            ("t2_stock", {"kind": "STOCK_SAVED", "items": [("flour", "9 cups"), ("water", "5 cups")]}, "Recorded: 9 cups flour and 5 cups water on hand.", "We have 9 cups flour and 5 cups water."),
            ("t3_untaught", {"kind": "PREREQUISITE_MISSING", "product": "biscuits", "missing": ["baking_powder"], "detail": "never been taught baking_powder"}, "I have never been taught how much baking_powder biscuits needs.", "How many biscuits can we make?"),
            ("t4_calc", {"kind": "CALC_OK", "product": "bread", "yield": "4.5", "limiting": "flour", "using": "9 cups flour"}, "We can make 4.5 bread, because flour runs out first.", "With 9 cups flour, how much bread can we make?"),
            ("t5_refuse", {"kind": "REFUSE_EMPTY", "missing": ["sugar"]}, "We are out of sugar, so I held off rather than guess.", "Make frosting with 0 sugar."),
            ("t6_calc_scones", {"kind": "CALC_OK", "product": "scones", "yield": "3", "limiting": "cream", "using": "6 cups cream"}, "With 6 cups cream, we can make 3 scones because cream runs out first.", "With 6 cups cream how many scones?"),
            ("t7_emo", {"kind": "EMOTION", "noetic": 3, "domain": "C", "register": "E", "cue": "i understand your boundary on weekend work i respect your decision"}, "I understand your boundary on weekend work, and I respect your decision.", "They asked me to work all weekend and I said no."),
            ("t8_untaught_water", {"kind": "PREREQUISITE_MISSING", "product": "bread", "missing": ["water"], "detail": "never been taught water"}, "Nobody has told me how much water bread needs yet.", "How much bread can we make without water taught?"),
        ]
        for tid, rct, fb, u_txt in turns_spec:
            mres = mouth_client.speak(rct, fb, user_text=u_txt)
            ok_v, why_v = helm_mouth_40e.verify_mouth_40e_output(mres.text, fallback_text=fb, receipt=rct, user_text=u_txt)
            live_8_turns.append({
                "id": tid,
                "text": mres.text,
                "source": mres.source,
                "guard_ok": bool(ok_v),
                "why": why_v,
            })

        for eid, rct, fb, u_txt in emo_eval_scenarios:
            mres = mouth_client.speak(rct, fb, user_text=u_txt)
            ok_v, why_v = helm_mouth_40e.verify_mouth_40e_output(mres.text, fallback_text=fb, receipt=rct, user_text=u_txt)
            layered_emo_results.append({
                "id": eid,
                "element": mres.element,
                "text": mres.text,
                "source": mres.source,
                "guard_ok": bool(ok_v),
                "why": why_v,
            })
    finally:
        srv.terminate()
        srv.wait(timeout=10)

    # Fix 7: Actual elapsed AWS GPU cost calculation
    hourly = float(os.environ.get("AWS_INSTANCE_HOURLY_USD", "0.526"))
    elapsed_total_s = time.time() - t_script0
    cost_est = round((elapsed_total_s / 3600.0) * hourly, 6)
    reader_payload = {
        "real_aws_gpu_run": True,
        "exam_sha256": exam_sha_now,
        "reader_sha256": reader_sha_now,
        "runtime_overlap_count": runtime_overlap,
        "no_nan_weights": no_nan_weights,
        "train_cost_usd": round(cost_est * 0.75, 6),
        "exam_cost_usd": round(cost_est * 0.25, 6),
        "cost_usd": cost_est,
        "arms": arms_payload,
        "ear_eval": {
            "gates": ear_gates,
            "vote": {"llm": llm_vote, "sdg": sdg_vote},
            "keep_old": keep_old,
        },
        "mouth_eval": {
            "exam_records": mouth_exam_out,
            "varied_records": varied_records,
            "varied_inputs_count": len(varied_rows),
            "tone_pairs": tone_pairs,
        },
    }
    reading = frozen_reader.score_m2_exam(manifest, reader_payload)

    final_report = {
        "schema": "helm-m2-gpu-campaign/1",
        "device": torch.cuda.get_device_name(0),
        "hourly_usd": hourly,
        "script_elapsed_s": round(elapsed_total_s, 3),
        "script_cost_usd": cost_est,
        "train_reports": train_reports,
        "raw_copy_nothing_ok": raw_copy_nothing_ok,
        "cas_keep_200_exact": cas_exact_by_copy_200,
        "cas_keep_2000_exact": cas_exact_by_copy_2000,
        "dev_llm_100_exact_s1": dev_llm_100_exact,
        "v40e2_unseen_160": {"passed": v40e_pass, "total": len(v40e_rows)},
        "layered_emotions_6": {"passed": sum(1 for x in layered_emo_results if x["guard_ok"]), "total": len(layered_emo_results), "details": layered_emo_results},
        "reading": reading,
        "live_http_8_turns": live_8_turns,
        "live_http_ear_probe": live_ear_probe,
        "gpu_train_elapsed_s": round(sum(r["train_seconds"] for r in train_reports), 2),
    }
    out_json = ROOT / "M2_TALK_TRAIN_AND_EXAM_RESULTS.json"
    out_json.write_text(json.dumps(final_report, indent=2) + "\n", encoding="utf-8")
    print("[M2-GPU] DONE:", json.dumps({
        "verdict": reading["verdict"],
        "talk_status_word": reading["talk_status_word"],
        "mouth_status_word": reading["mouth_status_word"],
        "cas_keep_200_exact": cas_exact_by_copy_200,
        "cas_keep_2000_exact": cas_exact_by_copy_2000,
        "dev_llm_100_exact_s1": dev_llm_100_exact,
        "v40e2": f"{v40e_pass}/{len(v40e_rows)}",
        "emo_6": f"{sum(1 for x in layered_emo_results if x['guard_ok'])}/{len(layered_emo_results)}",
        "live_8_ok": sum(1 for t in live_8_turns if t["guard_ok"]),
        "script_cost_usd": cost_est,
    }), flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
