"""Intake: every example file is recognized, looking stores nothing, and running keeps the order."""
from __future__ import annotations

import json
import shlex

import pytest
from test_engine import CLIENT, FILES, NOW, counts

from revenue_os import cli
from revenue_os.engine import RunError, Workspace
from revenue_os.intake import look, run_all, shell_word


@pytest.fixture
def ws(tmp_path):
    with Workspace(tmp_path / "home") as w:
        yield w


def fits(seen):
    return [i["offer"] for i in seen["fits"]]


@pytest.mark.parametrize("file,offers", [
    ("missed_calls", ["missed_calls"]),
    ("lead_review", ["lead_review"]),
    ("lien_notices", ["lien_notices", "receivables"]),
    ("receivables", ["lien_notices", "receivables"]),
])
def test_each_example_is_recognized_and_nothing_is_stored(ws, file, offers):
    tables = [r[0] for r in ws.db.execute("SELECT name FROM sqlite_master WHERE type = 'table'")]

    def stored():
        return {t: ws.db.execute("SELECT COUNT(*) FROM %s" % t).fetchone()[0] for t in tables}
    before = stored()
    seen = look(ws, path=FILES[file], client=CLIENT, now=NOW)
    assert fits(seen) == offers and len(seen["fits"]) + len(seen["others"]) == 4
    assert all(o["why"] for o in seen["others"])
    assert stored() == before and not (ws.home / "engagements").exists()


def test_what_it_shows_is_what_a_run_finds(ws):
    seen = look(ws, path=FILES["receivables"], client=CLIENT, now=NOW, options={"scope_confirmed": True})
    lien, chase = seen["fits"]
    assert chase["shows"] == "$13,050.00 owed on 6 open invoices; $12,082.00 past due; 7 to chase."
    assert lien["before"] is None and lien["command"].endswith("--scope-confirmed --now 2027-01-07T15:00:00Z")
    assert look(ws, path=FILES["receivables"], client=CLIENT, now=NOW)["fits"][0]["before"].startswith("Texas only.")
    reports = run_all(ws, seen, path=FILES["receivables"], now=NOW, options={"scope_confirmed": True})
    assert [r["offer"] for r in reports] == ["lien_notices", "receivables"]
    assert [counts(r) for r in reports] == [lien["decisions"], chase["decisions"]]
    # Liens ran first, so the chase list links its invoices to their notice dates.
    assert any("harmony.lien_deadline" in d["rules"] for d in reports[1]["decisions"])


def test_an_invoice_list_with_call_like_headings_is_not_a_call_log(ws, tmp_path):
    f = tmp_path / "list.csv"
    f.write_text("Date,Type,Number,Customer,Amount,Status\n10/08/2026,Invoice,1031,Example Builders,3180.00,Open\n",
                 encoding="utf-8")
    assert fits(look(ws, path=f, client=CLIENT, now=NOW)) == ["receivables"]


def test_a_file_no_offer_reads_says_why_for_each(ws, tmp_path):
    f = tmp_path / "menu.csv"
    f.write_text("Dish,Price\nSoup,4\n", encoding="utf-8")
    seen = look(ws, path=f, client=CLIENT, now=NOW)
    assert seen["fits"] == [] and len(seen["others"]) == 4
    with pytest.raises(RunError, match="No offer can read this file"):
        run_all(ws, seen, path=f, now=NOW)


def test_a_long_lead_list_waits_for_the_fifty_to_be_chosen(ws, tmp_path):
    f = tmp_path / "leads.csv"
    f.write_text("Name,Status,Created,Owner\n" + "".join("Lead %d,New,2027-01-05 09:00,\n" % n for n in range(51)),
                 encoding="utf-8")
    seen = look(ws, path=f, client=CLIENT, now=NOW)
    assert fits(seen) == ["lead_review"] and "51 records" in seen["fits"][0]["needs"]
    with pytest.raises(RunError, match="51 records"):
        run_all(ws, seen, path=f, now=NOW)
    options = {"select": "most_recent"}
    seen = look(ws, path=f, client=CLIENT, now=NOW, options=options)
    assert len(run_all(ws, seen, path=f, now=NOW, options=options)) == 1


@pytest.mark.parametrize("text", ["plain.csv", "two words", "Bo's $(rm -rf x) `y`", "", "a\"b", "né"])
def test_a_printed_command_survives_the_shell(text):
    assert shlex.split(shell_word(text)) == [text]


def test_the_command(tmp_path, capsys):
    base = ["--home", str(tmp_path / "home"), "--json", "intake", str(FILES["receivables"]), "--client", CLIENT,
            "--now", "2027-01-07T15:00:00Z"]
    assert cli.main(base) == 0
    assert "reports" not in json.loads(capsys.readouterr().out)
    assert cli.main(base + ["--run"]) == 0
    assert len(json.loads(capsys.readouterr().out)["reports"]) == 2
    menu = tmp_path / "menu.csv"
    menu.write_text("Dish,Price\nSoup,4\n", encoding="utf-8")
    assert cli.main(["--home", str(tmp_path / "home"), "intake", str(menu), "--client", CLIENT]) == 1
    assert "Nothing was stored." in capsys.readouterr().out
