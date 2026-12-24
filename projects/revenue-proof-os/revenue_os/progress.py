"""Progress: what a client's newer file shows about the findings from an earlier one.

The missed-call list, the lead review and the chase list each end with a client acting on findings.
A newer export of the same records shows part of what happened. Progress reads it, matches its rows
to the earlier findings by pseudonym (so it works after the raw files are deleted), and says for
each finding only what the newer file shows:

    invoices   marked paid, written off, a lower balance, still open, or not in the file
    calls      called back since the list, reached, called again, or no later call
    leads      now has an owner or a next step, closed, or still flagged

An outcome is suggested only where the file itself states one: an invoice the client's own list
marks paid or written off. "Paid" on a row whose figures don't cover what was owed says the invoice is
closed, not how much came in. An invoice missing from an open-invoice list, or one with nothing owed and
no word why, may have been paid, credited or voided. All of those are left to a person. Nothing is
recorded until a person names the sha256 of the suggestions they read. The newer file is not kept.
"""
from __future__ import annotations

import json
from datetime import datetime, timezone

from .approvals import now_utc, payload_hash
from .engine import (NEGATIVE, POSITIVE, RunError, Workspace, client_file, client_name, findings, invoice_identities,
                     lead_identities, own_subjects, record_outcome, zone_of)
from .evidence import js_trim
from .intake import not_a_lead_list
from .offers import lead_review as lr
from .offers import receivables as rv
from .offers.lien_notices import parse_money
from .offers.missed_calls import check_log, local_text
from .rhns.graph import from_ts
from .tables import cell, find_header, read_csv

PAID = {"paid", "paidinfull", "fullypaid"}
WRITTEN_OFF = {"writtenoff", "writeoff"}
VOID = {"void", "voided", "cancelled", "canceled", "deleted"}
FINAL = POSITIVE + NEGATIVE
CENT = 0.005
LEAD_FLAGS = {"no_owner": "has an owner now", "no_next_step": "has a next step now",
              "contact_unknown": "has a contact time now", "date_unreadable": "the created date can be read now"}
STATES = {
    "paid": "marked paid", "written_off": "marked written off", "void": "voided",
    "cleared": "nothing owed now", "lower": "lower balance", "open": "still open", "check": "check by hand",
    "called_back": "called back", "reached": "got through", "called_again": "called again, no call back",
    "quiet": "no later call",
    "closed": "closed", "fixed": "gaps filled", "partly": "some gaps filled", "flagged": "still flagged",
    "not_listed": "not in the newer file", "recorded": "already recorded",
}


def progress(ws: Workspace, *, path, client: str, now: datetime | None = None, tz: str = "America/Chicago") -> dict:
    """Match a newer file to the client's earlier findings. Reads only."""
    client, zone = client_name(client), zone_of(tz)
    now = (now or now_utc()).astimezone(timezone.utc)
    text, sha = client_file(path)
    earlier = _earlier(ws, client)
    if not earlier:
        raise RunError("No earlier missed-call list, lead review or chase list for %s. Use the client's name exactly "
                       "as it was run." % client)
    if any(sha == f["input_sha256"] for f in earlier):
        raise RunError("This is the file an earlier engagement ran on. Progress needs a newer export.")
    refused = []
    for offer, reader in (("receivables", _invoices), ("missed_calls", _calls), ("lead_review", _leads)):
        mine = [f for f in earlier if f["offer"] == offer]
        if not mine:
            continue
        try:
            items = reader(ws, text, mine, client=client, now=now, tz=tz, zone=zone)
        except ValueError as e:
            refused.append(str(e))
            continue
        break
    else:
        raise RunError("Can't match this file to the earlier work for %s. %s" % (client, " ".join(refused)))
    titles = {(eid, d["key"]): d["title"] for eid in {i["engagement"] for i in items} for d in findings(ws, eid)}
    for i in items:
        i["title"] = titles.get((i["engagement"], i["finding"]), "(purged)")
    suggested = [{"engagement": i["engagement"], "finding": i["finding"], "outcome": i["state"],
                  "amount": i["amount"] if i["state"] == "paid" else None,
                  "evidence": "client's newer invoice list (sha256 %s), row %d: status %s" % (
                      sha[:12], i["row"], i["status"])}
                 for i in items if i["state"] in ("paid", "written_off")]
    counts = {s: n for s in STATES if (n := sum(1 for i in items if i["state"] == s))}
    return {"client": client, "offer": offer, "file_sha256": sha, "findings": len(items), "counts": counts,
            "matched": sum(1 for i in items if i["state"] not in ("not_listed", "quiet", "recorded")),
            "paid_amount": round(sum(s["amount"] for s in suggested if s["outcome"] == "paid"), 2),
            "items": items, "suggested": suggested, "suggested_sha256": payload_hash({"outcomes": suggested})}


def record(ws: Workspace, seen: dict, *, sha256: str, by: str, at: datetime | None = None) -> list:
    """Record the suggested outcomes a person read, named by their sha256."""
    if not seen["suggested"]:
        raise RunError("This file states no outcome to record.")
    if sha256.strip().lower() != seen["suggested_sha256"]:
        raise RunError("Those are not the outcomes this file suggests. Run progress again and record what you read.")
    with ws.db.together():
        return [record_outcome(ws, engagement=s["engagement"], finding_key=s["finding"], outcome=s["outcome"], by=by,
                               evidence=s["evidence"], amount=s["amount"], at=at) for s in seen["suggested"]]


def _earlier(ws: Workspace, client: str) -> list:
    """The client's earlier findings, newest engagement first, one per subject and kind."""
    done = {(o["engagement"], o["finding_key"]): o["outcome"] for o in ws.ledger.outcomes() if o["outcome"] in FINAL}
    out, seen = [], {}
    for e in reversed(ws.ledger.engagements()):
        if e["client"].strip().lower() != client.lower() or e["offer"] == "lien_notices":
            continue
        for key, kind, ids, cues, amount, at in ws.db.execute(
                "SELECT finding_key, kind, identities, cues, amount, at FROM decisions WHERE engagement = ? "
                "ORDER BY priority DESC, finding_key", (e["id"],)).fetchall():
            pids = json.loads(ids)
            subject = (kind if e["offer"] == "receivables" else e["offer"], _own(e["offer"], pids) or key)
            outcome = done.get((e["id"], key))
            if subject in seen:  # on an older list too: remember an outcome recorded there
                if outcome and not seen[subject]["outcome"]:
                    seen[subject].setdefault("before", (outcome, e["id"]))
                continue
            seen[subject] = {
                "engagement": e["id"], "input_sha256": e["input_sha256"], "offer": e["offer"], "finding": key,
                "kind": kind, "pids": pids, "cues": json.loads(cues), "amount": amount, "at": from_ts(at),
                "outcome": outcome}
            out.append(seen[subject])
    return out


def _own(offer: str, pids: list) -> str | None:
    """The pseudonym that names the finding itself: the invoice, not its customer or job."""
    return next(iter(own_subjects(offer, pids)), None)


def _item(f: dict, state: str, note: str, row: int | None = None, status: str = "") -> dict:
    return {"engagement": f["engagement"], "finding": f["finding"], "kind": f["kind"], "state": state, "note": note,
            "row": row, "status": status, "amount": f["amount"]}


# ---- invoices ---------------------------------------------------------------------------------------

def _invoices(ws, text, earlier, *, client, now, tz, zone) -> list:
    records = read_csv(text)
    try:
        at, cols = find_header(records, rv.COLUMNS, lambda c: c["number"] is not None
                               and (c["balance"] is not None or c["amount"] is not None))
    except LookupError:
        raise ValueError("No invoice columns found. The list needs the invoice number, and the amount or "
                         "balance.") from None
    today = now.astimezone(zone).date()
    rows: dict = {}
    for line, cells in records[at + 1:]:
        def get(k, cells=cells):
            return js_trim(cell(cells, cols[k]))

        if get("type") and lr.normalize_header(get("type")) != "invoice":
            continue
        ids = invoice_identities({"customer": get("customer"), "job": get("job"), "number": get("number")})
        for kind, value in ids:
            if kind == "invoice":
                rows.setdefault(ws.pseudo(kind, "%s|%s" % (client.lower(), value)), []).append(
                    (line, {k: get(k) for k in cols}))
    items, owed = [], {}
    for f in earlier:  # an invoice's balance and its retainage are two findings on one row
        own = _own("receivables", f["pids"])
        owed[own] = owed.get(own, 0) + f["amount"]
    for f in earlier:
        own = _own("receivables", f["pids"])
        found = rows.get(own, []) if own else []
        if f["outcome"]:
            items.append(_item(f, "recorded", "Recorded as %s." % f["outcome"].replace("_", " ")))
        elif f.get("before"):
            items.append(_item(f, "check", "Recorded as %s in engagement %s, then listed as owed again." % (
                f["before"][0].replace("_", " "), f["before"][1])))
        elif own is None:
            items.append(_item(f, "check", "The earlier list gave this invoice no number, so it can't be matched."))
        elif not found:
            items.append(_item(f, "not_listed", "An open-invoice list leaves out more than paid invoices, so this "
                                                "can't show why."))
        elif len(found) > 1:
            items.append(_item(f, "check", "On %d rows of the newer file (%s)." % (
                len(found), ", ".join(str(line) for line, _ in found))))
        else:
            items.append(_invoice(f, found[0][0], found[0][1], today, round(owed[own], 2)))
    return items


def _unproven(f: dict, v: dict, owed: float, *, amount, paid, balance) -> str:
    """Why a row marked paid doesn't show that what was owed came in, or "". Nothing owed on it is not enough
    when the row's own figures add up to less: the rest was credited."""
    if v["balance"] and balance is None:
        return "its balance can't be read"
    if v["paid"] and paid is None:
        return "the amount paid can't be read"
    figure = amount if paid is None else paid
    if figure is None:
        return "" if balance is not None else "the list doesn't say how much"
    if figure < owed - CENT:
        return "it shows %s%s, less than the %s owed when the list was made" % (
            rv.money_text(figure), "" if paid is None else " paid", rv.money_text(owed))
    if f["kind"] == "retainage_due" and balance is None and (v["retainage"] or v["retainage_pct"]):
        return "it still lists retainage and shows no balance"
    return ""


def _invoice(f: dict, row: int, v: dict, today, owed: float) -> dict:
    status = lr.normalize_header(v["status"])
    amount, paid = parse_money(v["amount"]), parse_money(v["paid"]) if v["paid"] else None
    balance = parse_money(v["balance"]) if v["balance"] else None
    if balance is None and amount is not None and paid is not None:
        balance = round(amount - paid, 2)
    if status in PAID:
        if balance is not None and balance > CENT:
            return _item(f, "check", "Marked %s, but it shows %s owed." % (v["status"], rv.money_text(balance)), row)
        why = _unproven(f, v, owed, amount=amount, paid=paid, balance=balance)
        if why:
            return _item(f, "check", "Marked %s, but %s. Ask what was received, then record that amount." % (
                v["status"], why), row)
        return _item(f, "paid", "Marked %s. It was %s when the list was made." % (
            v["status"], rv.money_text(f["amount"])), row, v["status"])
    if status in WRITTEN_OFF:
        return _item(f, "written_off", "Marked %s." % v["status"], row, v["status"])
    if status in VOID:
        return _item(f, "void", "Marked %s. Ask whether another invoice replaced it." % v["status"], row)
    if balance is None:
        balance = amount
    if balance is None:
        return _item(f, "check", "Can't read the balance.", row)
    if balance <= CENT:
        return _item(f, "cleared", "Nothing is owed on it now. The list doesn't say whether it was paid or credited.",
                     row)
    held, why = rv.retainage_of(v["retainage"], v["retainage_pct"], amount=amount, balance=balance)
    if why:
        return _item(f, "check", "Can't read the retainage.", row)
    left = held if f["kind"] == "retainage_due" else round(balance - held, 2)
    if left < f["amount"] - CENT:
        return _item(f, "lower", "%s now, down from %s. The list doesn't say whether that was a payment or a credit."
                     % (rv.money_text(left), rv.money_text(f["amount"])), row)
    due = rv.parse_day(v["retainage_release"] if f["kind"] == "retainage_due" else v["due_date"])
    late = ", %d days late" % (today - due).days if due and due < today else ""
    return _item(f, "open", "%s still owed%s." % (rv.money_text(left), late), row)


# ---- calls ------------------------------------------------------------------------------------------

def _calls(ws, text, earlier, *, client, now, tz, zone) -> list:
    log = check_log(text, tz=tz)
    if log["status"] != "ok":
        raise ValueError(log["message"])
    by_pid: dict = {}
    for c in log["calls"]:
        by_pid.setdefault(ws.pseudo("phone", "%s|%s" % (client.lower(), c.number)), []).append(c)
    last = log["calls"][-1].at
    if all(last <= f["at"] for f in earlier):
        raise ValueError("This log ends before the list was made, so it can't show what happened since.")
    items = []
    for f in earlier:
        later = [c for c in by_pid.get(_own("missed_calls", f["pids"]), []) if c.at > f["at"]]
        back = next((c for c in later if c.direction == "out"), None)
        through = next((c for c in later if c.direction == "in" and c.answered), None)
        if f["outcome"]:
            items.append(_item(f, "recorded", "Recorded as %s." % f["outcome"].replace("_", " ")))
        elif back and not (through and through.at < back.at):
            items.append(_item(f, "called_back", "Called back %s." % local_text(back.at, zone), back.line))
        elif through:
            items.append(_item(f, "reached", "They called again and got through %s." % local_text(through.at, zone),
                               through.line))
        elif later:
            items.append(_item(f, "called_again", "Called again %s, with no call back in this log."
                               % local_text(later[-1].at, zone), later[-1].line))
        else:
            items.append(_item(f, "quiet", "No call to or from this number in the log since the list was made."))
    return items


# ---- leads ------------------------------------------------------------------------------------------

def _leads(ws, text, earlier, *, client, now, tz, zone) -> list:
    why = not_a_lead_list(text)
    if why:
        raise ValueError(why)
    parsed = lr.parse_csv(text)
    by_pid: dict = {}
    for m in lr.review(parsed, now=now, tz=tz, limit=lr.MAX_ROWS)["records"]:
        for kind, value in lead_identities(parsed["headers"], m):
            by_pid.setdefault(ws.pseudo(kind, "%s|%s" % (client.lower(), value)), {})[m["row"]] = m
    columns = {flag: lr.column(parsed["headers"], lr.ALIASES[key]) is not None for flag, key in (
        ("no_owner", "owner"), ("no_next_step", "next_action"), ("contact_unknown", "contact_timestamp"),
        ("date_unreadable", "created"))}
    items = []
    for f in earlier:
        found: dict = {}
        for pid in f["pids"]:
            found.update(by_pid.get(pid, {}))
        flags = [k for k in LEAD_FLAGS if f["cues"].get(k) and columns[k]]
        if f["outcome"]:
            items.append(_item(f, "recorded", "Recorded as %s." % f["outcome"].replace("_", " ")))
        elif not found:
            items.append(_item(f, "not_listed", "The newer list may cover other dates or another source."))
        elif len(found) > 1:
            items.append(_item(f, "check", "On %d rows of the newer list (%s)." % (
                len(found), ", ".join(str(r) for r in sorted(found)))))
        else:
            [(row, m)] = found.items()
            filled = [LEAD_FLAGS[k] for k in flags if _filled(k, m, parsed["headers"])]
            left = [k for k in LEAD_FLAGS if k in m["flags"] or k in flags and not _filled(k, m, parsed["headers"])]
            words = "; ".join(filled)
            if m["status"] == "not open":
                items.append(_item(f, "closed", "No longer open in the list." + (
                    " It %s." % words if filled else ""), row))
            elif filled:
                items.append(_item(f, "partly" if left else "fixed", "It %s." % words, row))
            else:
                items.append(_item(f, "flagged", "The same gaps show in the newer list.", row))
    return items


def _filled(flag: str, m: dict, headers: list) -> bool:
    """Whether the newer list, which has this column, holds what was missing. A missing flag is no proof: the
    review doesn't raise some of them on a closed lead, or on a list with no status."""
    if flag == "date_unreadable":
        return m["created"] is not None
    if flag == "contact_unknown":
        return m["contact"] == "recorded"
    column = lr.column(headers, lr.ALIASES["owner" if flag == "no_owner" else "next_action"])
    return bool(js_trim(m["values"][headers[column]]))


def progress_text(seen: dict, command: str) -> str:
    """The founder's view. `command` is the command that was run, to repeat with --record."""
    lines = ["%d earlier finding%s for %s: %s." % (
        seen["findings"], "" if seen["findings"] == 1 else "s", seen["client"],
        ", ".join("%d %s" % (n, STATES[s]) for s, n in seen["counts"].items()))]
    for state in STATES:
        for i in (i for i in seen["items"] if i["state"] == state):
            lines.append("  %-26s %s  %s%s" % (STATES[state], i["finding"], i["title"],
                                               " (row %d)" % i["row"] if i["row"] else ""))
            lines.append("  %-26s %s" % ("", i["note"]))
    if not seen["matched"]:
        lines.append("Nothing in this file shows a change. Check that it covers the same records and later dates.")
    lines.append("")
    if seen["suggested"]:
        paid = sum(1 for s in seen["suggested"] if s["outcome"] == "paid")
        lines.append("The file states %d outcome%s: %s." % (
            len(seen["suggested"]), "" if len(seen["suggested"]) == 1 else "s", "; ".join(
                (["%d paid, %s" % (paid, rv.money_text(seen["paid_amount"]))] if paid else [])
                + (["%d written off" % (len(seen["suggested"]) - paid)] if len(seen["suggested"]) > paid else []))))
        lines.append("It doesn't say why an invoice was paid. To record exactly these:")
        lines.append("  %s --record %s --by YOUR_NAME" % (command, seen["suggested_sha256"]))
    else:
        lines.append("The file states no outcome by itself. Ask the client, then record each one with: "
                     "revenue-os outcome")
    return "\n".join(lines)
