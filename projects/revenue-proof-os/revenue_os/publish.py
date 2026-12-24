"""Public use of an engagement's memorandum: the client's permission and a second person's review.

A case study, a website figure or a testimonial needs both. The permission names where the client
wrote it, and can be withdrawn. The review names the sha256 of the memorandum that was read, so any
later change to a figure cancels it. The reviewer must be someone who did no work on the
engagement: anyone the audit log shows acting on it can't also review it.

Names are typed, not proven. The software can refuse one name twice; it can't tell who is typing.
"""
from __future__ import annotations

from datetime import datetime, timezone

from .approvals import now_utc, payload_hash
from .engine import FORGOTTEN, RunError, Workspace
from .rhns.graph import ts


def memo(ws: Workspace, eid: str, *, public: bool = False) -> dict:
    """The memorandum, whether it may be used publicly, and what is missing if not."""
    m = ws.ledger.memorandum(eid)
    m["memo_sha256"] = _sha256(m)
    why = _blocked(ws, m)
    return {**m, "may_publish": why is None, "publish_blocked": why, "refused": public and why is not None}


def permit(ws: Workspace, eid: str, *, evidence: str, by: str, at: datetime | None = None) -> dict:
    """Record the client's written permission, and where it is."""
    by, at = _person(by), (at or now_utc()).astimezone(timezone.utc)
    if ws.ledger.engagement(eid)["client"] == FORGOTTEN:
        raise RunError("This client asked to be forgotten.")
    if not evidence.strip():
        raise RunError("Say where the client's written permission is, e.g. \"client email 2027-01-20\".")
    ws.db.execute("INSERT INTO public_use (engagement, evidence, permission_by, permission_at) VALUES (?,?,?,?) "
                  "ON CONFLICT(engagement) DO UPDATE SET evidence=excluded.evidence, "
                  "permission_by=excluded.permission_by, permission_at=excluded.permission_at",
                  (eid, evidence.strip(), by, ts(at)))
    ws.queue.audit.append(ts(at), by, "permission", eid, {"public_use": True})
    ws.db.commit()
    return memo(ws, eid)


def withdraw(ws: Workspace, eid: str, *, by: str, at: datetime | None = None) -> dict:
    """The client took their permission back. The review goes with it."""
    by, at = _person(by), (at or now_utc()).astimezone(timezone.utc)
    ws.ledger.engagement(eid)
    ws.db.execute("DELETE FROM public_use WHERE engagement = ?", (eid,))
    ws.queue.audit.append(ts(at), by, "permission", eid, {"public_use": False})
    ws.db.commit()
    return memo(ws, eid)


def review(ws: Workspace, eid: str, *, sha256: str, by: str, at: datetime | None = None) -> dict:
    """A second person approves the memorandum they read, named by its sha256."""
    by, at = _person(by), (at or now_utc()).astimezone(timezone.utc)
    m = memo(ws, eid)
    if _record(ws, eid) is None:
        raise RunError("Record the client's permission first.")
    if _key(by) in _hands(ws, eid):
        raise RunError("%s worked on this engagement. A second person has to review it." % by)
    if sha256.strip().lower() != m["memo_sha256"]:
        raise RunError("That is not the memorandum as it stands. Read it again and review that one.")
    ws.db.execute("UPDATE public_use SET reviewed_by = ?, reviewed_at = ?, reviewed_sha256 = ? WHERE engagement = ?",
                  (by, ts(at), m["memo_sha256"], eid))
    ws.queue.audit.append(ts(at), by, "reviewed", eid, {"memo_sha256": m["memo_sha256"]})
    ws.db.commit()
    return memo(ws, eid)


def _blocked(ws: Workspace, m: dict) -> str | None:
    r = _record(ws, m["engagement"])
    if r is None:
        return "needs the client's permission and a reviewer's approval"
    if not r["reviewed_by"]:
        return "needs a second person's review"
    if r["reviewed_sha256"] != m["memo_sha256"]:
        return "the memorandum changed after it was reviewed, so it needs a new review"
    if _key(r["reviewed_by"]) in _hands(ws, m["engagement"]):
        return "the reviewer also worked on this engagement, so a second person has to review it"
    return None


def _record(ws: Workspace, eid: str) -> dict | None:
    row = ws.db.execute("SELECT reviewed_by, reviewed_sha256 FROM public_use WHERE engagement = ?", (eid,)).fetchone()
    return dict(zip(("reviewed_by", "reviewed_sha256"), row)) if row else None


def _hands(ws: Workspace, eid: str) -> set:
    """Everyone the audit log shows working on the engagement, and whoever signs the messages."""
    who = [ws.setting("sender") or ""]
    for subject in [eid, *(p["id"] for p in ws.queue.list(engagement=eid))]:
        who += [e["actor"] for e in ws.queue.audit.entries(subject) if e["event"] != "reviewed"]
    return {_key(name) for name in who} - {"", "system"}


def _sha256(m: dict) -> str:
    return payload_hash({k: v for k, v in m.items() if k not in ("may_publish", "publish_blocked")})


def _person(by: str) -> str:
    by = " ".join(by.split())
    if not by or by.casefold() == "system":
        raise RunError("Say who is doing this, with --by.")
    return by


def _key(name: str) -> str:
    return " ".join(name.split()).casefold()
