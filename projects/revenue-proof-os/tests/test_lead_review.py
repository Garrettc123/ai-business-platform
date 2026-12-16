"""The $497 Lead Follow-Up Review and the free preview it is built on.

tests/golden/callback_core.json was produced by running the published callback-preview-core.mjs
under Node with TZ=UTC; tests/golden/date_parse.json records how V8 reads export timestamps in
two time zones. Set CALLBACK_GOLDEN to a larger vector file to run a bigger sweep.
"""
import json
import os
from datetime import datetime, timezone
from pathlib import Path

import pytest

from revenue_os.evidence import epoch_ms, parse_timestamp
from revenue_os.offers import lead_review as R

HERE = Path(__file__).parent / "golden"
GOLDEN = Path(os.environ.get("CALLBACK_GOLDEN") or HERE / "callback_core.json")
REFERENCE_SHA256 = "e0e6d296ed9cda438a6d6f89761508894adb8cb1c6010bb1553e9d6acbbbf185"
NOW = datetime(2026, 12, 16, 15, 0, tzinfo=timezone.utc)

# Values V8 reads by guessing; the port reports them as unreadable instead.
V8_GUESSES = {
    "Lead 2": "V8 reads any word followed by a number as a month of 2001",
    "2/30/2026": "V8 rolls an impossible day over into March",
    "2026-02-30": "V8 rolls an impossible day over into March",
    "2026-12": "a month is not a moment a lead arrived",
    "2026": "a year is not a moment a lead arrived",
}
SKIPPED_IN_CHICAGO = {"2026-03-08T02:30:00": "clocks skipped from 2:00 to 3:00 that night; V8 shifts it an hour"}


@pytest.fixture(scope="module")
def golden():
    return json.loads(GOLDEN.read_text(encoding="utf-8"))


def text_of(case):
    if "input" in case:
        return case["input"]
    r = case["recipe"]
    return r["head"] + r["repeat"] * r["times"] + r["tail"]


def outcome(fn, *args, **kw):
    try:
        return {"ok": fn(*args, **kw)}
    except ValueError as e:
        return {"error": str(e)}


def test_vectors_come_from_the_published_module(golden):
    assert golden["sha256"] == REFERENCE_SHA256
    assert golden["source"].endswith("/callback-preview-core.mjs")


def test_parse_csv_matches_the_browser(golden):
    bad = []
    for case in golden["cases"]["parse_csv"]:
        got = outcome(R.parse_csv, text_of(case))
        if "ok" in got:
            got["ok"] = {"headers": got["ok"]["headers"], "rows": got["ok"]["rows"]}
            if "recipe" in case:
                rows = got["ok"]["rows"]
                got["ok"] = {"headers": got["ok"]["headers"], "rows_count": len(rows), "first_row": rows[0]}
        expected = {k: case[k] for k in ("ok", "error") if k in case}
        if got != expected:
            bad.append((case.get("input", "<long>")[:80], got, expected))
    assert not bad, "%d differ; first: %r" % (len(bad), bad[:3])


def test_analyze_matches_the_browser_given_the_same_dates(golden):
    v8 = golden["date_parse_used"]
    bad = []
    for case in golden["cases"]["analyze"]:
        parsed = R.parse_csv(case["input"])
        got = outcome(R.analyze_csv, parsed, now_ms=case["now"], age_hours=case["age_hours"], parse=v8.get)
        expected = {k: case[k] for k in ("ok", "error") if k in case}
        if "ok" in expected:
            e = expected["ok"]
            expected["ok"] = {
                "total_rows": e["totalRows"],
                "columns_detected": {"owner": e["columnsDetected"]["owner"],
                                     "next_action": e["columnsDetected"]["nextAction"],
                                     "created": e["columnsDetected"]["created"],
                                     "status": e["columnsDetected"]["status"],
                                     "contact_timestamp": e["columnsDetected"]["contactTimestamp"]},
                "unassigned": e["unassigned"], "missing_next_action": e["missingNextAction"],
                "missing_contact_timestamp": e["missingContactTimestamp"], "aged_open": e["agedOpen"],
                "unparseable_dates": e["unparseableDates"], "age_threshold_hours": e["ageThresholdHours"],
                "response_time_measured": False, "missed_calls_proven": False}
        if got != expected:
            bad.append((case["input"][:120], got, expected))
    assert not bad, "%d differ; first: %r" % (len(bad), bad[:2])
    assert sum(1 for c in golden["cases"]["analyze"] if "ok" in c) > 100


@pytest.mark.parametrize("zone_key,tz", [("utc", "UTC"), ("america_chicago", "America/Chicago")])
def test_timestamps_read_like_a_browser_except_where_it_guesses(zone_key, tz):
    cases = json.loads((HERE / "date_parse.json").read_text(encoding="utf-8"))[zone_key]
    guesses = V8_GUESSES | (SKIPPED_IN_CHICAGO if tz == "America/Chicago" else {})
    for case in cases:
        t = parse_timestamp(case["input"], tz)
        got = None if t is None else epoch_ms(t)
        if case["input"] in guesses:
            assert got is None and case["ms"] is not None, case
        else:
            assert got == case["ms"], case


def leads(rows, header="Lead Name,Owner,Status,Created At,Next Action,First Contact At"):
    return R.parse_csv(header + "\n" + "\n".join(rows) + "\n")


def test_review_marks_only_what_the_list_shows():
    parsed = leads([
        "Pat Doe,Amy,New,2026-12-16T14:00:00Z,Call back,2026-12-16T14:03:00Z",
        "Sam Roe,,New,2026-12-10T09:00:00Z,,",
        "Lee Jo,Ben,Closed,2026-11-01T09:00:00Z,,2026-11-01T12:00:00Z",
        "Kim Ray,Ben,Open,yesterday,Send listings,",
    ])
    out = R.review(parsed, now=NOW, source="zillow.csv", tz="UTC", stale_after_days=3, response_target_minutes=5)
    by = {m["name"]: m for m in out["records"]}
    assert by["Sam Roe"]["flags"] == ["no_owner", "no_next_step", "sat_too_long", "contact_unknown"]
    assert by["Sam Roe"]["priority"] == "check first" and out["records"][0]["name"] == "Sam Roe"
    assert by["Pat Doe"]["flags"] == [] and by["Pat Doe"]["first_response_minutes"] == 3.0
    assert by["Lee Jo"]["flags"] == ["slow_first_response"] and by["Lee Jo"]["status"] == "not open"
    assert by["Kim Ray"]["flags"] == ["date_unreadable", "contact_unknown"]
    assert by["Sam Roe"]["row"] == 3 and out["findings"][0].evidence[0].line == 3
    assert str(out["findings"][0].evidence[0]) == "zillow.csv#L3"
    count = out["count"]
    assert (count["with_owner"], count["without_owner"], count["open"], count["not_open"]) == (3, 1, 3, 1)
    assert count["first_response"] == {"measured": 2, "median_minutes": 91.5, "slowest_minutes": 180.0}
    assert count["dates_covered"] == ["2026-11-01", "2026-12-16"]
    text = json.dumps(out["records"]) + json.dumps(out["caveats"])
    assert "nobody called" not in text.lower() and "never called" not in text.lower()
    assert "cannot tell from this list" in text.lower()


def test_no_age_or_speed_flags_without_the_teams_own_numbers():
    parsed = leads(["Sam Roe,Amy,New,2026-10-01T09:00:00Z,Call,2026-10-03T09:00:00Z"])
    out = R.review(parsed, now=NOW, tz="UTC")
    rec = out["records"][0]
    assert rec["flags"] == [] and rec["age_hours"] > 24 * 70 and rec["first_response_minutes"] == 2880.0
    assert any("No age limit was given" in c for c in out["caveats"])


def test_a_list_without_contact_times_says_so_once_not_per_record():
    parsed = R.parse_csv("Name,Owner,Status\nA,Amy,New\nB,Ben,New\n")
    out = R.review(parsed, now=NOW, tz="UTC")
    assert all(m["flags"] == [] and m["contact"] == "cannot tell from this list" for m in out["records"])
    assert any("cannot show whether anyone responded" in c for c in out["caveats"])
    assert out["count"]["contact_unknown"] == 2


def test_scope_is_fifty_records_unless_a_person_chooses():
    rows = ["Lead %d,Amy,New,2026-12-%02dT09:00:00Z,Call," % (i, 1 + i % 15) for i in range(60)]
    with pytest.raises(R.ScopeError, match="60 records; the review covers 50"):
        R.review(leads(rows), now=NOW, tz="UTC")
    out = R.review(leads(rows), now=NOW, tz="UTC", select="most_recent")
    assert out["count"]["records_reviewed"] == 50 and "most recent" in out["count"]["selection"]
    oldest_kept = min(datetime.fromisoformat(m["created"].replace("Z", "+00:00")) for m in out["records"])
    assert oldest_kept.day >= 3


def test_team_numbers_are_checked():
    with pytest.raises(ValueError):
        R.review(leads(["A,Amy,New,2026-12-01,,"]), now=NOW, stale_after_days=0)
    with pytest.raises(ValueError):
        R.review(leads(["A,Amy,New,2026-12-01,,"]), now=NOW, response_target_minutes=-5)


def test_rules_leave_the_teams_decisions_blank():
    text = R.follow_up_rules(team="Test Team")
    assert text.count("________") == 5 and "Test Team" in text
    filled = R.follow_up_rules(team="Test Team", assign_within_minutes=5, response_target_minutes=15,
                               backup="the team lead", stale_after_days=2, review_cadence="every weekday morning")
    assert "________" not in filled and "15 minutes" in filled and "older than 2 days" in filled


def test_lines_point_at_the_physical_file_lines():
    parsed = R.parse_csv('a,b\r\n\r\n1,"two\nlines"\n3,4\n')
    assert parsed["lines"] == [3, 5] and parsed["header_line"] == 1
