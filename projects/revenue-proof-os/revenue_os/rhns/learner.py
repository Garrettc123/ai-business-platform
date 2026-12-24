"""The learned (sub-symbolic) layer: an online logistic model over hashed features.

It estimates p_recover, the probability that acting on a finding brings money back (a booked job,
a paid invoice), from structured cues (kind, how often a number called, how late an invoice is,
how close a deadline is). It learns only from observed outcomes that a person recorded.

Until it is mature (enough positive and negative outcomes) it changes nothing and is only
reported. When mature it can only add doubt: a RECOVER_NOW it strongly doubts goes to a person
instead. It never vetoes on its own and never raises a finding the rules skipped.
Pure Python with a stable hash (zlib.crc32), so results are reproducible across machines.
"""
from __future__ import annotations

import json
import math
import zlib

DIM = 1 << 16
MIN_POSITIVES, MIN_NEGATIVES = 20, 50
DOUBT_BELOW = 0.15


def feature_names(kind: str, cues: dict) -> list:
    names = ["k:" + kind]
    for key, value in sorted(cues.items()):
        names.append("c:%s=%s" % (key, value))
        names.append("kc:%s:%s=%s" % (kind, key, value))
    return names


def hash_features(names, dim: int = DIM) -> dict:
    idx = {zlib.crc32(n.encode("utf-8")) % dim for n in names}
    if not idx:
        return {}
    v = 1.0 / math.sqrt(len(idx))
    return {j: v for j in idx}


def _sigmoid(z: float) -> float:
    z = max(-30.0, min(30.0, z))
    return 1.0 / (1.0 + math.exp(-z))


class OnlineLogit:
    """Logistic regression trained by SGD, with a decaying learning rate and L2 shrinkage."""

    def __init__(self, weights: dict | None = None, bias: float = 0.0, updates: int = 0, positives: int = 0,
                 negatives: int = 0, lr: float = 0.5, l2: float = 1e-5):
        self.w = {int(k): float(v) for k, v in (weights or {}).items()}
        self.bias, self.updates, self.positives, self.negatives = bias, updates, positives, negatives
        self.lr, self.l2 = lr, l2

    def predict(self, x: dict) -> float:
        return _sigmoid(self.bias + sum(self.w.get(j, 0.0) * v for j, v in x.items()))

    def update(self, x: dict, y: int, weight: float = 1.0):
        g = (self.predict(x) - y) * weight
        lr = self.lr / math.sqrt(1.0 + self.updates / 500.0)
        for j, v in x.items():
            w = self.w.get(j, 0.0)
            w -= lr * (g * v + self.l2 * w)
            if abs(w) < 1e-9:
                self.w.pop(j, None)
            else:
                self.w[j] = w
        self.bias -= lr * g
        self.updates += 1

    def fit(self, examples: list, epochs: int = 2):
        """examples: (x, y, weight). Classes are balanced within the batch (at most 10:1)."""
        pos = sum(1 for _, y, _ in examples if y == 1)
        neg = len(examples) - pos
        scale = {1: min(10.0, neg / pos) if pos and neg > pos else 1.0,
                 0: min(10.0, pos / neg) if neg and pos > neg else 1.0}
        for _ in range(epochs):
            for x, y, w in examples:
                self.update(x, y, w * scale[y])
        self.positives += pos
        self.negatives += neg

    def mature(self) -> bool:
        return self.positives >= MIN_POSITIVES and self.negatives >= MIN_NEGATIVES

    def describe(self) -> dict:
        return {"examples": self.positives + self.negatives, "positives": self.positives,
                "negatives": self.negatives, "features": len(self.w), "updates": self.updates,
                "mature": self.mature(), "needs": {"positives": MIN_POSITIVES, "negatives": MIN_NEGATIVES}}


class ModelStore:
    def __init__(self, con):
        self.con = con
        con.execute("CREATE TABLE IF NOT EXISTS models (name TEXT PRIMARY KEY, state TEXT)")
        con.execute("CREATE TABLE IF NOT EXISTS trained (example TEXT PRIMARY KEY, at TEXT)")

    def load(self, name: str) -> OnlineLogit:
        row = self.con.execute("SELECT state FROM models WHERE name=?", (name,)).fetchone()
        if not row:
            return OnlineLogit()
        s = json.loads(row[0])
        return OnlineLogit(s.get("w"), s.get("bias", 0.0), s.get("updates", 0), s.get("positives", 0),
                           s.get("negatives", 0))

    def save(self, name: str, model: OnlineLogit):
        state = {"w": {str(k): v for k, v in model.w.items()}, "bias": model.bias, "updates": model.updates,
                 "positives": model.positives, "negatives": model.negatives}
        self.con.execute("INSERT INTO models (name, state) VALUES (?,?) ON CONFLICT(name) DO UPDATE SET "
                         "state=excluded.state", (name, json.dumps(state, sort_keys=True)))

    def claim(self, example_key: str, at: str) -> bool:
        """True the first time an example is seen: each outcome trains the model once."""
        return self.con.execute("INSERT OR IGNORE INTO trained (example, at) VALUES (?,?)",
                                (example_key, at)).rowcount == 1
