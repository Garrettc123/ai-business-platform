"""The founder approval queue and the audit log.

Every action the software may not perform itself (see standards.ActionClass) becomes a proposal
here. A proposal is immutable: changing a draft means a new proposal. Approving one requires the
sha256 of the exact payload the approver reviewed, so an approval can never be applied to content
that changed after it was read. The software does not carry out an approved action; a person does,
then records it with `executed`.

Every proposal, decision and execution is written to an append-only audit log in which each entry
carries the hash of the one before it. `verify` recomputes the chain and finds the first entry that
was altered or removed.
"""
from __future__ import annotations

import hashlib
import json
import secrets
import sqlite3
from datetime import datetime, timedelta, timezone

from .rhns.graph import ts
from .standards import ActionClass, Violation

PENDING, APPROVED, REJECTED, EXECUTED, BLOCKED, EXPIRED = (
    "pending", "approved", "rejected", "executed", "blocked", "expired")
OPEN = (PENDING, APPROVED, BLOCKED)   # not yet carried out, turned down or run out
SCHEMA = """
CREATE TABLE IF NOT EXISTS approvals (
    id TEXT PRIMARY KEY, created_at TEXT NOT NULL, engagement TEXT NOT NULL, finding_key TEXT,
    action_class TEXT NOT NULL, title TEXT NOT NULL, payload TEXT NOT NULL, payload_sha256 TEXT NOT NULL,
    status TEXT NOT NULL, violations TEXT NOT NULL, expires_at TEXT NOT NULL,
    decided_by TEXT, decided_at TEXT, note TEXT, executed_by TEXT, executed_at TEXT, execution_note TEXT);
CREATE INDEX IF NOT EXISTS approvals_status ON approvals(status);
CREATE TABLE IF NOT EXISTS audit (
    seq INTEGER PRIMARY KEY AUTOINCREMENT, at TEXT NOT NULL, actor TEXT NOT NULL, event TEXT NOT NULL,
    subject TEXT NOT NULL, detail TEXT NOT NULL, prev_hash TEXT NOT NULL, hash TEXT NOT NULL);
"""
GENESIS = "0" * 64


def canonical(value) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def payload_hash(payload: dict) -> str:
    return hashlib.sha256(canonical(payload).encode("utf-8")).hexdigest()


class ApprovalError(Exception):
    pass


class AuditLog:
    def __init__(self, db: sqlite3.Connection):
        self.db = db
        db.executescript(SCHEMA)

    @staticmethod
    def _digest(prev: str, seq: int, at: str, actor: str, event: str, subject: str, detail: str) -> str:
        return hashlib.sha256(canonical([prev, seq, at, actor, event, subject, detail]).encode("utf-8")).hexdigest()

    def append(self, at: str, actor: str, event: str, subject: str, detail: dict) -> int:
        row = self.db.execute("SELECT seq, hash FROM audit ORDER BY seq DESC LIMIT 1").fetchone()
        seq, prev = (row[0] + 1, row[1]) if row else (1, GENESIS)
        body = canonical(detail)
        digest = self._digest(prev, seq, at, actor, event, subject, body)
        self.db.execute("INSERT INTO audit(seq, at, actor, event, subject, detail, prev_hash, hash) "
                        "VALUES (?,?,?,?,?,?,?,?)", (seq, at, actor, event, subject, body, prev, digest))
        return seq

    def verify(self) -> tuple[bool, int | None, int]:
        """(intact, first bad sequence number or None, entries checked)."""
        prev, expected_seq, count = GENESIS, 1, 0
        for seq, at, actor, event, subject, detail, prev_hash, digest in self.db.execute(
                "SELECT seq, at, actor, event, subject, detail, prev_hash, hash FROM audit ORDER BY seq"):
            count += 1
            if seq != expected_seq or prev_hash != prev or \
                    self._digest(prev, seq, at, actor, event, subject, detail) != digest:
                return False, seq, count
            prev, expected_seq = digest, seq + 1
        return True, None, count

    def entries(self, subject: str | None = None) -> list[dict]:
        q = "SELECT seq, at, actor, event, subject, detail FROM audit"
        rows = self.db.execute(q + (" WHERE subject = ? ORDER BY seq" if subject else " ORDER BY seq"),
                               (subject,) if subject else ())
        return [{"seq": r[0], "at": r[1], "actor": r[2], "event": r[3], "subject": r[4], "detail": json.loads(r[5])}
                for r in rows]


class ApprovalQueue:
    def __init__(self, db: sqlite3.Connection):
        self.db = db
        self.audit = AuditLog(db)

    def propose(self, *, engagement: str, title: str, action: ActionClass, payload: dict, at: datetime,
                violations: list[Violation] = (), finding_key: str | None = None, ttl_days: int = 7) -> dict:
        if action.software_may_perform:
            raise ApprovalError("%s needs no approval; the software may do it." % action.value)
        status = BLOCKED if violations or action is ActionClass.PROHIBITED else PENDING
        found = [str(v) for v in violations] or (["prohibited: never allowed"] if action is ActionClass.PROHIBITED
                                                 else [])
        pid = "A-" + secrets.token_hex(4)
        digest = payload_hash(payload)
        self.db.execute(
            "INSERT INTO approvals(id, created_at, engagement, finding_key, action_class, title, payload, "
            "payload_sha256, status, violations, expires_at) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
            (pid, ts(at), engagement, finding_key, action.value, title, canonical(payload), digest, status,
             canonical(found), ts(at + timedelta(days=ttl_days))))
        self.audit.append(ts(at), "system", "proposed" if status == PENDING else "blocked", pid,
                          # No title: it names the client, and an entry can never be removed from the chain.
                          {"engagement": engagement, "action": action.value, "sha256": digest, "violations": found})
        self.db.commit()
        return self.get(pid)

    def get(self, pid: str) -> dict:
        row = self.db.execute("SELECT * FROM approvals WHERE id = ?", (pid,)).fetchone()
        if row is None:
            raise ApprovalError("No proposal %s." % pid)
        cols = [d[0] for d in self.db.execute("SELECT * FROM approvals LIMIT 0").description]
        item = dict(zip(cols, row))
        item["payload"] = json.loads(item["payload"])
        item["violations"] = json.loads(item["violations"])
        return item

    def list(self, status: str | None = None, engagement: str | None = None) -> list[dict]:
        q, args = "SELECT id FROM approvals WHERE 1=1", []
        if status:
            q, args = q + " AND status = ?", args + [status]
        if engagement:
            q, args = q + " AND engagement = ?", args + [engagement]
        return [self.get(r[0]) for r in self.db.execute(q + " ORDER BY created_at, id", args)]

    def _require(self, pid: str, at: datetime, by: str, *allowed: str) -> dict:
        if not by.strip():
            raise ApprovalError("Say who is doing this: every decision is recorded with a person.")
        item = self.get(pid)
        if item["status"] in (PENDING, APPROVED) and ts(at) > item["expires_at"]:
            self._set(item, EXPIRED, at, "system", "expired", {})
            item = self.get(pid)
        if item["status"] not in allowed:
            raise ApprovalError("%s is %s, not %s." % (pid, item["status"], allowed[0]))
        return item

    def _set(self, item, status, at, actor, event, detail, **fields):
        """Move a proposal on from the state it was read in. If another command moved it first, nothing changes."""
        sets = ", ".join(["status = ?"] + ["%s = ?" % k for k in fields])
        if self.db.execute("UPDATE approvals SET %s WHERE id = ? AND status = ?" % sets,
                           [status, *fields.values(), item["id"], item["status"]]).rowcount != 1:
            raise ApprovalError("%s was just changed by another command. Look at it again." % item["id"])
        self.audit.append(ts(at), actor, event, item["id"], detail)
        self.db.commit()

    def approve(self, pid: str, *, by: str, sha256: str, at: datetime, note: str = "") -> dict:
        item = self._require(pid, at, by, PENDING)
        if sha256 != item["payload_sha256"]:
            raise ApprovalError("That is not the content of %s. Show it again and approve what you read." % pid)
        self._set(item, APPROVED, at, by, "approved", {"sha256": sha256, "note": note},
                  decided_by=by, decided_at=ts(at), note=note)
        return self.get(pid)

    def reject(self, pid: str, *, by: str, at: datetime, note: str = "") -> dict:
        self._set(self._require(pid, at, by, PENDING), REJECTED, at, by, "rejected", {"note": note}, decided_by=by,
                  decided_at=ts(at), note=note)
        return self.get(pid)

    def executed(self, pid: str, *, by: str, at: datetime, note: str = "") -> dict:
        """A person reports that they carried out an approved action (the software never does).

        An approval runs out with its proposal, so nothing is sent on it later. A person may still report, after
        that, what they sent while it held: the log says it was reported late."""
        item = self._require(pid, at, by, APPROVED, EXPIRED)
        if not item["decided_at"]:
            raise ApprovalError("%s expired without being approved." % pid)
        late = {"reported": "after the approval ran out"} if item["status"] == EXPIRED else {}
        self._set(item, EXECUTED, at, by, "executed", {"note": note, **late}, executed_by=by, executed_at=ts(at),
                  execution_note=note)
        return self.get(pid)

    def supersede(self, pid: str, *, at: datetime, by_pid: str) -> dict:
        """A newer proposal of the same kind replaced this one. The old content can no longer be approved, and an
        approval of it no longer holds: its files have been replaced."""
        item = self.get(pid)
        if item["status"] not in OPEN:
            raise ApprovalError("%s is %s; only an open proposal can be superseded." % (pid, item["status"]))
        self._set(item, EXPIRED, at, "system", "superseded", {"by": by_pid})
        return self.get(pid)

    def expire_one(self, pid: str, *, at: datetime, why: str) -> dict:
        """A proposal that can no longer be carried out."""
        self._set(self.get(pid), EXPIRED, at, "system", "expired", {"why": why})
        return self.get(pid)

    def forget(self, engagement: str):
        """Drop what an engagement's proposals said. Their number, dates, status and sha256 stay, so the
        audit log still matches them. The caller writes the one audit entry for the whole request."""
        for p in self.list(engagement=engagement):
            self.db.execute(
                "UPDATE approvals SET title = '(forgotten)', payload = ?, violations = '[]', note = '', "
                "execution_note = '', status = ? WHERE id = ?",
                (canonical({"kind": p["payload"].get("kind"), "forgotten": True}),
                 EXPIRED if p["status"] in OPEN else p["status"], p["id"]))

    def expire(self, at: datetime) -> int:
        stale = [r[0] for r in self.db.execute("SELECT id FROM approvals WHERE status IN (?, ?) AND expires_at < ?",
                                               (PENDING, APPROVED, ts(at)))]
        for pid in stale:
            self._set(self.get(pid), EXPIRED, at, "system", "expired", {})
        return len(stale)


def now_utc() -> datetime:
    return datetime.now(timezone.utc).replace(microsecond=0)
