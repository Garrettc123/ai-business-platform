"""Get-Paid: which unpaid invoices to chase first, and the message that fits each one.

The back-office version of the $19 Get-Paid tracker: due dates and days late, the ten invoices to
chase first, money held back as retainage, and five messages from a friendly nudge to a firm request.

    chase priority = amount due now x (1 + min(days late, 120) / 30)

so a larger and older balance comes first, and age stops adding weight after four months. Every
number comes from the customer's own list. A due date the list does not give is worked out from
the invoice's terms; with no terms either, Net 30 is assumed and the line says so.
Messages are drafts for a person to read, finish and send. This is not legal or accounting advice.
"""
from __future__ import annotations

import re
from datetime import date, datetime, timedelta

from ..evidence import Level, SourceRef, js_trim, parse_timestamp
from ..findings import Finding
from ..tables import cell, find_header, read_csv
from .lead_review import normalize_header
from .lien_notices import parse_money

COLUMNS = {
    "customer": ["customer", "customerfullname", "customername", "client", "billto", "generalcontractor", "contractor",
                 "name"],
    "job": ["job", "jobname", "project", "projectname", "jobaddress", "projectaddress"],
    "number": ["invoicenumber", "invoiceno", "invoice", "num", "no", "number", "refno", "ref"],
    "invoice_date": ["invoicedate", "date", "billdate", "dateissued", "issued", "txndate"],
    "due_date": ["duedate", "datedue", "paymentdue"],
    "terms": ["terms", "paymentterms"],
    "amount": ["invoiceamount", "amount", "invoicetotal", "total", "originalamount"],
    "paid": ["amountpaid", "paid", "paidtodate", "payments"],
    "balance": ["openbalance", "balancedue", "amountdue", "outstanding", "balance", "unpaidamount", "unpaid"],
    "retainage": ["retainageheld", "retainage", "retainageamount", "retention", "retentionamount"],
    "retainage_pct": ["retainagepercent", "retainagepct", "retainagerate", "retentionpercent", "retentionpct"],
    "retainage_release": ["retainagereleasedate", "retainagerelease", "retentionreleasedate", "retentionrelease",
                          "releasedate", "retainagedue"],
    "type": ["transactiontype", "type"],
    "status": ["invoicestatus", "status"],
}
CLOSED = {"paid", "void", "voided", "cancelled", "canceled", "draft", "writtenoff", "deleted"}
DEFAULT_TERMS_DAYS = 30
TOP = 10
TIERS = ((14, "friendly", "Friendly nudge"), (30, "reminder", "Reminder"), (60, "second", "Second notice"),
         (90, "firm", "Firm request"), (10 ** 9, "final", "Final notice"))
MESSAGES = {
    "friendly": "Hi {contact}, a quick note that invoice {number} for {job} ({amount}) was due {due}. "
                "Could you let me know when it's scheduled to be paid? {pay_how} Thanks, {sender}",
    "reminder": "Hi {contact}, following up on invoice {number} for {job}: {amount}, due {due}, now {days} days past "
                "due. If something is holding it up, tell me and we'll sort it out. {pay_how} Thanks, {sender}",
    "second": "Hi {contact}, this is my second notice for invoice {number} for {job}: {amount}, {days} days past due. "
              "Please send payment, or a date we can expect it, this week. {pay_how} {sender}",
    "firm": "{contact}, invoice {number} for {job} is {days} days past due ({amount}, due {due}). I need payment or a "
            "firm payment date from you. Please call me or reply today. {pay_how} {sender}",
    "final": "{contact}, invoice {number} for {job} remains unpaid: {amount}, {days} days past due. Please pay it, or "
             "call me to agree a payment date, by {pay_by}. {pay_how} {sender}",
}
PLACEHOLDERS = ("{contact}", "{sender}", "{pay_how}", "{pay_by}")


def parse_terms(raw: str) -> int | None:
    t = normalize_header(raw)
    if not t:
        return None
    if t in ("dueonreceipt", "dueuponreceipt", "uponreceipt", "onreceipt", "cod", "cashondelivery", "net0"):
        return 0
    m = re.search(r"net([0-9]{1,3})", t) or re.fullmatch(r"n([0-9]{1,3})", t) or re.fullmatch(r"([0-9]{1,3})days?", t)
    return int(m[1]) if m else None


def parse_day(raw: str) -> date | None:
    t = parse_timestamp(raw, "UTC")
    return t.date() if t else None


def money_text(x: float) -> str:
    return ("-$%s" if x < 0 else "$%s") % "{:,.2f}".format(abs(x))


def tier_for(days_late: int) -> tuple[str, str]:
    for limit, key, name in TIERS:
        if days_late <= limit:
            return key, name
    return TIERS[-1][1:]


def read_invoices(text: str, *, today: date, source: str = "invoices.csv") -> dict:
    records = read_csv(text)
    try:
        at, cols = find_header(records, COLUMNS, lambda c: (c["amount"] is not None or c["balance"] is not None)
                               and (c["invoice_date"] is not None or c["due_date"] is not None)
                               and (c["customer"] is not None or c["number"] is not None))
    except LookupError:
        raise ValueError("No invoice columns found. The list needs the customer or invoice number, the invoice "
                         "or due date, and the amount or balance.") from None
    headers = records[at][1]
    invoices, skipped = [], []
    for line, cells in records[at + 1:]:
        def get(k, cells=cells):
            return js_trim(cell(cells, cols[k]))

        kind = get("type")
        if kind and normalize_header(kind) != "invoice":
            skipped.append({"row": line, "reason": "not an invoice (%s)" % kind})
            continue
        if normalize_header(get("status")) in CLOSED:
            skipped.append({"row": line, "reason": "status is %s" % get("status")})
            continue
        issued, due_raw = parse_day(get("invoice_date")), get("due_date")
        due = parse_day(due_raw)
        if not issued and not due:
            if not re.search("total", " ".join(cells), re.I):
                skipped.append({"row": line, "reason": "no readable invoice or due date"})
            continue
        amount = parse_money(get("amount")) if cols["amount"] is not None else None
        paid = parse_money(get("paid")) if cols["paid"] is not None and get("paid") else 0.0
        if cols["balance"] is not None and get("balance"):
            balance = parse_money(get("balance"))
        elif amount is not None and paid is not None:
            balance = round(amount - paid, 2)
        else:
            balance = None
        if balance is None:
            skipped.append({"row": line, "reason": "can't read the amount"})
            continue
        if balance <= 0:
            skipped.append({"row": line, "reason": "nothing owed" if balance == 0 else "a credit"})
            continue
        assumptions = []
        terms = parse_terms(get("terms"))
        if due is None:
            if terms is None:
                terms = DEFAULT_TERMS_DAYS
                assumptions.append("No due date or terms in the list; Net %d assumed." % DEFAULT_TERMS_DAYS)
            due = issued + timedelta(days=terms)
        retainage, why = retainage_of(get("retainage"), get("retainage_pct"), amount=amount, balance=balance)
        assumptions += [why] if why else []
        release = parse_day(get("retainage_release")) if retainage else None
        invoices.append({
            "row": line, "customer": get("customer"), "job": get("job"), "number": get("number"),
            "invoice_date": issued.isoformat() if issued else None, "due_date": due.isoformat(),
            "balance": balance, "retainage": retainage, "due_now": round(balance - retainage, 2),
            "days_late": max(0, (today - due).days), "days_until_due": max(0, (due - today).days),
            "retainage_release": release.isoformat() if release else None,
            "retainage_days_late": max(0, (today - release).days) if release else 0,
            "assumptions": assumptions})
    return {"source": source, "headers": headers, "invoices": invoices, "skipped": skipped}


def retainage_of(held: str, percent: str, *, amount: float | None, balance: float) -> tuple[float, str]:
    """(the retainage held back out of the balance, why it couldn't be read or ""). An amount in the list counts
    before a percentage, which is taken of the invoice amount when there is one."""
    retainage, why = 0.0, ""
    if held:
        retainage = parse_money(held)
        if retainage is None:
            retainage, why = 0.0, "Can't read the retainage amount (%s); none counted." % held
    elif percent:
        pct = parse_money(percent.replace("%", ""))
        if pct is None or (pct <= 1 and "%" not in percent):
            why = "Can't tell what retainage %r means; none counted." % percent
        else:
            retainage = round((amount if amount is not None else balance) * pct / 100, 2)
    return max(0.0, min(retainage, balance)), why


def chase_list(read: dict, *, today: date, top: int = TOP) -> dict:
    items = []
    late_by_customer: dict[str, int] = {}
    for inv in read["invoices"]:
        if inv["due_now"] > 0 and inv["days_late"] > 0:
            late_by_customer[inv["customer"].lower()] = late_by_customer.get(inv["customer"].lower(), 0) + 1
    for inv in read["invoices"]:
        if inv["due_now"] > 0 and inv["days_late"] > 0:
            key, name = tier_for(inv["days_late"])
            items.append({"kind": "invoice", "invoice": inv, "amount": inv["due_now"], "days_late": inv["days_late"],
                          "tier": key, "tier_name": name,
                          "priority": round(inv["due_now"] * (1 + min(inv["days_late"], 120) / 30), 2)})
        if inv["retainage"] > 0 and inv["retainage_release"] and inv["retainage_days_late"] > 0:
            key, name = tier_for(inv["retainage_days_late"])
            items.append({"kind": "retainage", "invoice": inv, "amount": inv["retainage"],
                          "days_late": inv["retainage_days_late"], "tier": key, "tier_name": name,
                          "priority": round(inv["retainage"] * (1 + min(inv["retainage_days_late"], 120) / 30), 2)})
    items.sort(key=lambda i: (-i["priority"], i["invoice"]["row"]))
    open_items = [i for i in read["invoices"] if i["balance"] > 0]
    summary = {
        "as_of": today.isoformat(), "invoices_open": len(open_items),
        "owed": round(sum(i["balance"] for i in open_items), 2),
        "past_due": round(sum(i["due_now"] for i in open_items if i["days_late"] > 0), 2),
        "past_due_count": sum(1 for i in open_items if i["days_late"] > 0 and i["due_now"] > 0),
        "retainage_held": round(sum(i["retainage"] for i in open_items), 2),
        "retainage_past_release": round(sum(i["retainage"] for i in open_items if i["retainage_days_late"] > 0), 2),
        "not_yet_due": round(sum(i["due_now"] for i in open_items if i["days_late"] == 0), 2),
        "by_age": {name: round(sum(i["due_now"] for i in open_items if lo <= i["days_late"] <= hi), 2)
                   for name, lo, hi in (("1-30 days", 1, 30), ("31-60 days", 31, 60), ("61-90 days", 61, 90),
                                        ("over 90 days", 91, 10 ** 9))},
    }
    caveats = ["This is a tracking tool, not legal or accounting advice.",
               "Amounts and dates come from your list; check any line marked with an assumption."]
    if any(i["retainage"] for i in open_items):
        caveats.append("Retainage can have its own notice deadline in Texas. This list does not work it out.")
    if any(i["days_late"] > 45 for i in open_items):
        caveats.append("On a private commercial job in Texas, a lien notice can be due before an invoice is 90 days "
                       "late. Check the notice dates for older invoices.")
    findings = []
    for rank, item in enumerate(items, start=1):
        inv = item["invoice"]
        label = "Invoice %s" % inv["number"] if inv["number"] else "Row %d" % inv["row"]
        what = "retainage on %s" % label.lower() if item["kind"] == "retainage" else label
        cues = ["tier:" + item["tier"], "kind:" + item["kind"]]
        cues += ["assumed_terms"] if inv["assumptions"] else []
        cues += ["repeat_late_customer"] if late_by_customer.get(inv["customer"].lower(), 0) >= 2 else []
        findings.append(Finding(
            offer="receivables", kind="retainage_due" if item["kind"] == "retainage" else "chase_invoice",
            subject="%s · %s" % (label, inv["customer"] or "customer not named"),
            title="Chase %s from %s: %s, %d days %s" % (what, inv["customer"] or "the customer",
                                                        money_text(item["amount"]), item["days_late"],
                                                        "past release" if item["kind"] == "retainage" else "late"),
            reasons=["%s of %s is unpaid; it was due %s." % (
                money_text(item["amount"]), label,
                inv["retainage_release"] if item["kind"] == "retainage" else inv["due_date"])] + inv["assumptions"],
            evidence=[SourceRef(read["source"], inv["row"])],
            level=Level.ESTIMATED if inv["assumptions"] else Level.OBSERVED, amount=item["amount"],
            due=inv["retainage_release"] if item["kind"] == "retainage" else inv["due_date"],
            priority=item["priority"], cues=tuple(cues), caveats=tuple(caveats[:1]),
            data={"rank": rank, "tier": item["tier"], "tier_name": item["tier_name"], "row": inv["row"]}))
    return {"summary": summary, "chase_first": items[:top], "all": items, "caveats": caveats, "findings": findings,
            "skipped": read["skipped"]}


def draft_message(item: dict, *, sender: str | None = None, contact: str | None = None,
                  pay_how: str | None = None, pay_by: str | None = None) -> str:
    """The message for an item's tier. Anything a person has not supplied stays a {placeholder},
    and a draft with a placeholder left in it cannot be approved."""
    inv = item["invoice"]
    text = MESSAGES[item["tier"]]
    filled = text.format(
        contact=contact or "{contact}", sender=sender or "{sender}", pay_how=pay_how or "{pay_how}",
        pay_by=pay_by or "{pay_by}", number=inv["number"] or "(no number)", job=inv["job"] or "the job",
        amount=money_text(item["amount"]), due=_long(inv["retainage_release"] if item["kind"] == "retainage"
                                                     else inv["due_date"]),
        days=item["days_late"])
    if item["kind"] == "retainage":
        filled = filled.replace("invoice %s" % (inv["number"] or "(no number)"),
                                "the retainage on invoice %s" % (inv["number"] or "(no number)"), 1)
    return filled


def _long(iso: str | None) -> str:
    if not iso:
        return "(date not given)"
    d = datetime.strptime(iso, "%Y-%m-%d")
    return "%s %d, %d" % (d.strftime("%B"), d.day, d.year)
