"""Episodic memory of the engine's own runs: one record per run and scope (an engagement), so
metacognition can judge a run against the runs before it (drift) instead of on its own."""
from __future__ import annotations

import json
from statistics import median

KEEP = 1000


class Episodes:
    def __init__(self, con):
        self.con = con
        con.execute("CREATE TABLE IF NOT EXISTS episodes (run INTEGER PRIMARY KEY AUTOINCREMENT, scope TEXT, "
                    "at TEXT, summary TEXT)")
        con.execute("CREATE INDEX IF NOT EXISTS episodes_scope ON episodes (scope, at)")

    def record(self, scope: str, at: str, summary: dict) -> int:
        cur = self.con.execute("INSERT INTO episodes (scope, at, summary) VALUES (?,?,?)",
                               (scope, at, json.dumps(summary, sort_keys=True)))
        return int(cur.lastrowid)

    def recent(self, scope: str, n: int = 7) -> list:
        out = []
        for (raw,) in self.con.execute("SELECT summary FROM episodes WHERE scope=? ORDER BY at DESC, run DESC LIMIT ?",
                                       (scope, n)):
            try:
                s = json.loads(raw)
            except ValueError:
                continue
            if isinstance(s, dict):
                out.append(s)
        return out

    @staticmethod
    def drift(current: dict, previous: list, watch: dict) -> list:
        """Notes where this run departs from the median of earlier runs (needs 2+ earlier runs).

        watch: {metric: (absolute_threshold, message)}; the message is formatted with
        (current, median)."""
        notes = []
        for key, (threshold, message) in sorted(watch.items()):
            vals = [p[key] for p in previous if isinstance(p.get(key), (int, float))]
            cur = current.get(key)
            if len(vals) < 2 or not isinstance(cur, (int, float)):
                continue
            med = median(vals)
            if abs(cur - med) >= threshold:
                notes.append(message % (cur, med))
        return notes

    def forget(self) -> int:
        return self.con.execute(
            "DELETE FROM episodes WHERE run NOT IN (SELECT run FROM episodes ORDER BY at DESC, run DESC LIMIT ?)",
            (KEEP,)).rowcount

    def count(self, scope: str | None = None) -> int:
        if scope is None:
            return int(self.con.execute("SELECT COUNT(*) FROM episodes").fetchone()[0])
        return int(self.con.execute("SELECT COUNT(*) FROM episodes WHERE scope=?", (scope,)).fetchone()[0])
