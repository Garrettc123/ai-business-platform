"""Payments: only an exact, unambiguous match counts, nothing is recorded unread, and no payer is kept."""
from __future__ import annotations

from datetime import timedelta

import pytest
from test_engine import CLIENT, NOW, go, proposals

from revenue_os import cli
from revenue_os.daily import today
from revenue_os.engine import RunError, Workspace, mark_executed, record_outcome
from revenue_os.forget import forget
from revenue_os.payments import payments, reconcile

DAY = timedelta(days=1)
HEAD = "id,Description,Created date (UTC),Amount,Amount Refunded,Currency,Status,Customer Email\n"


@pytest.fixture
def ws(tmp_path):
    with Workspace(tmp_path / "home") as w:
        w.set_setting("payment_link_missed_calls", "https://pay.example.com/abc")
        yield w


def export(tmp_path, *rows, head=HEAD, name="payments.csv"):
    f = tmp_path / name
    f.write_text(head + "".join(r + "\n" for r in rows), encoding="utf-8")
    return f


def pay(pid, amount, day="2027-01-09", refunded="0.00", currency="usd", status="Paid"):
    return "%s,Payment,%s 15:04,%s,%s,%s,%s,payer@example.com" % (pid, day, amount, refunded, currency, status)


def asked(ws, client=CLIENT, now=NOW):
    """A missed-call list delivered, and its $97 payment request sent."""
    r = go(ws, "missed_calls", client=client, now=now)
    for kind in ("delivery", "payment_request"):
        [p] = proposals(ws, r["engagement"], kind)
        ws.queue.approve(p["id"], by="founder", sha256=p["payload_sha256"], at=now)
        mark_executed(ws, p["id"], by="founder", at=now)
    return r["engagement"]


def paid(ws, amounts, client=CLIENT):
    r = go(ws, "receivables", client=client)
    keys = [d["key"] for d in r["decisions"]][:len(amounts)]
    for key, amount in zip(keys, amounts):
        record_outcome(ws, engagement=r["engagement"], finding_key=key, outcome="paid", amount=amount, by="founder",
                       evidence="client email 2027-01-12", at=NOW + 5 * DAY)
    return r["engagement"], keys


def look(ws, f, **more):
    return payments(ws, path=f, now=NOW + 6 * DAY, **more)


def test_our_fee_is_found_and_recorded(ws, tmp_path):
    eid = asked(ws)
    assert not [i for i in today(ws, now=NOW + 2 * DAY)["items"] if "paid the $97" in i["what"]]
    assert [i["do"] for i in today(ws, now=NOW + 4 * DAY)["items"] if "paid the $97" in i["what"]] == [
        ["revenue-os payments FILE"]]
    f = export(tmp_path, pay("ch_0001", "97.00"), pay("ch_0002", "29.00"))
    seen = look(ws, f)
    assert [(i["record"], i["state"], i["payment"]["id"]) for i in seen["items"]] == [(eid, "matched", "ch_0001")]
    assert ws.ledger.engagement(eid)["fee"] is None, "looking records nothing"
    with pytest.raises(RunError):
        reconcile(ws, seen, sha256="0" * 64, by="founder")
    with pytest.raises(RunError):
        reconcile(ws, seen, sha256=seen["matches_sha256"], by=" ")
    assert ws.ledger.engagement(eid)["fee"] is None
    reconcile(ws, seen, sha256=seen["matches_sha256"], by="founder", at=NOW + 6 * DAY)
    assert ws.ledger.engagement(eid)["fee"] == 97
    assert not [i for i in today(ws, now=NOW + 6 * DAY)["items"] if "paid the $97" in i["what"]]
    again = look(ws, f)
    assert again["items"] == [] and again["already_used"] == 1
    assert ws.queue.audit.verify()[0]


def test_a_clients_outcomes_become_reconciled(ws, tmp_path):
    eid, keys = paid(ws, [2862.0, 1640.0])
    seen = look(ws, export(tmp_path, pay("pi_A1b2", '"2,862.00"')), client=CLIENT.upper())
    assert {i["record"]: i["state"] for i in seen["items"]} == {keys[0]: "matched", keys[1]: "none"}
    reconcile(ws, seen, sha256=seen["matches_sha256"], by="founder", at=NOW + 6 * DAY)
    got = {o["finding_key"]: o for o in ws.ledger.outcomes(eid)}
    assert got[keys[0]]["level"] == "reconciled" and got[keys[1]]["level"] == "observed"
    assert got[keys[0]]["evidence"].startswith("client email 2027-01-12; payment pi_A1b2 in the provider's export")
    assert ws.ledger.memorandum(eid)["weakest_evidence"] == "observed", "one unreconciled amount keeps the memo honest"


@pytest.mark.parametrize("row,why", [
    (pay("ch_0001", "97.00", status="Failed"), "not paid"),
    (pay("ch_0001", "97.00", status="Refunded"), "not paid"),
    (pay("ch_0001", "97.00", status=""), "not paid"),
    (pay("ch_0001", "97.00", refunded="97.00"), "refunded"),
    (pay("ch_0001", "97.00", refunded="10.00"), "refunded"),
    (pay("ch_0001", "97.00", refunded="??"), "refunded"),
    (pay("ch_0001", "97.00", currency="eur"), "not in US dollars"),
    (pay("ch_0001", "-97.00"), "unreadable"),
    (pay("ch_0001", "97.00", day="soon"), "unreadable"),
    (pay("<b>", "97.00"), "unreadable"),
])
def test_money_that_did_not_arrive_never_matches(ws, tmp_path, row, why):
    asked(ws)
    seen = look(ws, export(tmp_path, row))
    assert seen["left_out"] == {why: 1} and seen["matches"] == [] and seen["items"][0]["state"] == "none"


@pytest.mark.parametrize("amount,day", [("97.01", "2027-01-09"), ("970.00", "2027-01-09"), ("97.00", "2027-01-05"),
                                        ("97.00", "2027-01-15")])
def test_another_amount_or_date_never_matches(ws, tmp_path, amount, day):
    asked(ws)
    assert look(ws, export(tmp_path, pay("ch_0001", amount, day=day)))["items"][0]["state"] == "none"


def test_when_two_could_fit_a_person_picks(ws, tmp_path):
    a, b = asked(ws), asked(ws, client="Sample Plumbing Co")
    # One $97 payment and two clients who owe $97: the file can't say whose it is.
    one = export(tmp_path, pay("ch_0001", "97.00"))
    assert {i["state"] for i in look(ws, one)["items"]} == {"several"} and look(ws, one)["matches"] == []
    seen = look(ws, one, picks={b: "ch_0001"})
    assert {i["record"]: i["state"] for i in seen["items"]} == {a: "none", b: "picked"}
    # Two payments: once one is picked, the other is the only one left.
    two = export(tmp_path, pay("ch_0001", "97.00"), pay("ch_0002", "97.00"))
    seen = look(ws, two, picks={b: "ch_0001"})
    assert {m["engagement"]: m["payment"] for m in seen["matches"]} == {a: "ch_0002", b: "ch_0001"}
    for picks in ({a: "ch_0001", b: "ch_0001"}, {a: "ch_9999"}, {"MC-NOPE": "ch_0001"}):
        with pytest.raises(RunError):
            look(ws, two, picks=picks)


def test_a_payment_settles_one_record_across_files(ws, tmp_path):
    eid, keys = paid(ws, [500.0, 500.0])
    f = export(tmp_path, pay("pi_0001", "500.00"))
    seen = look(ws, f, client=CLIENT, picks={keys[0]: "pi_0001"})
    reconcile(ws, seen, sha256=seen["matches_sha256"], by="founder", at=NOW + 6 * DAY)
    later = export(tmp_path, pay("pi_0001", "500.00"), pay("pi_0002", "700.00"), name="later.csv")
    assert look(ws, later, client=CLIENT)["matches"] == []


def test_a_rejected_request_and_a_listed_twice_payment(ws, tmp_path):
    r = go(ws, "missed_calls")
    [ask] = proposals(ws, r["engagement"], "payment_request")
    ws.queue.reject(ask["id"], by="founder", at=NOW, note="not useful")
    assert look(ws, export(tmp_path, pay("ch_0001", "97.00")))["items"] == [], "there is nothing to pay"
    asked(ws, client="Sample Plumbing Co")
    seen = look(ws, export(tmp_path, pay("ch_0001", "97.00"), pay("ch_0001", "97.00")))
    assert seen["left_out"] == {"listed twice": 1} and len(seen["matches"]) == 1


def test_no_payer_is_kept_and_forgetting_covers_payments(ws, tmp_path):
    eid, _ = paid(ws, [2862.0])
    fee = asked(ws)
    for more in ({"client": CLIENT}, {}):
        seen = look(ws, export(tmp_path, pay("pi_0001", "2862.00"), pay("ch_0097", "97.00")), **more)
        reconcile(ws, seen, sha256=seen["matches_sha256"], by="founder", at=NOW + 6 * DAY)
    assert b"payer@example.com" not in (ws.home / "revenue_os.db").read_bytes()
    forget(ws, client=CLIENT, confirm=CLIENT, by="founder", at=NOW + 7 * DAY)
    assert ws.db.execute("SELECT payment, engagement FROM payments").fetchall() == [("ch_0097", fee)]


def test_a_file_that_is_not_payments_is_refused(ws, tmp_path):
    asked(ws)
    for head in ("id,Amount,Status\n", "Customer,Invoice #,Amount\n"):
        with pytest.raises(RunError, match="No payment columns"):
            look(ws, export(tmp_path, "a,1,Paid", head=head))
    with pytest.raises(RunError, match="Record outcomes first"):
        look(ws, export(tmp_path, pay("ch_0001", "97.00")), client="Sample Plumbing Co")


def test_the_command(ws, tmp_path, capsys):
    eid = asked(ws)
    f = export(tmp_path, pay("ch_0001", "97.00"), pay("ch_0002", "97.00"))
    base = ["--home", str(ws.home), "payments", str(f), "--now", "2027-01-13T15:00:00Z"]
    assert cli.main(base) == 0
    assert "--pick %s=ch_0002" % eid in capsys.readouterr().out
    assert cli.main(base + ["--pick", "nonsense"]) == 2
    base += ["--pick", eid + "=ch_0002"]
    assert cli.main(base) == 0
    text = capsys.readouterr().out
    assert "1 match, $97.00" in text and "--pick %s=ch_0002 --now 2027-01-13T15:00:00Z --record" % eid in text
    sha = text.split("--record ")[1].split()[0]
    assert cli.main(base + ["--record", sha]) == 2, "a recording names the person"
    assert cli.main(base + ["--record", sha, "--by", "founder"]) == 0
    assert "Recorded 1 payment." in capsys.readouterr().out and ws.ledger.engagement(eid)["fee"] == 97
