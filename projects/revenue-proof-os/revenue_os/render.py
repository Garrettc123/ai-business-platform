"""Deliverables: what the client receives, and the founder's brief and approval queue.

Client deliverables use the client's own data and the cautious wording of the offer pages. They
are written to the engagement's folder, which the retention purge deletes. The founder's pages
show decisions with their evidence, doubts and the command that approves each proposal.
Every value is HTML-escaped; nothing is loaded from the network.
"""
from __future__ import annotations

import csv
import html
import io

from .offers.lien_notices import DISCLAIMER, day_text, month_text, unassigned, unassigned_text
from .offers.missed_calls import none_waiting
from .offers.receivables import draft_message, money_text

STYLE = """body{font:15px/1.5 system-ui,-apple-system,Segoe UI,Roboto,sans-serif;color:#1d2430;max-width:860px;
margin:32px auto;padding:0 20px}h1{font-size:24px;margin:0 0 4px}h2{font-size:18px;margin:28px 0 8px;
border-bottom:1px solid #d8dde6;padding-bottom:4px}.muted{color:#5b6573}.row{display:flex;gap:16px;padding:8px 0;
border-bottom:1px solid #eef0f4}.row b{min-width:150px}.tag{display:inline-block;font-size:12px;padding:1px 8px;
border-radius:10px;background:#eef0f4}.now{background:#fde2e1}.check{background:#fff3cd}.ok{background:#e3f4e8}
table{border-collapse:collapse;width:100%}td,th{text-align:left;padding:6px 8px;border-bottom:1px solid #eef0f4;
vertical-align:top}code{font-size:12px;background:#f4f5f8;padding:1px 4px;border-radius:4px}
.letter{border:1px solid #d8dde6;padding:20px;margin:16px 0;page-break-after:always}@media print{body{margin:0}}"""


def esc(value) -> str:
    return html.escape("" if value is None else str(value))


def page(title: str, body: str) -> str:
    return ("<!DOCTYPE html>\n<html lang=\"en\"><head><meta charset=\"utf-8\"><meta name=\"viewport\" "
            "content=\"width=device-width,initial-scale=1\"><title>%s</title><style>%s</style></head><body>%s"
            "</body></html>\n" % (esc(title), STYLE, body))


def to_csv(header: list, rows: list) -> str:
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow([_safe_cell(h) for h in header])  # a lead list's own headings are the client's text too
    for r in rows:
        w.writerow(["" if v is None else _safe_cell(v) for v in r])
    return buf.getvalue()


def _safe_cell(v) -> str:
    """Spreadsheet formula injection guard: a cell that would start a formula is shown as text."""
    s = str(v)
    return "'" + s if s[:1] in ("=", "+", "-", "@", "\t", "\r") and not _is_number(s) else s


def _is_number(s: str) -> bool:
    try:
        float(s)
        return True
    except ValueError:
        return False


# ---- $97 missed-call list ---------------------------------------------------------------------

def missed_calls(result: dict, client: str) -> dict:
    if result["status"] != "ok":
        md = "# Missed calls for %s\n\n%s\n" % (client, result["message"])
        return {"missed-calls.md": md, "missed-calls.html": page("Missed calls", "<h1>Missed calls for %s</h1><p>%s"
                                                                 "</p>" % (esc(client), esc(result["message"])))}
    cov = result["coverage"]["text"]
    lines = ["# Missed calls with no call back in this log", "", "For %s. Dates covered: %s." % (client, cov), "",
             "Repeat callers are at the top, then the most recent.", ""]
    for e in result["no_callback"]:
        extra = (" · left a voicemail" if e["voicemail"] else "") + (" · from duration" if e["from_duration"] else "")
        lines.append("- **%s** · %s · %s%s" % (e["display"], e["latest_text"], e["times_text"], extra))
    none = "" if result["no_callback"] else none_waiting(
        missed=result["counts"]["missed"], check=len(result["check"]), withheld=result["withheld"]["missed"])
    if none:
        lines.append(none)
    if result["check"]:
        lines += ["", "## Check these", ""]
        lines += ["- **%s** · %s · %s. %s" % (e["display"], e["latest_text"], e["times_text"], e["reason"])
                  for e in result["check"]]
    lines += ["", "## Called back", ""]
    lines += ["- %s · %s · %s (%s)" % (e["display"], e["latest_text"], e["returned_text"], e["how"])
              for e in result["called_back"]] or ["- None in this log."]
    if result["withheld"]["missed"]:
        lines += ["", "%d missed call%s came from a hidden number and can't be called back." % (
            result["withheld"]["missed"], "" if result["withheld"]["missed"] == 1 else "s")]
    if result["unreadable"]:
        lines += ["", "## Can't read", ""]
        lines += ["- Row %d: %s" % (u["row"], u["reason"]) for u in result["unreadable"]]
    lines += ["", "## What this list can't tell you", ""] + ["- " + c for c in result["caveats"]] + [""]
    md = "\n".join(lines)

    def section(title, entries, right):
        if not entries:
            return ""
        rows = "".join("<div class=\"row\"><b>%s</b><span>%s</span><span class=\"muted\">%s</span></div>" % (
            esc(e["display"]), esc(e["latest_text"]), esc(right(e))) for e in entries)
        return "<h2>%s</h2>%s" % (esc(title), rows)

    body = ("<h1>Missed calls with no call back in this log</h1><p class=\"muted\">For %s. Dates covered: %s. Repeat "
            "callers first, then the most recent.</p>" % (esc(client), esc(cov)))
    body += "<p>%s</p>" % esc(none) if none else ""
    body += section("No call back in this log", result["no_callback"],
                    lambda e: e["times_text"] + (" · voicemail" if e["voicemail"] else ""))
    body += section("Check these", result["check"], lambda e: e["reason"])
    body += section("Called back", result["called_back"], lambda e: "%s (%s)" % (e["returned_text"], e["how"]))
    if result["unreadable"]:
        body += "<h2>Can't read</h2><ul>%s</ul>" % "".join(
            "<li>Row %d: %s</li>" % (u["row"], esc(u["reason"])) for u in result["unreadable"])
    body += "<h2>What this list can't tell you</h2><ul>%s</ul>" % "".join(
        "<li>%s</li>" % esc(c) for c in result["caveats"])
    rows = [["no call back", e["display"], e["latest_text"], e["times_called"], "", "", " ".join(map(str, e["rows"]))]
            for e in result["no_callback"]]
    rows += [["check", e["display"], e["latest_text"], e["times_called"], "", e["reason"],
              " ".join(map(str, e["rows"]))] for e in result["check"]]
    rows += [["called back", e["display"], e["latest_text"], e["times_called"], e["returned_text"], e["how"],
              " ".join(map(str, e["rows"]))] for e in result["called_back"]]
    return {"missed-calls.md": md, "missed-calls.html": page("Missed calls", body),
            "missed-calls.csv": to_csv(["list", "number", "latest missed call", "times called", "returned", "note",
                                        "log rows"], rows)}


# ---- $497 lead follow-up review -----------------------------------------------------------------

def lead_review(result: dict, preview: dict, rules: str, client: str) -> dict:
    c = result["count"]
    headers = list(result["records"][0]["values"].keys()) if result["records"] else []
    rows = [[m["priority"], "; ".join(m["flags"]), " ".join(m["why"]), m["row"]] + [m["values"][h] for h in headers]
            for m in result["records"]]
    marked = to_csv(["Review priority", "Flags", "Why", "File row"] + headers, rows)
    cols, n = c["columns"], c["records_reviewed"]
    fr = c["first_response"]
    ages = ", ".join("%s: %d" % (k, v) for k, v in c["open_age"].items() if v)
    limit = "%g days" % c["stale_after_days"] if c["stale_after_days"] is not None else None
    counts = [
        ("Had an owner", "%d of %d" % (c["with_owner"], n) if cols["owner"] else "cannot tell: no owner column"),
        ("Still open", "%d of %d%s" % (c["open"], n, "; %d more can't be told from the status" % c["status_unknown"]
                                       if c["status_unknown"] else "") if cols["status"]
         else "cannot tell: no status column"),
        ("Open, by age", ages or "none"),
        ("Open past your team's limit", "%d (limit %s)" % (c["past_stale_limit"], limit) if limit
         else "not flagged: no limit given"),
        ("No contact time in the list", "%d of %d (cannot tell from this list whether anyone responded)"
         % (c["contact_unknown"], n) if c["contact_unknown"] else "0 of %d" % n),
        ("First response", "%d measured; median %s, slowest %s" % (
            fr["measured"], _minutes(fr["median_minutes"]), _minutes(fr["slowest_minutes"])) if fr["measured"]
         else "not measured: no first-contact time in the list"),
        ("Dates that can't be read", str(c["dates_unreadable"])),
        ("Records flagged for review", "%d of %d" % (c["flagged"], n)),
    ]
    covered = " to ".join(c["dates_covered"]) if c["dates_covered"] else "no readable dates"
    lines = ["# Lead follow-up review: one-page count", "",
             "%s · %s · %s." % (client, c["source"], c["selection"]), "Dates covered: %s." % covered, "",
             "| What the list shows | Count |", "|---|---|"]
    lines += ["| %s | %s |" % (k, v) for k, v in counts]
    lines += ["", "A flag means \"review this record\", not \"the agent failed to call.\"", "", "## Caveats", ""]
    lines += ["- " + x for x in result["caveats"]]
    lines += ["", "Free preview counts for the whole file (browser method, %s-hour threshold): %d rows, %s aged "
              "open, %s unreadable dates." % (preview["age_threshold_hours"], preview["total_rows"],
                                              _or_na(preview["aged_open"]), _or_na(preview["unparseable_dates"])), ""]
    body = ("<h1>Lead follow-up review</h1><p class=\"muted\">%s · %s · %s. Dates covered: %s.</p><table>%s</table>"
            "<p>A flag means &ldquo;review this record&rdquo;, not &ldquo;the agent failed to call.&rdquo;</p>"
            "<h2>Caveats</h2><ul>%s</ul>" % (
                esc(client), esc(c["source"]), esc(c["selection"]), esc(covered),
                "".join("<tr><td>%s</td><td>%s</td></tr>" % (esc(k), esc(v)) for k, v in counts),
                "".join("<li>%s</li>" % esc(x) for x in result["caveats"])))
    return {"marked-leads.csv": marked, "one-page-count.md": "\n".join(lines),
            "one-page-count.html": page("Lead review", body), "follow-up-rules.md": rules}


def _minutes(m) -> str:
    if m is None:
        return "n/a"
    return "%g min" % m if m < 90 else "%.1f hours" % (m / 60)


def _or_na(v) -> str:
    return "n/a" if v is None else str(v)


# ---- Texas lien notice dates: the $79 self-serve tool's rule, done for you -------------------------

def lien_notices(jobs: list, read: dict, client: str, today: str, me: dict | None = None) -> dict:
    me = me or {}
    blank = "________________"
    open_jobs = [j for j in jobs if j["open"]]
    due = [j for j in open_jobs if j["next"]["status"] == "now"]
    unnamed = unassigned(read["invoices"])
    lines = ["# Texas lien notice dates", "", "For %s, as of %s." % (client, day_text(today)), ""]
    if open_jobs:
        lines.append("%s across %d job%s can still get a notice on time. %d need%s mailing within 10 days." % (
            money_text(sum(j["total"] for j in open_jobs)), len(open_jobs), "" if len(open_jobs) == 1 else "s",
            len(due), "s" if len(due) == 1 else ""))
    elif jobs or not unnamed:
        lines.append("None of these %s is inside the notice window. Talk to a construction attorney about "
                     "what is left." % ("jobs" if unnamed else "invoices"))
    if unnamed:
        lines += ["", "**%s**" % unassigned_text(unnamed)]
    for j in jobs:
        lines += ["", "## %s" % j["job"], "Owed by %s." % j["contractor"]]
        if j["next"]:
            n = j["next"]
            lines.append(("**Deadline is %s. Mail it today and call an attorney.**" % day_text(n["deadline"]))
                         if n["days"] < 0 else "**Mail by %s.**" % day_text(n["mail_by"]))
            lines.append("%s for %s." % (money_text(j["total"]), ", ".join(month_text(m) for m in sorted(
                {x["work_month"] for x in j["open"]}))))
            lines.append("Estimated lien affidavit date if %s was your last month on the job: %s." % (
                month_text(j["last_month"]), day_text(j["file_by"])))
        for x in j["late"]:
            lines.append("Past the date: %s for %s work was due %s. Left out of the notice. Ask an attorney." % (
                money_text(x["amount"]), month_text(x["work_month"]), day_text(x["deadline"])))
    lines += ["", "Credits skipped: %d. Rows skipped: %d." % (read["credits"], read["skipped"]), "", DISCLAIMER,
              "Not covered: retainage notices (which can be due sooner), bonded jobs, government jobs, homes.", ""]
    md = "\n".join(lines)
    letters = []
    for j in due:
        hired = j["contractor"]
        letters.append("\n".join([
            "%s\n%s" % (blank, blank), "", "NOTICE OF CLAIM FOR UNPAID LABOR OR MATERIALS", "",
            "WARNING: This notice is provided to preserve lien rights.", "",
            "Owner's property may be subject to a lien if sufficient funds are not withheld from future payments to "
            "the original contractor to cover this debt.", "",
            "Date: %s" % blank,
            "Project description and/or address: %s" % j["job"],
            "Claimant's name: %s" % (me.get("name") or blank),
            "Type of labor or materials provided: %s" % (me.get("work") or blank),
            "Original contractor's name: %s" % blank,
            "Party with whom claimant contracted if different from original contractor: %s" % hired,
            "Claim amount: %s" % money_text(j["total"]),
            "Unpaid amounts by month of work: " + "; ".join(
                "%s%s %s" % (month_text(x["work_month"]), " (invoice %s)" % x["number"] if x["number"] else "",
                             money_text(x["amount"])) for x in j["open"]), "",
            "%s (Claimant's contact person)" % (me.get("person") or blank),
            "%s (Claimant's address)" % (me.get("address") or blank), ""]))
    drafts = ("# Notice drafts\n\nOne draft per job that needs mailing within 10 days. Fill every blank, check the "
              "owner and original contractor in the county records, and mail each notice by certified mail to the "
              "owner and the original contractor by the date shown. %s\n\n---\n\n" % DISCLAIMER
              + "\n---\n\n".join(letters)) if letters else ""
    body = "<h1>Texas lien notice dates</h1><p class=\"muted\">For %s, as of %s.</p>" % (
        esc(client), esc(day_text(today)))
    body += "<p><b>%s</b></p>" % esc(unassigned_text(unnamed)) if unnamed else ""
    for j in jobs:
        body += "<h2>%s</h2><p class=\"muted\">Owed by %s</p>" % (esc(j["job"]), esc(j["contractor"]))
        if j["next"]:
            n = j["next"]
            tag = ("<span class=\"tag now\">Deadline is %s. Mail it today and call an attorney</span>" % esc(
                day_text(n["deadline"])) if n["days"] < 0 else "<span class=\"tag %s\">Mail by %s</span>" % (
                "now" if n["status"] == "now" else "ok", esc(day_text(n["mail_by"]))))
            body += "<p>%s %s</p>" % (tag, esc(money_text(j["total"])))
        for x in j["late"]:
            body += "<p><span class=\"tag\">Past the date</span> %s for %s work was due %s. Ask an attorney.</p>" % (
                esc(money_text(x["amount"])), esc(month_text(x["work_month"])), esc(day_text(x["deadline"])))
    body += "<p class=\"muted\">%s</p>" % esc(DISCLAIMER)
    out = {"lien-dates.md": md, "lien-dates.html": page("Lien notice dates", body)}
    if drafts:
        out["notice-drafts.md"] = drafts
    return out


# ---- Get-Paid chase list: the $19 self-serve tracker's method, done for you -----------------------

def receivables(chase: dict, client: str, sender: str | None = None) -> dict:
    s = chase["summary"]
    lines = ["# Invoices to chase first", "", "For %s, as of %s." % (client, s["as_of"]), "",
             "Owed: %s on %d open invoices. Past due: %s. Not yet due: %s. Retainage held: %s." % (
                 money_text(s["owed"]), s["invoices_open"], money_text(s["past_due"]), money_text(s["not_yet_due"]),
                 money_text(s["retainage_held"])), "",
             "| # | Invoice | Customer | Job | Amount | Days late | Message |", "|---|---|---|---|---|---|---|"]
    for rank, item in enumerate(chase["chase_first"], start=1):
        inv = item["invoice"]
        what = ("Retainage on " if item["kind"] == "retainage" else "") + (inv["number"] or "row %d" % inv["row"])
        lines.append("| %d | %s | %s | %s | %s | %d | %s |" % (
            rank, what, inv["customer"], inv["job"], money_text(item["amount"]), item["days_late"],
            item["tier_name"]))
    if not chase["chase_first"]:
        lines.append("| | Nothing past due. | | | | | |")
    lines += ["", "Past due by age: " + ", ".join("%s %s" % (k, money_text(v)) for k, v in s["by_age"].items()), ""]
    assumed = [i for i in chase["all"] if i["invoice"]["assumptions"]]
    if assumed:
        lines += ["Check: " + "; ".join("%s: %s" % (i["invoice"]["number"] or "row %d" % i["invoice"]["row"],
                                                    " ".join(i["invoice"]["assumptions"])) for i in assumed), ""]
    lines += ["## Notes", ""] + ["- " + c for c in chase["caveats"]] + [""]
    md = "\n".join(lines)
    drafts = ["# Message drafts", "", "One per invoice above, matched to how late it is. Read each one, fill the "
              "blanks, and send it yourself.", ""]
    for rank, item in enumerate(chase["chase_first"], start=1):
        drafts += ["## %d. %s (%s)" % (rank, item["invoice"]["number"] or "row %d" % item["invoice"]["row"],
                                       item["tier_name"]), "", draft_message(item, sender=sender), ""]
    rows = [[rank, item["kind"], item["invoice"]["number"], item["invoice"]["customer"], item["invoice"]["job"],
             item["amount"], item["invoice"]["due_date"] if item["kind"] == "invoice" else
             item["invoice"]["retainage_release"], item["days_late"], item["tier_name"], item["invoice"]["row"]]
            for rank, item in enumerate(chase["all"], start=1)]
    body = "<h1>Invoices to chase first</h1><p class=\"muted\">For %s, as of %s. Owed %s; past due %s.</p><table>" % (
        esc(client), esc(s["as_of"]), esc(money_text(s["owed"])), esc(money_text(s["past_due"])))
    body += "<tr><th>#</th><th>Invoice</th><th>Customer</th><th>Amount</th><th>Days late</th><th>Message</th></tr>"
    body += "".join("<tr><td>%d</td><td>%s</td><td>%s</td><td>%s</td><td>%d</td><td>%s</td></tr>" % (
        rank, esc(("Retainage on " if i["kind"] == "retainage" else "") + (i["invoice"]["number"] or "")),
        esc(i["invoice"]["customer"]), esc(money_text(i["amount"])), i["days_late"], esc(i["tier_name"]))
        for rank, i in enumerate(chase["chase_first"], start=1))
    body += "</table><ul>%s</ul>" % "".join("<li>%s</li>" % esc(c) for c in chase["caveats"])
    return {"chase-first.md": md, "chase-first.html": page("Chase first", body), "message-drafts.md": "\n".join(drafts),
            "chase-list.csv": to_csv(["rank", "kind", "invoice", "customer", "job", "amount", "due", "days late",
                                      "message", "file row"], rows)}


# ---- founder pages -------------------------------------------------------------------------------

def founder_brief(report: dict) -> str:
    lines = ["# Founder brief: %s" % report["engagement"], "",
             "%s for %s · input sha256 %s · %s findings." % (report["offer_name"], report["client"],
                                                             report["input_sha256"][:12], len(report["decisions"])),
             "Decisions: " + ", ".join("%s %d" % (k, v) for k, v in report["decision_counts"].items()), ""]
    if report["drift"]:
        lines += ["Drift against earlier runs:"] + ["- " + d for d in report["drift"]] + [""]
    lines += ["| Decision | Finding | Key | Main doubt | Linked |", "|---|---|---|---|---|"]
    for d in report["decisions"]:
        cells = (d["decision"], d["title"], "`%s`" % d["key"], d["deliberation"]["main_doubt"] or "",
                 " ".join(d.get("notes") or []))
        lines.append("| %s |" % " | ".join(c.replace("|", "/").replace("\n", " ") for c in cells))
    lines += ["", "Proposals waiting for you:"]
    lines += ["- %s `%s` (%s): %s" % (p["status"], p["id"], p["action_class"], p["title"]) for p in report["proposals"]]
    lines += ["", "Model: %s." % report["model"], ""]
    return "\n".join(lines)


def queue_page(pending: list, recent: list) -> str:
    def card(p):
        if p["status"] == "pending":
            how = "<p><code>revenue-os queue approve %s --by YOUR_NAME --sha256 %s</code></p>" % (
                esc(p["id"]), esc(p["payload_sha256"]))
        else:
            how = "<p class=\"muted\">Blocked. Fix what is listed above and run the engagement again.</p>"
        viol = "".join("<li>%s</li>" % esc(v) for v in p["violations"])
        files = "".join("<li><code>%s</code> sha256 %s</li>" % (esc(n), esc(h[:12]))
                        for n, h in sorted(p["payload"].get("files", {}).items()))
        return ("<div class=\"letter\"><b>%s</b> <span class=\"tag %s\">%s</span> <span class=\"tag\">%s</span>"
                "<p class=\"muted\">%s · created %s · expires %s</p><p>%s</p><pre>%s</pre>%s%s%s</div>" % (
                    esc(p["title"]), "check" if p["status"] == "blocked" else "ok", esc(p["status"]),
                    esc(p["action_class"]), esc(p["engagement"]), esc(p["created_at"]), esc(p["expires_at"]),
                    esc(p["payload"].get("summary", "")), esc(p["payload"].get("message", "")),
                    "<ul>%s</ul>" % files if files else "", "<ul>%s</ul>" % viol if viol else "", how))
    body = "<h1>Approval queue</h1><p class=\"muted\">Nothing here happens until a person approves it and then " \
           "does it.</p><h2>Waiting</h2>%s<h2>Recent decisions</h2><table>%s</table>" % (
               "".join(card(p) for p in pending) or "<p>Nothing waiting.</p>",
               "".join("<tr><td>%s</td><td>%s</td><td>%s</td><td>%s</td></tr>" % (
                   esc(p["id"]), esc(p["status"]), esc(p["title"]), esc(p.get("decided_by") or "")) for p in recent))
    return page("Approval queue", body)


def today_page(result: dict) -> str:
    """The founder's list for the day. It holds client names, counts and commands, never a client's rows."""
    tags = {"now": "now", "today": "check"}

    def card(i):
        return ("<div class=\"letter\"><span class=\"tag %s\">%s</span> <b>%s</b>%s<p>%s</p>%s</div>" % (
            tags.get(i["band"], ""), esc(i["band"]), esc(i["what"]),
            "<p class=\"muted\">Due %s</p>" % esc(i["due_text"]) if i["due_text"] else "", esc(i["why"]),
            "".join("<p><code>%s</code></p>" % esc(d) for d in i["do"])))
    body = "<h1>Today</h1><p class=\"muted\">%s. The software sends nothing; each step is yours to do.</p>%s" \
           "<p class=\"muted\">Prospecting messages checked today: %d of %d. %s%s</p>" % (
               esc(result["day"]), "".join(card(i) for i in result["items"]) or "<p>Nothing is waiting for you.</p>",
               result["prospecting_passed_today"], result["prospecting_daily_limit"], esc(result["backup_text"]),
               " <b>Back up now:</b> <code>revenue-os backup</code>" if result["backup_due"] else "")
    return page("Today", body)
