"""Get-Paid: due dates, days late, the chase-first order, retainage and message drafts."""
from datetime import date

import pytest

from revenue_os.offers import receivables as G

TODAY = date(2026, 12, 16)
OPEN_INVOICES = """Open Invoices
As of December 16, 2026
Customer,Job,Invoice #,Invoice Date,Due Date,Terms,Amount,Open Balance,Retainage,Retainage Release Date,Type
Brazos Builders,Elm St Retail,1042,11/01/2026,,Net 30,"4,200.00","4,200.00",420.00,,Invoice
Brazos Builders,Elm St Retail,1031,09/15/2026,10/15/2026,Net 30,"1,800.00","1,800.00",,,Invoice
Trinity GC,Warehouse 9,1029,10/02/2026,,,950.00,950.00,,,Invoice
Trinity GC,Warehouse 9,1017,06/01/2026,07/01/2026,Net 30,"2,300.00","2,300.00",230.00,11/30/2026,Invoice
Lone Star Constructors,Pecan Plaza,1011,12/10/2026,,Net 15,640.00,640.00,,,Invoice
Lone Star Constructors,Pecan Plaza,,11/20/2026,,,-120.00,-120.00,,,Credit Memo
Ridge GC,Tower A,1003,08/01/2026,08/31/2026,Net 30,"3,100.00",0.00,,,Invoice
Ridge GC,Tower A,1004,08/15/2026,,Due on receipt,500.00,500.00,,,Invoice
TOTAL,,,,,,,"$9,770.00",,,
"""


@pytest.fixture
def chased():
    read = G.read_invoices(OPEN_INVOICES, today=TODAY, source="open.csv")
    return read, G.chase_list(read, today=TODAY)


def test_due_dates_and_days_late(chased):
    read, _ = chased
    inv = {i["number"]: i for i in read["invoices"]}
    assert inv["1042"]["due_date"] == "2026-12-01" and inv["1042"]["days_late"] == 15
    assert inv["1042"]["due_now"] == 3780.0 and inv["1042"]["retainage"] == 420.0
    assert inv["1029"]["due_date"] == "2026-11-01" and inv["1029"]["assumptions"] == [
        "No due date or terms in the list; Net 30 assumed."]
    assert inv["1004"]["due_date"] == "2026-08-15" and inv["1004"]["days_late"] == 123
    assert inv["1011"]["days_late"] == 0 and inv["1011"]["days_until_due"] == 9
    assert "1003" not in inv
    reasons = {s["row"]: s["reason"] for s in read["skipped"]}
    assert reasons[9] == "not an invoice (Credit Memo)" and reasons[10] == "nothing owed"


def test_chase_first_order_and_tiers(chased):
    _, out = chased
    order = [(i["kind"], i["invoice"]["number"], i["tier"]) for i in out["chase_first"]]
    assert order == [("invoice", "1017", "final"), ("invoice", "1042", "reminder"), ("invoice", "1031", "firm"),
                     ("invoice", "1004", "final"), ("invoice", "1029", "second"), ("retainage", "1017", "reminder")]
    assert out["chase_first"][0]["priority"] == round(2070 * (1 + 120 / 30), 2)
    s = out["summary"]
    assert s["owed"] == 10390.0 and s["retainage_held"] == 650.0 and s["not_yet_due"] == 640.0
    assert s["past_due"] == 9100.0 and s["by_age"]["over 90 days"] == 2570.0


def test_findings_carry_the_amount_from_the_list(chased):
    _, out = chased
    f = out["findings"][0]
    assert f.kind == "chase_invoice" and f.amount == 2070.0 and f.due == "2026-07-01"
    assert str(f.evidence[0]) == "open.csv#L7" and f.level.label == "observed"
    assumed = next(x for x in out["findings"] if x.data["row"] == 6)
    assert assumed.level.label == "estimated" and "assumed_terms" in assumed.cues
    assert any(x.kind == "retainage_due" for x in out["findings"])


def test_messages_keep_unknowns_as_placeholders(chased):
    _, out = chased
    final = out["chase_first"][0]
    text = G.draft_message(final)
    assert "{contact}" in text and "{pay_by}" in text and "$2,070.00" in text and "168 days past due" in text
    done = G.draft_message(final, sender="Pat, Example Electric", contact="Sam", pay_how="Pay by check or ACH.",
                           pay_by="January 8, 2027")
    assert "{" not in done
    reminder = G.draft_message(out["chase_first"][1], sender="Pat")
    assert reminder.startswith("Hi {contact}, following up on invoice 1042") and "15 days past due" in reminder
    retainage = G.draft_message(out["chase_first"][5], sender="Pat")
    assert "the retainage on invoice 1017" in retainage and "$230.00" in retainage


@pytest.mark.parametrize("raw,days", [("Net 30", 30), ("net30", 30), ("2% 10 Net 30", 30), ("Due on receipt", 0),
                                      ("N15", 15), ("45 days", 45), ("", None), ("whenever", None)])
def test_terms(raw, days):
    assert G.parse_terms(raw) == days


def test_a_list_without_invoice_columns_is_refused():
    with pytest.raises(ValueError, match="No invoice columns found"):
        G.read_invoices("Name,Notes\nA,B\n", today=TODAY)
