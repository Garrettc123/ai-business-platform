"""The $97 missed-call list: matching, ordering, and saying only what the log shows."""
import pytest

from revenue_os.offers import missed_calls as M

RINGCENTRAL = """Call Log Report
"Dec 1, 2026 - Dec 15, 2026"
Type,Phone Number,Name,Date,Time,Action,Action Result,Direction,Duration
Voice,(817) 555-0142,,Tue 12/01/2026,10:14 AM,Phone Call,Missed,Incoming,0:00:00
Voice,(817) 555-0142,,Tue 12/01/2026,11:02 AM,Phone Call,Voicemail,Incoming,0:00:40
Voice,(817) 555-0142,,Wed 12/02/2026,8:30 AM,Phone Call,Missed,Incoming,0:00:00
Voice,(817) 555-0177,,Thu 12/03/2026,4:52 PM,Phone Call,Missed,Incoming,0:00:00
Voice,(817) 555-0177,,Fri 12/04/2026,9:00 AM,Phone Call,Missed,Incoming,0:00:00
Voice,(682) 555-0119,,Sat 12/05/2026,8:31 AM,Phone Call,No Answer,Incoming,0:00:00
Voice,(817) 555-0163,,Mon 12/07/2026,1:05 PM,Phone Call,Missed,Incoming,0:00:00
Voice,(817) 555-0163,,Mon 12/07/2026,3:05 PM,Phone Call,Call connected,Outgoing,0:02:10
Voice,(214) 555-0101,,Mon 12/07/2026,3:30 PM,Phone Call,Accepted,Incoming,0:05:00
Voice,(214) 555-0188,,Tue 12/08/2026,9:15 AM,Phone Call,Missed,Incoming,0:00:00
Voice,(214) 555-0188,,Tue 12/08/2026,9:40 AM,Phone Call,Accepted,Incoming,0:03:00
Voice,Anonymous,,Wed 12/09/2026,7:00 PM,Phone Call,Missed,Incoming,0:00:00
Voice,(940) 555-0123,,Thu 12/10/2026,10:00 AM,Phone Call,Missed,Incoming,0:00:00
Voice,(940) 555-0123,,Thu 12/10/2026,10:00 AM,Phone Call,Call connected,Outgoing,0:01:00
Voice,8.17555E+09,,Fri 12/11/2026,2:00 PM,Phone Call,Missed,Incoming,0:00:00
Voice,(817) 555-0199,,someday,2:00 PM,Phone Call,Missed,Incoming,0:00:00
"""


def test_the_list_matches_the_offer_page_example():
    out = M.check_log(RINGCENTRAL, source="rc.csv", tz="America/Chicago")
    assert out["status"] == "ok"
    rows = [(e["display"], e["times_text"], e["latest_text"]) for e in out["no_callback"]]
    assert rows == [("(817) 555-0142", "called 3 times", "Wed Dec 2, 8:30 AM"),
                    ("(817) 555-0177", "called twice", "Fri Dec 4, 9:00 AM"),
                    ("(682) 555-0119", "called once", "Sat Dec 5, 8:31 AM")]
    assert out["no_callback"][0]["voicemail"] is True
    back = {e["display"]: e for e in out["called_back"]}
    assert back["(817) 555-0163"]["returned_text"] == "returned in 2 hours"
    assert back["(817) 555-0163"]["how"] == "you called back"
    assert back["(214) 555-0188"]["how"] == "they called again and got through"
    assert [e["display"] for e in out["check"]] == ["(940) 555-0123"]
    assert out["withheld"]["missed"] == 1
    reasons = {u["row"]: u["reason"] for u in out["unreadable"]}
    assert "spreadsheet shortened" in reasons[18] and reasons[19] == "can't read the date and time"
    assert out["coverage"]["text"] == "Tue Dec 1 to Thu Dec 10, 2026 (Central time)"
    assert out["counts"]["missed"] == 10 and out["counts"]["unreadable"] == 2


def test_findings_point_at_the_rows_and_never_claim_more_than_the_log():
    out = M.check_log(RINGCENTRAL, source="rc.csv")
    first = out["findings"][0]
    assert first.kind == "no_callback" and first.subject == "(817) 555-0142"
    assert [str(e) for e in first.evidence] == ["rc.csv#L4", "rc.csv#L5", "rc.csv#L6"]
    assert set(first.cues) >= {"repeat_caller", "voicemail"}
    text = " ".join(f.title + " ".join(f.reasons) for f in out["findings"]).lower()
    assert "never called" not in text and "nobody called" not in text
    assert "no call back in this log" in text
    assert any("different phone" in c for c in out["caveats"])


def test_no_outgoing_calls_means_no_list():
    log = "Date/Time,Direction,From,Status\n2026-12-01 10:14,Incoming,8175550142,Missed\n"
    out = M.check_log(log)
    assert out["status"] == "needs_outgoing_calls" and out["no_callback"] == []
    assert "calls you made" in out["message"]


def test_a_later_answered_call_counts_and_contact_resets_the_count():
    log = ("Date,Time,Type,Number\n12/1/2026,9:00 AM,Missed,817-555-0142\n12/1/2026,9:30 AM,Outgoing,817-555-0142\n"
           "12/2/2026,9:00 AM,Missed,817-555-0142\n12/3/2026,9:00 AM,Outgoing,214-555-0100\n")
    out = M.check_log(log)
    assert [(e["display"], e["times_called"]) for e in out["no_callback"]] == [("(817) 555-0142", 1)]


def test_from_and_to_without_a_direction_column():
    shop = "(817) 555-0100"
    log = "Start Time,From,To,Result\n" + "\n".join([
        "2026-12-01 09:00,(214) 555-0111,%s,Missed" % shop,
        "2026-12-01 09:05,(214) 555-0122,%s,Answered" % shop,
        "2026-12-01 10:00,%s,(214) 555-0122,Answered" % shop,
        "2026-12-01 11:00,(214) 555-0133,%s,Missed" % shop,
        "2026-12-01 11:20,%s,(214) 555-0133,No Answer" % shop])
    out = M.check_log(log)
    assert [e["display"] for e in out["no_callback"]] == ["(214) 555-0111"]
    assert [e["display"] for e in out["called_back"]] == ["(214) 555-0133"]
    assert any("(817) 555-0100 were read as incoming" in c for c in out["caveats"])


def test_status_read_from_duration_is_marked():
    log = ("datetime,direction,number,duration\n2026-12-01T09:00:00,inbound,+18175550142,0\n"
           "2026-12-01T09:10:00,inbound,+18175550177,95\n2026-12-01T12:00:00,outbound,+12145550100,30\n")
    out = M.check_log(log, tz="UTC")
    assert [e["display"] for e in out["no_callback"]] == ["(817) 555-0142"]
    assert out["no_callback"][0]["from_duration"] is True and "from_duration" in out["findings"][0].cues
    assert any("0 seconds was counted as missed" in c for c in out["caveats"])


def test_dates_without_times_are_not_guessed():
    log = ("Date,Direction,Number,Result\n12/01/2026,Incoming,8175550142,Missed\n"
           "12/02/2026,Outgoing,8175550142,Answered\n")
    out = M.check_log(log)
    assert out["status"] == "empty" and all("no time of day" in u["reason"] for u in out["unreadable"])


def test_a_log_without_the_needed_columns_is_refused():
    with pytest.raises(ValueError, match="No call log columns found"):
        M.check_log("Name,Notes\nA,B\n")


@pytest.mark.parametrize("raw,seconds", [("0:00:40", 40), ("1:05", 65), ("65", 65), ("1m 5s", 65), ("2 min", 120),
                                         ("", None), ("n/a", None)])
def test_durations(raw, seconds):
    assert M.parse_seconds(raw) == seconds
