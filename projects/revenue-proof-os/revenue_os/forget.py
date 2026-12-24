"""Forget a client on request.

`about` shows what the workspace holds on a client. `forget` deletes it: their files and
deliverables, findings, outcomes, memory, run history, and the text of every proposal. The database
is rewritten afterwards, so the deleted rows don't linger in its free space, and backups that still
hold the client are replaced by one that doesn't.

What stays holds no client data: for each engagement its number, offer, dates and our own fee (our
books), and the audit log, whose chain would break if an entry were removed. The log names
proposals by number and sha256, never by client; notes a person typed into it stay as typed.
"""
from __future__ import annotations

import json
from datetime import datetime, timezone

from .approvals import now_utc
from .backup import backup, copies, folders_used, _drop
from .daily import today
from .engine import FORGOTTEN, OFFERS, RunError, Workspace, client_name, write_queue_page
from .rhns.graph import ts


def about(ws: Workspace, client: str) -> dict:
    """What the workspace holds on a client. Reads only."""
    client = client_name(client)
    mine = [e for e in ws.ledger.engagements() if e["client"].strip().lower() == client.lower()]
    if not mine:
        raise RunError("Nothing is held on %s. Use the client's name exactly as it was run." % client)
    eids = [e["id"] for e in mine]
    in_log = [e["seq"] for e in ws.queue.audit.entries()
              if client.lower() in json.dumps(e["detail"], ensure_ascii=False).lower()]
    held = [str(root) for root in folders_used(ws) if copies(ws, root)]
    gone = [str(root) for root in folders_used(ws) if not root.is_dir() and root != ws.home.resolve() / "backups"]
    return {"client": mine[-1]["client"], "engagements": eids,
            "with_files": [e["id"] for e in mine if (ws.home / e["folder"]).exists()],
            "findings": _count(ws, "decisions", eids), "outcomes": _count(ws, "outcomes", eids),
            "proposals": sum(len(ws.queue.list(engagement=eid)) for eid in eids),
            "subjects": len(_subjects(ws, eids)), "log_entries_naming_them": in_log,
            "backup_folders": held, "backup_folders_not_found": gone}


def forget(ws: Workspace, *, client: str, confirm: str, by: str, at: datetime | None = None) -> dict:
    """Delete it. `confirm` is the client's name typed again; `by` is who is doing it."""
    seen = about(ws, client)
    if not by.strip():
        raise RunError("Say who is doing this, with --by.")
    if confirm.strip().lower() != seen["client"].strip().lower():
        raise RunError("That is not the client's name. Nothing was deleted.")
    at = (at or now_utc()).astimezone(timezone.utc)
    eids, db = seen["engagements"], ws.db
    pids = _subjects(ws, eids)
    for eid in eids:
        ws.ledger.delete_folder(ws.home, ws.ledger.engagement(eid)["folder"])
    for pid in pids:
        db.execute("DELETE FROM kg_edges WHERE src = ? OR dst = ?", (pid, pid))
        db.execute("DELETE FROM kg_nodes WHERE id = ?", (pid,))
    for eid in eids:
        node = "engagement:" + eid
        db.execute("DELETE FROM kg_edges WHERE src = ? OR dst = ?", (node, node))
        db.execute("DELETE FROM kg_nodes WHERE id = ?", (node,))
        db.execute("DELETE FROM kg_facts WHERE source = ?", (eid,))
        db.execute("DELETE FROM decisions WHERE engagement = ?", (eid,))
        db.execute("DELETE FROM outcomes WHERE engagement = ?", (eid,))
        db.execute("DELETE FROM payments WHERE engagement = ? AND finding_key != ''", (eid,))  # our fee's stays
        db.execute("DELETE FROM public_use WHERE engagement = ?", (eid,))
        db.execute("DELETE FROM trained WHERE example LIKE ?", (eid + "|%",))
        ws.queue.forget(eid)
        db.execute("UPDATE engagements SET client = ?, summary = '{}', input_sha256 = '', direct_cost = NULL, "
                   "margin = NULL, margin_evidence = NULL, attribution_tier = 0, "
                   "purged_at = COALESCE(purged_at, ?) WHERE id = ?", (FORGOTTEN, ts(at), eid))
    for offer in OFFERS:
        db.execute("DELETE FROM episodes WHERE scope = ?", ("%s|%s" % (offer, seen["client"].strip().lower()),))
        db.execute("DELETE FROM models WHERE name = ?", (ws.model_name(offer, seen["client"]),))
    ws.queue.audit.append(ts(at), by.strip(), "forgot", "client", {"engagements": eids})
    db.commit()
    db.execute("VACUUM")
    write_queue_page(ws)
    today(ws, now=at)
    replaced = []
    if seen["backup_folders"]:
        old = [path for root in folders_used(ws) for path in copies(ws, root)]
        for root in seen["backup_folders"]:
            backup(ws, to=root, at=at)
        replaced = _drop([path for path in old if path.exists()])
    return {**seen, "backups_deleted": replaced}


def _count(ws, table: str, eids: list) -> int:
    return sum(ws.db.execute("SELECT COUNT(*) FROM %s WHERE engagement = ?" % table, (eid,)).fetchone()[0]
               for eid in eids)


def _subjects(ws, eids: list) -> list:
    """Every pseudonym these engagements put in memory. A pseudonym includes the client, so none is shared."""
    pids = set()
    for eid in eids:
        pids |= {r[0] for r in ws.db.execute("SELECT src FROM kg_edges WHERE rel = 'seen_in' AND dst = ?",
                                             ("engagement:" + eid,))}
        for (ids,) in ws.db.execute("SELECT identities FROM decisions WHERE engagement = ?", (eid,)):
            pids |= set(json.loads(ids))
    return sorted(pids)
