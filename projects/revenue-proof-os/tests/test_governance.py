"""STANDARDS and FEEDBACK: claim rules, the approval queue, the audit chain, outcomes and the memo."""
import ast
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from revenue_os.approvals import ApprovalError, ApprovalQueue, payload_hash
from revenue_os.evidence import Level
from revenue_os.outcomes import Ledger, OutcomeError, memorandum_text
from revenue_os.standards import ActionClass, ClaimContext, Contact, check_claims, check_outreach, unfilled

T0 = datetime(2026, 12, 16, 15, 0, tzinfo=timezone.utc)


@pytest.mark.parametrize("text,rule", [
    ("We guarantee you will get 5 new jobs.", "guarantee"),
    ("I promise these calls are new jobs.", "promise_results"),
    ("Nobody called these leads back.", "accusation"),
    ("Your agents ignored these leads.", "accusation"),
    ("The program's ROI was 300%.", "roi_without_cost"),
    ("Profit rose by $4,000.", "profit_without_margin"),
    ("This was incremental revenue.", "incremental_below_tier_2"),
    ("Results verified by our team.", "verified_without_evidence"),
    ("Act now, only 3 spots left!", "false_urgency"),
    ("Our clients love it.", "testimonial"),
    ("You have a valid lien on this job.", "legal_conclusion"),
    ("We will sue if this is unpaid.", "threat"),
])
def test_each_claim_rule_fires(text, rule):
    assert rule in [v.rule for v in check_claims(text)]


@pytest.mark.parametrize("text", [
    "There is no promise that any of these calls will turn into a job.",
    "A flag means review this record. It does not mean the agent failed to call.",
    "If the list cannot show a call, we write \"cannot tell from this list.\" We do not write \"nobody called.\"",
    "No call back in this log.",
    "We cannot promise recovered revenue or closed deals.",
    "No guaranteed sales results.",
])
def test_honest_caveats_pass(text):
    assert check_claims(text) == []


def test_roi_needs_a_cost_and_attribution_tier_2():
    text = "The program's ROI was 300%."
    assert [v.rule for v in check_claims(text, ClaimContext(direct_cost=97))] == ["roi_below_tier_2"]
    assert [v.rule for v in check_claims(text, ClaimContext(direct_cost=97, attribution_tier=1))] == \
        ["roi_below_tier_2"]
    assert check_claims(text, ClaimContext(direct_cost=97, attribution_tier=2)) == []
    assert [v.rule for v in check_claims(text, ClaimContext(attribution_tier=3))] == ["roi_without_cost"]


def test_evidence_unlocks_claims():
    ctx = ClaimContext(evidence=Level.VERIFIED, attribution_tier=2, direct_cost=500, margin_evidence=True,
                       real_deadline=True)
    assert check_claims("Verified: ROI 120%, incremental profit. Mail by Jan 12, act now.", ctx) == []
    assert [v.rule for v in check_claims("Results", ClaimContext(public=True))] == ["public_without_permission"]


def test_outreach_integrity():
    bad = check_outreach("I can help you recover $5,000 from missed calls.", purpose="prospecting", sender="Garcar",
                         contact=Contact(opted_out=True), sent_today=20)
    assert {v.rule for v in bad} == {"opted_out", "sender_not_identified", "no_decline_path", "earnings",
                                     "daily_limit"}
    ok = check_outreach("Hi Sam, this is Garcar Enterprise. Want a free check of your missed calls? Reply no and "
                        "I won't write again.", purpose="prospecting", sender="Garcar Enterprise")
    assert ok == []
    assert [v.rule for v in check_outreach("Hi {contact}, invoice 12 is due.", purpose="client_draft",
                                           sender=None)] == ["unfilled"]
    assert unfilled("Owner within ________ minutes; [insert date]") == ["[insert date]", "________"]


def test_action_classes():
    assert ActionClass.DRAFT.software_may_perform and not ActionClass.DRAFT.needs_approval
    assert all(a.needs_approval for a in (ActionClass.EXTERNAL_WRITE, ActionClass.COMMERCIAL, ActionClass.MONEY))
    assert not ActionClass.MONEY.software_may_perform


@pytest.fixture
def db():
    con = sqlite3.connect(":memory:")
    yield con
    con.close()


def test_approval_is_bound_to_the_exact_content(db):
    q = ApprovalQueue(db)
    payload = {"to": "client", "text": "Your list is attached."}
    item = q.propose(engagement="E1", title="Send the list", action=ActionClass.EXTERNAL_WRITE, payload=payload, at=T0)
    assert item["status"] == "pending" and item["payload_sha256"] == payload_hash(payload)
    with pytest.raises(ApprovalError, match="not the content"):
        q.approve(item["id"], by="founder", sha256=payload_hash({"to": "client", "text": "changed"}), at=T0)
    with pytest.raises(ApprovalError, match="not approved|is pending, not approved"):
        q.executed(item["id"], by="founder", at=T0)
    q.approve(item["id"], by="founder", sha256=item["payload_sha256"], at=T0 + timedelta(minutes=5))
    done = q.executed(item["id"], by="founder", at=T0 + timedelta(hours=1), note="emailed from my account")
    assert done["status"] == "executed" and done["executed_by"] == "founder"
    with pytest.raises(ApprovalError):
        q.propose(engagement="E1", title="draft", action=ActionClass.DRAFT, payload={}, at=T0)


def test_blocked_prohibited_and_expired(db):
    q = ApprovalQueue(db)
    from revenue_os.standards import Violation
    blocked = q.propose(engagement="E1", title="Send", action=ActionClass.EXTERNAL_WRITE, payload={"t": 1}, at=T0,
                        violations=[Violation("guarantee", "No guarantees.", "guarantee")])
    assert blocked["status"] == "blocked"
    with pytest.raises(ApprovalError):
        q.approve(blocked["id"], by="founder", sha256=blocked["payload_sha256"], at=T0)
    assert q.propose(engagement="E1", title="x", action=ActionClass.PROHIBITED, payload={}, at=T0)["status"] == \
        "blocked"
    old = q.propose(engagement="E1", title="Send", action=ActionClass.EXTERNAL_WRITE, payload={"t": 2}, at=T0,
                    ttl_days=1)
    with pytest.raises(ApprovalError, match="expired"):
        q.approve(old["id"], by="founder", sha256=old["payload_sha256"], at=T0 + timedelta(days=2))


def test_the_audit_chain_detects_tampering(db):
    q = ApprovalQueue(db)
    item = q.propose(engagement="E1", title="Send", action=ActionClass.EXTERNAL_WRITE, payload={"t": 1}, at=T0)
    q.reject(item["id"], by="founder", at=T0, note="wrong client")
    ok, bad, n = q.audit.verify()
    assert ok and bad is None and n == 2
    db.execute("UPDATE audit SET actor = 'someone else' WHERE seq = 2")
    assert q.audit.verify()[:2] == (False, 2)
    db.execute("UPDATE audit SET actor = 'founder' WHERE seq = 2")
    db.execute("DELETE FROM audit WHERE seq = 1")
    assert q.audit.verify()[0] is False


def test_outcomes_and_the_memorandum(db, tmp_path):
    ledger = Ledger(db)
    ledger.open_engagement(eid="E1", client="client:abc", offer="missed_calls", at=T0, tz="America/Chicago",
                           folder="engagements/E1", input_sha256="0" * 64, summary={})
    ledger.record(engagement="E1", finding_key="f1", outcome="paid", amount=1200.0, at=T0, by="founder",
                  evidence="Stripe payment pi_test", level=Level.RECONCILED)
    ledger.record(engagement="E1", finding_key="f2", outcome="spam", at=T0, by="founder", evidence="call notes")
    with pytest.raises(OutcomeError):
        ledger.record(engagement="E1", finding_key="f1", outcome="paid", amount=1.0, at=T0, by="x", evidence="p")
    with pytest.raises(OutcomeError, match="needs the amount"):
        ledger.record(engagement="E1", finding_key="f3", outcome="recovered", at=T0, by="x", evidence="note")
    memo = ledger.memorandum("E1")
    assert memo["figures"]["revenue"] == 1200.0 and "gross_profit" not in memo["figures"]
    assert memo["not_stated"]["roi_percent"] == "no direct program cost above zero"
    assert not memo["may_publish"] and not memo["may_say_verified"]
    with pytest.raises(OutcomeError, match="evidence"):
        ledger.set_terms("E1", margin=0.4)
    ledger.set_terms("E1", direct_cost=97.0, margin=0.4, margin_evidence="client's 2026 job costing")
    memo = ledger.memorandum("E1")
    assert memo["figures"]["gross_profit"] == 480.0 and memo["figures"]["net_contribution"] == 383.0
    assert "below tier 2" in memo["not_stated"]["roi_percent"]
    assert "not attributed" in memo["figures"]["revenue_label"]
    ledger.set_terms("E1", attribution_tier=2)
    memo = ledger.memorandum("E1")
    assert memo["figures"]["roi_percent"] == round(383 / 97 * 100, 1)
    text = memorandum_text(memo)
    assert "Incremental revenue" in text and "not permitted" in text
    assert check_claims(text, ClaimContext(evidence=Level.RECONCILED, attribution_tier=2, direct_cost=97,
                                           margin_evidence=True)) == []


def test_purge_deletes_only_inside_the_engagements_folder(db, tmp_path):
    ledger = Ledger(db)
    folder = tmp_path / "engagements" / "E1"
    (folder / "inputs").mkdir(parents=True)
    (folder / "inputs" / "log.csv").write_text("x")
    ledger.open_engagement(eid="E1", client="c", offer="missed_calls", at=T0, tz="UTC", folder="engagements/E1",
                           input_sha256="0" * 64, summary={})
    ledger.open_engagement(eid="E2", client="c", offer="missed_calls", at=T0, tz="UTC", folder="../outside",
                           input_sha256="0" * 64, summary={})
    (tmp_path.parent / "outside").mkdir(exist_ok=True)
    ledger.delivered("E1", T0)
    ledger.delivered("E2", T0)
    assert ledger.purge(T0 + timedelta(days=6, seconds=-1), tmp_path) == []
    assert ledger.purge(T0 + timedelta(days=6), tmp_path) == ["E1", "E2"]
    assert not folder.exists() and (tmp_path.parent / "outside").exists()


# ---- the software has no way to send ------------------------------------------------------------

ALLOWED_IMPORTS = {"__future__", "argparse", "base64", "collections", "contextlib", "csv", "dataclasses", "datetime",
                   "enum", "hashlib", "heapq", "hmac", "html", "io", "json", "math", "os", "pathlib", "re", "secrets",
                   "shutil", "sqlite3", "statistics", "sys", "time", "zlib", "zoneinfo"}
# The local web view may listen on this device, in one file, and read an address. It may not connect to anything.
ONLY_IN = {"serve.py": {"threading": None,
                        "http.server": {"BaseHTTPRequestHandler", "HTTPServer", "ThreadingHTTPServer"}},
           "web.py": {"urllib.parse": {"parse_qsl", "quote", "urlencode", "urlsplit"}}}
PROCESS_CALLS = {"system", "popen", "fork", "forkpty", "posix_spawn", "posix_spawnp", "startfile", "execl", "execle",
                 "execlp", "execlpe", "execv", "execve", "execvp", "execvpe", "spawnl", "spawnle", "spawnlp",
                 "spawnlpe", "spawnv", "spawnve", "spawnvp", "spawnvpe"}


def test_the_software_has_no_way_to_send():
    """It never sends, calls, texts, charges or files anything: nothing that can connect out, send mail or
    start a process is imported. A new import has to be added to the lists above on purpose."""
    package = Path(__file__).resolve().parents[1] / "revenue_os"
    files = sorted(package.rglob("*.py"))
    assert len(files) > 20
    for path in files:
        special = ONLY_IN.get(path.name, {}) if path.parent == package else {}
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"), str(path))):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    assert alias.name.split(".")[0] in ALLOWED_IMPORTS or special.get(alias.name, 0) is None, \
                        "%s imports %s" % (path.name, alias.name)
            elif isinstance(node, ast.ImportFrom) and not node.level:
                if special.get(node.module):
                    assert {a.name for a in node.names} <= special[node.module], "%s: %s" % (path.name, node.module)
                    continue
                assert (node.module or "").split(".")[0] in ALLOWED_IMPORTS, "%s imports %s" % (path.name, node.module)
                if node.module == "os":
                    assert not {a.name for a in node.names} & PROCESS_CALLS, "%s imports a process call" % path.name
            elif isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name) and node.value.id == "os":
                assert node.attr not in PROCESS_CALLS, "%s calls os.%s" % (path.name, node.attr)
            elif isinstance(node, ast.Attribute) and node.attr in ("connect", "connect_ex", "create_connection"):
                assert isinstance(node.value, ast.Name) and node.value.id == "sqlite3", "%s connects out" % path.name
            elif isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
                assert node.func.id not in ("__import__", "eval", "exec"), "%s calls %s" % (path.name, node.func.id)
