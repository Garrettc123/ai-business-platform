"""Payments: match a payment provider's export to money already on record.

Two questions, one reader:

    our export        did a client pay us? Matched to engagements we asked payment for, to record
                      our fee.
    a client's export did their customers pay? Matched to outcomes recorded as paid or recovered
                      for that client, to raise them to reconciled.

A match needs the exact amount, inside the dates it could have happened. It counts by itself only
when that payment fits one record and that record fits one payment. Anything else is shown and left
to a person, who can pick. Failed, refunded and foreign-currency payments never match, and one
payment is never used twice. Nothing is recorded until a person names the sha256 of the matches they
read. Only the payment's ID is kept: never the payer, and never the file.
"""
from __future__ import annotations

import re
from datetime import date, datetime, timedelta, timezone

from .approvals import EXECUTED, REJECTED, now_utc, payload_hash
from .engine import FORGOTTEN, OFFERS, RunError, Workspace, client_file, client_name, zone_of
from .evidence import Level, js_trim
from .offers.lead_review import normalize_header
from .offers.lien_notices import parse_money
from .offers.receivables import money_text, parse_day
from .outcomes import REVENUE
from .rhns.graph import from_ts, ts
from .tables import cell, find_header, read_csv

COLUMNS = {
    "id": ["id", "paymentid", "paymentintentid", "chargeid", "transactionid"],
    "amount": ["amount", "gross", "grossamount", "total", "totalcollected"],
    "refunded": ["amountrefunded", "refundedamount"],
    "currency": ["currency"],
    "status": ["status", "paymentstatus", "transactionstatus"],
    "date": ["createddateutc", "createdutc", "created", "createdat", "date", "paidat", "transactiondate"],
}
PAID = {"paid", "succeeded", "success", "successful", "completed", "complete", "captured"}
PAYMENT_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{3,63}")
SLACK = timedelta(days=1)            # an export's dates are UTC; the records' are the client's day
UPFRONT = timedelta(days=30)         # a lead review can be paid before the list is sent
STATES = {"matched": "matched", "picked": "picked by you", "several": "more than one fits",
          "none": "no payment found"}


def payments(ws: Workspace, *, path, client: str | None = None, picks: dict | None = None,
             now: datetime | None = None, tz: str = "America/Chicago") -> dict:
    """Match an export. Reads only. Without a client it is our own export; `picks` is {record: payment ID}."""
    zone = zone_of(tz)
    now = (now or now_utc()).astimezone(timezone.utc)
    text, sha = client_file(path)
    rows, left_out = _read(text)
    used = {r[0] for r in ws.db.execute("SELECT payment FROM payments")}
    again = [r for r in rows if r["id"] in used]
    rows = [r for r in rows if r["id"] not in used]
    if client is None:
        records = _fees(ws, now, zone)
    else:
        client = client_name(client)
        records = _outcomes(ws, client, zone)
        if not records and not again:
            raise RunError("No paid or recovered outcome is waiting to be reconciled for %s. Record outcomes first."
                           % client)
    picks = {k.strip(): v.strip() for k, v in (picks or {}).items()}
    unknown = sorted(set(picks) - {r["record"] for r in records})
    if unknown:
        raise RunError("No record %s is waiting for a payment." % ", ".join(unknown))
    for r in records:
        r["fits"] = [p for p in rows if p["cents"] == round(r["amount"] * 100)
                     and r["earliest"] <= p["day"] <= r["latest"]]
    chosen = {}
    for r in records:
        if r["record"] in picks:
            found = [p for p in r["fits"] if p["id"] == picks[r["record"]]]
            if not found:
                raise RunError("Payment %s does not fit %s: the amount or the date is different." % (
                    picks[r["record"]], r["record"]))
            chosen[r["record"]] = found[0]
    if len({p["id"] for p in chosen.values()}) != len(chosen):
        raise RunError("One payment can't settle two records.")
    taken = {p["id"] for p in chosen.values()}
    items = []
    for r in records:
        fits = [p for p in r["fits"] if p["id"] not in taken]
        rivals = [o for o in records if o is not r and o["record"] not in chosen
                  and any(p in o["fits"] for p in fits)]
        if r["record"] in chosen:
            state, payment = "picked", chosen[r["record"]]
        elif len(fits) == 1 and not rivals:
            state, payment = "matched", fits[0]
        else:
            state, payment = "several" if fits else "none", None
        items.append({**{k: r[k] for k in ("record", "engagement", "finding", "outcome", "title", "amount")},
                      "state": state, "payment": _shown(payment) if payment else None,
                      "fits": [_shown(p) for p in fits] if state == "several" else []})
    matches = [{"engagement": i["engagement"], "finding": i["finding"], "outcome": i["outcome"],
                "amount": i["amount"], "payment": i["payment"]["id"], "row": i["payment"]["row"],
                "evidence": "payment %s in the provider's export (sha256 %s), row %d" % (
                    i["payment"]["id"], sha[:12], i["payment"]["row"])}
               for i in items if i["payment"]]
    return {"client": client, "file_sha256": sha, "payments_read": len(rows), "left_out": left_out,
            "already_used": len(again), "items": items, "matches": matches,
            "matched_amount": round(sum(m["amount"] for m in matches), 2),
            "matches_sha256": payload_hash({"matches": matches})}


def reconcile(ws: Workspace, seen: dict, *, sha256: str, by: str, at: datetime | None = None) -> list:
    """Record the matches a person read, named by their sha256."""
    if not by.strip():
        raise RunError("Say who is recording these, with --by.")
    if not seen["matches"]:
        raise RunError("This file matches nothing to record.")
    if sha256.strip().lower() != seen["matches_sha256"]:
        raise RunError("Those are not the matches in this file. Run payments again and record what you read.")
    at = (at or now_utc()).astimezone(timezone.utc)
    with ws.db.together():
        for m in seen["matches"]:
            ws.db.execute("INSERT INTO payments (payment, engagement, finding_key, amount, at) VALUES (?,?,?,?,?)",
                          (m["payment"], m["engagement"], m["finding"] or "", m["amount"], ts(at)))
            if m["finding"] is None:
                ws.ledger.set_terms(m["engagement"], fee=m["amount"])
                event, detail = "fee_paid", {"fee": m["amount"], "payment": m["payment"]}
            else:
                ws.ledger.reconcile(m["engagement"], m["finding"], m["outcome"], evidence=m["evidence"])
                event, detail = "reconciled", {"finding": m["finding"], "outcome": m["outcome"],
                                               "amount": m["amount"], "payment": m["payment"]}
            ws.queue.audit.append(ts(at), by.strip(), event, m["engagement"], detail)
    return seen["matches"]


def _read(text: str) -> tuple[list, dict]:
    """The payments that went through, and how many rows were left out and why."""
    records = read_csv(text)
    needed = ("id", "amount", "status", "date")
    try:
        at, cols = find_header(records, COLUMNS, lambda c: all(c[k] is not None for k in needed))
    except LookupError:
        raise RunError("No payment columns found. The export needs an ID, an amount, a status and a date for each "
                       "payment.") from None
    rows, left_out, seen = [], {}, set()

    def skip(why):
        left_out[why] = left_out.get(why, 0) + 1

    for line, cells in records[at + 1:]:
        v = {k: js_trim(cell(cells, cols[k])) for k in cols}
        amount, day = parse_money(v["amount"]), parse_day(v["date"])
        if normalize_header(v["status"]) not in PAID:
            skip("not paid")
        elif amount is None or amount <= 0 or day is None or not PAYMENT_ID.fullmatch(v["id"]):
            skip("unreadable")
        elif v["refunded"] and parse_money(v["refunded"]) != 0:
            skip("refunded")
        elif v["currency"] and v["currency"].lower() != "usd":
            skip("not in US dollars")
        elif v["id"] in seen:
            skip("listed twice")
        else:
            seen.add(v["id"])
            rows.append({"id": v["id"], "row": line, "day": day, "cents": round(amount * 100)})
    return rows, left_out


def _shown(p: dict) -> dict:
    return {"id": p["id"], "row": p["row"], "day": p["day"].isoformat()}


def _outcomes(ws: Workspace, client: str, zone) -> list:
    """The client's paid and recovered outcomes that no payment record backs yet."""
    out = []
    for e in ws.ledger.engagements():
        if e["client"].strip().lower() != client.lower():
            continue
        listed = from_ts(e["created_at"]).astimezone(zone).date()
        for o in ws.ledger.outcomes(e["id"]):
            if o["outcome"] not in REVENUE or Level.parse(o["level"]).value >= Level.RECONCILED.value:
                continue
            out.append({"record": o["finding_key"], "engagement": e["id"], "finding": o["finding_key"],
                        "outcome": o["outcome"], "amount": o["amount"], "earliest": listed - SLACK,
                        "latest": from_ts(o["at"]).astimezone(zone).date() + SLACK,
                        "title": "%s, recorded as %s" % (e["id"], o["outcome"])})
    return _unique(out)


def _fees(ws: Workspace, now: datetime, zone) -> list:
    """Engagements a client should have paid us for, with no fee recorded."""
    out = []
    for e in ws.ledger.engagements():
        if e["fee"] is not None or e["client"] == FORGOTTEN:
            continue
        start = None
        if e["offer"] == "missed_calls":
            asks = [p for p in ws.queue.list(engagement=e["id"]) if p["payload"].get("kind") == "payment_request"]
            sent = [p for p in asks if p["status"] == EXECUTED]
            if sent and not any(p["status"] == REJECTED for p in asks):
                start = _day(sent[0]["executed_at"], zone)
        elif e["offer"] == "lead_review" and e["delivered_at"]:
            start = _day(e["created_at"], zone) - UPFRONT
        if start is None:
            continue
        out.append({"record": e["id"], "engagement": e["id"], "finding": None, "outcome": None,
                    "amount": float(OFFERS[e["offer"]]["price"]), "earliest": start - SLACK,
                    "latest": now.astimezone(zone).date() + SLACK,
                    "title": "%s for %s" % (OFFERS[e["offer"]]["name"], e["client"])})
    return out


def _unique(records: list) -> list:
    """A finding key can repeat in two engagements; then the record is named by both."""
    keys = [r["record"] for r in records]
    for r in records:
        if keys.count(r["record"]) > 1:
            r["record"] = "%s:%s" % (r["engagement"], r["finding"])
    return records


def _day(text: str, zone) -> date:
    return from_ts(text).astimezone(zone).date()


def payments_text(seen: dict, command: str) -> str:
    """The founder's view. `command` is the command that was run, to repeat with --record."""
    n = seen["payments_read"]
    skipped = "".join("; %d %s" % (count, why) for why, count in seen["left_out"].items())
    lines = ["%d payment%s read%s." % (n, "" if n == 1 else "s", skipped)]
    if seen["already_used"]:
        lines.append("%d already recorded from an earlier export." % seen["already_used"])
    if not seen["items"]:
        lines.append("No payment is waiting to be matched.")
    for state in STATES:
        for i in (i for i in seen["items"] if i["state"] == state):
            lines.append("  %-18s %s  %s  %s" % (STATES[state], money_text(i["amount"]), i["record"], i["title"]))
            if i["payment"]:
                p = i["payment"]
                lines.append("  %-18s payment %s on %s (row %d)" % ("", p["id"], p["day"], p["row"]))
            for p in i["fits"]:
                lines.append("  %-18s could be %s on %s: --pick %s=%s" % ("", p["id"], p["day"], i["record"], p["id"]))
    if seen["matches"]:
        lines += ["", "%d match%s, %s. To record exactly these:" % (
            len(seen["matches"]), "" if len(seen["matches"]) == 1 else "es", money_text(seen["matched_amount"])),
            "  %s --record %s --by YOUR_NAME" % (command, seen["matches_sha256"])]
    return "\n".join(lines)
