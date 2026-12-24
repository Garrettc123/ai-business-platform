"""End-to-end tests of the RHNS engagement cycle on the synthetic examples.

Every run here uses a fresh workspace and a fixed clock (January 7, 2027, 9:00 in Texas), so the
decisions are exact. The examples are synthetic: 555-01xx numbers, @example.com addresses and
made-up companies.
"""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from revenue_os import cli, render
from revenue_os.approvals import ApprovalError
from revenue_os.engine import (OFFERS, RunError, Workspace, check_message, cover_note, findings, first_pass,
                               mark_executed, purge, record_outcome, run, status)
from revenue_os.offers import lien_notices as ln
from revenue_os.offers import missed_calls as mc
from revenue_os.offers import receivables as rv
from revenue_os.outcomes import OutcomeError
from revenue_os.rhns.learner import OnlineLogit
from revenue_os.standards import check_claims, check_outreach

EXAMPLES = Path(__file__).resolve().parents[1] / "examples"
FILES = {"missed_calls": EXAMPLES / "missed-calls" / "call-log.csv",
         "lead_review": EXAMPLES / "lead-review" / "leads.csv",
         "lien_notices": EXAMPLES / "lien-notices" / "ar-aging-detail.csv",
         "receivables": EXAMPLES / "receivables" / "open-invoices.csv"}
NOW = datetime(2027, 1, 7, 15, 0, tzinfo=timezone.utc)
CLIENT = "Example Electric LLC"
LEAD_OPTIONS = {"stale_after_days": 3, "response_target_minutes": 15}


@pytest.fixture
def ws(tmp_path):
    with Workspace(tmp_path / "home") as w:
        yield w


def go(ws, offer, *, client=CLIENT, now=NOW, **options):
    if offer == "lead_review":
        options = {**LEAD_OPTIONS, **options}
    return run(ws, offer=offer, path=FILES[offer], client=client, now=now, options=options)


def counts(report):
    return {k: v for k, v in report["decision_counts"].items() if v}


def by_title(report, text):
    [d] = [d for d in report["decisions"] if text in d["title"]]
    return d


def proposals(ws, eid, kind=None):
    return [p for p in ws.queue.list(engagement=eid) if kind is None or p["payload"].get("kind") == kind]


# ---- the four offers -------------------------------------------------------------------------------

def test_missed_calls_example(ws):
    r = go(ws, "missed_calls")
    assert r["engagement"].startswith("MC-20270107-")
    assert counts(r) == {"RECOVER_NOW": 4, "NEEDS_HUMAN": 1}
    assert r["deliverables"] == ["missed-calls.csv", "missed-calls.html", "missed-calls.md"]
    out = Path(r["folder"]) / "out"
    assert all((out / name).is_file() for name in r["deliverables"])
    check = [d for d in r["decisions"] if d["decision"] == "NEEDS_HUMAN"]
    assert len(check) == 1 and check[0]["deliberation"]["main_doubt"].startswith("order: same minute")
    delivery = proposals(ws, r["engagement"], "delivery")
    assert [p["status"] for p in delivery] == ["pending"]
    assert "I delete your call log within 7 days" in delivery[0]["payload"]["message"]
    # No payment link is configured, so the payment request cannot be approved as written.
    [payment] = proposals(ws, r["engagement"], "payment_request")
    assert payment["status"] == "blocked" and payment["action_class"] == "commercial"
    assert any("[insert payment link]" in v for v in payment["violations"])


def test_lead_review_example(ws):
    r = go(ws, "lead_review")
    assert counts(r) == {"RECOVER_NOW": 5, "NEEDS_HUMAN": 1, "WATCH": 3}
    [unreadable] = [d for d in r["decisions"] if d["decision"] == "NEEDS_HUMAN"]
    assert unreadable["deliberation"]["main_doubt"].startswith("dates: unreadable")
    for d in r["decisions"]:
        assert len(d["rules"]) == len(set(d["rules"])), d["rules"]
    out = Path(r["folder"]) / "out"
    for name in ("marked-leads.csv", "one-page-count.md", "one-page-count.html", "follow-up-rules.md"):
        assert (out / name).is_file()
    assert "10 of 12" in (out / "one-page-count.md").read_text(encoding="utf-8")


def test_lien_scope_gate_and_supersede(ws):
    blocked = go(ws, "lien_notices")
    eid = blocked["engagement"]
    assert counts(blocked) == {"NEEDS_HUMAN": 4}
    [first] = proposals(ws, eid, "delivery")
    assert first["status"] == "blocked" and any("scope_unconfirmed" in v for v in first["violations"])

    confirmed = go(ws, "lien_notices", scope_confirmed=True)
    assert confirmed["engagement"] == eid
    assert counts(confirmed) == {"RECOVER_NOW": 2, "NEEDS_HUMAN": 1, "WATCH": 1}
    deliveries = {p["id"]: p for p in proposals(ws, eid, "delivery")}
    assert deliveries[first["id"]]["status"] == "expired"  # superseded: it can no longer be approved
    assert sorted(p["status"] for p in deliveries.values()) == ["expired", "pending"]
    late = [d for d in confirmed["decisions"] if d["decision"] == "NEEDS_HUMAN"]
    assert late and late[0]["deliberation"]["main_doubt"].startswith("deadline: notice date passed")
    text = (Path(confirmed["folder"]) / "out" / "lien-dates.md").read_text(encoding="utf-8")
    assert "**Mail by January 15, 2027.**" in text and "**Mail by March 15, 2027.**" in text
    assert "Past the date: $2,300.00 for September 2026 work was due December 15, 2026." in text

    # Running the same file again adds no duplicate proposal.
    go(ws, "lien_notices", scope_confirmed=True)
    assert len(proposals(ws, eid, "delivery")) == 2


def test_receivables_example(ws):
    r = go(ws, "receivables")
    assert counts(r) == {"RECOVER_NOW": 5, "NEEDS_HUMAN": 2}
    final = by_title(r, "Invoice 1017 ")
    assert final["decision"] == "NEEDS_HUMAN" and "receivables.final_notice" in final["rules"]
    assert final["deliberation"]["main_doubt"].startswith("tier: final notice")
    assumed = by_title(r, "Invoice 1050 ")
    assert assumed["decision"] == "NEEDS_HUMAN" and assumed["level"] == "estimated"
    assert assumed["deliberation"]["main_doubt"] == "terms: Net 30 assumed (no due date or terms in the list)"
    assert assumed["deliberation"]["would_change"] == ["the invoice's real due date"]
    out = Path(r["folder"]) / "out"
    assert "| 1 | 1017 | Sample General Contractors | Warehouse 9 | $2,070.00 | 96 | Final notice |" in (
        out / "chase-first.md").read_text(encoding="utf-8")


# ---- HARMONY, memory and isolation ------------------------------------------------------------------

def test_receivables_links_to_lien_deadline_for_the_same_job(ws):
    lien = go(ws, "lien_notices", scope_confirmed=True)
    r = go(ws, "receivables")
    elm = by_title(r, "Invoice 1031 ")
    assert "harmony.lien_deadline" in elm["rules"] and "harmony.cross_offer" in elm["rules"]
    assert "lien notice to mail by January 15, 2027 (engagement %s)" % lien["engagement"] in " ".join(elm["notes"])
    pecan = by_title(r, "Invoice 1053 ")
    assert any("March 15, 2027" in n for n in pecan["notes"])
    # September work on Warehouse 9 is past its own notice date: the job's January notice leaves it out.
    late = by_title(r, "Invoice 1017 ")
    assert "harmony.lien_notice_passed" in late["rules"] and "harmony.lien_deadline" not in late["rules"]
    assert "own lien notice date passed on December 15, 2026" in " ".join(late["notes"])
    assert "next notice, due January 15, 2027, leaves it out" in " ".join(late["notes"])
    # Retainage has its own notice rules, which neither offer works out.
    retainage = by_title(r, "retainage on invoice 1017")
    assert "harmony.retainage_notice" in retainage["rules"]
    assert "own Texas notice rules" in " ".join(retainage["notes"])
    brief = (Path(r["folder"]) / "founder-brief.md").read_text(encoding="utf-8")
    assert "lien notice to mail by January 15, 2027" in brief


def test_memory_is_per_client(ws):
    a = go(ws, "receivables")
    b = go(ws, "receivables", client="Sample Plumbing Co")
    assert a["engagement"] != b["engagement"]
    for d in b["decisions"]:
        memory = [c for c in d["deliberation"]["checks"] if c["name"] == "memory"]
        assert memory and memory[0]["evidence"] == "0 earlier engagement(s) with this subject"
        assert not d.get("notes")
    ids_a = {json.dumps(sorted(json.loads(row[0]))) for row in ws.db.execute(
        "SELECT identities FROM decisions WHERE engagement = ?", (a["engagement"],))}
    ids_b = {json.dumps(sorted(json.loads(row[0]))) for row in ws.db.execute(
        "SELECT identities FROM decisions WHERE engagement = ?", (b["engagement"],))}
    assert ids_a.isdisjoint(ids_b)


def test_same_client_is_remembered_next_week(ws):
    go(ws, "receivables")
    newer = ws.home / "newer.csv"   # the same invoices, exported again
    newer.write_text(FILES["receivables"].read_text(encoding="utf-8") + "\n", encoding="utf-8")
    later = run(ws, offer="receivables", path=newer, client=CLIENT, now=NOW + timedelta(days=7))
    seen = [c["evidence"] for d in later["decisions"] for c in d["deliberation"]["checks"] if c["name"] == "memory"]
    assert seen and all(e == "1 earlier engagement(s) with this subject" for e in seen)


def test_no_raw_customer_identifiers_in_memory(ws):
    go(ws, "missed_calls")
    go(ws, "receivables")
    for table in ("decisions", "kg_nodes", "kg_facts", "kg_edges", "episodes", "audit"):
        rows = ws.db.execute("SELECT * FROM %s" % table).fetchall()
        assert rows, table
        text = json.dumps(rows, default=str)
        assert "555-01" not in text and "5550142" not in text
        assert "Example Builders" not in text and "Sample General" not in text


# ---- outcomes and the learned layer -----------------------------------------------------------------

def test_spam_outcome_skips_the_subject_next_time(ws):
    first = go(ws, "missed_calls")
    target = next(d for d in first["decisions"] if d["decision"] == "RECOVER_NOW")
    rec = record_outcome(ws, engagement=first["engagement"], finding_key=target["key"], outcome="spam",
                         by="founder", evidence="call notes 2027-01-08", at=NOW + timedelta(days=1))
    assert rec["trained"] is True and rec["subjects"] >= 1
    later = go(ws, "missed_calls", now=NOW + timedelta(days=2))
    again = next(d for d in later["decisions"] if d["subject"] == target["subject"])
    assert again["decision"] == "SKIP" and "memory.not_a_lead_before" in again["rules"]


def test_learner_trains_once_per_finding(ws):
    r = go(ws, "receivables")
    key = by_title(r, "Invoice 1031 ")["key"]
    eid = r["engagement"]
    assert record_outcome(ws, engagement=eid, finding_key=key, outcome="no_answer", by="founder",
                          evidence="call log 2027-01-08", at=NOW)["trained"] is False
    assert record_outcome(ws, engagement=eid, finding_key=key, outcome="paid", amount=2862.0, by="founder",
                          evidence="bank deposit 2027-01-12", at=NOW)["trained"] is True
    assert record_outcome(ws, engagement=eid, finding_key=key, outcome="lost", by="founder",
                          evidence="client note", at=NOW)["trained"] is False
    with pytest.raises(OutcomeError):
        record_outcome(ws, engagement=eid, finding_key=key, outcome="paid", amount=1.0, by="founder",
                       evidence="duplicate", at=NOW)
    with pytest.raises(OutcomeError):
        record_outcome(ws, engagement=eid, finding_key="not-a-key", outcome="paid", amount=1.0, by="founder",
                       evidence="x", at=NOW)
    assert ws.models.load(ws.model_name("receivables", CLIENT)).describe()["examples"] == 1
    assert status(ws)["models"]["receivables"] == {"examples": 1, "clients": 1, "mature": 0}


def test_the_learned_layer_only_adds_doubt_once_mature(ws):
    def decisions_with(model):
        ws.models.save(ws.model_name("lien_notices", CLIENT), model)
        ws.db.commit()
        report = go(ws, "lien_notices", scope_confirmed=True)
        return {d["key"]: (d["decision"], d["rules"]) for d in report["decisions"]}

    base = decisions_with(OnlineLogit())
    assert "RECOVER_NOW" in {d for d, _ in base.values()} and "WATCH" in {d for d, _ in base.values()}
    # Not mature (19 positives): it changes nothing, however sure it is.
    assert decisions_with(OnlineLogit(bias=-10.0, positives=19, negatives=50)) == base
    # Mature and sure of every finding: it still raises nothing.
    assert decisions_with(OnlineLogit(bias=10.0, positives=20, negatives=50)) == base
    # Mature and doubtful of every finding: only RECOVER_NOW moves, and only to a person.
    doubtful = decisions_with(OnlineLogit(bias=-10.0, positives=20, negatives=50))
    for key, (decision, rules) in base.items():
        if decision == "RECOVER_NOW":
            assert doubtful[key][0] == "NEEDS_HUMAN" and "learned.doubt" in doubtful[key][1]
        else:
            assert doubtful[key] == (decision, rules)
    # What one client's outcomes taught never touches another's, however the first one's name is typed.
    other = go(ws, "lien_notices", scope_confirmed=True, client="Sample Plumbing Co")
    assert not any("learned.doubt" in d["rules"] for d in other["decisions"])
    same = go(ws, "lien_notices", scope_confirmed=True, client=CLIENT.upper(), now=NOW + timedelta(days=1))
    assert any("learned.doubt" in d["rules"] for d in same["decisions"])


# ---- approval, delivery and retention ---------------------------------------------------------------

def test_approval_is_bound_to_the_content_read(ws):
    r = go(ws, "receivables")
    [p] = proposals(ws, r["engagement"], "delivery")
    with pytest.raises(ApprovalError):
        ws.queue.approve(p["id"], by="founder", sha256="0" * 64, at=NOW)
    approved = ws.queue.approve(p["id"], by="founder", sha256=p["payload_sha256"], at=NOW)
    assert approved["status"] == "approved"
    purge_after = ws.ledger.engagement(r["engagement"])["purge_after"]
    done = mark_executed(ws, p["id"], by="founder", at=NOW + timedelta(days=3))
    assert done["status"] == "executed"
    engagement = ws.ledger.engagement(r["engagement"])
    assert engagement["delivered_at"] and engagement["purge_after"] == purge_after  # delivery never extends it
    ok, bad, entries = ws.queue.audit.verify()
    assert ok and bad is None and entries >= 3


def test_blocked_proposal_cannot_be_approved(ws):
    r = go(ws, "missed_calls")
    [payment] = proposals(ws, r["engagement"], "payment_request")
    with pytest.raises(ApprovalError):
        ws.queue.approve(payment["id"], by="founder", sha256=payment["payload_sha256"], at=NOW)


def test_payment_link_setting(ws):
    with pytest.raises(ValueError):
        ws.set_setting("payment_link_missed_calls", "buy.example.com/abc")
    with pytest.raises(ValueError):
        ws.set_setting("payment_link_missed_calls", "https://pay.example.com/a b")
    ws.set_setting("payment_link_missed_calls", "https://pay.example.com/abc")
    r = go(ws, "missed_calls")
    pending = [p for p in proposals(ws, r["engagement"], "payment_request") if p["status"] == "pending"]
    assert len(pending) == 1 and "https://pay.example.com/abc" in pending[0]["payload"]["message"]
    assert status(ws)["settings"]["payment_link_missed_calls"] == "set"


def test_a_purge_once_a_day_deletes_within_the_seven_days_promised(ws):
    r = go(ws, "missed_calls")
    folder = Path(r["folder"])
    assert (folder / "input").is_dir() and (folder / "out").is_dir()
    assert purge(ws, NOW + timedelta(days=6, minutes=-1))["engagements_purged"] == []
    # Yesterday's purge came just too early. Today's still falls inside the seven days.
    assert purge(ws, NOW + timedelta(days=7, minutes=-1))["engagements_purged"] == [r["engagement"]]
    assert not folder.exists()
    kept = findings(ws, r["engagement"])
    assert len(kept) == len(r["decisions"]) and all(f["title"] == "(purged)" for f in kept)
    # An outcome can still be recorded after the raw files are gone.
    rec = record_outcome(ws, engagement=r["engagement"], finding_key=kept[0]["key"], outcome="booked",
                         by="founder", evidence="calendar entry", at=NOW + timedelta(days=9))
    assert rec["outcome"] == "booked"


def test_the_workspace_is_owner_only(ws):
    r = go(ws, "missed_calls")
    folder = Path(r["folder"])
    for path in (ws.home, ws.home / "secret.key", folder / "input", folder / "out"):
        assert path.stat().st_mode & 0o077 == 0, path


# ---- inputs and outputs ------------------------------------------------------------------------------

def test_bad_runs_are_refused(ws, tmp_path):
    with pytest.raises(RunError):
        run(ws, offer="tax_prep", path=FILES["receivables"], client=CLIENT, now=NOW)
    with pytest.raises(RunError):
        run(ws, offer="receivables", path=tmp_path / "missing.csv", client=CLIENT, now=NOW)
    with pytest.raises(RunError):
        run(ws, offer="receivables", path=FILES["receivables"], client="  ", now=NOW)
    with pytest.raises(RunError):
        run(ws, offer="receivables", path=FILES["receivables"], client=CLIENT, now=NOW, tz="Mars/Olympus")


def test_a_file_over_ten_megabytes_is_refused(ws, tmp_path):
    big = tmp_path / "big.csv"
    big.write_bytes(b"Date,Number\n" + b"x" * 10_000_000)
    with pytest.raises(RunError, match="over 10 MB"):
        run(ws, offer="receivables", path=big, client=CLIENT, now=NOW)


def test_csv_cells_cannot_start_a_formula():
    text = render.to_csv(["a", "b", "c"], [["=HYPERLINK(\"http://x\")", "-12.50", "@SUM(A1)"]])
    assert "'=HYPERLINK" in text and "'@SUM" in text and ",-12.50," in text


def test_html_escapes_client_text(ws, tmp_path):
    log = tmp_path / "log.csv"
    log.write_text("Date,Time,Phone Number,Direction,Result,Name\n"
                   "1/5/2027,9:00 AM,(214) 555-0101,Incoming,Missed,<script>alert(1)</script>\n",
                   encoding="utf-8")
    r = run(ws, offer="missed_calls", path=log, client="<b>Client</b>", now=NOW)
    for name in r["deliverables"]:
        if name.endswith(".html"):
            html = (Path(r["folder"]) / "out" / name).read_text(encoding="utf-8")
            assert "<script>" not in html and "<b>Client</b>" not in html
    assert "<b>Client</b>" not in (ws.home / "queue.html").read_text(encoding="utf-8")


# ---- standards on every fixed text the software can send -------------------------------------------

def _perceived(summary, status="ok"):
    return type("P", (), {"summary": summary, "status": status})()


def test_every_static_text_passes_the_claims_rules():
    texts = list(rv.MESSAGES.values()) + list(mc.CAVEATS) + [ln.DISCLAIMER] + list(ln.SCOPE)
    for text in texts:
        assert check_claims(text) == [], text


@pytest.mark.parametrize("offer,summary,status", [
    ("missed_calls", {"no_callback": 4, "coverage": "December 28, 2026 to January 6, 2027"}, "ok"),
    ("missed_calls", {"no_callback": 1, "coverage": "January 6, 2027"}, "ok"),
    ("missed_calls", {"no_callback": 0, "missed": 3, "check": 0, "coverage": "January 6, 2027"}, "ok"),
    ("missed_calls", {"no_callback": 0, "missed": 3, "check": 1, "withheld_missed": 2, "coverage": "January 6, 2027"},
     "ok"),
    ("missed_calls", {"no_callback": 0, "missed": 0, "check": 0, "coverage": "January 6, 2027"}, "ok"),
    ("missed_calls", {}, "needs_outgoing_calls"),
    ("missed_calls", {}, "unreadable"),
    ("lead_review", {"selection": "the 50 most recent of 120 leads"}, "ok"),
    ("lien_notices", {"due": 2}, "ok"),
    ("lien_notices", {"due": 0}, "ok"),
    ("lien_notices", {"due": 0, "unassigned": 2}, "ok"),
    ("receivables", {}, "ok"),
])
def test_cover_notes_pass_the_outreach_rules(offer, summary, status):
    signature = "Garcar Enterprise"
    note = cover_note(offer, CLIENT, _perceived(summary, status), signature)
    assert check_outreach(note, purpose="deliverable", sender=signature) == [], note


def test_offers_match_the_published_prices():
    assert {k: v["price"] for k, v in OFFERS.items()} == {"missed_calls": 97, "lead_review": 497,
                                                          "lien_notices": 79, "receivables": 19}


# ---- the command line ----------------------------------------------------------------------------------

# ---- messages a person writes -----------------------------------------------------------------------

def pitch(ws, n: int) -> str:
    return ("Hi, I'm writing to ask whether a list of the missed calls your log shows no call back to would help "
            "your shop (note %d). It is $97, paid only after you see the list. If you'd rather not hear from me, "
            "reply no and I won't write again.\n\n%s" % (n, ws.signature()))


def test_prospecting_messages_are_checked_and_limited_per_day(ws):
    ws.set_setting("sender", "Pat Example")
    r = check_message(ws, pitch(ws, 0), purpose="prospecting", at=NOW)
    assert r["ok"] and r["prospecting_passed_today"] == 1
    assert check_message(ws, pitch(ws, 0), purpose="prospecting", at=NOW)["prospecting_passed_today"] == 1
    bad = check_message(ws, "We guarantee you will get 5 new jobs. Reply no to stop.", purpose="prospecting", at=NOW)
    assert not bad["ok"] and {v.split(":")[0] for v in bad["violations"]} == {"guarantee", "sender_not_identified"}
    assert not check_message(ws, pitch(ws, 1), purpose="prospecting", opted_out=True, at=NOW)["ok"]
    for n in range(2, 21):
        assert check_message(ws, pitch(ws, n), purpose="prospecting", at=NOW)["ok"]
    over = check_message(ws, pitch(ws, 21), purpose="prospecting", at=NOW)
    assert not over["ok"] and over["violations"][0].startswith("daily_limit")
    assert check_message(ws, pitch(ws, 21), purpose="prospecting", at=NOW + timedelta(days=1))["ok"]
    entries = [e for e in ws.queue.audit.entries("outreach")]
    assert len(entries) == 25 and all(set(e["detail"]) == {"purpose", "sha256", "ok", "violations"} for e in entries)
    assert "missed calls" not in json.dumps(entries) and ws.queue.audit.verify()[0]


def test_first_pass_approvals_are_counted(ws):
    assert first_pass(ws)["rate"] is None
    go(ws, "lien_notices")                       # blocked until the scope is confirmed
    go(ws, "lien_notices", scope_confirmed=True)  # replaces the blocked proposal
    [p] = ws.queue.list("pending")
    ws.queue.approve(p["id"], by="founder", sha256=p["payload_sha256"], at=NOW)
    assert first_pass(ws) == {"approved": 1, "rejected_or_replaced": 1, "rate": 0.5}


def test_cli_round_trip(tmp_path, capsys, monkeypatch):
    monkeypatch.setattr(cli, "now_utc", lambda: NOW)
    home = str(tmp_path / "cli-home")
    assert cli.main(["--home", home, "--json", "run", "receivables", str(FILES["receivables"]), "--client", CLIENT,
                     "--now", "2027-01-07T15:00:00Z"]) == 0
    report = json.loads(capsys.readouterr().out)
    eid = report["engagement"]
    [pid] = [p["id"] for p in report["proposals"]]
    assert cli.main(["--home", home, "--json", "queue", "show", pid]) == 0
    sha = json.loads(capsys.readouterr().out)["payload_sha256"]
    assert cli.main(["--home", home, "queue", "approve", pid, "--by", "founder", "--sha256", "f" * 64]) == 2
    capsys.readouterr()
    assert cli.main(["--home", home, "queue", "approve", pid, "--by", "founder", "--sha256", sha]) == 0
    assert cli.main(["--home", home, "queue", "executed", pid, "--by", "founder"]) == 0
    assert cli.main(["--home", home, "memo", eid, "--public"]) == 3
    assert cli.main(["--home", home, "audit"]) == 0
    assert cli.main(["--home", home, "--json", "status"]) == 0
    capsys.readouterr()
    assert cli.main(["--home", home, "settings", "--payment-link-missed-calls", "not a link"]) == 2
    message = tmp_path / "message.txt"
    message.write_text("Results verified by our team. Garcar Enterprise", encoding="utf-8")
    assert cli.main(["--home", home, "check", str(message), "--purpose", "deliverable"]) == 1
    message.write_text("Here is your list.\n\nGarcar Enterprise", encoding="utf-8")
    assert cli.main(["--home", home, "check", str(message), "--purpose", "deliverable"]) == 0
