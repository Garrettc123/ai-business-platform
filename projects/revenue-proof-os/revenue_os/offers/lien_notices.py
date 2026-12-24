"""Texas lien-notice deadlines from unpaid invoices (the $79 Texas Lien Notice tool).

A line-for-line port of the published browser tool's core, lien-notice-core.mjs on
garrettc123.github.io, so the back office and the customer's browser compute the same dates.
tests/golden/lien_core.json holds vectors produced by running that JavaScript module, and
tests/test_lien_parity.py checks this port against every one of them.

Scope, exactly as the tool states it: Texas Property Code ch. 53, private NON-residential
projects with no payment bond, claimants other than the original contractor, prime contracts signed in 2022 or later.
    Notice:    s.53.056(a-1)(1), the 15th day of the 3rd month after the month of the work.
    Affidavit: s.53.052(b), the 15th day of the 4th month after the month the claimant last
               provided labor or materials.
The mail-by date is conservative: it never relies on the weekend or holiday extension in
s.53.003(e) and moves back to the last postal business day.

This applies a calendar rule to the facts entered. It is not legal advice and does not decide
whether a lien exists. Not covered: retainage notices, bonded jobs, government jobs, homes.

Deliberate differences from the browser module, all on input that is not a real date or amount:
a work month before the year 1000, or one whose dates would fall past 9999, is rejected (the
browser returns the wrong century or NaN there); `today` must be a YYYY-MM-DD date; and an amount
too long to be a finite number is unreadable (the browser reads it as Infinity).
"""
from __future__ import annotations

import math
import re
from datetime import date, timedelta

from ..evidence import JS_WS_CLASS, Level, SourceRef, js_round, js_trim
from ..findings import Finding

_WORK_MONTH = re.compile(r"([0-9]{4})-(0[1-9]|1[0-2])", re.ASCII)
_ISO_MONTH = re.compile(r"([0-9]{4})-([0-9]{1,2})(?:-([0-9]{1,2}))?", re.ASCII)
_US_DATE = re.compile(r"([0-9]{1,2})/([0-9]{1,2})/([0-9]{4}|[0-9]{2})", re.ASCII)
_PAREN = re.compile(r"\([^\n\r  ]*\)")
_MONEY_STRIP = re.compile(r"[$,()\-" + JS_WS_CLASS + r"]")
_MONEY_DIGITS = re.compile(r"[0-9]*\.?[0-9]+|[0-9]+\.", re.ASCII)
_WS_RUN = re.compile(r"[" + JS_WS_CLASS + r"]+")
_TODAY = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", re.ASCII)
_TOTAL = re.compile("total", re.IGNORECASE | re.ASCII)
_INVOICE = re.compile("invoice", re.IGNORECASE | re.ASCII)

SCOPE = ("The job is private and commercial. Homes, condos and government jobs follow different rules.",
         "You were hired by a contractor, sub or supplier, not directly by the property owner.",
         "The prime contract on the job was signed in 2022 or later.")
NOT_COVERED = ("retainage notices, which can be due sooner", "bonded jobs", "government jobs", "homes")
DISCLAIMER = ("This software is not a substitute for the advice of an attorney. It applies the general calendar "
              "rule to the facts you enter. It does not decide whether you have a lien.")


def fifteenth_after(work_month: str, months: int) -> str:
    m = _WORK_MONTH.fullmatch(work_month or "")
    index = int(m[1]) * 12 + int(m[2]) - 1 + months if m else 0
    if not m or int(m[1]) < 1000 or index // 12 > 9999:
        raise ValueError("Work month must look like 2026-09.")
    return date(index // 12, index % 12 + 1, 15).isoformat()


def mail_by(deadline: str) -> str:
    """Conservative: never rely on the extension in s.53.003(e); mail on the last postal business day."""
    d = date.fromisoformat(deadline)

    def closed(x: date) -> bool:
        w = (x.weekday() + 1) % 7  # JavaScript getUTCDay: Sunday is 0
        third_monday = w == 1 and 15 <= x.day <= 21
        return w in (0, 6) or (third_monday and x.month in (1, 2))

    while closed(d):
        d -= timedelta(days=1)
    return d.isoformat()


def deadline_for(work_month: str, today: str) -> dict:
    if not (isinstance(today, str) and _TODAY.fullmatch(today)):
        raise ValueError("today must be a date like 2026-12-16.")
    deadline = fifteenth_after(work_month, 3)
    mail = mail_by(deadline)
    days = (date.fromisoformat(mail) - date.fromisoformat(today)).days
    if work_month > today[:7]:
        status = "future"
    elif today > deadline:
        status = "late"
    elif days <= 10:
        status = "now"
    else:
        status = "upcoming"
    return {"deadline": deadline, "mail_by": mail, "days": days, "status": status}


def parse_csv(text: str) -> list:
    rows, row, cell, quoted = [], [], "", False
    if text.startswith("﻿"):
        text = text[1:]
    i, n = 0, len(text)
    while i < n:
        c = text[i]
        if quoted:
            if c == '"' and i + 1 < n and text[i + 1] == '"':
                cell += '"'
                i += 1
            elif c == '"':
                quoted = False
            else:
                cell += c
        elif c == '"':
            quoted = True
        elif c == ",":
            row.append(js_trim(cell))
            cell = ""
        elif c == "\n":
            row.append(js_trim(cell))
            rows.append(row)
            row, cell = [], ""
        elif c != "\r":
            cell += c
        i += 1
    if quoted:
        raise ValueError("That CSV has an unclosed quote. Export it again.")
    if cell or row:
        row.append(js_trim(cell))
        rows.append(row)
    return rows


def parse_money(s) -> float | None:
    """A money cell as dollars; None where JavaScript's version gives NaN."""
    t = js_trim("" if s is None else str(s))
    if not t:
        return None
    negative = bool(_PAREN.fullmatch(t)) or "-" in t
    digits = _MONEY_STRIP.sub("", t)
    if not _MONEY_DIGITS.fullmatch(digits):
        return None
    value = js_round(float(digits) * 100) / 100
    if not math.isfinite(value):  # hundreds of digits: not an amount anyone owes
        return None
    return -value if negative else value


def _leap(y: int) -> bool:
    return y % 4 == 0 and (y % 100 != 0 or y % 400 == 0)


def _days_in_month(y: int, mo: int) -> int:
    if 0 <= y <= 99:  # Date.UTC reads two-digit years as 1900 + y
        y += 1900
    return [31, 29 if _leap(y) else 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31][mo - 1]


def parse_month(s) -> str | None:
    t = js_trim("" if s is None else str(s))
    m = _ISO_MONTH.fullmatch(t)
    if m:
        y, mo, d = int(m[1]), int(m[2]), int(m[3] or 1)
    else:
        m = _US_DATE.fullmatch(t)
        if not m:
            return None
        y = int(m[3])
        y = 2000 + y if y < 100 else y
        mo, d = int(m[1]), int(m[2])
    if not (1 <= mo <= 12 and 1 <= d <= _days_in_month(y, mo)):
        return None
    return "%d-%02d" % (y, mo)


NAMES = {
    "amount": ["open balance", "balance due", "amount due", "outstanding", "balance", "unpaid amount", "unpaid",
               "amount"],
    "type": ["transaction type", "type"],
    "work": ["work month", "month of work", "service date", "work date"],
    "date": ["invoice date", "date"],
    "customer": ["customer full name", "customer", "client", "general contractor", "contractor", "name"],
    "job": ["job", "project", "job name", "project name", "job address", "project address"],
    "number": ["num", "no.", "invoice", "invoice number", "invoice #", "number"],
}


def read_aging(text: str) -> dict:
    """Unpaid invoices from an A/R Aging Detail export (or a typed list), as the browser tool reads them.

    Each invoice also carries `row`, its 1-based record number in the file (the line number when no
    cell spans lines), so every finding can point back to the row it came from."""
    rows = parse_csv(text)

    def find(cells, key):
        for name in NAMES[key]:
            if name in cells:
                return cells.index(name)
        return -1

    at, col = -1, {}
    for i in range(min(len(rows), 15)):
        if at >= 0:
            break
        cells = [c.lower() for c in rows[i]]
        c = {k: find(cells, k) for k in NAMES}
        if c["amount"] >= 0 and (c["date"] >= 0 or c["work"] >= 0):
            at, col = i, c
    if at < 0:
        raise ValueError("No date and amount columns found. Export the A/R Aging DETAIL report as CSV, "
                         "or type the invoices in below.")
    out = {"invoices": [], "credits": 0, "skipped": 0, "check_amounts": rows[at][col["amount"]].lower() == "amount"}
    for row_number, r in enumerate(rows[at + 1:], start=at + 2):
        def get(k, r=r):
            idx = col[k]
            return r[idx] if 0 <= idx < len(r) else ""

        amount = parse_money(get("amount"))
        service, billed = parse_month(get("work")), parse_month(get("date"))
        if not (service or billed):  # section headings and totals in accounting exports have no date
            if amount is not None and not _TOTAL.search(" ".join(r)):
                out["skipped"] += 1
            continue
        if amount is None:
            out["skipped"] += 1
            continue
        if amount < 0:
            out["credits"] += 1
            continue
        if amount == 0:
            continue
        kind = get("type")
        if kind and not _INVOICE.fullmatch(kind):
            out["skipped"] += 1
            continue
        gc, *rest = get("customer").split(":")
        out["invoices"].append({"contractor": js_trim(gc), "job": get("job") or js_trim(":".join(rest)),
                                "number": get("number"), "amount": amount, "work_month": service or billed,
                                "estimated": not service, "row": row_number})
    if not out["invoices"]:
        raise ValueError("No unpaid invoices found in that file.")
    return out


def _key(s) -> str:
    return js_trim(_WS_RUN.sub(" ", str(s or "").lower()))


def group_jobs(invoices: list, today: str) -> list:
    jobs: dict = {}
    for inv in invoices:
        if not inv.get("job") or not inv.get("contractor"):
            continue
        jid = _key(inv["contractor"]) + "|" + _key(inv["job"])
        if jid not in jobs:
            jobs[jid] = {"id": jid, "contractor": inv["contractor"], "job": inv["job"], "open": [], "late": []}
        d = deadline_for(inv["work_month"], today)
        if d["status"] != "future":
            jobs[jid]["late" if d["status"] == "late" else "open"].append({**inv, **d})
    out = []
    for j in jobs.values():
        every = j["open"] + j["late"]
        if not every:
            continue
        first = sorted(j["open"], key=lambda a: a["deadline"])[0] if j["open"] else None
        last_month = sorted(i["work_month"] for i in every)[-1]
        cents = sum(js_round(i["amount"] * 100) for i in j["open"])
        out.append({**j, "total": cents / 100, "next": first, "last_month": last_month,
                    "file_by": mail_by(fifteenth_after(last_month, 4))})
    return sorted(out, key=lambda a: (a["next"] or {}).get("deadline") or "9")


# ---- Back office: findings for the RHNS engine (not part of the browser port) ---------------

def unassigned(invoices: list) -> list:
    """Unpaid invoices with no contractor or no job named: the calendar rule works job by job, so it says nothing
    about these. They are reported, never taken as having no date."""
    return [i for i in invoices if not i.get("job") or not i.get("contractor")]


def unassigned_text(rows: list) -> str:
    missing = {"contractor": not all(i.get("contractor") for i in rows), "job": not all(i.get("job") for i in rows)}
    return "No date worked out for %d invoice%s (%s): the file doesn't name the %s. Row%s %s. Each may still have a " \
           "notice due, so add the missing names and run the file again." % (
               len(rows), "" if len(rows) == 1 else "s", money_text(sum(i["amount"] for i in rows)),
               " or the ".join(k for k, gone in missing.items() if gone), "" if len(rows) == 1 else "s",
               ", ".join(str(i["row"]) for i in rows[:20]) + (" and more" if len(rows) > 20 else ""))


def money_text(x: float) -> str:
    return "${:,.2f}".format(x)


def month_text(work_month: str) -> str:
    y, m = work_month.split("-")
    return "%s %s" % (["January", "February", "March", "April", "May", "June", "July", "August", "September",
                       "October", "November", "December"][int(m) - 1], y)


def day_text(iso: str) -> str:
    y, m, d = (int(x) for x in iso.split("-"))
    return "%s %d, %d" % (month_text("%d-%02d" % (y, m)).split(" ")[0], d, y)


def findings_for(jobs: list, *, source: str) -> list:
    """One finding per job with a notice still on time, and one per invoice already past its date."""
    out = []
    for j in jobs:
        subject = "%s (%s)" % (j["job"], j["contractor"])
        identity = [("job", j["id"]), ("customer", _key(j["contractor"]))]
        if j["next"]:
            n = j["next"]
            months = sorted({i["work_month"] for i in j["open"]})
            estimated = any(i.get("estimated") for i in j["open"])
            late_now = n["days"] < 0
            title = ("Deadline for %s is %s. Mail it today and call an attorney." % (j["job"], day_text(n["deadline"]))
                     if late_now else "Mail the lien notice for %s by %s." % (j["job"], day_text(n["mail_by"])))
            worked = ", ".join(month_text(m) for m in months)
            reasons = ["%s unpaid for %s work, owed by %s." % (money_text(j["total"]), worked, j["contractor"]),
                       "Notice deadline %s under s.53.056(a-1)(1); mail by %s, the last postal business day before it."
                       % (day_text(n["deadline"]), day_text(n["mail_by"])),
                       "Estimated lien affidavit date if %s was the last month on the job: %s."
                       % (month_text(j["last_month"]), day_text(j["file_by"]))]
            if estimated:
                reasons.append("Some work months were filled in from invoice dates; change them if the work was "
                               "earlier.")
            days = max(n["days"], 0)
            out.append(Finding(
                offer="lien_notices", kind="notice_due" if n["status"] == "now" else "notice_upcoming",
                subject=subject, title=title, reasons=reasons,
                evidence=[SourceRef(source, i["row"]) for i in j["open"] if i.get("row")],
                level=Level.ESTIMATED if estimated else Level.OBSERVED, amount=j["total"], due=n["mail_by"],
                priority=round(j["total"] * (2.0 if n["status"] == "now" else 1.0) / (1 + days / 10), 2),
                cues=("status:" + n["status"],) + (("mail_by_passed",) if late_now else ())
                + (("estimated_month",) if estimated else ()),
                caveats=(DISCLAIMER,),
                data={"job_id": j["id"], "contractor": j["contractor"], "job": j["job"], "status": n["status"],
                      "days": n["days"], "deadline": n["deadline"], "mail_by": n["mail_by"], "file_by": j["file_by"],
                      "identity": identity}))
        for x in j["late"]:
            out.append(Finding(
                offer="lien_notices", kind="notice_late", subject=subject,
                title="Past the notice date: %s for %s work on %s." % (
                    money_text(x["amount"]), month_text(x["work_month"]), j["job"]),
                reasons=["%s for %s work was due %s. Left out of the notice. Ask an attorney."
                         % (money_text(x["amount"]), month_text(x["work_month"]), day_text(x["deadline"]))],
                evidence=[SourceRef(source, x["row"])] if x.get("row") else [],
                level=Level.ESTIMATED if x.get("estimated") else Level.OBSERVED, amount=x["amount"],
                due=x["deadline"], priority=0.0, cues=("status:late",), caveats=(DISCLAIMER,),
                data={"job_id": j["id"], "contractor": j["contractor"], "job": j["job"], "status": "late",
                      "deadline": x["deadline"], "invoice": x.get("number") or None,
                      "identity": identity + ([("invoice", "%s|%s" % (_key(j["contractor"]), _key(x["number"])))]
                                              if x.get("number") and _key(x["number"]) else [])}))
    return out
