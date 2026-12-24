"""Public use needs the client's written permission and a second person who read this exact memorandum."""
from __future__ import annotations

import pytest
from test_engine import CLIENT, NOW, go, proposals

from revenue_os import cli, publish
from revenue_os.engine import RunError, Workspace, record_outcome
from revenue_os.forget import forget


@pytest.fixture
def ws(tmp_path):
    with Workspace(tmp_path / "home") as w:
        yield w


@pytest.fixture
def eid(ws):
    r = go(ws, "receivables")
    record_outcome(ws, engagement=r["engagement"], finding_key=r["decisions"][0]["key"], outcome="paid", amount=2862.0,
                   by="Founder One", evidence="payment record PR-0001", at=NOW)
    return r["engagement"]


def ready(ws, eid, by="Second Person"):
    m = publish.permit(ws, eid, evidence="client email 2027-01-20", by="Founder One", at=NOW)
    return publish.review(ws, eid, sha256=m["memo_sha256"], by=by, at=NOW)


def test_it_takes_permission_and_a_second_person(ws, eid):
    m = publish.memo(ws, eid, public=True)
    assert m["refused"] and "permission" in m["publish_blocked"]
    with pytest.raises(RunError, match="permission first"):
        publish.review(ws, eid, sha256=m["memo_sha256"], by="Second Person")
    with pytest.raises(RunError, match="written permission"):
        publish.permit(ws, eid, evidence=" ", by="Founder One")
    m = publish.permit(ws, eid, evidence="client email 2027-01-20", by="Founder One", at=NOW)
    assert not m["may_publish"] and "second person" in m["publish_blocked"]
    with pytest.raises(RunError, match="not the memorandum"):
        publish.review(ws, eid, sha256="0" * 64, by="Second Person")
    m = publish.review(ws, eid, sha256=m["memo_sha256"], by="Second Person", at=NOW)
    assert m["may_publish"] and not publish.memo(ws, eid, public=True)["refused"]
    assert ws.queue.audit.verify()[0]


@pytest.mark.parametrize("name", ["Founder One", " founder  ONE ", "system", ""])
def test_the_same_person_cannot_be_the_second(ws, eid, name):
    with pytest.raises(RunError):
        ready(ws, eid, by=name)
    assert not publish.memo(ws, eid)["may_publish"]


def test_anyone_who_worked_on_it_cannot_review_it(ws, eid):
    [p] = proposals(ws, eid, "delivery")
    ws.queue.approve(p["id"], by="Helper Two", sha256=p["payload_sha256"], at=NOW)
    ws.set_setting("sender", "Signer Three")
    for name in ("Helper Two", "Signer Three"):
        with pytest.raises(RunError, match="worked on this engagement"):
            ready(ws, eid, by=name)
    assert ready(ws, eid)["may_publish"]
    # Joining the work after reviewing it cancels the review too.
    ws.queue.audit.append("2027-01-08T00:00:00Z", "Second Person", "executed", p["id"], {})
    assert "also worked" in publish.memo(ws, eid)["publish_blocked"]


def test_a_changed_figure_cancels_the_review(ws, eid):
    assert ready(ws, eid)["may_publish"]
    ws.ledger.set_terms(eid, direct_cost=97.0)
    m = publish.memo(ws, eid, public=True)
    assert m["refused"] and "changed after it was reviewed" in m["publish_blocked"]
    assert publish.review(ws, eid, sha256=m["memo_sha256"], by="Second Person")["may_publish"]


def test_a_client_can_take_it_back(ws, eid):
    ready(ws, eid)
    assert not publish.withdraw(ws, eid, by="Founder One")["may_publish"]
    # Permission given again starts over: the old review doesn't come back with it.
    again = publish.permit(ws, eid, evidence="client email 2027-02-01", by="Founder One")
    assert not again["may_publish"]
    ready(ws, eid)
    forget(ws, client=CLIENT, confirm=CLIENT, by="Founder One")
    assert not publish.memo(ws, eid)["may_publish"]
    with pytest.raises(RunError, match="forgotten"):
        publish.permit(ws, eid, evidence="client email", by="Founder One")


def test_the_commands(ws, eid, capsys):
    home = ["--home", str(ws.home)]
    assert cli.main(home + ["memo", eid, "--public"]) == 3
    assert cli.main(home + ["permission", eid, "--evidence", "client email 2027-01-20", "--by", "Founder One"]) == 0
    capsys.readouterr()
    assert cli.main(home + ["memo", eid]) == 0
    sha = capsys.readouterr().out.split("Memorandum sha256: ")[1].split()[0]
    assert cli.main(home + ["review", eid, "--sha256", sha, "--by", "founder one"]) == 2
    assert cli.main(home + ["review", eid, "--sha256", sha, "--by", "Second Person"]) == 0
    assert cli.main(home + ["memo", eid, "--public"]) == 0
    assert cli.main(home + ["permission", eid, "--withdraw", "--by", "Founder One"]) == 0
    assert cli.main(home + ["memo", eid, "--public"]) == 3
