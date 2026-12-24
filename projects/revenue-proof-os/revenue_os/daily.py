"""Today: one ranked list of what needs the founder, across every client and offer.

Each engagement already knows what it waits for: a proposal to read, an approved message to send, a
blocker to clear, a lien notice date coming up, an outcome to ask about. Today collects them from
the ledger, the queue and memory, puts the most urgent first, and gives the command for each.

    now         a broken audit log, or a date or promise already missed
    today       due by the end of the local day
    this week   due within 7 days
    when you can

It purges first, as every run does, so opening it each morning also keeps the 7-day deletion. The
list names clients, engagements and counts. It never copies a client's rows (a number, a lead, an
invoice, a job), because today.html sits outside the folders the purge deletes.
"""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

from . import render
from .approvals import APPROVED, BLOCKED, EXECUTED, EXPIRED, PENDING, now_utc
from .backup import last_backup
from .engine import (FORGOTTEN, NEEDS_HUMAN, NEGATIVE, OFFERS, POSITIVE, PROSPECTING_DAILY_LIMIT, RECOVER_NOW,
                     Workspace, findings, prospecting_passed, purge, shell_word, with_home, zone_of)
from .offers.lien_notices import day_text
from .offers.missed_calls import local_text
from .rhns.graph import from_ts, ts
from .rhns.store import private

NOW, TODAY, WEEK, LATER = "now", "today", "this week", "when you can"
BANDS = (NOW, TODAY, WEEK, LATER)
# Turnaround on the offer pages: within 24 hours of the log; a 48-hour target for the lead review.
# Counted from the first run, so run a file the day it arrives.
PROMISE_HOURS = {"missed_calls": 24, "lead_review": 48}
LIEN_DAYS = 10            # the days the lien tool counts as "mail now"
ASK_AFTER, ASK_UNTIL = timedelta(days=7), timedelta(days=45)   # after delivery: ask what happened
PAID_BY = timedelta(days=3)       # after a payment request: look for the payment
MISSED_FOR = timedelta(days=14)   # how long an engagement that was never delivered stays on the list
SENDS = ("delivery", "request_data")
BACKUP_EVERY = timedelta(days=2)  # a daily backup that has missed a day


def today(ws: Workspace, *, now: datetime | None = None, tz: str = "America/Chicago") -> dict:
    zone = zone_of(tz)
    now = (now or now_utc()).astimezone(timezone.utc)
    purge(ws, now)
    items: list = []

    def add(what: str, why: str, do: list, *, due: datetime | None = None, e: dict | None = None, first=False,
            overdue=False):
        if first or overdue or (due and due <= now):
            band = NOW
        elif due is None or due > now + timedelta(days=7):
            band = LATER
        else:
            band = TODAY if due.astimezone(zone).date() == now.astimezone(zone).date() else WEEK
        items.append({"band": band, "what": what, "why": why, "do": do, "due": ts(due) if due else None,
                      "due_text": local_text(due, zone) if due else None, "client": e["client"] if e else None,
                      "engagement": e["id"] if e else None, "first": first})

    intact, bad, _ = ws.queue.audit.verify()
    if not intact:
        add("Stop approving: the audit log is broken at entry %s" % bad, "Something changed or removed an entry. Find "
            "out what before approving anything else.", ["revenue-os audit"], first=True)

    engagements = [e for e in ws.ledger.engagements() if e["client"] != FORGOTTEN]
    final = {(o["engagement"], o["finding_key"]) for o in ws.ledger.outcomes() if o["outcome"] in POSITIVE + NEGATIVE}
    newest_file, newest_offer, first_run, lien_jobs = {}, {}, {}, {}
    for e in engagements:  # oldest first, so the newest engagement wins
        same = (e["client"].lower(), e["offer"], e["input_sha256"])
        newest_file[same] = e["id"]
        newest_offer[(e["client"].lower(), e["offer"])] = e["id"]
        first_run.setdefault(same, from_ts(e["created_at"]))
    for e in reversed(engagements):  # newest first: the newest file that lists a job says what its date is
        if e["offer"] == "lien_notices":
            seen = lien_jobs.setdefault(e["client"].lower(), set())
            e["mail_by"] = _lien_dates(ws, e, seen)
            seen |= _jobs(ws, e["id"])
    deleted: dict = {}
    for e in engagements:
        if e["purged_at"] and now - from_ts(e["purged_at"]) < timedelta(days=1):
            deleted.setdefault(e["client"], []).append(e["id"])
        same = (e["client"].lower(), e["offer"], e["input_sha256"])
        if newest_file[same] != e["id"]:
            continue  # the same file was run again on a later day
        # The turnaround was promised from the day the file came in, not from the day it was run again.
        _engagement(ws, e, first_run[same], now, zone, final, newest_offer[same[:2]] == e["id"], add)

    for client, eids in sorted(deleted.items()):
        add("Delete your other copies of what %s sent" % client, "The workspace has deleted its copy (%s). Email, "
            "downloads and sent files are yours to delete, within 7 days of receiving them." % ", ".join(eids), [],
            overdue=True)

    items.sort(key=lambda i: (BANDS.index(i["band"]), not i["first"], i["due"] or "9", i["engagement"] or ""))
    local = now.astimezone(zone)
    backed_up = last_backup(ws)
    result = {"at": ts(now), "day": day_text(local.date().isoformat()), "items": items,
              "last_backup": ts(backed_up) if backed_up else None,
              "backup_text": "Last backup: %s." % local_text(backed_up, zone) if backed_up else "Never backed up.",
              "backup_due": bool(engagements) and (backed_up is None or now - backed_up > BACKUP_EVERY),
              "counts": {b: sum(1 for i in items if i["band"] == b) for b in BANDS},
              "prospecting_passed_today": len(prospecting_passed(ws, now, zone)),
              "prospecting_daily_limit": PROSPECTING_DAILY_LIMIT}
    path = write_page(ws, result)
    return {**result, "page": str(path)}


def _engagement(ws, e, created, now, zone, final, newest, add):
    eid, name, client = e["id"], OFFERS[e["offer"]]["name"], e["client"]
    delivered = from_ts(e["delivered_at"]) if e["delivered_at"] else None
    kept_until = from_ts(e["purge_after"])
    mail_by = e.get("mail_by", {})
    proposals = ws.queue.list(engagement=eid)
    show = lambda p: "revenue-os queue show %s" % p["id"]                        # noqa: E731
    done = lambda p: "revenue-os queue executed %s --by YOUR_NAME" % p["id"]     # noqa: E731

    sends = [p for p in proposals if p["payload"].get("kind") in SENDS]
    send = _current(sends)
    sent = any(p["status"] == EXECUTED for p in sends)
    if send:
        # Late when the offer page's turnaround passes, or a notice has to be mailed, or the file is deleted.
        due = min([kept_until] + [created + timedelta(hours=h) for h in [PROMISE_HOURS.get(e["offer"])] if h]
                  + [_end_of(d, zone) for d in mail_by])
        kind = "the %s" % name if send["payload"]["kind"] == "delivery" else "the request for a complete call log"
        check = [k for k, d in _decisions(ws, eid) if d == NEEDS_HUMAN and (eid, k) not in final]
        first = " %d finding%s need%s your decision first: revenue-os findings %s --decision NEEDS_HUMAN." % (
            len(check), "" if len(check) == 1 else "s", "s" if len(check) == 1 else "", eid) if check else ""
        if send["status"] == APPROVED:
            add("Send %s to %s" % (kind, client), "You approved it. Send it yourself, then record it.",
                [show(send), done(send)], due=due, e=e)
        elif send["status"] == PENDING:
            add("Read and approve %s for %s" % (kind, client), "Drafted and waiting for you.%s" % first, [show(send)],
                due=due, e=e)
        elif send["status"] == BLOCKED:
            add("Unblock %s for %s" % (kind, client), " ".join(send["violations"]), [show(send)], due=due, e=e)
        elif send["status"] == EXPIRED and send["decided_at"] and not sent and now - created < MISSED_FOR:
            add("Did you send %s to %s?" % (kind, client), "You approved it, and the approval has run out. If you sent "
                "it, record it. If not, ask for a new export, or tell them it's closed.", [show(send), done(send)],
                due=due, e=e)
        elif send["status"] == EXPIRED and not sent and now - created < MISSED_FOR:
            add("Never sent to %s: %s" % (client, kind), "The proposal expired. Ask for a new export, or tell them "
                "it's closed.", [], due=due, e=e)

    asks = [p for p in proposals if p["payload"].get("kind") == "payment_request"]
    ask = _current(asks)
    if ask and not any(p["status"] in (EXECUTED, "rejected") for p in asks):
        price = "$%d" % ask["payload"]["amount_usd"]
        gone = ask["status"] == EXPIRED or (ask["status"] == BLOCKED and kept_until <= now)  # can't be run again
        if gone:
            if delivered and now - delivered < ASK_UNTIL:
                add("%s was never asked for the %s" % (client, price), "The payment request ran out. If the list was "
                    "useful, write the message yourself and check it before you send it.",
                    ["revenue-os check message.txt --purpose deliverable"], e=e)
        elif ask["status"] == APPROVED:
            add("Send %s the %s payment request" % (client, price), "You approved it. Send it yourself, then record "
                "it.", [show(ask), done(ask)], due=from_ts(ask["expires_at"]), e=e)
        elif ask["status"] == BLOCKED:
            no_link = "[insert payment link]" in ask["payload"]["message"]
            add("Clear what blocks the %s payment request for %s" % (price, client),
                "No payment link is set." if no_link else " ".join(ask["violations"]),
                ["revenue-os settings --payment-link-missed-calls LINK",
                 "then run the same file again: revenue-os run missed_calls FILE --client %s" % shell_word(client)],
                due=from_ts(ask["expires_at"]), e=e)
        elif delivered and ask["status"] == PENDING:
            add("Ask %s for the %s" % (client, price), "The list was delivered %s. If it was useful, approve and send "
                "the payment request; if not, reject it." % local_text(delivered, zone), [show(ask)],
                due=from_ts(ask["expires_at"]), e=e)

    paid_ask = next((p for p in asks if p["status"] == EXECUTED), None)
    if paid_ask and e["fee"] is None and PAID_BY <= now - from_ts(paid_ask["executed_at"]) < ASK_UNTIL:
        add("See whether %s paid the $%d" % (client, paid_ask["payload"]["amount_usd"]), "You sent the payment request "
            "%s, and no fee is recorded. Export your payments from the provider and match them." % local_text(
                from_ts(paid_ask["executed_at"]), zone), ["revenue-os payments FILE"], e=e)

    for d, jobs in mail_by.items():
        if delivered and timedelta(0) <= _end_of(d, zone) - now <= timedelta(days=LIEN_DAYS):
            add("%s has %d job%s with a lien notice to mail by %s" % (client, jobs, "" if jobs == 1 else "s",
                                                                      day_text(d)),
                "The client mails it. Check that they have the draft and the date." + (
                    "" if newest else " Their newer file doesn't list %s: ask whether it was paid." % (
                        "this job" if jobs == 1 else "these jobs")),
                ["revenue-os findings %s" % eid], due=_end_of(d, zone), e=e)

    if delivered and newest and e["offer"] != "lien_notices" and ASK_AFTER <= now - delivered < ASK_UNTIL:
        waiting = [k for k, d in _decisions(ws, eid) if d in (RECOVER_NOW, NEEDS_HUMAN) and (eid, k) not in final]
        if waiting:
            add("Ask %s what happened with the %s" % (client, name), "%d finding%s from %s %s no recorded outcome. A "
                "newer export shows part of it." % (len(waiting), "" if len(waiting) == 1 else "s",
                                                    local_text(delivered, zone), "has" if len(waiting) == 1 else
                                                    "have"),
                ["revenue-os progress FILE --client %s" % shell_word(client),
                 "revenue-os outcome %s KEY OUTCOME --by YOUR_NAME --evidence WHERE" % eid], e=e)


def _current(proposals: list) -> dict | None:
    """The newest one still open, else the newest: a replaced proposal never hides the one that replaced it."""
    still_open = [p for p in proposals if p["status"] in (PENDING, APPROVED, BLOCKED)]
    return (still_open or proposals or [None])[-1]


def _decisions(ws, eid: str) -> list:
    return ws.db.execute("SELECT finding_key, decision FROM decisions WHERE engagement = ? ORDER BY finding_key",
                         (eid,)).fetchall()


def _jobs(ws, eid: str) -> set:
    """The pseudonyms of the jobs an engagement has findings on."""
    return {pid for ids, in ws.db.execute("SELECT identities FROM decisions WHERE engagement = ?", (eid,))
            for pid in json.loads(ids) if pid.startswith("job:")}


def _lien_dates(ws, e: dict, elsewhere: set) -> dict:
    """Mail-by dates and how many jobs each one covers: from the engagement's report while it exists, so a
    date that has passed still counts against an undelivered engagement, and from memory after that. Jobs
    listed `elsewhere`, in a newer file, are left to it. A job a newer file leaves out keeps its reminder."""
    eid = e["id"]
    about = dict((key, set(json.loads(ids))) for key, ids in ws.db.execute(
        "SELECT finding_key, identities FROM decisions WHERE engagement = ?", (eid,)))
    closed = {o["finding_key"] for o in ws.ledger.outcomes(eid) if o["outcome"] in POSITIVE + NEGATIVE}
    if (ws.home / e["folder"] / "report.json").exists():
        days = [d["due"] for d in findings(ws, eid)
                if d["kind"] in ("notice_due", "notice_upcoming") and d["key"] not in closed
                and not about.get(d["key"], set()) & elsewhere]
    else:
        done = elsewhere | {pid for key, pids in about.items() if key in closed for pid in pids}
        days = [day for pid, day in ws.db.execute("SELECT entity, value FROM kg_facts WHERE kind = 'lien_mail_by' AND "
                                                  "source = ?", (eid,)) if pid not in done]
    return {day: days.count(day) for day in sorted(set(days))}


def _end_of(day: str, zone) -> datetime:
    y, m, d = (int(x) for x in day.split("-"))
    return datetime(y, m, d, 23, 59, tzinfo=zone).astimezone(timezone.utc)


def write_page(ws: Workspace, result: dict) -> Path:
    path = ws.home / "today.html"
    items = [{**i, "why": with_home(ws.home, i["why"]), "do": [with_home(ws.home, d) for d in i["do"]]}
             for i in result["items"]]
    path.write_text(render.today_page({**result, "items": items}), encoding="utf-8")
    private(path)
    return path


def today_text(result: dict) -> str:
    lines = ["%s: %s" % (result["day"], ", ".join("%d %s" % (n, b) for b, n in result["counts"].items() if n)
                         or "nothing is waiting for you.")]
    for n, i in enumerate(result["items"], start=1):
        lines.append("%2d. [%s] %s%s" % (n, i["band"], i["what"], " · due %s" % i["due_text"] if i["due_text"] else ""))
        lines.append("    %s" % i["why"])
        lines += ["      " + d for d in i["do"]]
    lines += ["", "Prospecting messages checked today: %d of %d." % (result["prospecting_passed_today"],
                                                                     result["prospecting_daily_limit"]),
              result["backup_text"] + (" Back up now: revenue-os backup" if result["backup_due"] else "")]
    return "\n".join(lines)
