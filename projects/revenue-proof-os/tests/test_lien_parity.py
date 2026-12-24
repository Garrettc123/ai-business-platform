"""The lien-notice port gives the same answers as the published browser tool.

tests/golden/lien_core.json was produced by running lien-notice-core.mjs (its sha256 is in the
file) under Node with TZ=UTC over hand-picked edge cases and seeded random inputs. Set
LIEN_GOLDEN to a larger vector file to run a bigger sweep.
"""
import json
import os
import re
from pathlib import Path

import pytest

from revenue_os.offers import lien_notices as L

GOLDEN = Path(os.environ.get("LIEN_GOLDEN") or Path(__file__).parent / "golden" / "lien_core.json")
REFERENCE_SHA256 = "196558a370008ab0cc0b399c0be0766f61027cd2a6cc510e31eda9dfff3f08e9"


@pytest.fixture(scope="module")
def golden():
    return json.loads(GOLDEN.read_text(encoding="utf-8"))


def snake(value):
    """The JavaScript module's camelCase keys, renamed the way the Python port names them."""
    if isinstance(value, dict):
        return {re.sub(r"[A-Z]", lambda m: "_" + m[0].lower(), k): snake(v) for k, v in value.items()}
    if isinstance(value, list):
        return [snake(v) for v in value]
    return value


def without_rows(value):
    """The port adds each invoice's source row number; the browser module does not track it."""
    if isinstance(value, dict):
        return {k: without_rows(v) for k, v in value.items() if k != "row"}
    if isinstance(value, list):
        return [without_rows(v) for v in value]
    return value


def outcome(fn, *args):
    try:
        return {"ok": fn(*args)}
    except ValueError as e:
        return {"error": str(e)}


def check(cases, actual_of, expected_of):
    bad = []
    for case in cases:
        actual, expected = actual_of(case), expected_of(case)
        if actual != expected:
            bad.append((case, actual, expected))
    assert not bad, "%d of %d differ; first: %r" % (len(bad), len(cases), bad[:3])


def test_vectors_come_from_the_published_module(golden):
    assert golden["sha256"] == REFERENCE_SHA256
    assert golden["source"].endswith("/lien-notice-core.mjs")


def outside_real_dates(case):
    """Years before 1000 or past 9999: the browser module answers in the wrong century or with NaN."""
    month, ok = case["work_month"], case.get("ok")
    return (isinstance(month, str) and month[:1] == "0") or (
        isinstance(ok, str) and not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", ok))


def test_fifteenth_after(golden):
    cases = [c for c in golden["cases"]["fifteenth_after"] if not outside_real_dates(c)]
    check(cases, lambda c: outcome(L.fifteenth_after, c["work_month"], c["months"]),
          lambda c: {k: c[k] for k in ("ok", "error") if k in c})
    check([c for c in cases if c.get("mail_by")], lambda c: L.mail_by(c["ok"]), lambda c: c["mail_by"])
    rejected = [c for c in golden["cases"]["fifteenth_after"] if outside_real_dates(c)]
    assert rejected and all("error" in outcome(L.fifteenth_after, c["work_month"], c["months"]) for c in rejected)


def test_mail_by_every_day_of_two_years(golden):
    check(golden["cases"]["mail_by"], lambda c: L.mail_by(c["date"]), lambda c: c["mail_by"])


def test_deadline_for(golden):
    check(golden["cases"]["deadline_for"], lambda c: outcome(L.deadline_for, c["work_month"], c["today"]),
          lambda c: snake({k: c[k] for k in ("ok", "error") if k in c}))


def test_parse_money(golden):
    # The browser reads hundreds of digits as Infinity; the port calls such an amount unreadable.
    check(golden["cases"]["parse_money"], lambda c: L.parse_money(c["input"]),
          lambda c: None if c["out"] in ("Infinity", "-Infinity") else c["out"])
    assert any(c["out"] == "Infinity" for c in golden["cases"]["parse_money"])


def test_parse_month(golden):
    check(golden["cases"]["parse_month"], lambda c: L.parse_month(c["input"]), lambda c: c["out"])


def test_parse_csv(golden):
    check(golden["cases"]["parse_csv"], lambda c: outcome(L.parse_csv, c["input"]),
          lambda c: {k: c[k] for k in ("ok", "error") if k in c})


def test_read_aging_and_group_jobs(golden):
    cases = golden["cases"]["read_aging"]
    check(cases, lambda c: snake(without_rows(outcome(L.read_aging, c["input"]))), lambda c: snake(c["read"]))
    grouped = [(c, g) for c in cases for g in c.get("groups", [])]
    assert grouped
    check(grouped,
          lambda cg: without_rows(outcome(L.group_jobs, L.read_aging(cg[0]["input"])["invoices"], cg[1]["today"])),
          lambda cg: snake({k: cg[1][k] for k in ("ok", "error") if k in cg[1]}))


def test_rejects_years_the_browser_module_gets_wrong():
    for month in ("0050-03", "0999-11", "9999-10"):
        with pytest.raises(ValueError, match="Work month must look like 2026-09."):
            L.deadline_for(month, "2026-12-16")
    with pytest.raises(ValueError, match="today must be a date"):
        L.deadline_for("2026-09", "Dec 16")


def test_every_invoice_points_back_to_its_row():
    text = "Report\n\nDate,Customer,Amount\n2026-09-03,Acme GC:Site 1,100\nTotal,,100\n2026-10-03,Acme GC:Site 1,50\n"
    rows = [i["row"] for i in L.read_aging(text)["invoices"]]
    assert rows == [4, 6]
