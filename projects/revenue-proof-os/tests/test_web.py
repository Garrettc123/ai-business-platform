"""The local web view: only this device and only with the key, nothing approved that wasn't read, nothing
a client sent left behind, and nothing on a page that can run or load."""
from __future__ import annotations

import http.client
import re
import threading
import time
from datetime import timedelta
from html import unescape
from urllib.parse import urlencode

import pytest
from test_engine import CLIENT, FILES, NOW, go, proposals

from revenue_os import cli, web
from revenue_os.engine import ApprovalError, Workspace, approve, record_outcome
from revenue_os.serve import HOST, Server

PORT = 8765
DAY = timedelta(days=1)


class Browser:
    """What a browser would send to a running App, without a socket."""

    def __init__(self, home, at=NOW):
        self.now = at
        self.app = web.App(home, port=PORT, clock=lambda: self.now)
        self.headers = {"host": "127.0.0.1:%d" % PORT, "cookie": "%s=%s" % (self.app.cookie, self.app.key)}

    def ask(self, method, target, body=b"", **headers):
        h = {**self.headers, **{k.replace("_", "-"): v for k, v in headers.items()}}
        h = {k: v for k, v in h.items() if v is not None}
        status, sent, content = self.app.refuse(method, target, h) or self.app.handle(method, target, h, body)
        self.sent = dict(sent)
        return status, unescape(content.decode("utf-8"))

    def get(self, target, **query):
        return self.ask("GET", target + ("?" + urlencode(query) if query else ""))

    def post(self, target, **form):
        return self.ask("POST", target, urlencode(form).encode(), origin="http://127.0.0.1:%d" % PORT,
                        content_type="application/x-www-form-urlencoded")

    def upload(self, path, **form):
        parts = ["--XyZ\r\nContent-Disposition: form-data; name=\"%s\"\r\n\r\n%s\r\n" % kv for kv in form.items()]
        head = "--XyZ\r\nContent-Disposition: form-data; name=\"file\"; filename=\"%s\"\r\n" \
               "Content-Type: text/csv\r\n\r\n" % path.name
        body = "".join(parts).encode() + head.encode() + path.read_bytes() + b"\r\n--XyZ--\r\n"
        return self.ask("POST", "/upload", body, origin="http://127.0.0.1:%d" % PORT,
                        content_type="multipart/form-data; boundary=XyZ")

    @staticmethod
    def hidden(text, action):
        """The hidden fields of the form that goes to `action`."""
        form = re.search(r'<form method="post" action="%s".*?</form>' % action, text, re.S).group(0)
        return dict(re.findall(r'<input type="hidden" name="([^"]*)" value="([^"]*)">', form))


@pytest.fixture
def home(tmp_path):
    return tmp_path / "home"


@pytest.fixture
def ws(home):
    with Workspace(home) as w:
        yield w


# ---- who may ask ----------------------------------------------------------------------------------

def test_only_the_holder_of_the_key_gets_in(home):
    b = Browser(home)
    assert b.get("/")[0] == 200
    for cookie in (None, "", "other=1", b.app.cookie + "=", b.app.cookie + "=" + "x" * 43, b.app.cookie + "=é"):
        for target in ("/", "/queue", "/file?id=A-1&name=x", "/nothing"):
            assert b.ask("GET", target, cookie=cookie)[0] == 403, cookie
    assert b.ask("GET", "/?key=wrong", cookie=None)[0] == 403
    assert b.ask("GET", "/?key=" + b.app.key, cookie=None)[0] == 303
    assert b.sent["Location"] == "/" and "HttpOnly; SameSite=Strict" in b.sent["Set-Cookie"]
    assert Browser(home).app.key != b.app.key, "a new key every start"


def test_a_site_that_points_its_name_here_is_refused(home):
    b = Browser(home)
    for host in ("evil.example", "evil.example:%d" % PORT, "127.0.0.1", "127.0.0.1:1", "", None):
        assert b.ask("GET", "/", host=host)[0] == 421, host
        assert b.ask("GET", "/?key=" + b.app.key, host=host)[0] == 421, host


def test_a_form_from_anywhere_else_is_refused(home, ws):
    r = go(ws, "receivables")
    [p] = proposals(ws, r["engagement"], "delivery")
    b = Browser(home)
    form = urlencode({"id": p["id"], "sha256": p["payload_sha256"], "by": "founder"}).encode()
    for origin in (None, "null", "https://evil.example", "http://127.0.0.1:9999", "http://127.0.0.1"):
        assert b.ask("POST", "/approve", form, origin=origin)[0] == 403, origin
    assert ws.queue.get(p["id"])["status"] == "pending"
    assert b.get("/approve", id=p["id"], sha256=p["payload_sha256"], by="founder")[0] == 404, "a link can't approve"


def test_no_page_can_run_or_load_anything(home, ws):
    nasty = "<script>alert(1)</script>\"'><img src=x onerror=alert(1)>"
    r = go(ws, "receivables", client=nasty)
    [p] = proposals(ws, r["engagement"], "delivery")
    b = Browser(home)
    for target in ("/", "/queue", "/clients", "/settings", "/proposal?id=" + p["id"],
                   "/engagement?id=" + r["engagement"], "/upload?" + urlencode({"client": nasty, "use": nasty})):
        status, sent, raw = b.app.handle("GET", target, b.headers, b"")
        policy = dict(sent)["Content-Security-Policy"]
        assert status == 200 and b"<script" not in raw and b"<img" not in raw, target
        assert "default-src 'none'" in policy and "unsafe" not in policy and "script-src" not in policy
        assert web.STYLE_HASH in policy and dict(sent)["Cache-Control"] == "no-store"
    b.get("/file", id=p["id"], name=sorted(p["payload"]["files"])[0])
    assert b.sent["Content-Security-Policy"].startswith("sandbox; default-src 'none'")


# ---- reading, approving, recording ----------------------------------------------------------------

def test_a_whole_job_from_the_browser(home, ws):
    ws.set_setting("payment_link_missed_calls", "https://pay.example.com/abc")
    b = Browser(home)
    status, text = b.upload(FILES["missed_calls"], use="intake", client=CLIENT)
    assert status == 200 and "Run it for " + CLIENT in text and ws.ledger.engagements() == []
    assert b.post("/run", **b.hidden(text, "/run"))[0] == 303 and b.sent["Location"] == "/queue"
    [e] = ws.ledger.engagements()
    [p] = proposals(ws, e["id"], "delivery")
    assert p["title"] in b.get("/queue")[1]

    _, text = b.get("/proposal", id=p["id"])
    assert p["payload"]["message"] in text and all(name in text for name in p["payload"]["files"])
    name = sorted(n for n in p["payload"]["files"] if n.endswith(".md"))[0]
    out = home / e["folder"] / "out"
    assert b.get("/file", id=p["id"], name=name)[1] == unescape((out / name).read_text(encoding="utf-8"))
    b.get("/file", id=p["id"], name=name, save="yes")
    assert b.sent["Content-Disposition"].startswith("attachment;")

    same = b.hidden(text, "/approve")
    assert b.post("/approve", **same)[0] == 400, "a person's name is needed"
    assert b.post("/approve", **{**same, "sha256": "0" * 64}, by="founder")[0] == 400
    assert ws.queue.get(p["id"])["status"] == "pending"
    assert b.post("/approve", **same, by="founder")[0] == 303
    assert ws.queue.get(p["id"])["decided_by"] == "founder"
    _, text = b.get("/proposal", id=p["id"])
    assert b.post("/executed", **b.hidden(text, "/executed"), by="founder")[0] == 303
    assert ws.ledger.engagement(e["id"])["delivered_at"]

    _, text = b.get("/engagement", id=e["id"])
    form = b.hidden(text, "/outcome")
    assert b.post("/outcome", **form, outcome="paid", amount="lots", evidence="invoice 12", by="founder")[0] == 400
    assert b.post("/outcome", **form, outcome="booked", amount="", evidence="invoice 12", by="founder")[0] == 303
    [o] = ws.ledger.outcomes()
    assert (o["outcome"], o["recorded_by"], o["amount"]) == ("booked", "founder", None)
    assert ws.queue.audit.verify()[0]


def test_rejecting_from_the_browser(home, ws):
    r = go(ws, "receivables")
    [p] = proposals(ws, r["engagement"], "delivery")
    b = Browser(home)
    _, text = b.get("/proposal", id=p["id"])
    assert b.post("/reject", **b.hidden(text, "/reject"), by=" ")[0] == 400
    with pytest.raises(ApprovalError, match="Say who"):
        ws.queue.reject(p["id"], by=" ", at=NOW)
    assert b.post("/reject", **b.hidden(text, "/reject"), by="founder", note="wrong month")[0] == 303
    assert ws.queue.get(p["id"])["status"] == "rejected"


@pytest.mark.parametrize("change", ["edited", "deleted"])
def test_a_file_changed_after_it_was_drafted_is_never_approved_or_shown(home, ws, change):
    r = go(ws, "receivables")
    [p] = proposals(ws, r["engagement"], "delivery")
    name = sorted(p["payload"]["files"])[0]
    path = home / "engagements" / r["engagement"] / "out" / name
    path.write_text("Pay someone else", encoding="utf-8") if change == "edited" else path.unlink()
    b = Browser(home)
    assert b.get("/file", id=p["id"], name=name)[0] == 400
    assert b.post("/approve", id=p["id"], sha256=p["payload_sha256"], by="founder")[0] == 400
    # The command line refuses the same way.
    assert cli.main(["--home", str(home), "queue", "approve", p["id"], "--by", "founder", "--sha256",
                     p["payload_sha256"]]) == 2
    assert ws.queue.get(p["id"])["status"] == "pending"


def test_nothing_is_approved_on_a_broken_audit_log(home, ws):
    r = go(ws, "receivables")
    [p] = proposals(ws, r["engagement"], "delivery")
    ws.db.execute("UPDATE audit SET detail = '{}' WHERE seq = 1")
    ws.db.commit()
    with pytest.raises(ApprovalError, match="broken at entry 1"):
        approve(ws, p["id"], by="founder", sha256=p["payload_sha256"], at=NOW)
    assert "Stop approving" in Browser(home).get("/")[1]


@pytest.mark.parametrize("name", ["../report.json", "../../../secret.key", "/etc/passwd", "report.json", ""])
def test_only_a_proposals_own_files_are_served(home, ws, name):
    r = go(ws, "receivables")
    [p] = proposals(ws, r["engagement"], "delivery")
    assert Browser(home).get("/file", id=p["id"], name=name)[0] == 400


# ---- files a person adds --------------------------------------------------------------------------

def test_looking_at_a_file_leaves_nothing_on_disk(home, ws, monkeypatch):
    b = Browser(home)
    for use, client in (("intake", CLIENT), ("intake", ""), ("progress", CLIENT), ("paid", CLIENT), ("fees", ""),
                        ("nonsense", CLIENT)):
        b.upload(FILES["receivables"], use=use, client=client)
        assert not any(p.is_file() for p in (home / "uploads").rglob("*")), use
    assert ws.ledger.engagements() == [] and len(b.app.held) == web.MAX_HELD
    held = next(iter(b.app.held))
    late = time.monotonic() + web.HOLD_SECONDS + 1
    monkeypatch.setattr(web.time, "monotonic", lambda: late)
    assert b.post("/run", held=held, use="intake", client=CLIENT)[0] == 400 and b.app.held == {}


def test_a_crash_leaves_no_upload_behind(home):
    (home / "uploads" / "x").mkdir(parents=True)
    (home / "uploads" / "x" / "calls.csv").write_text("555-0100", encoding="utf-8")
    Browser(home)
    assert not (home / "uploads").exists()


def test_lien_notices_stay_blocked_until_the_scope_is_ticked(home, ws):
    b = Browser(home)
    for more, state in (({}, "blocked"), ({"scope_confirmed": "yes"}, "pending")):
        _, text = b.upload(FILES["lien_notices"], use="intake", client=CLIENT)
        assert "The client confirmed in writing" in text
        assert b.post("/run", **b.hidden(text, "/run"), **more)[0] == 303
        eid = next(e["id"] for e in ws.ledger.engagements() if e["offer"] == "lien_notices")
        assert [p["status"] for p in proposals(ws, eid, "delivery") if p["status"] != "expired"] == [state]


def test_a_newer_export_and_payments_are_recorded_only_as_read(home, ws, tmp_path):
    r = go(ws, "receivables")
    due = [d for d in r["decisions"] if d["amount"]][:2]
    for d in due:
        record_outcome(ws, engagement=r["engagement"], finding_key=d["key"], outcome="paid", amount=500.0, by="founder",
                       evidence="client email", at=NOW)
    f = tmp_path / "payments.csv"
    f.write_text("id,Amount,Status,Created date (UTC)\npi_0001,500.00,Paid,2027-01-07 10:00\n", encoding="utf-8")
    b = Browser(home)
    _, text = b.upload(f, use="paid", client=CLIENT)
    assert "more than one fits" in text and "/reconcile" not in text
    _, text = b.post("/again", **b.hidden(text, "/again"), **{"pick:" + due[0]["key"]: "pi_0001"})
    form = b.hidden(text, "/reconcile")
    assert b.post("/reconcile", **{**form, "sha256": "0" * 64}, by="founder")[0] == 400
    assert b.post("/reconcile", **form, by="founder")[0] == 303
    assert sorted(o["level"] for o in ws.ledger.outcomes()) == ["observed", "reconciled"]


def test_settings_and_backup(home, ws):
    go(ws, "receivables")
    b = Browser(home)
    assert b.post("/settings", business_name="", sender="Second Name",
                  payment_link_missed_calls="javascript:alert(1)")[0] == 400
    assert b.post("/settings", business_name="", sender="Second Name", payment_link_missed_calls="")[0] == 303
    assert ws.setting("sender") == "Second Name" and ws.setting("business_name") is None
    ws.set_setting("payment_link_missed_calls", "https://pay.example.com/abc")
    assert "pay.example.com" not in b.get("/settings")[1]
    assert b.post("/backup")[0] == 303 and "Backed up and checked." in b.get("/")[1]
    assert len(list((home / "backups").iterdir())) == 1


# ---- the server -----------------------------------------------------------------------------------

@pytest.fixture
def server(home):
    s = Server(home, 0)
    t = threading.Thread(target=s.run, args=(1,), daemon=True)
    t.start()
    yield s
    s.app.last_used = -10**9
    t.join(5)
    s.server_close()
    assert not t.is_alive(), "it stops when it hasn't been used"


def talk(server, method, target, body=None, **headers):
    c = http.client.HTTPConnection(HOST, server.server_port, timeout=10)
    c.request(method, target, body, {k.replace("_", "-"): v for k, v in headers.items()})
    answer = c.getresponse()
    text = answer.read().decode("utf-8")
    c.close()
    return answer, text


def test_it_listens_on_this_device_only_and_answers(server, capsys):
    assert server.server_address[0] == HOST == "127.0.0.1"
    app = server.app
    assert talk(server, "GET", "/")[0].status == 403
    first, _ = talk(server, "GET", app.address.split(str(server.server_port))[1])
    cookie = first.getheader("Set-Cookie").split(";")[0]
    spare = http.client.HTTPConnection(HOST, server.server_port, timeout=10)
    spare.connect()  # a browser's spare connection must not hold up the next page
    answer, text = talk(server, "GET", "/", cookie=cookie)
    spare.close()
    assert answer.status == 200 and "Nothing is waiting for you" in text
    assert answer.getheader("Cache-Control") == "no-store" and answer.getheader("Server") == "revenue-os "
    assert talk(server, "PUT", "/", cookie=cookie)[0].status == 501
    # Too big is refused from its length, before it is read.
    c = http.client.HTTPConnection(HOST, server.server_port, timeout=10)
    c.putrequest("POST", "/upload")
    for name, value in (("cookie", cookie), ("origin", "http://127.0.0.1:%d" % server.server_port),
                        ("content-length", str(web.MAX_BODY + 1))):
        c.putheader(name, value)
    c.endheaders()
    assert c.getresponse().status == 413
    c.close()
    assert capsys.readouterr().err == "", "nothing is logged"


def test_a_failure_never_shows_its_details(server, monkeypatch, capsys):
    def fail(app, ws, form):
        raise KeyError("a client's phone number")
    monkeypatch.setitem(web.GETS, "/queue", fail)
    answer, text = talk(server, "GET", "/queue", cookie="%s=%s" % (server.app.cookie, server.app.key))
    assert answer.status == 500 and "phone" not in text
    assert "KeyError" in capsys.readouterr().err


def test_the_command(home, capsys, server):
    assert cli.main(["--home", str(home), "web", "--port", "0", "--idle-minutes", "0"]) == 0
    out = capsys.readouterr().out
    assert re.search(r"http://127\.0\.0\.1:\d+/\?key=[\w-]{43}", out) and out.endswith("Stopped.\n")
    assert cli.main(["--home", str(home), "web", "--port", "99999"]) == 2
    assert cli.main(["--home", str(home), "web", "--port", str(server.server_port)]) == 2
