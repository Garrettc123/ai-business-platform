"""Evidence: where every fact came from, and how strong it is.

    No fact without a source. No source without a timestamp. No inference presented as fact.

Evidence levels follow the Revenue Proof OS standard:
    ESTIMATED   calculated from disclosed inputs and assumptions
    OBSERVED    read directly from a source-system record (a row of the customer's export)
    TRACEABLE   a source record linked to a workflow or an approved action
    RECONCILED  checked against source records (an outcome matched to a payment)
    VERIFIED    reconciled and reviewed by the required people
"""
from __future__ import annotations

import math
import re
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from enum import Enum
from zoneinfo import ZoneInfo


class Level(Enum):
    ESTIMATED = 0
    OBSERVED = 1
    TRACEABLE = 2
    RECONCILED = 3
    VERIFIED = 4

    @property
    def label(self) -> str:
        return self.name.lower()

    @classmethod
    def parse(cls, value: str) -> "Level":
        try:
            return cls[str(value).strip().upper()]
        except KeyError:
            raise ValueError("evidence level must be one of: %s" % ", ".join(m.label for m in cls)) from None


@dataclass(frozen=True)
class SourceRef:
    file: str
    line: int | None = None

    def __str__(self) -> str:
        return self.file if self.line is None else "%s#L%d" % (self.file, self.line)


# JavaScript's String.prototype.trim and \s: whitespace and line terminators as ECMAScript defines them.
JS_WS = ("\t\n\v\f\r \u00a0\u1680\u2000\u2001\u2002\u2003\u2004\u2005\u2006\u2007\u2008\u2009"
         "\u200a\u2028\u2029\u202f\u205f\u3000\ufeff")
JS_WS_CLASS = re.escape(JS_WS)


_SPACES = re.compile("[%s]+" % JS_WS_CLASS)


def js_trim(value) -> str:
    return str(value).strip(JS_WS)


def js_round(x: float) -> float:
    """Math.round: the nearest integer, halves toward +infinity, as a float like JavaScript's Number."""
    if not math.isfinite(x):
        return x
    r = math.floor(x)
    return float(r + 1 if x - r >= 0.5 else r)


_JS_DECIMAL = re.compile(r"[+-]?(?:Infinity|(?:[0-9]+\.?[0-9]*|\.[0-9]+)(?:[eE][+-]?[0-9]+)?)", re.ASCII)
_JS_RADIX = re.compile(r"0([xXoObB])([0-9a-fA-F]+)", re.ASCII)


def js_number(value) -> float:
    """JavaScript's Number(value) for what a form field or CSV cell can hold; NaN where it gives NaN."""
    if isinstance(value, (bool, int, float)):
        return float(value)
    t = js_trim("" if value is None else str(value))
    if not t:
        return 0.0
    if _JS_DECIMAL.fullmatch(t):
        return float(t.replace("Infinity", "inf"))
    m = _JS_RADIX.fullmatch(t)
    if m:
        try:
            return float(int(m[2], {"x": 16, "o": 8, "b": 2}[m[1].lower()]))
        except ValueError:
            return math.nan
        except OverflowError:
            return math.inf
    return math.nan


def utf16_len(text: str) -> int:
    return len(text.encode("utf-16-le")) // 2


MONTHS = {m: i for i, m in enumerate(
    ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"], start=1)}
_MONTH_WORDS = {"january", "february", "march", "april", "may", "june", "july", "august", "september", "october",
                "november", "december", "sept"} | set(MONTHS)
_WEEKDAYS = {"mon", "tue", "tues", "wed", "thu", "thur", "thurs", "fri", "sat", "sun", "monday", "tuesday",
             "wednesday", "thursday", "friday", "saturday", "sunday"}
# US zone abbreviations that phone systems print, as minutes east of UTC.
ZONE_ABBREVIATIONS = {"z": 0, "ut": 0, "utc": 0, "gmt": 0, "est": -300, "edt": -240, "cst": -360, "cdt": -300,
                      "mst": -420, "mdt": -360, "pst": -480, "pdt": -420}

_TIME = (r"([0-9]{1,2}):([0-9]{2})(?::([0-9]{2})(?:\.([0-9]+))?)?(?:\s*([ap])\.?m\.?)?"
         r"(?:\s*(?:(z|utc|ut|gmt|[ecmp][sd]t)|(?:gmt|utc)?([+-])([0-9]{2})(?::?([0-9]{2}))?))?(?:\s*\([^()]*\))?")
_DAY = r"(?:([a-z]{3,9})\.?,?\s+)?"
_ISO_DATE = re.compile(r"([0-9]{4})-([0-9]{2})-([0-9]{2})", re.ASCII)
_FORMS = (
    ("ymd", re.compile(r"([0-9]{4})([-/])([0-9]{1,2})\2([0-9]{1,2})(?:(?:T|\s+)" + _TIME + ")?", re.ASCII | re.I)),
    ("mdy", re.compile(r"([0-9]{1,2})([-/])([0-9]{1,2})\2([0-9]{4}|[0-9]{2})(?:,?\s+" + _TIME + ")?", re.ASCII | re.I)),
    ("wordy_mdy", re.compile(_DAY + r"([a-z]{3,9})\.?\s+([0-9]{1,2})(?:st|nd|rd|th)?,?\s+([0-9]{4})"
                             r"(?:,?\s+(?:at\s+)?" + _TIME + ")?", re.ASCII | re.I)),
    ("wordy_dmy", re.compile(_DAY + r"([0-9]{1,2})[\s-]+([a-z]{3,9})\.?[\s-]+([0-9]{4}|[0-9]{2})"
                             r"(?:,?\s+" + _TIME + ")?", re.ASCII | re.I)),
)


def _year(text: str) -> int:
    y = int(text)
    return y + (2000 if y < 50 else 1900) if len(text) == 2 else y


def _month(word: str) -> int | None:
    w = word.lower()
    return MONTHS[w[:3]] if w in _MONTH_WORDS else None


def parse_timestamp(value, tz: str = "UTC") -> datetime | None:
    """Read the timestamp formats that phone systems, CRMs and spreadsheets export; None otherwise.

    Matches how browsers read the same text (V8's Date.parse) wherever both read it: an ISO date
    with nothing around it ("2026-12-01") is midnight UTC, a value with a zone or offset is that
    instant, and every other value is local time in `tz`. Returns an aware datetime in UTC.
    A value that is not a real date, or names only a month or year, or a local time skipped by a
    daylight-saving change, returns None: it is reported as unreadable, never guessed."""
    raw = "" if value is None else str(value)
    m = _ISO_DATE.fullmatch(raw)
    if m:
        try:
            return datetime(int(m[1]), int(m[2]), int(m[3]), tzinfo=timezone.utc)
        except ValueError:
            return None
    t = _SPACES.sub(" ", js_trim(raw))  # some exports put a narrow no-break space before AM or PM
    for form, pattern in _FORMS:
        m = pattern.fullmatch(t)
        if not m:
            continue
        g = m.groups()
        if form == "ymd":
            y, mo, d, rest = int(g[0]), int(g[2]), int(g[3]), g[4:]
        elif form == "mdy":
            mo, d, y, rest = int(g[0]), int(g[2]), _year(g[3]), g[4:]
        elif form == "wordy_mdy":
            mo, d, y, rest = _month(g[1]), int(g[2]), int(g[3]), g[4:]
        else:
            d, mo, y, rest = int(g[1]), _month(g[2]), _year(g[3]), g[4:]
        if form.startswith("wordy") and (mo is None or (g[0] and g[0].lower() not in _WEEKDAYS)):
            return None
        return _assemble(y, mo, d, rest, ZoneInfo(tz))
    return None


def _assemble(y, mo, d, rest, zone) -> datetime | None:
    hh, mi, ss, frac, ampm, abbr, sign, oh, om = rest
    try:
        day = datetime(y, mo, d)
    except ValueError:
        return None
    if hh is None:
        return _local(day, zone)
    h, minute, second = int(hh), int(mi), int(ss or 0)
    if ampm:
        if h > 12:
            return None
        h = h % 12 + (12 if ampm.lower() == "p" else 0)
    micro = int((frac or "0")[:6].ljust(6, "0"))
    if h == 24 and minute == second == micro == 0 and not ampm:
        day, h = day + timedelta(days=1), 0
    if h > 23 or minute > 59 or second > 59:
        return None
    naive = day.replace(hour=h, minute=minute, second=second, microsecond=micro)
    if abbr:
        offset = ZONE_ABBREVIATIONS[abbr.lower()]
    elif sign:
        if int(oh) > 23 or int(om or 0) > 59:
            return None
        offset = (1 if sign == "+" else -1) * (int(oh) * 60 + int(om or 0))
    else:
        return _local(naive, zone)
    return naive.replace(tzinfo=timezone(timedelta(minutes=offset))).astimezone(timezone.utc)


def _local(naive: datetime, zone: ZoneInfo) -> datetime | None:
    """Local wall time to UTC. A time skipped by a daylight-saving change does not exist: None.
    A time that occurs twice when clocks go back is read as the first one, as browsers do."""
    aware = naive.replace(tzinfo=zone)
    back = aware.astimezone(timezone.utc).astimezone(zone).replace(tzinfo=None)
    if back != naive:
        return None
    return aware.astimezone(timezone.utc)


def epoch_ms(t: datetime) -> int:
    """Milliseconds since 1970 like JavaScript's Date: whole milliseconds, rounded down."""
    return (t - _EPOCH) // timedelta(milliseconds=1)


_EPOCH = datetime(1970, 1, 1, tzinfo=timezone.utc)
