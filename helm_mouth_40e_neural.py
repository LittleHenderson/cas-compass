"""helm_mouth_40e_neural.py -- Live GPU/CPU CTTModel neural backend for the 40-Element Mouth.

CLAIM STATUS: ENGINEERED-NOT-VALIDATED.
Lazily loaded ONLY when HELM_MOUTH_40E=1 AND HELM_MOUTH_40E_WEIGHTS points to a valid checkpoint.
Process-isolated via SubprocessCTTNeuralMouthBackend so the parent CanonicalRecipeBrain process
NEVER imports PyTorch or NumPy (honoring helm_brain_canonical.py's TORCH_ALREADY_LOADED invariant).
"""
from __future__ import annotations

import argparse
import atexit
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from typing import Any, Dict, FrozenSet, List, Optional, Tuple

from helm_voice import CAS_JARGON_RX, CAS_NOTATION_RX

PKG_ENV = "HELM_MOUTH_V2_PKG_DIR"
WORKER_PY_ENV = "HELM_MOUTH_40E_WORKER_PYTHON"
_CLEAN_WORD_RX = re.compile(r"[a-zA-Z0-9]+(?:/[a-zA-Z0-9]+|\.[a-zA-Z0-9]+)?")
_ATOMIC_NUM_RX = re.compile(r"\b\d+(?:\.\d+|/\d+)\b")


def extract_locked_input_words(text: str, mouth_lock_mod: Any) -> List[str]:
    """Extract input words keeping decimals (4.5) and fractions (5/2) as indivisible locked units."""
    raw = str(text or "")
    atomic_nums = _ATOMIC_NUM_RX.findall(raw)
    masked = _ATOMIC_NUM_RX.sub(" ", raw)
    base_words = mouth_lock_mod.input_words(masked)
    seen = set()
    merged: List[str] = []
    for w in list(base_words) + atomic_nums:
        if w not in seen:
            seen.add(w)
            merged.append(w)
    return merged


def build_neural_cue(
    receipt: Optional[Dict[str, Any]],
    fallback_text: str = "",
    user_text: str = "",
) -> Tuple[str, str]:
    """Map checked loop receipt + fallback text into a clean (situation, cue) pair for CTTModel."""
    rec = receipt or {}
    status = str(rec.get("loop_status") or "").upper()
    if any(k in status for k in ("REFUSE", "ABSENT", "CONFLICT")):
        situation = "REFUSE"
    elif any(k in status for k in ("CLARIFY", "UNDETERMINED")) or (
        "?" in (user_text or "") and "SUCCESS" not in status and "WITNESS" not in status
    ):
        situation = "ASK"
    else:
        situation = "ANSWER"

    # Structured receipt cue builder (be0878f5 fix): build clean concise cues directly
    # from verified receipt facts so A4-s1-40E stays inside its trained cue manifold.
    structured_cue = ""
    rr = rec.get("recipe_receipt") if isinstance(rec.get("recipe_receipt"), dict) else {}
    ein = rec.get("english_in") if isinstance(rec.get("english_in"), dict) else {}
    wit = ein.get("witness") if isinstance(ein.get("witness"), dict) else {}

    if status == "WITNESS_ADMITTED":
        prod = str(rr.get("product") or wit.get("product") or "").strip().lower()
        ing = str(rr.get("ran_out") or wit.get("ran_out") or "").strip().lower()
        det = rr.get("detail") if isinstance(rr.get("detail"), dict) else {}
        val_raw = str(det.get("value") or "").strip()
        if val_raw.endswith("/1"):
            val_raw = val_raw[:-2]
        if prod and ing and val_raw:
            structured_cue = f"got it one {prod} needs {val_raw} {ing}"
        elif fallback_text:
            # Wide-brain witness fallback: take the concise first sentence (preserves product, amount, unit, ingredient)
            first_sent = re.split(r"(?<=[.!?])\s+", fallback_text.strip())[0]
            structured_cue = first_sent
    elif status in ("STOCK_RECORDED", "INVENTORY_RECORDED"):
        stocks = ein.get("stocks") or rec.get("stock_recorded") or []
        parts = []
        for s in stocks:
            if isinstance(s, dict):
                nm = str(s.get("name") or s.get("item") or "").strip().lower()
                am = str(s.get("amount") or "").strip()
                un = str(s.get("unit") or "").strip().lower()
                if nm and am:
                    parts.append(f"{am} {un} {nm}".replace("  ", " ").strip())
        if parts:
            structured_cue = "recorded " + " and ".join(parts) + " on hand"
    elif "SUCCESS" in status and rr:
        prod = str(rr.get("product") or rec.get("product") or "").strip().lower()
        yld_raw = str(rr.get("yield") or rec.get("output_value") or "").strip()
        # Preserve exact decimal representation shown in fallback_text (e.g. "4.5" instead of "9/2")
        yld = yld_raw
        if "/" in yld_raw and fallback_text:
            from fractions import Fraction  # noqa: WPS433
            try:
                f_val = Fraction(yld_raw)
                dec_s = f"{float(f_val):g}"
                if dec_s in fallback_text:
                    yld = dec_s
            except Exception:
                pass
        lim = str(rr.get("limiting_reagent") or rec.get("limiting_reagent") or "").strip().lower()
        # Also include any stock number explicitly stated in fallback_text (e.g., "9 cups flour")
        masked_fb = _ATOMIC_NUM_RX.sub(" ", fallback_text or "")
        fb_nums = _ATOMIC_NUM_RX.findall(fallback_text or "") + re.findall(r"\b\d+\b", masked_fb)
        extra_num = next((n for n in fb_nums if n != yld and n != yld_raw), None)
        if prod and yld and lim:
            if extra_num:
                structured_cue = f"with {extra_num} cups {lim} we can make {yld} {prod} because {lim} runs out first"
            else:
                structured_cue = f"we can make {yld} {prod} because {lim} runs out first"
    elif any(k in status for k in ("REFUSE", "ABSENT", "CLARIFY", "UNDETERMINED")):
        m_out = re.search(
            r"\bout of\s+([^.,!?]+?)[\s,]+so\s+i\s+held off on\s+([^.,!?]+?)(?=\s+rather than guess|[.,!?]|$)",
            fallback_text or "",
            re.I,
        )
        if m_out:
            items_s = m_out.group(1).strip().lower()
            tgt_s = m_out.group(2).strip().lower()
            structured_cue = f"we are out of {items_s} so i held off on {tgt_s} rather than guess"
        else:
            abs_list = ein.get("absent") or rec.get("absent_recorded") or rec.get("missing_ingredients") or []
            abs_names = []
            for a in abs_list:
                if isinstance(a, dict) and a.get("name"):
                    abs_names.append(str(a["name"]).strip().lower())
                elif isinstance(a, str) and a.strip():
                    abs_names.append(a.strip().lower())
            top = ein.get("topic") if isinstance(ein.get("topic"), dict) else {}
            prod = str(top.get("name") or rr.get("product") or "").strip().lower()
            if abs_names and prod:
                structured_cue = f"we are out of {' and '.join(abs_names)} so i held off on {prod} rather than guess"
            else:
                m_unt = re.search(r"never been taught\s+([^.,!?]+)", fallback_text or "", re.I)
                if m_unt:
                    unt_items = m_unt.group(1).strip().lower()
                    structured_cue = f"i do not know how much {unt_items} to use yet so please teach me"

    base_str = (structured_cue or fallback_text or user_text or "").strip()
    # Expand common English contractions before word tokenization so fragments like "ve" or "re" never leak
    for c_rx, c_exp in (
        (r"\bi've\b", "i have"),
        (r"\bwe're\b", "we are"),
        (r"\bthat's\b", "that is"),
        (r"\bdon't\b", "do not"),
        (r"\bcan't\b", "cannot"),
        (r"\bi'll\b", "i will"),
        (r"\bit's\b", "it is"),
    ):
        base_str = re.sub(c_rx, c_exp, base_str, flags=re.I)
    base_str = CAS_NOTATION_RX.sub(" ", base_str)
    base_str = CAS_JARGON_RX.sub(" ", base_str)
    tokens = _CLEAN_WORD_RX.findall(base_str.lower())
    cue = " ".join(tokens[:24]).strip()
    if not cue:
        cue = "nothing was changed"
    return situation, cue


class _CachedMouthAutomaton:
    """Walks a pre-built base FUNCTION_WORDS trie + tiny per-row input_words overlay trie in lockstep."""

    def __init__(self, base: Any, vocab: Any, input_text: str, mouth_lock: Any) -> None:
        self.base = base
        self.mouth_lock = mouth_lock
        self.extra = mouth_lock.MouthAutomaton(vocab, extract_locked_input_words(input_text, mouth_lock))
        self.start_tokens: FrozenSet[str] = base.start_tokens | self.extra.start_tokens
        self.word_starts: FrozenSet[str] = base.word_starts | self.extra.word_starts
        self.punct: FrozenSet[str] = base.punct
        self.b_node = None
        self.e_node = None
        self.words = 0
        self.ended = False
        self.dead = False
        self.word_is_number = False
        self.last_number = False
        self._cache: Dict[Tuple[int, int, bool], FrozenSet[str]] = {}

    def allowed(self) -> FrozenSet[str]:
        if self.ended or self.dead:
            return frozenset()
        bn, en = self.b_node, self.e_node
        if bn is None and en is None:
            out = set(self.word_starts if self.last_number else self.start_tokens)
            if self.words:
                out |= self.punct | {self.mouth_lock.EOS}
            return frozenset(out)
        key = (id(bn) if bn is not None else 0, id(en) if en is not None else 0, self.word_is_number)
        got = self._cache.get(key)
        if got is None:
            out = set()
            if bn is not None:
                out |= set(bn.kids)
            if en is not None:
                out |= set(en.kids)
            if (bn is not None and bn.end) or (en is not None and en.end):
                out |= (self.word_starts if self.word_is_number else self.start_tokens) | self.punct | {self.mouth_lock.EOS}
            got = self._cache[key] = frozenset(out)
        return got

    def step(self, tok: str) -> None:
        if tok not in self.allowed():
            self.dead = True
            return
        if tok == self.mouth_lock.EOS:
            self.ended = True
            return
        bn, en = self.b_node, self.e_node
        if bn is not None or en is not None:
            bn_k = bn.kids.get(tok) if bn is not None else None
            en_k = en.kids.get(tok) if en is not None else None
            if bn_k is not None or en_k is not None:
                self.b_node = bn_k
                self.e_node = en_k
                return
        if tok in self.punct:
            if bn is not None or en is not None:
                self.last_number = self.word_is_number
            self.b_node = None
            self.e_node = None
            return
        if tok.startswith("en:##"):
            self.dead = True
            return
        if bn is not None or en is not None:
            self.last_number = self.word_is_number
        self.word_is_number = tok[3:4].isdigit()
        if not self.word_is_number:
            self.last_number = False
        self.b_node = self.base.root.kids.get(tok)
        self.e_node = self.extra.root.kids.get(tok)
        self.words += 1


class CTTNeuralMouthBackend:
    """In-process PyTorch CTTModel wrapper (runs inside the isolated worker subprocess)."""

    accepts_fallback = True

    def __init__(
        self,
        weights_path: str,
        pkg_dir: Optional[str] = None,
        device: Optional[str] = None,
        top_p: float = 0.9,
    ) -> None:
        wpath = Path(weights_path)
        if not wpath.is_file():
            raise FileNotFoundError(f"CTT weights checkpoint not found: {weights_path}")

        if pkg_dir:
            pkg_root = Path(pkg_dir)
        elif (os.environ.get(PKG_ENV) or "").strip():
            pkg_root = Path(os.environ[PKG_ENV].strip())
        else:
            pkg_root = Path(__file__).resolve().parent / "docs" / "working" / "helm_talk_design_v1" / "mouth_v2" / "package_source"
        if not (pkg_root / "data" / "vocab.json").is_file():
            raise FileNotFoundError(f"mouth_v2 package_source not found at: {pkg_root}")

        pkg_str = str(pkg_root)
        if pkg_str not in sys.path:
            sys.path.insert(0, pkg_str)

        import torch  # noqa: WPS433 -- strictly inside worker subprocess!
        from helm_cas_translator import model as ctt_model, param_count  # noqa: E402, WPS433
        from helm_cas_translator.vocab import SEP  # noqa: E402, WPS433
        from mouth_task import lock as mouth_lock, sample as mouth_sample, vocab_m  # noqa: E402, WPS433

        self._torch = torch
        self._sep = SEP
        self._mouth_lock = mouth_lock
        self._mouth_sample = mouth_sample
        self._vocab_m = vocab_m
        self.pkg_root = pkg_root
        self.weights_path = wpath
        self.top_p = float(top_p)

        if device:
            self.device = torch.device(device)
        else:
            self.device = torch.device("cuda" if torch.cuda.is_available() else "cpu")

        self.vm = vocab_m.load(str(pkg_root / "data" / "vocab.json"))
        fn_words = json.loads((pkg_root / "data" / "FUNCTION_WORDS.json").read_text(encoding="utf-8"))
        self.base_auto = mouth_lock.MouthAutomaton(self.vm, fn_words)

        try:
            state = torch.load(str(wpath), map_location=self.device, weights_only=True)
        except TypeError:
            state = torch.load(str(wpath), map_location=self.device)

        cfg = None
        man_path = wpath.parent / "WEIGHTS_MANIFEST.json"
        if man_path.is_file():
            try:
                man = json.loads(man_path.read_text(encoding="utf-8"))
                if isinstance(man.get("config"), dict) and {"d_model", "enc_layers", "dec_layers", "heads", "ff"}.issubset(man["config"].keys()):
                    cfg = {k: int(man["config"][k]) for k in ("d_model", "enc_layers", "dec_layers", "heads", "ff")}
            except Exception:
                cfg = None
        if cfg is None:
            d_m = int(state["emb.weight"].shape[1])
            enc_l = max((int(k.split(".")[2]) for k in state if k.startswith("encoder.layers.")), default=3) + 1
            dec_l = max((int(k.split(".")[2]) for k in state if k.startswith("decoder.layers.")), default=3) + 1
            ff_d = int(state["encoder.layers.0.linear1.weight"].shape[0])
            if (d_m, enc_l, dec_l, ff_d) == (256, 4, 4, 1024):
                cfg = dict(param_count.CONFIGS["A4_9p6M"])
            else:
                heads_map = {192: 6, 256: 8, 384: 8, 512: 8, 768: 12}
                cfg = {"d_model": d_m, "enc_layers": enc_l, "dec_layers": dec_l, "heads": heads_map.get(d_m, 8), "ff": ff_d}

        net = ctt_model.CTTModel.from_config(len(self.vm), cfg, dropout=0.0).to(self.device)
        net.load_state_dict(state)
        net.eval()
        self.net = net
        self.last_prompt_cue: str = ""
        self.last_situation: str = "ANSWER"

    def generate(
        self,
        coord: Any,
        user_text: str,
        receipt: Optional[Dict[str, Any]],
        fallback_text: str = "",
        *,
        situation_override: Optional[str] = None,
        cue_override: Optional[str] = None,
        names_map: Optional[Dict[str, str]] = None,
    ) -> str:
        if cue_override is not None:
            situation = situation_override or "ANSWER"
            cue = cue_override
        else:
            situation, cue = build_neural_cue(receipt, fallback_text=fallback_text, user_text=user_text)
        self.last_prompt_cue = cue
        self.last_situation = situation

        src_ids = [
            self.vm.m_id,
            self.vm.id[coord.noetic_token],
            self.vm.id[coord.domain_token],
            self.vm.id[coord.register_token],
            self._sep,
        ] + self.vm.english_ids(cue)

        from helm_mouth_40e import verify_mouth_40e_output  # noqa: WPS433

        seed_hex = hashlib.sha256(f"{cue}|{coord.element_code}|{coord.register}|{situation}".encode("utf-8")).hexdigest()[:8]
        base_seed = int(seed_hex, 16)
        first_txt = ""
        for attempt in range(4):
            auto = _CachedMouthAutomaton(self.base_auto, self.vm, cue, self._mouth_lock)
            with self._torch.no_grad():
                res = self._mouth_sample.sample_locked(
                    self.net,
                    [src_ids],
                    [auto],
                    self.vm.tokens,
                    self.vm.id,
                    self.device,
                    [base_seed + attempt],
                    top_p=self.top_p if attempt < 3 else 0.0,
                    max_len=64,
                )
            r0 = res[0]
            if not r0.get("complete"):
                continue
            txt = self._vocab_m.detokenize(r0["tokens"], names_map or {}).strip()
            txt = re.sub(r"(\d)\.\s+(\d)", r"\1.\2", txt)
            txt = re.sub(r"(\d)\s*/\s*(\d)", r"\1/\2", txt)
            if not first_txt:
                first_txt = txt
            if not fallback_text:
                return txt
            ok_g, _ = verify_mouth_40e_output(txt, fallback_text=fallback_text, receipt=receipt, user_text=user_text)
            if ok_g:
                return txt
        return first_txt

    def read_ear(self, text: str, max_len: int = 48) -> Dict[str, Any]:
        """Run Direction [B] constrained CAS-token Ear inference cleanly inside the model worker."""
        from cube_task import target as cube_target  # noqa: WPS433
        from helm_cas_translator import model as ctt_model  # noqa: WPS433

        src_ids = self.vm.base.encode_source(cube_target.DIRECTION, str(text or ""), [])[0]
        auto = cube_target.automaton_for(str(text or ""))
        with self._torch.no_grad():
            res = ctt_model.greedy_locked(
                self.net,
                [src_ids],
                [auto],
                self.vm.tokens,
                self.vm.id,
                self.device,
                max_len=max_len,
            )
        r0 = res[0]
        toks = list(r0.get("tokens") or [])
        complete = bool(r0.get("complete"))
        filled = cube_target.fill(toks, str(text or "")) if (complete and toks) else None
        is_none = (filled == cube_target.NONE) or (toks == [cube_target.NONE])
        return {
            "complete": complete,
            "tokens": toks,
            "filled": filled,
            "is_none": is_none,
        }

    def __call__(
        self,
        coord: Any,
        user_text: str,
        receipt: Optional[Dict[str, Any]],
        fallback_text: str = "",
    ) -> str:
        return self.generate(coord, user_text, receipt, fallback_text=fallback_text)


class SubprocessCTTNeuralMouthBackend:
    """Process-isolated client that keeps PyTorch and NumPy strictly out of CanonicalRecipeBrain's process."""

    accepts_fallback = True

    def __init__(
        self,
        weights_path: str,
        pkg_dir: Optional[str] = None,
        device: Optional[str] = None,
        top_p: float = 0.9,
        python_exe: Optional[str] = None,
        startup_timeout: float = 60.0,
    ) -> None:
        wpath = Path(weights_path)
        if not wpath.is_file():
            raise FileNotFoundError(f"CTT weights checkpoint not found: {weights_path}")

        repo_root = str(Path(__file__).resolve().parent)
        py_bin = python_exe or (os.environ.get(WORKER_PY_ENV) or "").strip() or sys.executable
        cmd = [py_bin, "-u", "-m", "helm_mouth_40e_neural", "--worker", "--weights", str(wpath), "--top-p", str(top_p)]
        if pkg_dir:
            cmd.extend(["--pkg-dir", str(pkg_dir)])
        if device:
            cmd.extend(["--device", str(device)])

        env = os.environ.copy()
        prev_pp = env.get("PYTHONPATH", "")
        env["PYTHONPATH"] = f"{repo_root}{os.pathsep}{prev_pp}" if prev_pp else repo_root

        self._lock = threading.Lock()
        self.last_prompt_cue: str = ""
        self.last_situation: str = "ANSWER"
        self.worker_device: str = "unknown"
        self._proc: Optional[subprocess.Popen[str]] = subprocess.Popen(
            cmd,
            cwd=repo_root,
            env=env,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            bufsize=1,
        )
        atexit.register(self.close)

        line_box: List[Optional[str]] = [None]
        err_box: List[Optional[str]] = [None]

        def _read_ready() -> None:
            try:
                assert self._proc is not None and self._proc.stdout is not None
                line_box[0] = self._proc.stdout.readline()
            except Exception as exc:
                err_box[0] = f"{type(exc).__name__}: {exc}"

        t = threading.Thread(target=_read_ready, daemon=True)
        t.start()
        t.join(timeout=startup_timeout)
        if t.is_alive():
            self.close()
            raise TimeoutError(f"Neural 40E worker failed to become ready within {startup_timeout}s")

        raw_line = (line_box[0] or "").strip()
        if err_box[0] or not raw_line:
            stderr_txt = ""
            if self._proc and self._proc.stderr:
                try:
                    stderr_txt = self._proc.stderr.read().strip()
                except Exception:
                    pass
            self.close()
            raise RuntimeError(f"Neural 40E worker startup failed: {err_box[0] or stderr_txt or 'EOF'}")

        info = json.loads(raw_line)
        if not info.get("ready"):
            self.close()
            raise RuntimeError(f"Neural 40E worker refused: {info}")
        self.worker_device = str(info.get("device") or "unknown")

    def generate(
        self,
        coord: Any,
        user_text: str,
        receipt: Optional[Dict[str, Any]],
        fallback_text: str = "",
        *,
        situation_override: Optional[str] = None,
        cue_override: Optional[str] = None,
        names_map: Optional[Dict[str, str]] = None,
    ) -> str:
        with self._lock:
            if self._proc is None or self._proc.poll() is not None or self._proc.stdin is None or self._proc.stdout is None:
                raise RuntimeError("Neural 40E worker process is not running")
            req = {
                "noetic": int(coord.noetic),
                "domain": str(coord.domain),
                "register": str(coord.register),
                "element_code": str(coord.element_code),
                "user_text": str(user_text or ""),
                "receipt": receipt or {},
                "fallback_text": str(fallback_text or ""),
                "situation_override": situation_override,
                "cue_override": cue_override,
                "names_map": names_map,
            }
            self._proc.stdin.write(json.dumps(req, default=str) + "\n")
            self._proc.stdin.flush()
            resp_raw = self._proc.stdout.readline()
            if not resp_raw:
                raise RuntimeError("Neural 40E worker closed stdout unexpectedly")
            resp = json.loads(resp_raw)
            if not resp.get("ok"):
                raise RuntimeError(f"Neural 40E worker error: {resp.get('error')}")
            self.last_prompt_cue = str(resp.get("cue") or "")
            self.last_situation = str(resp.get("situation") or "ANSWER")
            return str(resp.get("text") or "")

    def __call__(
        self,
        coord: Any,
        user_text: str,
        receipt: Optional[Dict[str, Any]],
        fallback_text: str = "",
    ) -> str:
        return self.generate(coord, user_text, receipt, fallback_text=fallback_text)

    def close(self) -> None:
        proc = getattr(self, "_proc", None)
        if proc is None:
            return
        self._proc = None
        try:
            if proc.stdin and not proc.stdin.closed:
                proc.stdin.close()
        except Exception:
            pass
        try:
            proc.wait(timeout=3.0)
        except Exception:
            try:
                proc.terminate()
                proc.wait(timeout=2.0)
            except Exception:
                try:
                    proc.kill()
                except Exception:
                    pass



class RemoteHTTPNeuralMouthBackend:
    """Pure-stdlib HTTP client speaking to scripts/helm_40e_gpu_server.py (0 PyTorch/NumPy in brain process)."""

    accepts_fallback = True

    def __init__(self, server_url: str, token: Optional[str] = None, timeout: float = 15.0) -> None:
        self.base_url = server_url.strip().rstrip("/")
        if not self.base_url.startswith(("http://", "https://")):
            raise ValueError(f"Invalid HELM 40E server URL: {server_url!r}")
        self.token = token
        self.timeout = float(timeout)
        self.last_prompt_cue: str = ""
        self.last_situation: str = "ANSWER"

    def health(self) -> Dict[str, Any]:
        req = urllib.request.Request(f"{self.base_url}/health", method="GET")
        if self.token:
            req.add_header("Authorization", f"Bearer {self.token}")
        with urllib.request.urlopen(req, timeout=self.timeout) as resp:
            return json.loads(resp.read().decode("utf-8"))

    def generate(
        self,
        coord: Any,
        user_text: str,
        receipt: Optional[Dict[str, Any]],
        fallback_text: str = "",
        *,
        situation_override: Optional[str] = None,
        cue_override: Optional[str] = None,
        names_map: Optional[Dict[str, str]] = None,
    ) -> str:
        payload = json.dumps(
            {
                "noetic": int(coord.noetic),
                "domain": str(coord.domain),
                "register": str(coord.register),
                "element_code": str(coord.element_code),
                "user_text": str(user_text or ""),
                "receipt": receipt or {},
                "fallback_text": str(fallback_text or ""),
                "situation_override": situation_override,
                "cue_override": cue_override,
                "names_map": names_map,
            },
            default=str,
        ).encode("utf-8")
        req = urllib.request.Request(f"{self.base_url}/speak", data=payload, method="POST")
        req.add_header("Content-Type", "application/json")
        if self.token:
            req.add_header("Authorization", f"Bearer {self.token}")
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                data = json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as he:
            body = he.read().decode("utf-8", errors="replace")
            raise RuntimeError(f"HTTP {he.code} from 40E server: {body}") from he
        if not data.get("ok"):
            raise RuntimeError(f"40E server error: {data.get('error')}")
        self.last_prompt_cue = str(data.get("cue") or "")
        self.last_situation = str(data.get("situation") or "ANSWER")
        return str(data.get("text") or "")

    def __call__(
        self,
        coord: Any,
        user_text: str,
        receipt: Optional[Dict[str, Any]],
        fallback_text: str = "",
    ) -> str:
        return self.generate(coord, user_text, receipt, fallback_text=fallback_text)

def _worker_main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--worker", action="store_true", required=True)
    ap.add_argument("--weights", required=True)
    ap.add_argument("--pkg-dir", default=None)
    ap.add_argument("--device", default=None)
    ap.add_argument("--top-p", type=float, default=0.9)
    args = ap.parse_args()

    from helm_mouth_40e import Element40Coord

    backend = CTTNeuralMouthBackend(
        args.weights,
        pkg_dir=args.pkg_dir,
        device=args.device,
        top_p=args.top_p,
    )
    sys.stdout.write(json.dumps({"ready": True, "device": str(backend.device)}) + "\n")
    sys.stdout.flush()

    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            req = json.loads(line)
            coord = Element40Coord(noetic=int(req["noetic"]), domain=str(req["domain"]), register=str(req["register"]))
            txt = backend.generate(
                coord,
                req.get("user_text", ""),
                req.get("receipt") or {},
                fallback_text=req.get("fallback_text", ""),
                situation_override=req.get("situation_override"),
                cue_override=req.get("cue_override"),
                names_map=req.get("names_map"),
            )
            out = {"ok": True, "text": txt, "cue": backend.last_prompt_cue, "situation": backend.last_situation}
        except Exception as exc:
            out = {"ok": False, "error": f"{type(exc).__name__}: {exc}"}
        sys.stdout.write(json.dumps(out) + "\n")
        sys.stdout.flush()
    return 0


if __name__ == "__main__":
    raise SystemExit(_worker_main())
