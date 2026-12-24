"""Declarative memory: a knowledge graph of pseudonymous subjects, with facts that expire.

Nodes are subjects (an engagement, a caller, a lead, a job, an invoice), always pseudonymous ids
from store.pseudonym. Edges link them (a caller who is also an open lead; an invoice on a job that
has a lien-notice date). Facts are statements about a subject with a source and a lifetime: an
outcome ("recovered", "not_a_job") or an observation ("repeat caller"). Expired facts are
forgotten, so stale knowledge stops steering decisions.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

SCHEMA = (
    "CREATE TABLE IF NOT EXISTS kg_nodes (id TEXT PRIMARY KEY, kind TEXT, first_seen TEXT, last_seen TEXT)",
    "CREATE TABLE IF NOT EXISTS kg_edges (src TEXT, rel TEXT, dst TEXT, at TEXT, PRIMARY KEY (src, rel, dst))",
    "CREATE TABLE IF NOT EXISTS kg_facts (entity TEXT, kind TEXT, value TEXT, source TEXT, observed_at TEXT, "
    "expires_at TEXT, PRIMARY KEY (entity, kind, value))",
    "CREATE INDEX IF NOT EXISTS kg_facts_entity ON kg_facts (entity, kind)",
    "CREATE INDEX IF NOT EXISTS kg_edges_dst ON kg_edges (dst, rel)",
)


def ts(t: datetime) -> str:
    """A UTC timestamp string; an aware time in another zone is converted first."""
    if t.tzinfo is not None:
        t = t.astimezone(timezone.utc)
    return t.strftime("%Y-%m-%dT%H:%M:%SZ")


def from_ts(text: str) -> datetime:
    """The time `ts` wrote."""
    return datetime.strptime(text, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)


class KnowledgeGraph:
    def __init__(self, con):
        self.con = con
        for stmt in SCHEMA:
            con.execute(stmt)

    def node(self, node_id: str, kind: str, at: datetime):
        self.con.execute("INSERT INTO kg_nodes (id, kind, first_seen, last_seen) VALUES (?,?,?,?) "
                         "ON CONFLICT(id) DO UPDATE SET last_seen=excluded.last_seen", (node_id, kind, ts(at), ts(at)))

    def link(self, src: str, rel: str, dst: str, at: datetime):
        self.con.execute("INSERT INTO kg_edges (src, rel, dst, at) VALUES (?,?,?,?) "
                         "ON CONFLICT(src, rel, dst) DO UPDATE SET at=excluded.at", (src, rel, dst, ts(at)))

    def assert_fact(self, entity: str, kind: str, value: str, source: str, at: datetime, ttl_days: int):
        self.con.execute(
            "INSERT INTO kg_facts (entity, kind, value, source, observed_at, expires_at) VALUES (?,?,?,?,?,?) "
            "ON CONFLICT(entity, kind, value) DO UPDATE SET source=excluded.source, "
            "observed_at=excluded.observed_at, expires_at=excluded.expires_at",
            (entity, kind, str(value), source, ts(at), ts(at + timedelta(days=ttl_days))))

    def facts(self, entity: str, kind: str | None = None, at: datetime | None = None) -> list:
        sql = "SELECT kind, value, source, observed_at FROM kg_facts WHERE entity=?"
        args: list = [entity]
        if kind is not None:
            sql += " AND kind=?"
            args.append(kind)
        if at is not None:
            sql += " AND expires_at>?"
            args.append(ts(at))
        sql += " ORDER BY observed_at DESC, kind, value"
        return [{"kind": k, "value": v, "source": s, "observed_at": o} for k, v, s, o in self.con.execute(sql, args)]

    def neighbors(self, node_id: str, rel: str | None = None) -> list:
        sql = "SELECT rel, dst FROM kg_edges WHERE src=?" + (" AND rel=?" if rel else "")
        args = (node_id, rel) if rel else (node_id,)
        out = [(r, d) for r, d in self.con.execute(sql, args)]
        sql = "SELECT rel, src FROM kg_edges WHERE dst=?" + (" AND rel=?" if rel else "")
        out += [(r, s) for r, s in self.con.execute(sql, args)]
        return sorted(set(out))

    def drop(self, source: str, kinds: tuple):
        """Take back what one source said, before it says it again."""
        self.con.execute("DELETE FROM kg_facts WHERE source = ? AND kind IN (%s)" % ",".join("?" * len(kinds)),
                         (source, *kinds))

    def forget(self, at: datetime) -> int:
        return self.con.execute("DELETE FROM kg_facts WHERE expires_at<=?", (ts(at),)).rowcount

    def counts(self) -> dict:
        one = lambda sql: int(self.con.execute(sql).fetchone()[0])  # noqa: E731
        return {"nodes": one("SELECT COUNT(*) FROM kg_nodes"), "edges": one("SELECT COUNT(*) FROM kg_edges"),
                "facts": one("SELECT COUNT(*) FROM kg_facts")}
