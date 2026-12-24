"""The daily list: what each stage of an engagement asks of the founder, in what order, and what the
page may hold. Every run uses a fresh workspace and a fixed clock (January 7, 2027, 9:00 in Texas)."""
from __future__ import annotations

import json
from datetime import timedelta

import pytest
from test_engine import CLIENT, NOW, go, proposals

from revenue_os import cli
from revenue_os.daily import today, today_text
from revenue_os.engine import RunError, Workspace, check_message, mark_executed, record_outcome

HOUR, DAY = timedelta(hours=1), timedelta(days=1)


@pytest.fixture
def ws(tmp_path):
    with Workspace(tmp_path / "home") as w:
        w.set_setting("payment_link_missed_calls", "https://pay.example.com/abc")
        yield w


def deliver(ws, report, at):
    [p] = proposals(ws, report["engagement"], "delivery")
    ws.queue.approve(p["id"], by="founder", sha256=p["payload_sha256"], at=at)
    mark_executed(ws, p["id"], by="founder", at=at)


def whats(result, band=None):
    return [i["what"] for i in result["items"] if band is None or i["band"] == band]


def test_an_empty_workspace_has_nothing_waiting(ws):
    r = today(ws, now=NOW)
    assert r["items"] == [] and today_text(r).startswith("January 7, 2027: nothing is waiting for you.")
    assert "Prospecting messages checked today: 0 of 20." in today_text(r)


def test_an_engagement_from_draft_to_payment(ws):
    r = go(ws, "missed_calls")
    eid = r["engagement"]
    [delivery], [payment] = proposals(ws, eid, "delivery"), proposals(ws, eid, "payment_request")
    [read] = today(ws, now=NOW + HOUR)["items"]
    assert read["what"] == "Read and approve the Missed-call list for %s" % CLIENT
    assert read["due"] == "2027-01-08T15:00:00Z", "the page promises the list within 24 hours"
    assert "1 finding needs your decision first" in read["why"]
    assert read["do"] == ["revenue-os queue show " + delivery["id"]]
    # Past the promise it moves to the top band. The payment request stays hidden until the list is delivered.
    [late] = today(ws, now=NOW + 25 * HOUR)["items"]
    assert late["band"] == "now"

    ws.queue.approve(delivery["id"], by="founder", sha256=delivery["payload_sha256"], at=NOW + 2 * HOUR)
    [send] = today(ws, now=NOW + 3 * HOUR)["items"]
    assert send["what"] == "Send the Missed-call list to %s" % CLIENT
    assert "revenue-os queue executed %s --by YOUR_NAME" % delivery["id"] in send["do"]

    mark_executed(ws, delivery["id"], by="founder", at=NOW + 4 * HOUR)
    [ask] = today(ws, now=NOW + 5 * HOUR)["items"]
    assert ask["what"] == "Ask %s for the $97" % CLIENT and ask["do"] == ["revenue-os queue show " + payment["id"]]
    ws.queue.approve(payment["id"], by="founder", sha256=payment["payload_sha256"], at=NOW + 6 * HOUR)
    assert whats(today(ws, now=NOW + 7 * HOUR)) == ["Send %s the $97 payment request" % CLIENT]
    mark_executed(ws, payment["id"], by="founder", at=NOW + 8 * HOUR)
    assert today(ws, now=NOW + 9 * HOUR)["items"] == []


def test_a_rejected_payment_request_is_not_asked_again(ws):
    r = go(ws, "missed_calls")
    deliver(ws, r, NOW)
    [payment] = proposals(ws, r["engagement"], "payment_request")
    ws.queue.reject(payment["id"], by="founder", at=NOW, note="not useful")
    assert today(ws, now=NOW + HOUR)["items"] == []


def test_a_missing_payment_link_is_shown_while_the_file_can_still_be_run(ws):
    ws.set_setting("payment_link_missed_calls", None)
    r = go(ws, "missed_calls")
    [blocked] = [i for i in today(ws, now=NOW + HOUR)["items"] if i["what"].startswith("Clear what blocks the $97")]
    assert blocked["why"] == "No payment link is set."
    deliver(ws, r, NOW + 2 * HOUR)
    late = today(ws, now=NOW + 8 * DAY)
    assert "%s was never asked for the $97" % CLIENT in whats(late)
    assert not any("run the same file again" in " ".join(i["do"]) for i in late["items"]), "the file is deleted"


def test_a_list_that_was_never_sent_is_not_forgotten(ws):
    go(ws, "receivables")
    [item] = [i for i in today(ws, now=NOW + 8 * DAY)["items"] if i["what"].startswith("Never sent")]
    assert item["what"] == "Never sent to %s: the Get-Paid chase list" % CLIENT and item["band"] == "now"
    assert today(ws, now=NOW + 15 * DAY)["items"] == [], "after two weeks it leaves the list"


def test_opening_the_list_deletes_files_past_retention(ws):
    r = go(ws, "missed_calls")
    folder = ws.home / "engagements" / r["engagement"]
    assert folder.exists()
    seen = today(ws, now=NOW + 7 * DAY + HOUR)
    assert not folder.exists()
    [copies] = [i for i in seen["items"] if i["what"].startswith("Delete your other copies")]
    assert copies["band"] == "now" and r["engagement"] in copies["why"]


def test_a_lien_date_is_the_deadline_of_an_undelivered_engagement(ws):
    go(ws, "lien_notices", scope_confirmed=True, now=NOW + 5 * DAY)   # January 12; two jobs mail by January 15
    [item] = today(ws, now=NOW + 5 * DAY + HOUR)["items"]
    assert item["band"] == "this week" and item["due"] == "2027-01-16T05:59:00Z", "the end of January 15 in Texas"
    [late] = today(ws, now=NOW + 9 * DAY)["items"]
    assert late["band"] == "now" and late["due"] == item["due"], "a passed date never makes the job less urgent"


def test_a_delivered_lien_notice_stays_until_its_date(ws):
    r = go(ws, "lien_notices", scope_confirmed=True)
    deliver(ws, r, NOW + DAY)

    def notices(at):
        return [i for i in today(ws, now=at)["items"] if "lien notice to mail" in i["what"]]
    # Two jobs must be mailed by January 15; the March 15 one is not due yet.
    [notice] = notices(NOW + 2 * DAY)
    assert notice["what"] == "%s has 2 jobs with a lien notice to mail by January 15, 2027" % CLIENT
    assert notice["band"] == "this week"
    [last_day] = notices(NOW + 8 * DAY)   # the files are deleted by now; memory still holds the date
    assert last_day["band"] == "today" and "2 jobs" in last_day["what"]
    assert notices(NOW + 9 * DAY) == []


def test_an_unconfirmed_lien_scope_says_what_unblocks_it(ws):
    go(ws, "lien_notices")
    [item] = today(ws, now=NOW + HOUR)["items"]
    assert item["what"].startswith("Unblock the Texas lien notice dates") and "--scope-confirmed" in item["why"]


def test_a_week_after_delivery_it_asks_what_happened(ws):
    r = go(ws, "receivables")
    deliver(ws, r, NOW)
    assert today(ws, now=NOW + 6 * DAY)["items"] == []
    asks = [i for i in today(ws, now=NOW + 9 * DAY)["items"] if i["what"].startswith("Ask ")]
    assert [a["band"] for a in asks] == ["when you can"] and "7 findings" in asks[0]["why"]
    for d in r["decisions"]:
        record_outcome(ws, engagement=r["engagement"], finding_key=d["key"], outcome="paid", amount=d["amount"],
                       by="founder", evidence="payment record", at=NOW + 9 * DAY)
    assert today(ws, now=NOW + 10 * DAY + HOUR)["items"] == []


def test_a_replaced_proposal_never_hides_the_current_one(ws):
    # Both runs share one timestamp, so only the status tells the replaced proposal from the current one.
    for n in range(8):
        go(ws, "lien_notices", client="Client %d" % n)
        go(ws, "lien_notices", client="Client %d" % n, scope_confirmed=True)
    assert all(w.startswith("Read and approve") for w in whats(today(ws, now=NOW + HOUR)))


def test_a_corrected_rerun_after_delivery_is_waiting_again(ws):
    r = go(ws, "lead_review")
    deliver(ws, r, NOW)
    assert today(ws, now=NOW + HOUR)["items"] == []
    go(ws, "lead_review", now=NOW + 2 * HOUR, stale_after_days=5)   # the team changed its limit
    assert whats(today(ws, now=NOW + 3 * HOUR)) == ["Read and approve the Lead Follow-Up Review for %s" % CLIENT]
    # Left unapproved it expires, but the client did get a review, so it is not "never sent".
    assert not any(w.startswith("Never sent") for w in whats(today(ws, now=NOW + 8 * DAY)))


def test_the_same_file_run_again_is_one_item(ws):
    go(ws, "receivables")
    go(ws, "receivables", now=NOW + DAY)
    assert len(today(ws, now=NOW + DAY + HOUR)["items"]) == 1


def test_most_urgent_first_and_a_broken_audit_log_above_everything(ws):
    go(ws, "receivables", client="Sample Plumbing Co")
    go(ws, "missed_calls")
    go(ws, "lead_review", client="Example Realty")
    seen = today(ws, now=NOW + 30 * HOUR)
    assert [i["client"] for i in seen["items"]] == [CLIENT, "Example Realty", "Sample Plumbing Co"]
    assert [i["band"] for i in seen["items"]] == ["now", "this week", "this week"]
    ws.db.execute("UPDATE audit SET detail = '{}' WHERE seq = 1")
    broken = today(ws, now=NOW + 30 * HOUR)["items"][0]
    assert broken["what"] == "Stop approving: the audit log is broken at entry 1" and broken["band"] == "now"


def test_the_page_never_holds_a_clients_rows(ws):
    """today.html is outside the folders the purge deletes, so it holds clients, counts and commands only."""
    for offer in ("missed_calls", "lead_review", "lien_notices", "receivables"):
        go(ws, offer)
    seen = today(ws, now=NOW + HOUR)
    page = (ws.home / "today.html").read_text(encoding="utf-8")
    for text in (page, json.dumps(seen), today_text(seen)):
        assert CLIENT in text
        for row in ("555-01", "@example.com", "Avery Example", "Example Builders", "Elm St Retail", "1031", "$3,"):
            assert row not in text, row


def test_client_text_is_escaped_and_quoted(ws):
    r = go(ws, "receivables", client="<b>Bo's</b> $(date)")
    deliver(ws, r, NOW)
    seen = today(ws, now=NOW + 9 * DAY)
    assert "<b>Bo" not in (ws.home / "today.html").read_text(encoding="utf-8")
    [ask] = [i for i in seen["items"] if i["what"].startswith("Ask ")]
    assert ask["do"][0] == "revenue-os progress FILE --client '<b>Bo'\"'\"'s</b> $(date)'"


def test_prospecting_is_counted_for_the_local_day(ws):
    text = "Would a list of missed calls help? Reply no and I won't write again.\n\n" + ws.signature()
    assert check_message(ws, text, purpose="prospecting", at=NOW)["ok"]
    assert today(ws, now=NOW + HOUR)["prospecting_passed_today"] == 1
    assert today(ws, now=NOW + DAY)["prospecting_passed_today"] == 0


def test_the_command(tmp_path, capsys):
    home = str(tmp_path / "home")
    assert cli.main(["--home", home, "today", "--now", "2027-01-07T15:00:00Z"]) == 0
    assert "nothing is waiting for you" in capsys.readouterr().out
    assert cli.main(["--home", home, "today", "--tz", "Mars/Olympus"]) == 2
    with Workspace(home) as ws, pytest.raises(RunError):
        today(ws, tz="Mars/Olympus")
