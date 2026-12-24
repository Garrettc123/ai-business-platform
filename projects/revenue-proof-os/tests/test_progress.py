"""Progress: a newer file says only what it shows, and an outcome is recorded only as a person read it."""
from __future__ import annotations

from datetime import timedelta

import pytest
from test_engine import CLIENT, EXAMPLES, FILES, NOW, by_title, go

from revenue_os import cli
from revenue_os.engine import RunError, Workspace, purge, record_outcome
from revenue_os.progress import progress, record

LATER = NOW + timedelta(days=13)
HEAD = "Customer,Job,Invoice #,Due Date,Amount,Amount Paid,Open Balance,Status,Retainage,Type\n"
INVOICES = (EXAMPLES / "receivables" / "open-invoices-later.csv").read_text(encoding="utf-8")


@pytest.fixture
def ws(tmp_path):
    with Workspace(tmp_path / "home") as w:
        yield w


def write(tmp_path, text, name="newer.csv"):
    f = tmp_path / name
    f.write_text(text, encoding="utf-8")
    return f


def states(seen, report):
    titles = {d["key"]: d["title"] for d in report["decisions"]}
    return {titles[i["finding"]].split(":")[0].split(" from ")[0]: i["state"] for i in seen["items"]}


def test_each_invoice_says_only_what_the_newer_list_shows(ws, tmp_path):
    r = go(ws, "receivables")
    seen = progress(ws, path=write(tmp_path, INVOICES), client=CLIENT.upper(), now=LATER)
    assert states(seen, r) == {
        "Chase Invoice 1031": "paid", "Chase Invoice 1044": "lower", "Chase Invoice 1029": "cleared",
        "Chase Invoice 1017": "open", "Chase retainage on invoice 1017": "open", "Chase Invoice 1050": "written_off",
        "Chase Invoice 1053": "not_listed"}
    notes = " ".join(i["note"] for i in seen["items"])
    assert "$1,780.00 now, down from $3,780.00" in notes and "$2,070.00 still owed, 109 days late" in notes
    # Only what the client's own list states becomes a suggestion; nothing owed is not proof of payment.
    assert [(s["outcome"], s["amount"]) for s in seen["suggested"]] == [("paid", 2862.0), ("written_off", None)]
    assert seen["paid_amount"] == 2862.0 and ws.ledger.outcomes() == []


def test_outcomes_are_recorded_only_as_read_and_only_once(ws, tmp_path):
    r = go(ws, "receivables")
    f = write(tmp_path, INVOICES)
    seen = progress(ws, path=f, client=CLIENT, now=LATER)
    with pytest.raises(RunError):
        record(ws, seen, sha256="0" * 64, by="founder", at=LATER)
    assert ws.ledger.outcomes() == []
    assert len(record(ws, seen, sha256=seen["suggested_sha256"], by="founder", at=LATER)) == 2
    paid = next(o for o in ws.ledger.outcomes(r["engagement"]) if o["outcome"] == "paid")
    assert paid["amount"] == 2862.0 and paid["level"] == "observed" and paid["recorded_by"] == "founder"
    assert "row 2: status Paid" in paid["evidence"] and "Example" not in paid["evidence"]
    again = progress(ws, path=f, client=CLIENT, now=LATER)
    assert again["counts"]["recorded"] == 2 and again["suggested"] == []
    with pytest.raises(RunError, match="states no outcome"):
        record(ws, again, sha256=again["suggested_sha256"], by="founder")
    assert ws.ledger.memorandum(r["engagement"])["figures"]["revenue"] == 2862.0
    assert ws.queue.audit.verify()[0]


def test_it_works_after_the_raw_files_are_deleted_and_keeps_no_copy(ws, tmp_path):
    go(ws, "receivables")
    purge(ws, LATER)
    seen = progress(ws, path=write(tmp_path, INVOICES, "january-list.csv"), client=CLIENT, now=LATER)
    assert seen["counts"]["paid"] == 1 and {i["title"] for i in seen["items"]} == {"(purged)"}
    assert not list(ws.home.rglob("*january-list*"))
    assert b"Example Builders" not in (ws.home / "revenue_os.db").read_bytes()


@pytest.mark.parametrize("row,state", [
    ('Example Builders,Elm St Retail,1031,,"3,180.00",,"3,180.00",Paid,,Invoice', "check"),
    ('Example Builders,Elm St Retail,1031,,"3,180.00",,,Paid,,Invoice', "paid"),
    ('Example Builders,Elm St Retail,1031,,"3,180.00",,0.00,Void,,Invoice', "void"),
    ('Example Builders,Elm St Retail,1031,,"3,180.00","3,180.00",,,,Invoice', "cleared"),
    ('Example Builders,Elm St Retail,1031,,"3,180.00",,"3,180.00",,318.00,Invoice', "open"),
    ('Example Builders,Elm St Retail,1031,,,,n/a,,,Invoice', "check"),
    ('Someone Else,Elm St Retail,1031,,"3,180.00",,0.00,Paid,,Invoice', "not_listed"),
])
def test_invoice_rows(ws, tmp_path, row, state):
    r = go(ws, "receivables")
    seen = progress(ws, path=write(tmp_path, HEAD + row + "\n"), client=CLIENT, now=LATER)
    assert states(seen, r)["Chase Invoice 1031"] == state


@pytest.mark.parametrize("figures,says", [   # amount, amount paid, open balance; 2,862.00 was owed
    (',,', "doesn't say how much"),
    ('"3,180.00",,n/a', "balance can't be read"),
    ('"3,180.00",see note,0.00', "amount paid can't be read"),
    ('"3,180.00","1,000.00",0.00', "$1,000.00 paid, less than the $2,862.00 owed"),
    ('"2,000.00",,0.00', "$2,000.00, less than the $2,862.00 owed"),
    (',,0.00', None), ('"2,862.00",,', None), (',"2,862.00",', None), ('"3,180.00","3,180.00",n/a', None),
])
def test_paid_states_an_amount_only_when_the_row_shows_one(ws, tmp_path, figures, says):
    go(ws, "receivables")
    row = "Example Builders,Elm St Retail,1031,,%s,Paid,,Invoice\n" % figures
    seen = progress(ws, path=write(tmp_path, HEAD + row), client=CLIENT, now=LATER)
    item = next(i for i in seen["items"] if i["row"] == 2)
    if says:
        assert item["state"] == "check" and says in item["note"] and "Marked Paid" in item["note"]
        assert seen["suggested"] == [] and seen["paid_amount"] == 0
    else:
        assert [(s["outcome"], s["amount"]) for s in seen["suggested"]] == [("paid", 2862.0)]


@pytest.mark.parametrize("figures,retainage,paid", [   # invoice 1017 had 2,070.00 to chase and 230.00 held back
    ('"2,300.00",,0.00', "230.00", 2300.0), ('"2,300.00","2,300.00",', "", 2300.0),
    (',"2,070.00",', "", 0),                 # covers the balance or the retainage, not both
    ('"2,300.00",,', "230.00", 2070.0),      # nothing says the retainage was released
])
def test_an_invoice_and_its_retainage_share_what_the_row_shows(ws, tmp_path, figures, retainage, paid):
    go(ws, "receivables")
    row = "Sample General Contractors,Warehouse 9,1017,,%s,Paid,%s,Invoice\n" % (figures, retainage)
    assert progress(ws, path=write(tmp_path, HEAD + row), client=CLIENT, now=LATER)["paid_amount"] == paid


def test_an_invoice_on_two_rows_is_left_to_a_person(ws, tmp_path):
    r = go(ws, "receivables")
    row = 'Example Builders,Elm St Retail,1031,,"3,180.00",,0.00,Paid,,Invoice\n'
    seen = progress(ws, path=write(tmp_path, HEAD + row + row), client=CLIENT, now=LATER)
    assert states(seen, r)["Chase Invoice 1031"] == "check" and seen["suggested"] == []


def test_an_invoice_recorded_from_an_older_list_is_not_counted_twice(ws, tmp_path):
    first = go(ws, "receivables")
    record_outcome(ws, engagement=first["engagement"], finding_key=by_title(first, "Invoice 1031 ")["key"],
                   outcome="paid", amount=2862.0, by="founder", evidence="payment record", at=NOW)
    second = go(ws, "receivables", now=NOW + timedelta(days=1))
    seen = progress(ws, path=write(tmp_path, INVOICES), client=CLIENT, now=LATER)
    item = next(i for i in seen["items"] if i["finding"] == by_title(second, "Invoice 1031 ")["key"])
    assert item["engagement"] == second["engagement"] and item["state"] == "check"
    assert first["engagement"] in item["note"] and seen["paid_amount"] == 0


def test_a_newer_call_log(ws, tmp_path):
    r = go(ws, "missed_calls")
    head = "Phone Number,Date,Time,Result,Direction\n"
    log = head + ("(817) 555-0142,1/8/2027,9:10 AM,Accepted,Outgoing\n"
                  "(817) 555-0177,1/9/2027,9:10 AM,Accepted,Incoming\n"
                  "(469) 555-0134,1/9/2027,9:20 AM,Missed,Incoming\n"
                  "(682) 555-0119,1/7/2027,8:00 AM,Accepted,Outgoing\n")   # an hour before the list was made
    seen = progress(ws, path=write(tmp_path, log), client=CLIENT, now=LATER)
    assert seen["offer"] == "missed_calls" and seen["suggested"] == [], "a call back is not a booked job"
    got = {next(d["subject"] for d in r["decisions"] if d["key"] == i["finding"]): i["state"] for i in seen["items"]}
    assert got == {"(817) 555-0142": "called_back", "(817) 555-0177": "reached", "(469) 555-0134": "called_again",
                   "(940) 555-0123": "quiet", "(682) 555-0119": "quiet"}
    old = head + "(817) 555-0142,1/6/2027,9:10 AM,Accepted,Outgoing\n"
    with pytest.raises(RunError, match="ends before the list was made"):
        progress(ws, path=write(tmp_path, old, "old.csv"), client=CLIENT, now=LATER)
    # Without outgoing calls a log can't show call backs, so nothing is said about them.
    with pytest.raises(RunError, match="no outgoing calls"):
        progress(ws, path=write(tmp_path, head + "(817) 555-0142,1/8/2027,9:10 AM,Missed,Incoming\n", "in.csv"),
                 client=CLIENT, now=LATER)


def test_a_call_log_is_never_read_as_an_invoice_list(ws, tmp_path):
    go(ws, "receivables")
    go(ws, "missed_calls")
    log = "Number,Date,Time,Status,Direction\n(817) 555-0142,1/8/2027,9:10 AM,Completed,Outgoing\n"
    assert progress(ws, path=write(tmp_path, log), client=CLIENT, now=LATER)["offer"] == "missed_calls"


def test_a_newer_lead_list(ws, tmp_path):
    r = go(ws, "lead_review")
    first = by_title(r, "Avery Example")
    assert {"no_owner", "no_next_step"} <= set(first["cues"])
    text = FILES["lead_review"].read_text(encoding="utf-8")
    lines = text.splitlines()
    row = next(i for i, line in enumerate(lines) if line.startswith("Avery Example"))

    def state(new):
        newer = "\n".join(lines[:row] + [new] + lines[row + 1:]) + "\n"
        seen = progress(ws, path=write(tmp_path, newer), client=CLIENT, now=LATER)
        assert seen["suggested"] == []
        return next(i for i in seen["items"] if i["finding"] == first["key"])
    filled = "Avery Example,(817) 555-0110,avery@example.com,Zillow,New,Agent Riley,2027-01-06 21:12,Call,%s,%s"
    done = state(filled % ("2027-01-08 09:00", "2027-01-08 09:00"))
    assert done["state"] == "fixed" and "has an owner now" in done["note"]
    assert state(filled % ("", ""))["state"] == "partly"
    assert state((filled % ("", "")).replace(",New,", ",Closed,"))["state"] == "closed"
    assert state(lines[row] + " ")["state"] == "flagged"


def test_refusals(ws, tmp_path):
    with pytest.raises(RunError, match="No earlier"):
        progress(ws, path=FILES["receivables"], client=CLIENT, now=LATER)
    go(ws, "receivables")
    with pytest.raises(RunError, match="newer export"):
        progress(ws, path=FILES["receivables"], client=CLIENT, now=LATER)
    with pytest.raises(RunError, match="No earlier"):
        progress(ws, path=write(tmp_path, INVOICES), client="Sample Plumbing Co", now=LATER)
    with pytest.raises(RunError, match="Can't match this file"):
        progress(ws, path=write(tmp_path, "Dish,Price\nSoup,4\n"), client=CLIENT, now=LATER)


def test_the_command(ws, tmp_path, capsys):
    go(ws, "receivables")
    base = ["--home", str(ws.home), "progress", str(write(tmp_path, INVOICES)), "--client", CLIENT,
            "--now", "2027-01-20T15:00:00Z"]
    assert cli.main(base) == 0
    text = capsys.readouterr().out
    assert "The file states 2 outcomes: 1 paid, $2,862.00; 1 written off." in text
    sha = text.split("--record ")[1].split()[0]
    assert cli.main(base + ["--record", sha]) == 2, "a recording names the person"
    assert cli.main(["--home", str(ws.home), "--json"] + base[2:] + ["--record", sha, "--by", "founder"]) == 0
    capsys.readouterr()
    assert cli.main(base) == 0 and "states no outcome" in capsys.readouterr().out
    assert len(ws.ledger.outcomes()) == 2
