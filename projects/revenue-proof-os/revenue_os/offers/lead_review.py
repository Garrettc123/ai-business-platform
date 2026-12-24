"""The $497 Lead Follow-Up Review, and the free callback-sheet preview it grows from.

`parse_csv` and `analyze_csv` are a port of the published browser preview,
callback-preview-core.mjs on garrettc123.github.io; tests/golden/callback_core.json holds vectors
from that module and tests/test_lead_review.py checks this port against them.

`review` is the paid service on top: one lead source, up to 50 records, marked one by one.
The rules it follows are the ones the offer page promises:
  - If the list cannot show a call, the record says "cannot tell from this list". Never "nobody called".
  - A record "sat too long" only against the number of days the team chose. No team number, no age flag.
  - Response time is measured only from a first-contact or first-response time in the list itself.
  - A flag means "review this record", not "the agent failed to call".
"""
from __future__ import annotations

import math
import re
import statistics
import time
from datetime import datetime, timezone

from ..evidence import Level, SourceRef, epoch_ms, js_number, js_trim, parse_timestamp, utf16_len
from ..findings import Finding

MAX_CHARACTERS = 2_000_000
MAX_ROWS = 5000
REVIEW_LIMIT = 50
OPEN = {"new", "open", "pending", "active", "uncontacted", "awaitingresponse", "notcontacted"}
# Words that say a lead is finished. Anything else, or a blank, is not proof either way, so the paid review calls it
# unknown and still checks the record. (The free preview counts only OPEN, as the browser page does.)
NOT_OPEN = {"closed", "closedwon", "closedlost", "won", "lost", "sold", "dead", "archived", "inactive", "converted",
            "complete", "completed", "done", "cancelled", "canceled", "expired", "disqualified", "unqualified",
            "notqualified", "notinterested", "donotcontact", "duplicate", "spam", "junk", "trash", "withdrawn"}
ALIASES = {
    "owner": ["owner", "leadowner", "assignedto", "assignee", "assigneduser", "assignedperson"],
    "next_action": ["nextaction", "nextstep", "followupaction", "nextfollowup"],
    "created": ["createdat", "createddate", "leadcreated", "leaddate", "created"],
    "status": ["status", "leadstatus", "stage", "pipelinestage"],
    "contact_timestamp": ["lastcontacted", "contactedat", "firstcontactat", "firstresponseat", "lastcallat"],
}
FIRST_RESPONSE = ["firstcontactat", "firstresponseat", "firstcontact", "firstresponse", "firstcallat",
                  "firstcalledat", "firstreplyat", "respondedat"]
NAME = ["name", "leadname", "fullname", "contactname", "clientname", "buyername", "client", "lead", "contact"]
_NOT_ALNUM = re.compile(r"[^a-z0-9]")


class ScopeError(ValueError):
    """The file holds more records than the paid review covers; a person agrees which ones."""


def normalize_header(value) -> str:
    return _NOT_ALNUM.sub("", js_trim("" if value is None else str(value)).lower())


def parse_csv(source) -> dict:
    """Strict CSV, exactly as the browser preview reads it. Also returns `lines`: the physical line
    each data row starts on, so every marked record points back to the customer's file."""
    text = str(source)
    if text.startswith("﻿"):
        text = text[1:]
    if not text or utf16_len(text) > MAX_CHARACTERS:
        raise ValueError("CSV is empty or exceeds the 2 MB preview limit.")
    rows: list[list[str]] = []
    starts: list[int] = []
    row: list[str] = []
    field: list[str] = []
    inside, at_start = False, True
    line, row_line = 1, 1
    i, n = 0, len(text)
    while i < n:
        c = text[i]
        if inside:
            if c == '"' and i + 1 < n and text[i + 1] == '"':
                field.append('"')
                i += 1
            elif c == '"':
                inside = False
            else:
                field.append(c)
                if c == "\n" or (c == "\r" and not (i + 1 < n and text[i + 1] == "\n")):
                    line += 1
        elif c == '"' and at_start:
            inside, at_start = True, False
        elif c == '"':
            raise ValueError("Malformed CSV quoting.")
        elif c == ",":
            row.append("".join(field))
            field.clear()
            at_start = True
        elif c == "\n" or c == "\r":
            if c == "\r" and i + 1 < n and text[i + 1] == "\n":
                i += 1
            row.append("".join(field))
            field.clear()
            at_start = True
            if any(js_trim(v) != "" for v in row):
                rows.append(row)
                starts.append(row_line)
            row = []
            if len(rows) > MAX_ROWS + 1:
                raise ValueError("Preview supports at most 5,000 data rows.")
            line += 1
            row_line = line
        else:
            field.append(c)
            at_start = False
        i += 1
    if inside:
        raise ValueError("Unclosed quoted CSV field.")
    if field or row:
        row.append("".join(field))
        if any(js_trim(v) != "" for v in row):
            rows.append(row)
            starts.append(row_line)
        if len(rows) > MAX_ROWS + 1:
            raise ValueError("Preview supports at most 5,000 data rows.")
    headers = rows.pop(0) if rows else None
    header_line = starts.pop(0) if starts else None
    if not headers or not any(js_trim(v) for v in headers):
        raise ValueError("CSV needs a header row.")
    if len(headers) > 100:
        raise ValueError("Preview supports at most 100 columns.")
    keys = [normalize_header(h) for h in headers]
    if any(not k for k in keys) or len(set(keys)) != len(keys):
        raise ValueError("Column headings must be distinct and nonempty.")
    if not rows:
        raise ValueError("CSV has no data rows.")
    if any(len(r) != len(headers) for r in rows):
        raise ValueError("CSV row width does not match column headings.")
    return {"headers": headers, "rows": rows, "lines": starts, "header_line": header_line}


def column(headers: list, aliases: list) -> int | None:
    normalized = [normalize_header(h) for h in headers]
    return next((i for i, name in enumerate(normalized) if name in aliases), None)


def _ms_parser(tz: str):
    def parse(value):
        t = parse_timestamp(value, tz)
        return None if t is None else epoch_ms(t)
    return parse


def analyze_csv(parsed: dict, now_ms: float | None = None, age_hours=48, tz: str = "UTC", parse=None) -> dict:
    """The free preview's counts, exactly as the browser computes them. `parse` reads a created
    date to epoch milliseconds or None; by default it is `parse_timestamp` in the time zone `tz`."""
    headers, rows = parsed["headers"], parsed["rows"]
    finite = isinstance(now_ms, (int, float)) and not isinstance(now_ms, bool) and math.isfinite(now_ms)
    now = now_ms if finite else time.time() * 1000
    hours = js_number(48 if age_hours is None else age_hours)
    if not math.isfinite(hours) or hours < 1 or hours > 720:
        raise ValueError("Choose an age threshold between 1 and 720 hours.")
    col = {k: column(headers, a) for k, a in ALIASES.items()}
    parse = parse or _ms_parser(tz)

    def count_blank(idx):
        return None if idx is None else sum(1 for r in rows if js_trim(r[idx]) == "")

    aged = unreadable = None
    if col["created"] is not None and col["status"] is not None:
        aged = unreadable = 0
        for r in rows:
            if normalize_header(r[col["status"]]) not in OPEN:
                continue
            ts = parse(r[col["created"]])
            if ts is None or ts > now:
                unreadable += 1
                continue
            if now - ts > hours * 3_600_000:
                aged += 1
    return {
        "total_rows": len(rows),
        "columns_detected": {k: None if v is None else headers[v] for k, v in col.items()},
        "unassigned": count_blank(col["owner"]),
        "missing_next_action": count_blank(col["next_action"]),
        "missing_contact_timestamp": count_blank(col["contact_timestamp"]),
        "aged_open": aged,
        "unparseable_dates": unreadable,
        "age_threshold_hours": int(hours) if hours.is_integer() else hours,
        "response_time_measured": False,
        "missed_calls_proven": False,
    }


# ---- The paid review -------------------------------------------------------------------------

def _duration(minutes: float) -> str:
    if minutes < 90:
        return "%d minute%s" % (round(minutes), "" if round(minutes) == 1 else "s")
    hours = minutes / 60
    if hours < 48:
        return "%.1f hours" % hours if hours < 10 else "%d hours" % round(hours)
    return "%d days" % round(hours / 24)


def _bucket(hours: float) -> str:
    for limit, name in ((24, "under 1 day"), (72, "1 to 3 days"), (168, "3 to 7 days"), (720, "7 to 30 days")):
        if hours < limit:
            return name
    return "over 30 days"


AGE_BUCKETS = ("under 1 day", "1 to 3 days", "3 to 7 days", "7 to 30 days", "over 30 days", "date unreadable")


def review(parsed: dict, *, now: datetime, source: str = "leads.csv", tz: str = "America/Chicago",
           stale_after_days: float | None = None, response_target_minutes: float | None = None,
           limit: int = REVIEW_LIMIT, select: str | None = None) -> dict:
    """Mark each record of one lead export for the $497 review.

    `stale_after_days` and `response_target_minutes` must come from the team. Without them the
    review reports ages and response times but flags nothing as too old or too slow."""
    if stale_after_days is not None and not 0 < stale_after_days <= 365:
        raise ValueError("The team's stale limit must be between 0 and 365 days.")
    if response_target_minutes is not None and not 0 < response_target_minutes <= 10080:
        raise ValueError("The team's response target must be between 0 and 10,080 minutes (7 days).")
    headers, rows, lines = parsed["headers"], parsed["rows"], parsed.get("lines") or [None] * len(parsed["rows"])
    col = {k: column(headers, a) for k, a in ALIASES.items()}
    first_col = column(headers, FIRST_RESPONSE)
    name_col = column(headers, NAME)
    now_utc = now.astimezone(timezone.utc)

    def created_of(r):
        if col["created"] is None:
            return None
        return parse_timestamp(r[col["created"]], tz)

    records = list(zip(rows, lines))
    selection = "all %d records" % len(records)
    if len(records) > limit:
        if select != "most_recent":
            raise ScopeError("The file has %d records; the review covers %d. Agree which %d with the client, "
                             "or choose the %d most recent by created date." % (len(records), limit, limit, limit))
        dated = [(t, rl) for t, rl in ((created_of(rl[0]), rl) for rl in records) if t and t <= now_utc]
        if len(dated) < limit:
            raise ScopeError("The file has %d records and only %d have a created date that can be read, so the %d most "
                             "recent can't be told. Agree which %d with the client and send only those."
                             % (len(records), len(dated), limit, limit))
        records = [rl for _, rl in sorted(dated, key=lambda d: d[0], reverse=True)[:limit]]
        selection = "the %d most recent of %d records, by created date" % (limit, len(rows))

    marked, waits, ages_open = [], [], []
    buckets = dict.fromkeys(AGE_BUCKETS, 0)
    counts = {"with_owner": 0, "without_owner": 0, "open": 0, "not_open": 0, "status_unknown": 0,
              "with_contact_time": 0, "contact_unknown": 0, "dates_unreadable": 0, "past_stale_limit": 0,
              "over_response_target": 0}
    created_seen = []
    for r, line in records:
        values = dict(zip(headers, r))
        flags, why = [], []
        status_raw = r[col["status"]] if col["status"] is not None else None
        status_word = normalize_header(status_raw)
        is_open = True if status_word in OPEN else False if status_word in NOT_OPEN else None
        created = created_of(r)
        created_raw = r[col["created"]] if col["created"] is not None else None
        if created_raw is not None and js_trim(created_raw) and created is None:
            flags.append("date_unreadable")
            why.append("The created date can't be read (%r). Check it in the lead system." % js_trim(created_raw))
            counts["dates_unreadable"] += 1
        elif created is not None and created > now_utc:
            flags.append("date_unreadable")
            why.append("The created date is after the review date. Check it in the lead system.")
            counts["dates_unreadable"] += 1
            created = None
        if created is not None:
            created_seen.append(created)
        if col["owner"] is not None:
            if js_trim(r[col["owner"]]):
                counts["with_owner"] += 1
            else:
                counts["without_owner"] += 1
                flags.append("no_owner")
                why.append("No owner in the list. Check who has this lead.")
        if col["status"] is not None:
            counts["status_unknown" if is_open is None else "open" if is_open else "not_open"] += 1
        first_raw = js_trim(r[first_col]) if first_col is not None else ""
        first = parse_timestamp(first_raw, tz) if first_raw else None
        if first is not None and first > now_utc:
            why.append("The first response time is after the review date. Check it in the lead system.")
            if "date_unreadable" not in flags:
                flags.append("date_unreadable")
                counts["dates_unreadable"] += 1
            first, first_raw = None, ""
        age_hours = None
        if created is not None:
            age_hours = (now_utc - created).total_seconds() / 3600
        if is_open and col["next_action"] is not None and not js_trim(r[col["next_action"]]):
            flags.append("no_next_step")
            why.append("Open, with no next step written. Check what happens next.")
        if is_open:
            if age_hours is None:
                buckets["date unreadable"] += 1
            else:
                buckets[_bucket(age_hours)] += 1
                ages_open.append(age_hours)
                if stale_after_days is not None and age_hours > stale_after_days * 24:
                    flags.append("sat_too_long")
                    counts["past_stale_limit"] += 1
                    why.append("Open %s since it came in, past the %g-day limit your team chose. Check this record."
                               % (_duration(age_hours * 60), stale_after_days))
        contact_raw = r[col["contact_timestamp"]] if col["contact_timestamp"] is not None else None
        if first_raw or contact_raw is not None and js_trim(contact_raw):
            counts["with_contact_time"] += 1
            contact = "recorded"
        else:
            counts["contact_unknown"] += 1
            contact = "cannot tell from this list"
            if (contact_raw is not None or first_col is not None) and is_open is not False:
                # Other leads have a time; this one does not.
                flags.append("contact_unknown")
                why.append("No contact time in the list for this lead. Cannot tell from this list whether anyone "
                           "responded.")
        wait = None
        if first is not None and created is not None and first >= created:
            wait = (first - created).total_seconds() / 60
            waits.append(wait)
            if response_target_minutes is not None and wait > response_target_minutes:
                flags.append("slow_first_response")
                counts["over_response_target"] += 1
                why.append("First contact recorded %s after the lead came in; your team's target is %s."
                           % (_duration(wait), _duration(response_target_minutes)))
        weights = {"no_owner": 3, "no_next_step": 2, "sat_too_long": 2, "slow_first_response": 1,
                   "contact_unknown": 1, "date_unreadable": 1}
        score = sum(weights[f] for f in flags) * (0.5 if is_open is False else 1.0)
        name = js_trim(r[name_col]) if name_col is not None else ""
        marked.append({"row": line, "name": name or ("row %s" % line if line else "unnamed"), "values": values,
                       "status": "unknown" if is_open is None else "open" if is_open else "not open",
                       "created": created.isoformat().replace("+00:00", "Z") if created else None,
                       "age_hours": None if age_hours is None else round(age_hours, 1), "contact": contact,
                       "first_response_minutes": None if wait is None else round(wait, 1),
                       "flags": flags, "why": why, "score": score,
                       "priority": "check first" if score >= 3 else "check" if score > 0 else "no flags"})
    marked.sort(key=lambda m: (-m["score"], -(m["age_hours"] is not None), m["age_hours"] or 0, m["row"] or 0))

    caveats = ["A flag means review this record. It does not mean the agent failed to call."]
    if col["contact_timestamp"] is None and first_col is None:
        caveats.append("This list has no call, text or email times, so it cannot show whether anyone responded.")
    if first_col is None:
        caveats.append("Response time was not measured: the list has no first-contact or first-response time.")
    if stale_after_days is None:
        caveats.append("No age limit was given by the team, so no lead is flagged as waiting too long.")
    if col["status"] is None:
        caveats.append("The list has no status column, so open and closed leads cannot be told apart.")
    elif counts["status_unknown"]:
        caveats.append("%d record%s a status that is blank or doesn't say open or closed. Each is reviewed as if it "
                       "may still be open." % (counts["status_unknown"],
                                               " has" if counts["status_unknown"] == 1 else "s have"))
    if col["owner"] is None:
        caveats.append("The list has no owner column, so it cannot show who had each lead.")
    count = {
        "source": source, "records_in_file": len(rows), "records_reviewed": len(records), "selection": selection,
        "dates_covered": [min(created_seen).date().isoformat(), max(created_seen).date().isoformat()]
        if created_seen else None,
        "columns": {k: None if v is None else headers[v] for k, v in col.items()}
        | {"first_response": None if first_col is None else headers[first_col]},
        **counts,
        "open_age": buckets,
        "stale_after_days": stale_after_days,
        "response_target_minutes": response_target_minutes,
        "first_response": {"measured": len(waits),
                           "median_minutes": round(statistics.median(waits), 1) if waits else None,
                           "slowest_minutes": round(max(waits), 1) if waits else None},
        "flagged": sum(1 for m in marked if m["flags"]),
        "flags_by_kind": {k: sum(1 for m in marked if k in m["flags"]) for k in
                          ("no_owner", "no_next_step", "sat_too_long", "slow_first_response", "contact_unknown",
                           "date_unreadable")},
    }
    findings = [Finding(offer="lead_review", kind=m["flags"][0], subject=m["name"],
                        title="Check %s: %s" % (m["name"], m["why"][0]), reasons=list(m["why"]),
                        evidence=[SourceRef(source, m["row"])], level=Level.OBSERVED, priority=m["score"],
                        cues=tuple(m["flags"]) + ("status:" + m["status"].replace(" ", "_"),),
                        caveats=(caveats[0],), data={"row": m["row"], "age_hours": m["age_hours"]})
                for m in marked if m["flags"] and m["status"] != "not open"]
    return {"count": count, "records": marked, "caveats": caveats, "findings": findings}


def follow_up_rules(*, team: str = "your team", assign_within_minutes: float | None = None,
                    response_target_minutes: float | None = None, backup: str | None = None,
                    stale_after_days: float | None = None, review_cadence: str | None = None) -> str:
    """Written follow-up rules for the team's current system. Anything the team has not decided
    stays a blank for them to fill in; nothing is assumed for them."""
    blank = "________"

    def mins(v):
        return _duration(v) if v is not None else blank

    return "\n".join([
        "# Lead follow-up rules for %s" % team,
        "",
        "A draft for your team to finish and adopt. Blanks are decisions only your team can make.",
        "",
        "1. **Who owns a new lead.** Every new lead gets one named owner within %s of arriving. "
        "The owner's name goes in the lead system's owner field." % mins(assign_within_minutes),
        "2. **How long they have.** The owner makes first contact within %s, and records the time "
        "of that call, text or email in the lead system." % mins(response_target_minutes),
        "3. **Who steps in.** If the owner is in a showing or away, %s takes the lead and records it."
        % (backup or blank),
        "4. **What happens next.** Every open lead has a written next step and a date for it.",
        "5. **What the manager sees.** %s, the manager reviews open leads older than %s days, and any lead "
        "with no owner or no next step." % (
            review_cadence.capitalize() if review_cadence else blank,
            "%g" % stale_after_days if stale_after_days is not None else blank),
        "",
        "These rules work in the system you already use. Installing timers, routing or backups is a separate, "
        "separately quoted service.",
        "",
    ])
