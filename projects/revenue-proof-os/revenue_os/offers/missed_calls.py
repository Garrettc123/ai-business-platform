"""The $97 missed-call list for trades shops: which missed calls show no call back.

The method is the one the offer page states, and nothing more:
  - Every missed incoming call is matched against the calls made afterward. A number counts as
    called back when the log shows a LATER outgoing call to it, or a LATER answered call from it.
  - Repeat callers come first, then the most recent. Each line shows the number, the date and time
    of the latest missed call, and how many times it called since the last contact.
  - Anything the log does not make clear is shown as "can't read", never guessed: an unreadable
    time or number, a call that cannot be placed before or after another, a status that is missing.
  - The dates covered are always stated. A log with no outgoing calls cannot show call backs, so no
    list is made; the customer is asked for the outgoing calls instead.

What a call log cannot show is said on every list: spam looks like a customer, a call back from
another phone or by text is invisible, and no missed call is promised to be a job.
"""
from __future__ import annotations

import re
from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import datetime
from zoneinfo import ZoneInfo

from ..evidence import Level, SourceRef, js_trim, parse_timestamp
from ..findings import Finding
from ..tables import cell, find_header, read_csv
from .lead_review import normalize_header

COLUMNS = {
    "when": ["datetime", "dateandtime", "starttime", "callstarttime", "callstart", "calltime", "startedat", "createdat",
             "datestarted", "timestamp", "calldate", "date"],
    "clock": ["time", "timeofcall", "calltimeofday"],
    "direction": ["direction", "calldirection", "inout", "inboundoutbound", "calltype", "type"],
    "result": ["result", "callresult", "actionresult", "status", "callstatus", "disposition", "outcome",
               "resultdescription"],
    "from": ["from", "fromnumber", "caller", "callerid", "callernumber", "callerphone", "callerphonenumber",
             "fromphone"],
    "to": ["to", "tonumber", "callednumber", "dialednumber", "destination", "tophone", "recipient"],
    "number": ["phonenumber", "number", "externalnumber", "contactnumber", "otherparty", "remotenumber",
               "customernumber", "customerphone", "phone", "contact"],
    "duration": ["duration", "callduration", "talkduration", "talktime", "durationseconds", "durationsec", "seconds",
                 "length", "billedduration", "durationmin", "minutes"],
}
INCOMING = {"incoming", "inbound", "in", "received", "incomingcall", "inboundcall", "receivedcall"}
OUTGOING = {"outgoing", "outbound", "out", "dialed", "placed", "outgoingcall", "outboundcall", "made", "dialedcall"}
VOICEMAIL = {"voicemail", "voicemailleft", "leftvoicemail", "missedvoicemail", "noanswervoicemail", "senttovoicemail",
             "sendtovoicemail", "missedcallvoicemail"}
MISSED = {"missed", "missedcall", "noanswer", "unanswered", "notanswered", "abandoned", "rejected", "declined", "busy",
          "hangup", "hungup", "callerhungup", "callerabandoned"} | VOICEMAIL
ANSWERED = {"answered", "accepted", "completed", "connected", "callconnected", "success", "successful",
            "answeredcall", "talked", "callaccepted"}
WITHHELD = {"anonymous", "private", "privatenumber", "restricted", "unknown", "unknowncaller", "blocked",
            "nocallerid", "unavailable", "notavailable", "withheld", "callerunknown"}
_WEEKDAY = re.compile(r"(?:mon|tue|tues|wed|thu|thur|thurs|fri|sat|sun)[a-z]*\.?,?\s+", re.I | re.ASCII)
_EXTENSION = re.compile(r"\s*(?:x|ext\.?|extension|;ext=)\s*[0-9]+\s*$", re.I | re.ASCII)
_SECONDS = re.compile(r"[0-9]:[0-9]{2}:[0-9]{2}")
ZONE_NAMES = {"America/Chicago": "Central time", "America/New_York": "Eastern time", "America/Denver": "Mountain time",
              "America/Phoenix": "Arizona time", "America/Los_Angeles": "Pacific time", "UTC": "UTC"}
CAVEATS = (
    "A call log doesn't say who was a customer and who was spam. You'll know most of them when you call.",
    "If you called back from a different phone or sent a text, the log won't show it.",
    "There is no promise that any of these calls will turn into a job.",
)


def normalize_number(raw: str) -> tuple[str, str | None, str]:
    """(kind, key, display): kind is us, intl, withheld, blank or unreadable. Never guesses digits."""
    t = js_trim(raw or "")
    if not t:
        return "blank", None, ""
    if normalize_header(t) in WITHHELD:
        return "withheld", None, "number withheld"
    if re.fullmatch(r"[0-9]\.[0-9]+e\+?[0-9]+", t, re.I):
        return "unreadable", None, "a spreadsheet shortened this number to %s; export it as text" % t
    t = re.sub(r"^tel:", "", t, flags=re.I)
    t = _EXTENSION.sub("", t)
    if re.fullmatch(r"[0-9]+\.0", t):
        t = t[:-2]
    if re.search(r"[A-Za-z]", t) or not re.fullmatch(r"[0-9+()\-.\s/]+", t):
        return "unreadable", None, t
    digits = re.sub(r"[^0-9]", "", t)
    plus = t.startswith("+")
    if len(digits) == 11 and digits[0] == "1":
        digits = digits[1:]
    elif plus:
        if 8 <= len(digits) <= 15:
            return "intl", "+" + digits, "+" + digits
        return "unreadable", None, t
    elif digits.startswith("011") and 11 <= len(digits) <= 18:
        return "intl", "+" + digits[3:], "+" + digits[3:]
    if len(digits) != 10:
        return "unreadable", None, t if len(digits) != 7 else "%s (no area code)" % t
    if digits[0] in "01" or digits[3] in "01":
        return "unreadable", None, t
    return "us", digits, "(%s) %s-%s" % (digits[:3], digits[3:6], digits[6:])


def parse_seconds(raw: str, minutes: bool = False) -> float | None:
    t = js_trim(raw or "").lower()
    if not t:
        return None
    m = re.fullmatch(r"([0-9]+):([0-9]{1,2}):([0-9]{1,2})", t)
    if m:
        return int(m[1]) * 3600 + int(m[2]) * 60 + int(m[3])
    m = re.fullmatch(r"([0-9]+):([0-9]{1,2})", t)
    if m:
        return int(m[1]) * 60 + int(m[2])
    m = re.fullmatch(r"[0-9]+(?:\.[0-9]+)?", t)
    if m:
        return float(t) * (60 if minutes else 1)
    m = re.fullmatch(r"(?:([0-9]+)\s*h(?:ours?|rs?)?)?\s*(?:([0-9]+)\s*m(?:in(?:utes?|s)?)?)?\s*"
                     r"(?:([0-9]+)\s*s(?:ec(?:onds?|s)?)?)?", t)
    if m and any(m.groups()):
        return int(m[1] or 0) * 3600 + int(m[2] or 0) * 60 + int(m[3] or 0)
    return None


@dataclass
class Call:
    line: int
    at: datetime
    precise: bool
    direction: str                 # in | out
    answered: bool | None          # for incoming calls
    voicemail: bool
    inferred: bool                 # answered or missed read from the duration, not a status
    number: str
    display: str


def _order(a: Call, b: Call) -> int:
    """-1, 0 or 1: a before, at the same time as, or after b, at the precision both times carry."""
    x, y = a.at, b.at
    if not (a.precise and b.precise):
        x, y = x.replace(second=0, microsecond=0), y.replace(second=0, microsecond=0)
    return (x > y) - (x < y)


def local_text(t: datetime, zone: ZoneInfo, with_year: bool = False) -> str:
    loc = t.astimezone(zone)
    hour = loc.hour % 12 or 12
    text = "%s %s %d, %d:%02d %s" % (loc.strftime("%a"), loc.strftime("%b"), loc.day, hour, loc.minute,
                                     "AM" if loc.hour < 12 else "PM")
    return text + (" %d" % loc.year if with_year else "")


def span_text(minutes: float) -> str:
    if minutes < 1:
        return "under a minute"
    if minutes < 90:
        return "%d minute%s" % (round(minutes), "" if round(minutes) == 1 else "s")
    if minutes < 48 * 60:
        return "%d hours" % round(minutes / 60)
    return "%d days" % round(minutes / 1440)


def times_text(n: int) -> str:
    return {1: "called once", 2: "called twice"}.get(n, "called %d times" % n)


def _own_numbers(records, cols) -> set[str]:
    """With From and To but no direction, the shop's own line is the number on one side of most calls."""
    seen = Counter()
    for _, cells in records:
        for side in ("from", "to"):
            kind, key, _ = normalize_number(cell(cells, cols[side]))
            if key:
                seen[key] += 1
    if not seen:
        return set()
    top, count = seen.most_common(1)[0]
    return {top} if count > len(records) / 2 else set()


def check_log(text: str, *, source: str = "call-log.csv", tz: str = "America/Chicago") -> dict:
    zone = ZoneInfo(tz)
    records = read_csv(text)
    try:
        at, cols = find_header(records, COLUMNS, lambda c: c["when"] is not None
                               and (c["direction"] is not None or c["result"] is not None)
                               and any(c[k] is not None for k in ("number", "from", "to")))
    except LookupError:
        raise ValueError("No call log columns found. The log needs the date and time of each call, the phone "
                         "number, and whether the call was incoming, outgoing or missed.") from None
    headers = records[at][1]
    body = records[at + 1:]
    combine_clock = cols["clock"] is not None and normalize_header(headers[cols["when"]]) in ("date", "calldate")
    minutes_column = cols["duration"] is not None and normalize_header(headers[cols["duration"]]) in (
        "minutes", "durationmin")
    own = _own_numbers(body, cols) if cols["direction"] is None and cols["from"] is not None \
        and cols["to"] is not None else set()

    calls: list[Call] = []
    unreadable: list[dict] = []
    withheld: list[int] = []
    inferred_count = 0
    for line, cells in body:
        def bad(reason):
            unreadable.append({"row": line, "reason": reason, "values": dict(zip(headers, cells))})

        raw_when = js_trim(cell(cells, cols["when"]) + (" " + cell(cells, cols["clock"]) if combine_clock else ""))
        raw_when = _WEEKDAY.sub("", raw_when, count=1) if _WEEKDAY.match(raw_when) else raw_when
        when = parse_timestamp(raw_when, tz) if ":" in raw_when else None
        if when is None:
            if not raw_when:
                bad("no date and time")
            elif ":" not in raw_when and parse_timestamp(raw_when, tz) is not None:
                bad("only a date, no time of day, so calls that day can't be put in order")
            else:
                bad("can't read the date and time")
            continue
        direction_word = normalize_header(cell(cells, cols["direction"]))
        result_word = normalize_header(cell(cells, cols["result"]))
        direction = "in" if direction_word in INCOMING else "out" if direction_word in OUTGOING else None
        if direction is None and own:
            frm = normalize_number(cell(cells, cols["from"]))[1]
            to = normalize_number(cell(cells, cols["to"]))[1]
            direction = "out" if frm in own else "in" if to in own else None
        answered = None
        voicemail = direction_word in VOICEMAIL or result_word in VOICEMAIL
        if direction_word in MISSED:
            direction, answered = "in", False
        if result_word in MISSED:
            answered = False
            direction = direction or "in"  # only an incoming call can be missed when nothing else says
        elif result_word in ANSWERED or result_word == "received":
            answered = True
        if direction is None:
            bad("can't tell if this call was incoming or outgoing")
            continue
        if cols["number"] is not None and js_trim(cell(cells, cols["number"])):
            raw_number = cell(cells, cols["number"])
        else:
            raw_number = cell(cells, cols["from" if direction == "in" else "to"])
        kind, number, display = normalize_number(raw_number)
        inferred = False
        if direction == "in" and answered is None:
            seconds = parse_seconds(cell(cells, cols["duration"]), minutes_column) if cols["duration"] is not None \
                else None
            if seconds is None:
                bad("can't tell whether this call was answered")
                continue
            answered, inferred = seconds > 0, True
            inferred_count += 1
        if kind == "withheld":
            if direction == "in" and answered is False:
                withheld.append(line)
            continue
        if number is None:
            bad("can't read the number (%s)" % display if display else "no phone number")
            continue
        if number in own:
            continue
        calls.append(Call(line, when, bool(_SECONDS.search(raw_when)), direction, answered, voicemail, inferred,
                          number, display))

    calls.sort(key=lambda c: (c.at, c.line))
    coverage = None
    if calls:
        first, last = calls[0].at, calls[-1].at
        same_year = first.astimezone(zone).year == last.astimezone(zone).year
        coverage = {"first": first.isoformat().replace("+00:00", "Z"), "last": last.isoformat().replace("+00:00", "Z"),
                    "days": (last - first).days + 1,
                    "text": "%s to %s (%s)" % (_day(first, zone, not same_year), _day(last, zone, True),
                                               ZONE_NAMES.get(tz, tz))}
    counts = {"rows": len(body), "calls": len(calls), "incoming": sum(c.direction == "in" for c in calls),
              "outgoing": sum(c.direction == "out" for c in calls),
              "missed": sum(c.direction == "in" and c.answered is False for c in calls) + len(withheld),
              "unreadable": len(unreadable), "withheld_missed": len(withheld), "status_from_duration": inferred_count}
    caveats = list(CAVEATS)
    if inferred_count:
        caveats.append("%d call%s had no answered or missed status, so a call of 0 seconds was counted as missed. "
                       "Those lines are marked \"from duration\"."
                       % (inferred_count, "" if inferred_count == 1 else "s"))
    if own:
        caveats.append("The log has no incoming/outgoing column; calls to %s were read as incoming and calls "
                       "from it as outgoing." % ", ".join(normalize_number(n)[2] for n in sorted(own)))
    if coverage and coverage["days"] < 7:
        caveats.append("The log covers only %d day%s." % (coverage["days"], "" if coverage["days"] == 1 else "s"))
    result = {"status": "ok", "source": source, "coverage": coverage, "counts": counts, "no_callback": [],
              "called_back": [], "check": [], "withheld": {"missed": len(withheld), "rows": withheld},
              "unreadable": unreadable, "caveats": caveats, "findings": [], "calls": calls}
    if not calls:
        result.update(status="empty", message="No readable calls in this log.")
        return result
    if counts["outgoing"] == 0:
        result.update(status="needs_outgoing_calls",
                      message="This log has no outgoing calls, so it can't show which missed calls were called "
                              "back. Please send the log with the calls you made too, for the same dates.")
        return result

    by_number: dict[str, list[Call]] = defaultdict(list)
    for c in calls:
        by_number[c.number].append(c)
    now_ref = calls[-1].at
    for number, items in by_number.items():
        missed = [c for c in items if c.direction == "in" and c.answered is False]
        if not missed:
            continue
        contacts = [c for c in items if c.direction == "out" or c.answered]
        latest = missed[-1]
        before = [c for c in contacts if _order(c, latest) < 0]
        after = [c for c in contacts if _order(c, latest) > 0]
        same = [c for c in contacts if _order(c, latest) == 0]
        last_contact = max(before, key=lambda c: (c.at, c.line)) if before else None
        since = [m for m in missed if last_contact is None or _order(m, last_contact) > 0]
        entry = {"number": number, "display": latest.display, "latest_missed": latest.at.isoformat().replace(
            "+00:00", "Z"), "latest_text": local_text(latest.at, zone), "times_called": len(since),
            "times_text": times_text(len(since)), "voicemail": any(m.voicemail for m in since),
            "from_duration": any(m.inferred for m in since), "rows": [m.line for m in since]}
        if after:
            back = min(after, key=lambda c: (c.at, c.line))
            minutes = (back.at - latest.at).total_seconds() / 60
            entry.update(returned_minutes=round(minutes, 1), returned_text="returned in " + span_text(minutes),
                         how="you called back" if back.direction == "out" else "they called again and got through",
                         returned_row=back.line)
            result["called_back"].append(entry)
        elif same:
            entry["reason"] = ("A call with this number at the same minute as the missed call: the log can't show "
                               "which came first. Check row %d." % same[0].line)
            result["check"].append(entry)
        else:
            result["no_callback"].append(entry)
    result["no_callback"].sort(key=lambda e: e["latest_missed"], reverse=True)
    result["no_callback"].sort(key=lambda e: e["times_called"], reverse=True)
    result["called_back"].sort(key=lambda e: e["latest_missed"], reverse=True)
    result["check"].sort(key=lambda e: e["latest_missed"], reverse=True)

    by_line = {c.line: c for c in calls}
    for e in result["no_callback"] + result["check"]:
        latest = datetime.fromisoformat(e["latest_missed"].replace("Z", "+00:00"))
        loc = latest.astimezone(zone)
        age_days = (now_ref - latest).total_seconds() / 86400
        cues = ["repeat_caller"] if e["times_called"] >= 2 else []
        cues += ["voicemail"] * e["voicemail"] + ["from_duration"] * e["from_duration"]
        cues += ["weekend"] if loc.weekday() >= 5 else []
        cues += ["after_hours"] if loc.hour < 7 or loc.hour >= 19 else []
        checking = "reason" in e
        result["findings"].append(Finding(
            offer="missed_calls", kind="check_order" if checking else "no_callback", subject=e["display"],
            title="%s: %s, last %s. %s" % (
                e["display"], e["times_text"], e["latest_text"],
                "Check the order of calls." if checking else "No call back in this log."),
            reasons=[e["reason"]] if checking else [
                "Missed call%s at %s." % ("s" if e["times_called"] > 1 else "",
                                          ", ".join(local_text(by_line[r].at, zone) for r in e["rows"])),
                "No later call to or from this number in the log."],
            evidence=[SourceRef(source, r) for r in e["rows"]], level=Level.OBSERVED,
            priority=e["times_called"] + max(0.0, 1 - min(age_days, 30) / 30), cues=tuple(cues),
            caveats=CAVEATS[:2], data={"number": e["number"], "times_called": e["times_called"],
                                       "latest_missed": e["latest_missed"]}))
    return result


def none_waiting(*, missed: int, check: int, withheld: int) -> str:
    """What a list with no missed callers to call back does show. It says every call was returned only when each
    missed call is known to have been."""
    if not missed:
        return "This log has no missed calls."
    if not check and not withheld:
        return "Every missed call in this log was followed by a call to or from the same number."
    unsure = ["%d number%s to check, where the log can't show which call came first" % (
        check, "" if check == 1 else "s")] if check else []
    unsure += ["%d missed call%s from a hidden number, which can't be called back" % (
        withheld, "" if withheld == 1 else "s")] if withheld else []
    return "No other missed caller is waiting for a call back in this log. Still open: %s." % "; ".join(unsure)


def _day(t: datetime, zone: ZoneInfo, with_year: bool) -> str:
    loc = t.astimezone(zone)
    return "%s %s %d%s" % (loc.strftime("%a"), loc.strftime("%b"), loc.day, ", %d" % loc.year if with_year else "")
