"""Cases where a careful reader found the software saying or keeping more than it should: reruns, crashes, odd files.

Each test names what went wrong. The clock and the examples are the ones test_engine.py uses."""
from __future__ import annotations

import csv
import io
import json
import os
import random
import re
import sqlite3
import time
from datetime import timedelta
from pathlib import Path

import pytest
from test_engine import CLIENT, FILES, NOW, by_title, go, proposals

from revenue_os import cli, engine, web
from revenue_os.approvals import ApprovalError, ApprovalQueue
from revenue_os.daily import today
from revenue_os.engine import (RunError, Workspace, approve, contact_columns, mark_executed, purge, record_outcome, run,
                               set_terms)
from revenue_os.evidence import parse_timestamp
from revenue_os.intake import look
from revenue_os.offers import lead_review as lr
from revenue_os.offers import receivables
from revenue_os.offers.missed_calls import check_log
from revenue_os.outcomes import OutcomeError
from revenue_os.progress import progress
from revenue_os.rhns.search import StepBudget, best_first
from revenue_os.rhns.store import workspace_secret
from revenue_os.standards import ActionClass, check_claims, check_outreach

DAY, HOUR = timedelta(days=1), timedelta(hours=1)


@pytest.fixture
def ws(tmp_path):
    with Workspace(tmp_path / "home") as w:
        yield w


def table(path, *rows) -> Path:
    with open(path, "w", encoding="utf-8", newline="") as f:
        csv.writer(f).writerows(rows)
    return path


def approved(ws, report, kind="delivery", at=NOW):
    [p] = [p for p in proposals(ws, report["engagement"], kind) if p["status"] == "pending"]
    return approve(ws, p["id"], by="founder", sha256=p["payload_sha256"], at=at)


def whats(ws, now):
    return [i["what"] for i in today(ws, now=now)["items"]]


# ---- approvals --------------------------------------------------------------------------------------

def test_an_approval_runs_out_with_its_files_and_a_send_can_still_be_reported(ws):
    p = approved(ws, go(ws, "receivables"))
    assert whats(ws, NOW + 5 * DAY) == ["Send the Get-Paid chase list to %s" % CLIENT]
    seen = whats(ws, NOW + 6 * DAY)
    assert "Did you send the Get-Paid chase list to %s?" % CLIENT in seen
    assert not any(w.startswith("Send ") for w in seen)
    assert ws.queue.get(p["id"])["status"] == "expired"
    done = mark_executed(ws, p["id"], by="founder", at=NOW + 6 * DAY)
    assert done["status"] == "executed"
    assert ws.queue.audit.entries(p["id"])[-1]["detail"]["reported"] == "after the approval ran out"


def test_a_proposal_nobody_approved_cannot_be_reported_as_sent(ws):
    [p] = proposals(ws, go(ws, "receivables")["engagement"])
    with pytest.raises(ApprovalError):
        mark_executed(ws, p["id"], by="founder", at=NOW)
    purge(ws, NOW + 8 * DAY)
    with pytest.raises(ApprovalError, match="without being approved"):
        mark_executed(ws, p["id"], by="founder", at=NOW + 8 * DAY)


def test_an_approved_message_runs_out_too(ws):
    queue = ws.queue
    ids = [queue.propose(engagement="E1", title="Write", action=ActionClass.EXTERNAL_WRITE, payload={"n": n}, at=NOW)
           for n in range(2)]
    for p in ids:
        queue.approve(p["id"], by="founder", sha256=p["payload_sha256"], at=NOW)
    late = queue.executed(ids[0]["id"], by="founder", at=NOW + 8 * DAY)   # no sweep has run since
    assert late["status"] == "executed"
    assert [e["event"] for e in queue.audit.entries(late["id"])] == ["proposed", "approved", "expired", "executed"]
    assert queue.expire(NOW + 8 * DAY) == 1 and queue.get(ids[1]["id"])["status"] == "expired"


def test_two_commands_at_once_cannot_both_decide(ws):
    [p] = proposals(ws, go(ws, "receivables")["engagement"])
    queue, read = ws.queue, ws.queue.get(p["id"])
    queue.reject(p["id"], by="founder", at=NOW)
    with pytest.raises(ApprovalError, match="another command"):  # it read "pending" before the other one wrote
        queue._set(read, "approved", NOW, "founder", "approved", {})
    assert queue.get(p["id"])["status"] == "rejected"
    assert [e["event"] for e in queue.audit.entries(p["id"])] == ["proposed", "rejected"]


def test_a_rerun_that_changes_the_files_ends_the_approval_of_the_old_ones(ws):
    old = approved(ws, go(ws, "lead_review"))
    go(ws, "lead_review", stale_after_days=30)
    assert ws.queue.get(old["id"])["status"] == "expired"
    [new] = [p for p in ws.queue.list("pending")]
    assert new["payload"]["files"] != old["payload"]["files"]


# ---- what a run stores ------------------------------------------------------------------------------

def test_a_run_that_fails_leaves_no_client_file_without_a_deletion_date(ws, monkeypatch):
    monkeypatch.setattr(engine.shutil, "copyfile", lambda a, b: (Path(b).write_bytes(b"client rows"), 1 / 0))
    with pytest.raises(ZeroDivisionError):
        go(ws, "receivables")
    copies = [f for f in (ws.home / "engagements").rglob("*") if f.is_file()]
    assert copies
    purge(ws, NOW + 6 * DAY)
    assert not any(f.exists() for f in copies)


def test_a_run_that_fails_later_saves_nothing_it_decided(ws, monkeypatch):
    monkeypatch.setattr(engine.Episodes, "record", lambda *a: 1 / 0)
    with pytest.raises(ZeroDivisionError):
        go(ws, "receivables")
    assert ws.queue.list() == [] and ws.queue.audit.entries() == []
    assert ws.db.execute("SELECT COUNT(*) FROM decisions").fetchone() == (0,)


def test_running_a_file_again_never_keeps_it_longer(ws):
    go(ws, "receivables")
    later = run(ws, offer="lien_notices", path=FILES["receivables"], client=CLIENT, now=NOW + 5 * DAY)
    assert ws.ledger.engagement(later["engagement"])["purge_after"] == "2027-01-13T15:00:00Z"
    assert len(purge(ws, NOW + 6 * DAY)["engagements_purged"]) == 2
    with pytest.raises(RunError, match="came in on 2027-01-07 and is past retention"):
        go(ws, "receivables", now=NOW + 6 * DAY)
    # Another client's copy of the same file is another receipt.
    assert go(ws, "receivables", now=NOW + 6 * DAY, client="Sample Plumbing Co")


def test_a_deleted_engagement_is_not_rebuilt_by_an_old_clock(ws):
    r = go(ws, "receivables")
    purge(ws, NOW + 6 * DAY)
    with pytest.raises(RunError, match="past retention"):
        go(ws, "receivables", now=NOW)
    assert not Path(r["folder"]).exists()


def test_a_rerun_forgets_what_it_no_longer_finds(ws, tmp_path):
    f = table(tmp_path / "leads.csv", ["Name", "Owner", "Status", "Created At", "Next Step"],
              ["Lead One", "Kim", "Open", "2027-01-02T15:00:00Z", "Call"], ["Lead Two", "", "Open", "", "Call"])
    first = run(ws, offer="lead_review", path=f, client=CLIENT, now=NOW, options={"stale_after_days": 3})
    assert len(first["decisions"]) == 2
    again = run(ws, offer="lead_review", path=f, client=CLIENT, now=NOW, options={"stale_after_days": 10})
    assert again["engagement"] == first["engagement"] and len(again["decisions"]) == 1
    assert ws.db.execute("SELECT finding_key FROM decisions").fetchall() == [(again["decisions"][0]["key"],)]
    assert ws.db.execute("SELECT COUNT(*) FROM kg_facts WHERE kind = 'finding'").fetchone() == (1,)


def test_a_rerun_keeps_a_finding_with_an_outcome(ws, tmp_path):
    f = table(tmp_path / "leads.csv", ["Name", "Owner", "Status", "Created At"],
              ["Lead One", "Kim", "Open", "2027-01-02T15:00:00Z"])
    r = run(ws, offer="lead_review", path=f, client=CLIENT, now=NOW, options={"stale_after_days": 3})
    key = r["decisions"][0]["key"]
    record_outcome(ws, engagement=r["engagement"], finding_key=key, outcome="booked", by="founder", evidence="note",
                   at=NOW)
    run(ws, offer="lead_review", path=f, client=CLIENT, now=NOW, options={"stale_after_days": 10})
    assert ws.db.execute("SELECT finding_key FROM decisions").fetchall() == [(key,)]


@pytest.mark.skipif(os.name != "posix", reason="needs file permissions")
def test_an_open_folder_used_as_the_workspace_keeps_client_rows_private(tmp_path):
    home = tmp_path / "shared"
    home.mkdir(mode=0o755)
    os.chmod(home, 0o755)
    before = os.umask(0o022)
    try:
        with Workspace(home) as ws:
            go(ws, "receivables")
            today(ws, now=NOW)
        for name in ("revenue_os.db", "secret.key", "engagements", "queue.html", "today.html"):
            assert (home / name).stat().st_mode & 0o077 == 0, name
        os.chmod(home / "engagements", 0o755)  # as an older version left it
        with Workspace(home):
            assert (home / "engagements").stat().st_mode & 0o077 == 0
    finally:
        os.umask(before)


@pytest.mark.skipif(os.name != "posix", reason="needs file permissions")
def test_every_file_a_command_writes_is_for_its_owner_only(tmp_path, capsys):
    before = os.umask(0o022)
    try:
        assert cli.main(["--home", str(tmp_path / "home"), "run", "receivables", str(FILES["receivables"]), "--client",
                         CLIENT, "--now", "2027-01-07T15:00:00Z"]) == 0
    finally:
        os.umask(before)
    files = [f for f in (tmp_path / "home").rglob("*") if f.is_file()]
    assert len(files) > 6 and [f.name for f in files if f.stat().st_mode & 0o077] == []


def test_a_missing_key_is_never_replaced_once_there_are_records(tmp_path):
    with Workspace(tmp_path / "home"):
        pass
    (tmp_path / "home" / "secret.key").unlink()
    with pytest.raises(ValueError, match="missing.*backup"):
        Workspace(tmp_path / "home")
    assert not (tmp_path / "home" / "secret.key").exists()


def test_two_commands_starting_together_share_one_key(tmp_path, monkeypatch):
    winner, real = "ab" * 32, os.open

    def beaten(path, flags, *mode):
        """Another command creates the key between our look and our own attempt."""
        Path(path).write_text(winner + "\n", encoding="utf-8")
        return real(path, flags, *mode)
    monkeypatch.setattr(os, "open", beaten)
    assert workspace_secret(tmp_path) == bytes.fromhex(winner)


# ---- outcomes ---------------------------------------------------------------------------------------

def test_one_receipt_is_never_counted_twice(ws):
    r = go(ws, "receivables")
    key = r["decisions"][0]["key"]
    say = dict(engagement=r["engagement"], finding_key=key, by="founder", evidence="payment record", amount=1200,
               at=NOW)
    record_outcome(ws, outcome="paid", **say)
    with pytest.raises(OutcomeError, match="count it twice"):
        record_outcome(ws, outcome="recovered", **say)
    assert ws.ledger.memorandum(r["engagement"])["figures"]["revenue"] == 1200


@pytest.mark.parametrize("bad", [float("nan"), float("inf")])
def test_an_amount_is_a_number(ws, bad):
    r = go(ws, "receivables")
    with pytest.raises(OutcomeError):
        record_outcome(ws, engagement=r["engagement"], finding_key=r["decisions"][0]["key"], outcome="paid",
                       by="founder", evidence="payment record", amount=bad, at=NOW)
    for term in ("fee", "direct_cost", "margin"):
        with pytest.raises(OutcomeError):
            set_terms(ws, r["engagement"], by="founder", margin_evidence="books", **{term: bad})
    with pytest.raises(OutcomeError):
        set_terms(ws, r["engagement"], by="founder", fee=-1.0)
    assert ws.ledger.outcomes() == [] and ws.ledger.engagement(r["engagement"])["fee"] is None


def test_an_outcome_is_saved_whole_or_not_at_all(ws, monkeypatch):
    r = go(ws, "receivables")
    say = dict(engagement=r["engagement"], finding_key=r["decisions"][0]["key"], outcome="paid", by="founder",
               evidence="payment record", amount=10, at=NOW)
    with monkeypatch.context() as m:
        m.setattr(ws.graph, "assert_fact", lambda *a: 1 / 0)
        with pytest.raises(ZeroDivisionError):
            record_outcome(ws, **say)
    assert ws.ledger.outcomes() == [] and ws.db.execute("SELECT COUNT(*) FROM trained").fetchone() == (0,)
    assert record_outcome(ws, **say)["trained"]


def test_a_send_and_its_delivery_date_are_saved_together(ws, monkeypatch):
    p = approved(ws, go(ws, "receivables"))
    monkeypatch.setattr(ws.ledger, "delivered", lambda *a: 1 / 0)
    with pytest.raises(ZeroDivisionError):
        mark_executed(ws, p["id"], by="founder", at=NOW)
    assert ws.queue.get(p["id"])["status"] == "approved"


def test_terms_and_their_audit_entry_are_saved_together(ws, monkeypatch):
    r = go(ws, "receivables")
    monkeypatch.setattr(ws.queue.audit, "append", lambda *a: 1 / 0)
    with pytest.raises(ZeroDivisionError):
        set_terms(ws, r["engagement"], by="founder", fee=19.0)
    assert ws.ledger.engagement(r["engagement"])["fee"] is None


def test_what_happened_to_one_invoice_says_nothing_about_the_customers_others(ws, tmp_path):
    head = ["Customer", "Invoice", "Due Date", "Balance"]
    r = run(ws, offer="receivables", client=CLIENT, now=NOW, path=table(
        tmp_path / "a.csv", head, ["Example Builders", "1001", "2026-12-01", "500"]))
    record_outcome(ws, engagement=r["engagement"], finding_key=r["decisions"][0]["key"], outcome="already_handled",
                   by="founder", evidence="client call", at=NOW)
    later = run(ws, offer="receivables", client=CLIENT, now=NOW + DAY, path=table(
        tmp_path / "b.csv", head, ["Example Builders", "1001", "2026-12-01", "500"],
        ["Example Builders", "1002", "2026-12-01", "700"]))
    assert by_title(later, "1001")["decision"] == "WATCH" and by_title(later, "1002")["decision"] == "RECOVER_NOW"


def test_two_leads_with_no_name_are_not_one_person(ws, tmp_path):
    head = ["Name", "Phone", "Owner", "Status"]
    r = run(ws, offer="lead_review", client=CLIENT, now=NOW, path=table(tmp_path / "a.csv", head, ["", "", "", "Open"]))
    record_outcome(ws, engagement=r["engagement"], finding_key=r["decisions"][0]["key"], outcome="spam", by="founder",
                   evidence="client call", at=NOW)
    later = run(ws, offer="lead_review", client=CLIENT, now=NOW + DAY, path=table(
        tmp_path / "b.csv", head, ["", "", "", "New"]))
    assert [d["decision"] for d in later["decisions"]] == ["RECOVER_NOW"]


# ---- today ------------------------------------------------------------------------------------------

def test_running_a_file_again_does_not_move_the_promised_turnaround(ws):
    go(ws, "missed_calls")
    go(ws, "missed_calls", now=NOW + 20 * HOUR)
    [item] = [i for i in today(ws, now=NOW + 21 * HOUR)["items"] if i["what"].startswith("Read")]
    assert item["due"] == "2027-01-08T15:00:00Z"


def test_a_lien_date_left_out_of_a_newer_file_keeps_its_reminder(ws, tmp_path):
    def deliver(name, at, *jobs, month="2026-10"):
        f = table(tmp_path / name, ["Customer", "Job", "Work Month", "Num", "Open Balance"],
                  *[["Example GC", job, month, n, "1000"] for n, job in enumerate(jobs)])
        r = run(ws, offer="lien_notices", client=CLIENT, now=at, path=f, options={"scope_confirmed": True})
        mark_executed(ws, approved(ws, r, at=at)["id"], by="founder", at=at)

    deliver("a.csv", NOW, "Clinic", "Warehouse")
    deliver("b.csv", NOW + HOUR, "Warehouse")
    for when in (NOW + 2 * HOUR, NOW + 7 * DAY):   # from the report, then from memory
        items = [i for i in today(ws, now=when)["items"] if "lien notice to mail" in i["what"]]
        assert sorted("newer file doesn't list this job" in i["why"] for i in items) == [False, True]
        assert all("has 1 job with" in i["what"] for i in items)
    deliver("c.csv", NOW + 7 * DAY, "Warehouse", month="2026-11")   # corrected, so its date is a month later
    [item] = [i for i in today(ws, now=NOW + 7 * DAY + HOUR)["items"] if "lien notice to mail" in i["what"]]
    assert "newer file doesn't list this job" in item["why"] and "has 1 job with" in item["what"]


# ---- commands it prints -----------------------------------------------------------------------------

def test_a_printed_command_opens_the_same_workspace(tmp_path, capsys, monkeypatch):
    monkeypatch.setattr(cli, "now_utc", lambda: NOW)
    home, at = str(tmp_path / "my home"), ["--now", "2027-01-07T15:00:00Z"]
    run_it = ["run", "receivables", str(FILES["receivables"]), "--client", CLIENT, *at]
    assert cli.main(["--home", home, *run_it]) == 0
    assert "revenue-os --home '%s' queue show <id>" % home in capsys.readouterr().out
    assert cli.main(["--home", home, "today", *at]) == 0
    shown = capsys.readouterr().out
    assert "revenue-os --home '%s' queue show" % home in shown and "revenue-os queue" not in shown
    assert "revenue-os queue" not in (Path(home) / "today.html").read_text(encoding="utf-8")
    eid = Path(next((Path(home) / "engagements").iterdir())).name
    assert cli.main(["--home", home, "outcome", eid, "nothing", "paid", "--by", "founder", "--evidence", "x"]) == 2
    assert "revenue-os --home '%s' findings" % home in capsys.readouterr().err
    monkeypatch.setenv("REVENUE_OS_HOME", home)   # now it is the default, so nothing needs naming
    assert cli.main(["today", *at]) == 0
    assert "revenue-os queue show" in capsys.readouterr().out


def test_a_name_with_a_space_survives_being_pasted(tmp_path, capsys, monkeypatch):
    monkeypatch.setattr(cli, "now_utc", lambda: NOW)
    home = ["--home", str(tmp_path / "home")]
    cli.main(home + ["--json", "run", "receivables", str(FILES["receivables"]), "--client", CLIENT, "--now",
                     "2027-01-07T15:00:00Z"])
    [p] = json.loads(capsys.readouterr().out)["proposals"]
    assert cli.main(home + ["queue", "approve", p["id"], "--by", "Jane Doe", "--sha256", p["payload_sha256"]]) == 0
    assert "--by 'Jane Doe'" in capsys.readouterr().out


def test_the_command_intake_prints_runs_what_it_showed(ws, tmp_path):
    rows = [["Lead %d" % n, "2026-12-%02d" % (n % 28 + 1), "Open", ""] for n in range(51)]
    f = table(tmp_path / "leads.csv", ["Name", "Created", "Status", "Owner"], *rows)
    options = {"select": "most_recent", "stale_after_days": 3.0, "backup": "the office", "scope_confirmed": True}
    [item] = look(ws, path=f, client=CLIENT, now=NOW, tz="America/New_York", options=options)["fits"]
    assert item["command"].endswith("--most-recent --stale-after-days 3.0 --backup 'the office' --tz America/New_York "
                                    "--now 2027-01-07T15:00:00Z")


def test_a_list_with_only_mobile_numbers_is_a_lead_list(ws, tmp_path):
    f = table(tmp_path / "leads.csv", ["Mobile", "Status", "Owner"], ["(512) 555-0142", "Open", ""])
    assert [i["offer"] for i in look(ws, path=f, client=CLIENT, now=NOW)["fits"]] == ["lead_review"]
    assert contact_columns(["Cell", "cell_number", "Cancelled At", "E-mail"]) == (["Cell", "cell_number"], ["E-mail"])


def test_every_label_in_the_web_view_is_about_its_own_box():
    for box in (web.field("Your name", "by"), web.choice("What happened", "outcome", [("", "Choose")]),
                web.tick("Confirmed", "ok")):
        assert re.fullmatch(r"<label[^>]*>.*<(input|select) .*</label>", box) and " id=" not in box


# ---- reading files ----------------------------------------------------------------------------------

def test_a_narrow_space_before_pm_is_read():
    want = parse_timestamp("1/6/2027, 3:05:00 PM", "America/Chicago")
    assert want and parse_timestamp("1/6/2027, 3:05:00\u202fPM", "America/Chicago") == want
    assert parse_timestamp("Jan\u00a06,\u202f2027 3:05\u202fPM", "America/Chicago") == want


def review(*rows, **options):
    text = io.StringIO()
    csv.writer(text).writerows(rows)
    return lr.review(lr.parse_csv(text.getvalue()), now=NOW, **options)


def test_the_most_recent_need_dates_to_be_told():
    names = [["Lead %d" % n, "Open"] for n in range(51)]
    with pytest.raises(lr.ScopeError, match="only 0 have a created date"):
        review(["Name", "Status"], *names, select="most_recent")
    dated = [[*r, "2027-01-0%d" % (n % 6 + 1)] for n, r in enumerate(names)]
    dated[0][2] = "2028-01-01"   # not a real created date yet, so never one of the most recent
    got = review(["Name", "Status", "Created"], *dated, select="most_recent")
    assert len(got["records"]) == 50 and "Lead 0" not in {m["name"] for m in got["records"]}


def test_a_blank_or_unfamiliar_status_is_unknown_not_closed():
    got = review(["Name", "Status", "Owner"], ["A", "", ""], ["B", "Nurture", ""], ["C", "Closed Won", ""],
                 ["D", "Open", ""])
    assert {m["name"]: m["status"] for m in got["records"]} == {
        "A": "unknown", "B": "unknown", "C": "not open", "D": "open"}
    assert sorted(f.subject for f in got["findings"]) == ["A", "B", "D"]
    assert got["count"]["status_unknown"] == 2 and any("2 records have a status" in c for c in got["caveats"])


def test_a_first_response_time_is_a_contact_time():
    head = ["Name", "Status", "Created At", "Last Contacted", "First Response At"]
    [m] = review(head, ["A", "Open", "2027-01-06T14:00:00Z", "", "2027-01-06T14:10:00Z"])["records"]
    assert m["contact"] == "recorded" and m["flags"] == [] and m["first_response_minutes"] == 10


def test_a_response_in_the_future_is_checked_not_measured():
    got = review(["Name", "Status", "Created At", "First Response At"],
                 ["A", "Open", "2027-01-07T14:00:00Z", "2027-01-07T16:00:00Z"], response_target_minutes=15)
    [m] = got["records"]
    assert m["first_response_minutes"] is None and got["count"]["first_response"]["measured"] == 0
    assert "date_unreadable" in m["flags"] and "slow_first_response" not in m["flags"]


def test_invoices_with_no_job_named_are_reported_not_called_past_the_window(ws, tmp_path):
    f = table(tmp_path / "aging.csv", ["Customer", "Job", "Work Month", "Open Balance"],
              ["Example GC", "", "2026-10", "1000"])
    r = run(ws, offer="lien_notices", path=f, client=CLIENT, now=NOW, options={"scope_confirmed": True})
    [p] = proposals(ws, r["engagement"])
    text = (Path(r["folder"]) / "out" / "lien-dates.md").read_text(encoding="utf-8")
    page = (Path(r["folder"]) / "out" / "lien-dates.html").read_text(encoding="utf-8")
    assert "inside the notice window" not in text
    for place in (text, page.replace("&#x27;", "'")):
        assert "No date worked out for 1 invoice ($1,000.00): the file doesn't name the job. Row 2." in place
    assert "1 with no job or contractor named" in p["payload"]["summary"] and "1 invoice has no date yet" in \
        p["payload"]["message"]


def test_every_call_was_returned_is_said_only_when_the_log_shows_it(ws, tmp_path):
    head = ["Date Time", "Direction", "Number", "Result"]
    same = [["1/6/2027 9:00 AM", "Incoming", "(512) 555-0142", "Missed"],
            ["1/6/2027 9:00 AM", "Outgoing", "(512) 555-0142", "Answered"]]
    hidden = [["1/6/2027 9:30 AM", "Incoming", "Anonymous", "Missed"]]
    back = [["1/6/2027 8:00 AM", "Incoming", "(512) 555-0143", "Missed"],
            ["1/6/2027 8:30 AM", "Outgoing", "(512) 555-0143", "Answered"]]
    for n, (rows, returned) in enumerate(((back, True), (back + same, False), (back + hidden, False))):
        r = run(ws, offer="missed_calls", path=table(tmp_path / ("%d.csv" % n), head, *rows), client=CLIENT, now=NOW)
        [p] = proposals(ws, r["engagement"], "delivery")
        out = Path(r["folder"]) / "out"
        said = [p["payload"]["message"], (out / "missed-calls.md").read_text(encoding="utf-8")]
        assert [("Every missed call" in s) for s in said] == [returned, returned]
        assert [("Still open: 1" in s) for s in said] == [not returned, not returned]


def test_a_clients_own_heading_cannot_become_a_formula(ws, tmp_path):
    f = table(tmp_path / "leads.csv", ["Name", "Owner", "Status", "=1+1"], ["Lead One", "", "Open", "\t=2+2"])
    r = run(ws, offer="lead_review", path=f, client=CLIENT, now=NOW)
    [sheet] = (Path(r["folder"]) / "out").glob("*.csv")
    rows = list(csv.reader(io.StringIO(sheet.read_text(encoding="utf-8"))))
    assert rows[0][-1] == "'=1+1" and rows[1][-1].startswith("'")


# ---- what a newer file shows ------------------------------------------------------------------------

def test_retainage_given_as_a_percentage_is_read_the_same_way_twice(ws, tmp_path):
    head = ["Customer", "Invoice", "Due Date", "Amount", "Retainage Percent", "Retainage Release Date", "Notes"]
    row = ["Example Builders", "1001", "2026-11-01", "1000", "10%", "2026-12-01"]
    run(ws, offer="receivables", client=CLIENT, now=NOW, path=table(tmp_path / "a.csv", head, [*row, ""]))
    seen = progress(ws, client=CLIENT, now=NOW + DAY, path=table(tmp_path / "b.csv", head, [*row, "same"]))
    assert {i["state"] for i in seen["items"]} == {"open"} and len(seen["items"]) == 2
    assert sorted(re.search(r"\$[0-9.]+", i["note"]).group(0) for i in seen["items"]) == ["$100.00", "$900.00"]


def test_a_retainage_that_could_mean_two_things_is_not_counted():
    assert receivables.retainage_of("", "0.1", amount=1000, balance=1000) == (
        0.0, "Can't tell what retainage '0.1' means; none counted.")
    assert receivables.retainage_of("", "0.5%", amount=1000, balance=1000) == (5.0, "")
    assert receivables.retainage_of("50", "10%", amount=1000, balance=1000) == (50.0, "")
    assert receivables.retainage_of("", "10%", amount=None, balance=400) == (40.0, "")
    assert receivables.retainage_of("5000", "", amount=1000, balance=400) == (400, "")


@pytest.mark.parametrize("head,row,state", [
    (["Name", "Owner", "Next Step"], ["Lead One", "Kim", ""], "flagged"),                     # no status any more
    (["Name", "Owner", "Next Step", "Status"], ["Lead One", "Kim", "", "Nurture"], "flagged"),  # an unknown one
    (["Name", "Owner", "Next Step", "Status"], ["Lead One", "Kim", "Call Friday", "Open"], "fixed"),
    (["Name", "Owner", "Next Step", "Status"], ["Lead One", "Kim", "", "Closed"], "closed"),
])
def test_a_gap_is_filled_only_when_the_newer_list_fills_it(ws, tmp_path, head, row, state):
    run(ws, offer="lead_review", client=CLIENT, now=NOW, path=table(
        tmp_path / "a.csv", ["Name", "Owner", "Next Step", "Status"], ["Lead One", "Kim", "", "Open"]))
    [item] = progress(ws, client=CLIENT, now=NOW + DAY, path=table(tmp_path / "b.csv", head, row))["items"]
    assert item["state"] == state and ("next step now" in item["note"]) == (state == "fixed")


# ---- messages ---------------------------------------------------------------------------------------

@pytest.mark.parametrize("text", [
    "No upfront fee; we guarantee results.", "No upfront fee, we guarantee results.",
    "No upfront fee and we guarantee results.", "This is not a sales call. We guarantee results.",
    "Not cheap, but guaranteed.", "No contract \u2014 guaranteed results.",
    "We do not guarantee sales. Everything else is guaranteed.", "Not verified. Results verified by our team.",
    "It is not incremental. This revenue was generated by Garcar."])
def test_a_no_about_something_else_excuses_nothing(text):
    assert check_claims(text), text


@pytest.mark.parametrize("text", [
    "No guaranteed sales results.", "We don\u2019t guarantee results.", "Results are not something we can guarantee.",
    "We can't promise jobs or guarantee\nresults.", "These figures are not verified.",
    "This is not, and we do not claim it is, a guarantee."])
def test_an_honest_caveat_still_passes(text):
    assert check_claims(text) == [], text


def test_a_later_earnings_figure_is_found():
    text = "You will not make $500. You will make $5,000.\nReply STOP and I won't write again.\nGarcar Enterprise"
    assert "earnings" in {v.rule for v in check_outreach(text, purpose="prospecting", sender="Garcar Enterprise")}


# ---- size -------------------------------------------------------------------------------------------

class Node:
    def __init__(self, value, steps):
        self.value, self.left, self.started = value, steps, False

    @property
    def done(self):
        return self.left <= 0

    def step(self, budget):
        self.started, self.left = True, self.left - 1
        self.value *= 0.5 if self.left % 2 else 1
        budget.spend(1)
        return 1


def slow_best_first(nodes, budget, *, max_started, start_cost, priority, on_step):
    """The search as it is defined: look at every open node before each step."""
    started = 0
    while True:
        can_start = started < max_started and budget.remaining() >= start_cost
        options = [n for n in nodes if not n.done and (n.started or can_start)]
        if not options:
            return started
        node = max(options, key=priority)
        started += not node.started
        on_step(node, node.step(budget))


def test_the_search_takes_the_same_steps_as_looking_at_everything():
    for seed in range(200):
        rnd = random.Random(seed)
        make = [(rnd.choice((1, 2, 3, 5)), rnd.randint(0, 4)) for _ in range(rnd.randint(0, 12))]
        limits = dict(max_started=rnd.randint(1, 12), start_cost=1, priority=lambda n: n.value)
        steps = rnd.randint(1, 25)
        paths = []
        for search in (best_first, slow_best_first):
            nodes, path = [Node(*m) for m in make], []

            def step(node, _):
                path.append(nodes.index(node))
                for other in nodes[::3]:   # what one finding shows can lower the others while they wait
                    other.value *= 0.7
            search(nodes, StepBudget(steps), on_step=step, **limits)
            paths.append(path)
        assert paths[0] == paths[1], seed


def test_big_files_finish():
    begun = time.monotonic()
    stats = best_first([Node(n % 97, 3) for n in range(100_000)], StepBudget(20000), max_started=5000, start_cost=1,
                       priority=lambda n: n.value)
    assert stats["started"] == 5000 and stats["expansions"] == 15000
    rows = ["Date Time,Direction,Number,Result", "1/1/2027 9:00 AM,Outgoing,(512) 555-0143,Answered"]
    rows += ["1/%d/2027 %d:%02d AM,Incoming,(512) 555-0142,Missed" % (n % 6 + 1, n % 11 + 1, n % 60)
             for n in range(20_000)]
    [entry] = check_log("\n".join(rows))["no_callback"]
    assert entry["times_called"] == 20_000
    assert time.monotonic() - begun < 20   # reading every row for every row took minutes


def test_the_queue_works_on_a_plain_connection():
    queue = ApprovalQueue(sqlite3.connect(":memory:"))
    assert queue.list() == [] and queue.audit.verify()[0]
