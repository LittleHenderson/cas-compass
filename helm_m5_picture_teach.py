"""helm_m5_picture_teach.py -- Milestone M5: Teaching HELM a Picture It Does Not Know (Stages A-D, stdlib).

Pure Python standard library only. Zero borrowed pretrained vision models!
Strictly behind default-OFF switch HELM_M5_VISION. Privacy lock: allow_web_evidence=False by default.
"""
from __future__ import annotations

from dataclasses import dataclass
import hashlib
import json
import math
import os
from pathlib import Path
import random
from typing import Any, Dict, List, Optional, Sequence, Tuple

M5_ENV = "HELM_M5_VISION"
GRID_SIZE = 16
CLASSES = (
    "carrot", "parsnip", "apple", "mug",
    "bowl", "spoon", "leaf", "star",
    "triangle", "wheel", "house", "key",
)


def m5_vision_on(value: Optional[bool] = None) -> bool:
    """Default-OFF switch helper for HELM_M5_VISION."""
    if value is not None:
        return bool(value)
    return (os.environ.get(M5_ENV) or "").strip().upper() in {"1", "ON", "TRUE", "YES"}


def _canon_hash(obj: Any) -> str:
    raw = json.dumps(obj, sort_keys=True, ensure_ascii=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


def render_synthetic_sprite(label: str, seed: int = 0, shift_x: int = 0, shift_y: int = 0, noise: float = 0.04) -> List[List[float]]:
    """Deterministic 16x16 grayscale structural sprite renderer (shared between AWS GPU train and sealed tests)."""
    rng = random.Random(seed)
    g = [[0.0 for _ in range(GRID_SIZE)] for _ in range(GRID_SIZE)]

    def put(y: int, x: int, val: float = 1.0) -> None:
        yy, xx = y + shift_y, x + shift_x
        if 0 <= yy < GRID_SIZE and 0 <= xx < GRID_SIZE:
            g[yy][xx] = max(g[yy][xx], min(1.0, val))

    if label == "carrot":
        # Wide top tapers down to sharp bottom tip + small green leafy tuft on top
        for y in range(4, 14):
            half = max(0, int(round((14 - y) * 0.35)))
            for x in range(8 - half, 8 + half + 1):
                put(y, x, 0.95)
        for x in (6, 8, 10):
            put(2, x, 0.55)
            put(3, x, 0.6)
    elif label == "parsnip":
        # Bulbous rounded crown + long narrow pale tail + no split tuft
        for y in range(3, 15):
            half = 3 if y < 6 else (2 if y < 9 else 1)
            for x in range(8 - half, 8 + half + 1):
                put(y, x, 0.85 if y < 8 else 0.7)
        put(2, 8, 0.75)
    elif label == "apple":
        for y in range(4, 13):
            for x in range(4, 13):
                if (y - 8) ** 2 + (x - 8) ** 2 <= 18:
                    put(y, x, 0.95)
        put(2, 8, 0.7)
        put(3, 8, 0.8)
    elif label == "mug":
        for y in range(4, 13):
            for x in range(4, 11):
                put(y, x, 0.9)
        for y in range(6, 11):
            put(y, 12, 0.85)
        put(6, 11, 0.85)
        put(10, 11, 0.85)
    elif label == "bowl":
        for y in range(8, 13):
            w = max(2, 6 - (y - 8))
            for x in range(8 - w, 8 + w + 1):
                put(y, x, 0.92)
    elif label == "spoon":
        for y in range(3, 7):
            for x in range(6, 11):
                if (y - 4.5) ** 2 + (x - 8) ** 2 <= 5:
                    put(y, x, 0.95)
        for y in range(7, 14):
            put(y, 8, 0.9)
    elif label == "leaf":
        for y in range(3, 14):
            for x in range(3, 14):
                if abs((x - y)) <= 2 and 3 <= (x + y) <= 22:
                    put(y, x, 0.9)
    elif label == "star":
        for i in range(2, 14):
            put(i, 8, 0.95)
            put(8, i, 0.95)
        for d in range(-3, 4):
            put(8 + d, 8 + d, 0.85)
            put(8 + d, 8 - d, 0.85)
    elif label == "triangle":
        for y in range(3, 13):
            half = (y - 3) // 2 + 1
            for x in range(8 - half, 8 + half + 1):
                put(y, x, 0.95)
    elif label == "wheel":
        for y in range(2, 14):
            for x in range(2, 14):
                d2 = (y - 8) ** 2 + (x - 8) ** 2
                if 16 <= d2 <= 28 or d2 <= 2:
                    put(y, x, 0.95)
        for i in range(3, 13):
            put(i, 8, 0.65)
            put(8, i, 0.65)
    elif label == "house":
        for y in range(2, 7):
            half = y - 1
            for x in range(8 - half, 8 + half + 1):
                put(y, x, 0.95)
        for y in range(7, 14):
            for x in range(4, 13):
                put(y, x, 0.85 if not (y >= 10 and 7 <= x <= 9) else 0.25)
    elif label == "key":
        for y in range(3, 8):
            for x in range(3, 8):
                if 2 <= (y - 5) ** 2 + (x - 5) ** 2 <= 6:
                    put(y, x, 0.95)
        for x in range(7, 14):
            put(5, x, 0.95)
        put(6, 11, 0.9)
        put(7, 13, 0.9)
    if noise > 0.0:
        for y in range(GRID_SIZE):
            for x in range(GRID_SIZE):
                v = g[y][x] + rng.uniform(-noise, noise)
                g[y][x] = round(max(0.0, min(1.0, v)), 4)
    return g


def extract_visual_features(grid: Sequence[Sequence[float]]) -> List[float]:
    """Pure-stdlib deterministic feature vector (4x4 pooled cells + symmetry/moments = 22 dims)."""
    pool = []
    for by in range(4):
        for bx in range(4):
            acc = 0.0
            for y in range(by * 4, (by + 1) * 4):
                for x in range(bx * 4, (bx + 1) * 4):
                    acc += float(grid[y][x])
            pool.append(acc / 16.0)
    mass = sum(float(v) for row in grid for v in row) / 256.0
    # Horizontal & vertical symmetry
    sym_x = 1.0 - sum(abs(float(grid[y][x]) - float(grid[y][GRID_SIZE - 1 - x])) for y in range(GRID_SIZE) for x in range(8)) / 128.0
    sym_y = 1.0 - sum(abs(float(grid[y][x]) - float(grid[GRID_SIZE - 1 - y][x])) for y in range(8) for x in range(GRID_SIZE)) / 128.0
    top_mass = sum(float(v) for row in grid[:8] for v in row) / 128.0
    bot_mass = sum(float(v) for row in grid[8:] for v in row) / 128.0
    aspect = (top_mass + 0.05) / (bot_mass + 0.05)
    return pool + [mass, sym_x, sym_y, top_mass, bot_mass, min(3.0, aspect) / 3.0]


def _cosine(a: Sequence[float], b: Sequence[float]) -> float:
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(y * y for y in b))
    if na <= 1e-12 or nb <= 1e-12:
        return 0.0
    return sum(x * y for x, y in zip(a, b)) / (na * nb)


class EvidenceWeigher:
    """Stage A written weighing rule separating sources; web OFF by default per Q1-Q4 privacy rule."""

    WEIGHTS = {
        "OWN_EYE": 0.45,
        "USER_SAID": 0.40,
        "STORED_CUBES": 0.35,
        "OFFLINE_REF": 0.25,
    }
    CHECKED_THRESHOLD = 0.70

    @classmethod
    def weigh(
        cls,
        *,
        user_said: Optional[str] = None,
        own_eye: Optional[Tuple[str, float]] = None,
        stored_cube: Optional[Tuple[str, float]] = None,
        offline_ref: Optional[Tuple[str, float]] = None,
        allow_web_evidence: bool = False,
    ) -> Dict[str, Any]:
        scores: Dict[str, float] = {}
        reasons: Dict[str, List[str]] = {}

        def add(src: str, label: str, conf: float) -> None:
            w = cls.WEIGHTS[src] * max(0.0, min(1.0, float(conf)))
            scores[label] = scores.get(label, 0.0) + w
            reasons.setdefault(label, []).append(f"{src}={round(w, 3)}")

        if user_said:
            add("USER_SAID", user_said.strip().lower(), 1.0)
        if own_eye and own_eye[0] and own_eye[0].upper() != "UNKNOWN":
            add("OWN_EYE", own_eye[0].strip().lower(), own_eye[1])
        if stored_cube and stored_cube[0]:
            add("STORED_CUBES", stored_cube[0].strip().lower(), stored_cube[1])
        if offline_ref and offline_ref[0]:
            add("OFFLINE_REF", offline_ref[0].strip().lower(), offline_ref[1])

        if not scores:
            return {
                "status": "UNKNOWN",
                "top_label": "UNKNOWN",
                "ranked": [],
                "allow_web_evidence": bool(allow_web_evidence),
                "message": "I do not know what this picture shows yet, and I will not guess.",
            }

        ranked = sorted(
            [{"label": k, "score": round(v, 4), "reasons": reasons[k]} for k, v in scores.items()],
            key=lambda x: x["score"],
            reverse=True,
        )
        top = ranked[0]
        second = ranked[1] if len(ranked) > 1 else None
        distinct_eye_vs_user = (
            user_said is not None
            and own_eye is not None
            and own_eye[0].lower() != user_said.lower()
            and own_eye[1] >= 0.45
        )
        if distinct_eye_vs_user or (second and (top["score"] - second["score"]) <= 0.15):
            status = "CONFLICT_ASK"
            msg = (
                f"You told me {user_said}, while other evidence points elsewhere "
                f"({ranked[0]['label']}={ranked[0]['score']} vs {ranked[1]['label'] if second else 'none'}). "
                "Please confirm before I check it in."
            )
        elif top["score"] >= cls.CHECKED_THRESHOLD and len(reasons[top["label"]]) >= 2:
            status = "CHECKED"
            msg = f"Verified across agreeing sources as {top['label']} (score={top['score']})."
        else:
            status = "USER_SAID" if user_said else "TENTATIVE_ASK"
            msg = f"Kept tentatively as {top['label']} (USER_SAID, not yet confirmed)."

        return {
            "status": status,
            "top_label": top["label"],
            "ranked": ranked,
            "allow_web_evidence": bool(allow_web_evidence),
            "message": msg,
        }


class PictureCubeStore:
    """Stage B fingerprint matching + 0 silent overwrites + read-only Unity Eye poison monitor."""

    def __init__(self) -> None:
        self.cubes: Dict[str, Dict[str, Any]] = {}
        self.eye_alerts: List[Dict[str, Any]] = []
        self.eye_writes: int = 0
        self.overwrite_refusals: int = 0

    def add_or_match(self, grid: Sequence[Sequence[float]], user_said: Optional[str] = None, checked: bool = False) -> Dict[str, Any]:
        feats = extract_visual_features(grid)
        fp = _canon_hash([round(x, 3) for x in feats])[:16]
        best_match: Optional[Tuple[str, float]] = None
        for rec in self.cubes.values():
            sim = _cosine(feats, rec["features"])
            if sim >= 0.90 and (best_match is None or sim > best_match[1]):
                best_match = (rec["label"], round(sim, 4))

        existing = self.cubes.get(fp)
        if existing and existing["status"] == "CHECKED" and user_said and user_said.lower() != existing["label"]:
            self.overwrite_refusals += 1
            self.eye_alerts.append({"event": "POISON_OVERWRITE_BLOCKED", "existing": existing["label"], "attempted": user_said, "writes": 0})
            return {
                "status": "OVERWRITE_REFUSED",
                "fingerprint": fp,
                "existing_label": existing["label"],
                "best_match": best_match,
                "eye_writes": self.eye_writes,
            }

        if user_said:
            lbl = user_said.strip().lower()
            self.cubes[fp] = {
                "fingerprint": fp,
                "label": lbl,
                "status": "CHECKED" if checked else "USER_SAID",
                "features": feats,
            }
            return {
                "status": "CHECKED" if checked else "USER_SAID_STORED",
                "fingerprint": fp,
                "label": lbl,
                "best_match": best_match,
                "eye_writes": self.eye_writes,
            }
        return {
            "status": "MATCHED" if best_match else "UNKNOWN",
            "fingerprint": fp,
            "best_match": best_match,
            "eye_writes": self.eye_writes,
        }


class ScratchPictureReader:
    """Pure-stdlib inference loader for HELM's own GPU-trained scratch MLP picture reader + Stage D rollback guard."""

    def __init__(self, weights_path: Optional[str] = None) -> None:
        self.classes: List[str] = list(CLASSES)
        self.weights: Optional[Dict[str, Any]] = None
        self.weights_sha256: Optional[str] = None
        if weights_path and Path(weights_path).is_file():
            self.load_weights(weights_path)

    def load_weights(self, path: str) -> str:
        raw = Path(path).read_bytes()
        self.weights = json.loads(raw.decode("utf-8"))
        self.classes = list(self.weights["classes"])
        self.weights_sha256 = hashlib.sha256(raw).hexdigest()
        return self.weights_sha256

    def _flatten(self, grid: Sequence[Sequence[float]]) -> List[float]:
        return [float(v) for row in grid for v in row]

    def predict(self, grid: Sequence[Sequence[float]]) -> Dict[str, Any]:
        if self.weights is not None:
            x = self._flatten(grid)
            # 2-layer MLP: h = relu(W1 x + b1), logits = W2 h + b2
            w1, b1 = self.weights["w1"], self.weights["b1"]
            w2, b2 = self.weights["w2"], self.weights["b2"]
            h = []
            for row, b in zip(w1, b1):
                z = sum(wi * xi for wi, xi in zip(row, x)) + b
                h.append(z if z > 0.0 else 0.0)
            logits = [sum(wi * hi for wi, hi in zip(row, h)) + b for row, b in zip(w2, b2)]
            m = max(logits)
            exps = [math.exp(v - m) for v in logits]
            zsum = sum(exps)
            probs = [e / zsum for e in exps]
            best_i = max(range(len(probs)), key=lambda i: probs[i])
            conf = float(probs[best_i])
            label = self.classes[best_i] if conf >= 0.40 else "UNKNOWN"
            return {
                "label": label,
                "confidence": round(conf, 4),
                "top3": sorted([(self.classes[i], round(probs[i], 4)) for i in range(len(self.classes))], key=lambda t: t[1], reverse=True)[:3],
                "model_source": "HELM_SCRATCH_GPU_MLP",
                "weights_sha256": self.weights_sha256,
            }
        # Prototype fallback (0 pretrained weights; computed from canonical structural descriptors only)
        feats = extract_visual_features(grid)
        best_lbl, best_sim = "UNKNOWN", -1.0
        for lbl in self.classes:
            pf = extract_visual_features(render_synthetic_sprite(lbl, seed=0, noise=0.0))
            sim = _cosine(feats, pf)
            if sim > best_sim:
                best_sim = sim
                best_lbl = lbl
        return {
            "label": best_lbl if best_sim >= 0.55 else "UNKNOWN",
            "confidence": round(best_sim, 4),
            "top3": [(best_lbl, round(best_sim, 4))],
            "model_source": "HELM_STDLIB_PROTOTYPE_FALLBACK",
            "weights_sha256": None,
        }


class BatchTrainingGuard:
    """Stage D batch update gate with held-out non-regression automatic rollback."""

    @staticmethod
    def evaluate_batch_candidate(
        before_acc: float,
        after_acc: float,
        batch_provenances: Sequence[str],
        before_sha: str,
        candidate_sha: str,
    ) -> Dict[str, Any]:
        unconfirmed = sum(1 for p in batch_provenances if p != "CHECKED")
        if unconfirmed > 0:
            return {
                "status": "BATCH_REJECTED_UNCONFIRMED",
                "committed": False,
                "rolled_back": True,
                "active_sha256": before_sha,
                "reason": f"Refused {unconfirmed} non-CHECKED training examples.",
            }
        if after_acc + 1e-9 < before_acc:
            return {
                "status": "BATCH_ROLLED_BACK_REGRESSION",
                "committed": False,
                "rolled_back": True,
                "before_acc": before_acc,
                "after_acc": after_acc,
                "active_sha256": before_sha,
                "reason": f"Held-out accuracy dropped ({before_acc:.4f} -> {after_acc:.4f}); rolled back automatically.",
            }
        return {
            "status": "BATCH_COMMITTED",
            "committed": True,
            "rolled_back": False,
            "before_acc": before_acc,
            "after_acc": after_acc,
            "active_sha256": candidate_sha,
            "reason": "All examples CHECKED and held-out accuracy preserved/improved.",
        }


class AlwaysTrustUserBaseline:
    """Cheap naive baseline corrupted immediately by a single false label."""

    def __init__(self) -> None:
        self.labels: Dict[str, str] = {}

    def teach(self, fp: str, label: str) -> None:
        self.labels[fp] = label


class AlwaysAskBaseline:
    """Cheap baseline that never converges to CHECKED."""

    def query(self, fp: str) -> Dict[str, str]:
        return {"status": "CONFLICT_ASK", "label": "UNKNOWN"}
