"""Backups are whole, restorable and never hold client files. Forgetting a client leaves no trace of
them in the workspace or its backups, and the audit chain intact."""
from __future__ import annotations

import json
import os
import stat
from datetime import timedelta

import pytest
from test_engine import CLIENT, FILES, NOW, go, proposals

from revenue_os import cli, publish
from revenue_os.backup import KEEP, backup, check, copies, restore
from revenue_os.daily import today
from revenue_os.engine import FORGOTTEN, RunError, Workspace, findings, mark_executed, record_outcome
from revenue_os.forget import about, forget

DAY = timedelta(days=1)
OTHER = "Sample Plumbing Co"


@pytest.fixture
def ws(tmp_path):
    with Workspace(tmp_path / "home") as w:
        yield w


def worked(ws, client=CLIENT):
    """A client with every kind of record: files, findings, an outcome, memory and proposals."""
    reports = [go(ws, offer, client=client, scope_confirmed=True)
               for offer in ("missed_calls", "lien_notices", "receivables", "lead_review")]
    r = reports[2]
    record_outcome(ws, engagement=r["engagement"], finding_key=r["decisions"][0]["key"], outcome="paid", amount=2862.0,
                   by="founder", evidence="payment record PR-0001", at=NOW)
    return reports


def tree(folder) -> bytes:
    """Every file's name and bytes, except the files clients sent (an example's title row names CLIENT)."""
    return b"".join(p.name.encode() + p.read_bytes() for p in sorted(folder.rglob("*"))
                    if p.is_file() and p.parent.name != "input")


# ---- backup and restore ---------------------------------------------------------------------------

def test_a_backup_restores_to_the_same_workspace(ws, tmp_path):
    reports = worked(ws)
    done = backup(ws, at=NOW)
    before = {"engagements": ws.ledger.engagements(), "outcomes": ws.ledger.outcomes(), "memory": ws.graph.counts()}
    got = restore(tmp_path / "new", done["path"], at=NOW + timedelta(hours=1))
    assert got["audit_intact"] and got["run_again"] == sorted(r["engagement"] for r in reports)
    with Workspace(tmp_path / "new") as copy:
        assert {"engagements": copy.ledger.engagements(), "outcomes": copy.ledger.outcomes(),
                "memory": copy.graph.counts()} == before
        # The same key: the same customer is still recognized.
        assert copy.pseudo("phone", "x") == ws.pseudo("phone", "x")
        # Deliverables aren't in a backup, so nothing that needs one can still be approved or sent.
        assert {p["status"] for p in copy.queue.list() if p["payload"].get("files")} == {"expired"}
        assert {p["status"] for p in copy.queue.list() if not p["payload"].get("files")} <= {"pending", "blocked"}
        again = go(copy, "receivables", now=NOW + timedelta(hours=2))
        assert proposals(copy, again["engagement"], "delivery")[-1]["status"] in ("pending", "expired")
        assert any(p["status"] == "pending" for p in proposals(copy, again["engagement"], "delivery"))


def test_a_backup_holds_no_client_files_and_is_owner_only(ws):
    worked(ws)
    path = backup(ws, at=NOW)["path"]
    assert sorted(os.listdir(path)) == ["manifest.json", "revenue_os.db", "secret.key"]
    raw = b"".join((ws.home.__class__(path) / n).read_bytes() for n in os.listdir(path))
    for row in (b"555-01", b"@example.com", b"Avery Example", b"Example Builders", b"Elm St Retail"):
        assert row not in raw, row
    if os.name == "posix":
        assert stat.S_IMODE(os.stat(path).st_mode) == 0o700
        assert stat.S_IMODE(os.stat(path + "/secret.key").st_mode) == 0o600
        assert stat.S_IMODE(os.stat(path + "/revenue_os.db").st_mode) == 0o600


def test_backing_up_purges_first(ws):
    r = go(ws, "receivables")
    done = backup(ws, at=NOW + 8 * DAY)
    assert done["engagements_purged"] == [r["engagement"]]
    assert not (ws.home / "engagements" / r["engagement"]).exists()


@pytest.mark.parametrize("name", ["revenue_os.db", "secret.key", "manifest.json"])
def test_a_damaged_backup_is_refused(ws, tmp_path, name):
    go(ws, "receivables")
    path = tmp_path / "home" / "backups"
    backup(ws, at=NOW)
    [copy] = path.iterdir()
    raw = bytearray((copy / name).read_bytes())
    raw[len(raw) // 2] ^= 0xFF
    (copy / name).write_bytes(bytes(raw))
    with pytest.raises(RunError):
        check(copy)
    with pytest.raises(RunError):
        restore(tmp_path / "new", copy)
    assert not (tmp_path / "new").exists()


def test_restore_never_overwrites_a_workspace(ws, tmp_path):
    go(ws, "receivables")
    path = backup(ws, at=NOW)["path"]
    with pytest.raises(RunError, match="already holds a workspace"):
        restore(ws.home, path)
    # The command must not create a workspace before it looks for one.
    assert cli.main(["--home", str(tmp_path / "new"), "restore", path]) == 0
    assert cli.main(["--home", str(tmp_path / "new"), "restore", path]) == 2


def test_old_backups_are_dropped_and_nothing_else_is(ws, tmp_path):
    root = tmp_path / "drive"
    with Workspace(tmp_path / "other") as other:
        theirs = backup(other, to=root, at=NOW - 30 * DAY)["path"]
    (root / "revenue-os-20200101-000000").mkdir()   # the right name, but not a backup
    (root / "photos").mkdir()
    for day in range(KEEP + 3):
        done = backup(ws, to=root, at=NOW + day * DAY)
    assert len(copies(ws, root)) == KEEP and len(done["removed"]) == 1
    assert os.path.isdir(theirs) and (root / "photos").is_dir() and (root / "revenue-os-20200101-000000").is_dir()


def test_a_broken_audit_log_keeps_every_older_backup(ws, capsys):
    go(ws, "receivables")
    backup(ws, at=NOW)
    ws.db.execute("UPDATE audit SET detail = '{}' WHERE seq = 1")
    ws.db.commit()
    assert backup(ws, at=NOW + DAY, keep=1)["removed"] == []
    assert cli.main(["--home", str(ws.home), "backup", "--keep", "1"]) == 4
    assert "broken at entry 1" in capsys.readouterr().out


def test_a_failed_backup_leaves_nothing_behind(ws, monkeypatch):
    def fail(_):
        raise RunError("disk trouble")
    monkeypatch.setattr("revenue_os.backup.check", fail)
    with pytest.raises(RunError):
        backup(ws, at=NOW)
    assert list((ws.home / "backups").iterdir()) == [] and copies(ws, ws.home / "backups") == []


def test_a_backup_never_goes_where_the_purge_deletes(ws):
    with pytest.raises(RunError, match="engagements folder"):
        backup(ws, to=ws.home / "engagements" / "x", at=NOW)


def test_today_says_when_a_backup_is_due(ws):
    assert today(ws, now=NOW)["backup_due"] is False, "an empty workspace has nothing to lose"
    go(ws, "receivables")
    assert today(ws, now=NOW)["backup_due"] is True
    backup(ws, at=NOW)
    assert today(ws, now=NOW + DAY)["backup_due"] is False
    late = today(ws, now=NOW + 3 * DAY)
    assert late["backup_due"] is True and "Back up now" in (ws.home / "today.html").read_text(encoding="utf-8")


# ---- forget ---------------------------------------------------------------------------------------

def test_forgetting_a_client_leaves_no_trace_of_them(ws, tmp_path):
    drive = tmp_path / "drive"
    worked(ws)
    keep = worked(ws, client=OTHER)
    first = proposals(ws, go(ws, "missed_calls")["engagement"], "delivery")[0]
    ws.queue.approve(first["id"], by="founder", sha256=first["payload_sha256"], at=NOW)
    mark_executed(ws, first["id"], by="founder", at=NOW)
    ws.ledger.set_terms(first["engagement"], fee=97, margin=0.35, margin_evidence="%s job costing" % CLIENT)
    publish.permit(ws, first["engagement"], evidence="%s email 2027-01-07" % CLIENT, by="founder", at=NOW)
    backup(ws, at=NOW)
    backup(ws, to=drive, at=NOW)
    subjects = {pid for pid, in ws.db.execute("SELECT id FROM kg_nodes")}
    mine = about(ws, CLIENT.lower())
    assert len(mine["engagements"]) == 4 and mine["subjects"] and len(mine["backup_folders"]) == 2
    other = [ws.ledger.engagement(r["engagement"]) for r in keep], findings(ws, keep[2]["engagement"])

    done = forget(ws, client=CLIENT, confirm=CLIENT.upper(), by="founder", at=NOW + timedelta(hours=1))
    assert len(done["backups_deleted"]) == 2
    for place in (ws.home, drive):
        held = tree(place).lower()
        assert CLIENT.lower().encode() not in held, place
        assert held.count(OTHER.lower().encode()) or place == drive
        for eid in mine["engagements"]:
            assert not (ws.home / "engagements" / eid).exists()
    left = {pid for pid, in ws.db.execute("SELECT id FROM kg_nodes")}
    assert len(subjects) - len(left) == mine["subjects"] + 4, "their subjects and four engagements"
    assert not ws.db.execute("SELECT 1 FROM kg_facts WHERE source IN (%s)" % ",".join("?" * 4),
                             mine["engagements"]).fetchall()
    assert [n for n, in ws.db.execute("SELECT name FROM models")] == [ws.model_name("receivables", OTHER)]
    # The other client is untouched, the chain holds, and our own books keep the fee.
    assert ([ws.ledger.engagement(r["engagement"]) for r in keep], findings(ws, keep[2]["engagement"])) == other
    assert ws.queue.audit.verify()[0]
    book = ws.ledger.engagement(first["engagement"])
    assert (book["client"], book["fee"], book["margin"], book["input_sha256"]) == (FORGOTTEN, 97, None, "")
    # The log still matches the proposal it names.
    assert ws.queue.get(first["id"])["payload_sha256"] == first["payload_sha256"]
    assert ws.queue.get(first["id"])["status"] == "executed"
    assert {i["client"] for i in today(ws, now=NOW + 2 * DAY)["items"]} == {OTHER}


def test_deleted_rows_do_not_linger_in_the_database_file(ws):
    """Two ways, each enough alone: deleted rows are overwritten, and forgetting rewrites the file, which also
    clears rows deleted by a version that didn't overwrite them."""
    assert ws.db.execute("PRAGMA secure_delete").fetchone() == (1,)
    ws.db.execute("PRAGMA secure_delete=OFF")
    worked(ws)
    forget(ws, client=CLIENT, confirm=CLIENT, by="founder", at=NOW)
    assert CLIENT.encode() not in (ws.home / "revenue_os.db").read_bytes()


def test_a_forgotten_client_can_come_back_as_a_new_one(ws):
    r = go(ws, "missed_calls")
    record_outcome(ws, engagement=r["engagement"], finding_key=r["decisions"][0]["key"], outcome="spam", by="founder",
                   evidence="call notes", at=NOW)
    forget(ws, client=CLIENT, confirm=CLIENT, by="founder", at=NOW + DAY)
    fresh = go(ws, "missed_calls", now=NOW + 2 * DAY)
    assert fresh["decision_counts"] == r["decision_counts"], "nothing about them is remembered"


def test_forgetting_needs_the_name_again_and_a_person(ws):
    go(ws, "receivables")
    before = tree(ws.home)
    for client, confirm, by in ((CLIENT, OTHER, "founder"), (CLIENT, CLIENT, " "), (OTHER, OTHER, "founder")):
        with pytest.raises(RunError):
            forget(ws, client=client, confirm=confirm, by=by, at=NOW)
    assert tree(ws.home) == before
    with pytest.raises(RunError, match="asked to be forgotten"):
        go(ws, "receivables", client=FORGOTTEN)


def test_the_audit_log_never_names_a_client(ws):
    """Its entries can't be removed, so nothing the software writes there may name one."""
    worked(ws)
    backup(ws, at=NOW)
    assert CLIENT not in json.dumps(ws.queue.audit.entries())
    p = proposals(ws, go(ws, "receivables")["engagement"], "delivery")[0]
    ws.queue.reject(p["id"], by="founder", at=NOW, note="%s changed their mind" % CLIENT)
    assert len(about(ws, CLIENT)["log_entries_naming_them"]) == 1, "a note a person typed is reported"


def test_the_commands(tmp_path, capsys):
    home = ["--home", str(tmp_path / "home")]
    assert cli.main(home + ["run", "receivables", str(FILES["receivables"]), "--client", CLIENT]) == 0
    assert cli.main(home + ["backup"]) == 0
    assert "Backed up and checked" in capsys.readouterr().out
    assert cli.main(home + ["forget", "--client", CLIENT]) == 0
    shown = capsys.readouterr().out
    assert "To do it: revenue-os --home %s forget --client 'Example Electric LLC' --confirm 'Example Electric LLC'" \
        % home[1] in shown
    assert cli.main(home + ["forget", "--client", CLIENT, "--confirm", "yes", "--by", "founder"]) == 2
    assert cli.main(home + ["forget", "--client", CLIENT, "--confirm", CLIENT, "--by", "founder"]) == 0
    assert "Deleted 1 backup that held them" in capsys.readouterr().out
    assert cli.main(home + ["forget", "--client", CLIENT]) == 2
