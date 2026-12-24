"""The local web view: the same work as the command line, from a browser on this device.

It reads, approves and records. It never sends: like everywhere else, a person carries out what they
approved, then marks it done. This file has no network code; serve.py listens, on this device only.

Who may ask:
  - the address printed at the start holds a random key, new each time. It becomes a cookie that page
    scripts can't read and other sites can't use;
  - the request must name this device and port (against a site that points its own name here);
  - a form must come from one of these pages, not from another page or another local program.

What a page may do: nothing is loaded from anywhere, no script runs, and nothing is cached. A file a
person uploads waits in memory for 15 minutes at most, and is written to disk only while it is read,
unless they run it as an engagement.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import re
import secrets
import shutil
import sqlite3
import time
from urllib.parse import parse_qsl, quote, urlencode, urlsplit

from .approvals import APPROVED, BLOCKED, PENDING, ApprovalError, now_utc
from .backup import backup
from .daily import today
from .engine import (DECISIONS, FORGOTTEN, OFFERS, SETTINGS, RunError, Workspace, approve, deliverable, findings,
                     mark_executed, record_outcome, safe_name, status, write_queue_page, zone_of)
from .intake import look, run_all
from .offers.missed_calls import local_text
from .offers.receivables import money_text
from .outcomes import OUTCOMES, REVENUE, OutcomeError
from .payments import STATES as PAYMENT_STATES
from .payments import payments, reconcile
from .progress import STATES as PROGRESS_STATES
from .progress import progress, record
from .render import STYLE, esc
from .rhns.graph import from_ts

MAX_FILE = 10_000_000
MAX_BODY = MAX_FILE + 20_000
HOLD_SECONDS = 15 * 60
MAX_HELD = 3
MORE = """body{overflow-wrap:anywhere}nav{display:flex;flex-wrap:wrap;gap:4px 18px;margin:0 0 20px}nav a{padding:8px 0}
label{display:block;margin:12px 0 4px;font-weight:600}input,select,textarea{margin-top:4px;
font:16px system-ui,sans-serif;width:100%;box-sizing:border-box;padding:10px;border:1px solid #b9c1ce;
border-radius:8px;background:#fff}
input[type=checkbox]{width:22px;height:22px;vertical-align:middle;margin:0 8px 0 0}label.tick{font-weight:400}
button,.button{display:inline-block;font:600 16px system-ui,sans-serif;padding:12px 18px;margin:14px 8px 0 0;
border:0;border-radius:8px;background:#1f5fbf;color:#fff;text-decoration:none}button.quiet{background:#e6e9ef;
color:#1d2430}a{color:#1f5fbf}pre{white-space:pre-wrap;background:#f4f5f8;padding:12px;
border-radius:8px;font-size:14px}.tag{white-space:nowrap}.note{background:#e3f4e8;padding:12px;border-radius:8px}
.bad{background:#fde2e1;padding:12px;border-radius:8px}summary{padding:12px 0;cursor:pointer}
details{border-bottom:1px solid #eef0f4}details form{padding:0 0 16px}"""
CSS = STYLE + MORE
STYLE_HASH = base64.b64encode(hashlib.sha256(CSS.encode("utf-8")).digest()).decode("ascii")
PAGE_POLICY = ("default-src 'none'; style-src 'sha256-%s'; form-action 'self'; frame-ancestors 'none'; "
               "base-uri 'none'" % STYLE_HASH)
FILE_POLICY = "sandbox; default-src 'none'; style-src 'unsafe-inline'; frame-ancestors 'none'"
FRAME = """<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>%s</title><style>%s</style></head><body><nav><a href="/">Today</a><a href="/queue">Queue</a>
<a href="/upload">Add a file</a><a href="/clients">Clients</a><a href="/settings">Settings</a></nav>
%s<h1>%s</h1>%s</body></html>
"""
TYPES = {"html": "text/html; charset=utf-8", "csv": "text/csv; charset=utf-8"}
USES = {"intake": "New work: see what it is, then run it", "progress": "A newer export: see what changed",
        "paid": "This client's payments: see which outcomes they prove", "fees": "Our own payments: see who paid us"}


class App:
    """One running web view. `refuse` decides who may ask; `handle` answers."""

    def __init__(self, home, *, port: int, tz: str = "America/Chicago", clock=now_utc):
        self.home, self.tz, self.clock = home, tz, clock
        self.key = secrets.token_urlsafe(32)
        self.cookie = "revenue_os_%d" % port
        self.hosts = {"127.0.0.1:%d" % port, "localhost:%d" % port}
        self.address = "http://127.0.0.1:%d/?key=%s" % (port, self.key)
        self.held: dict = {}
        self.notice, self.name = "", ""
        self.last_used = time.monotonic()
        with Workspace(home) as ws:
            shutil.rmtree(ws.home / "uploads", ignore_errors=True)  # left by a crash

    # ---- who may ask
    def refuse(self, method: str, target: str, headers: dict):
        """The refusal, or None when this request may go on. Runs before a form's body is read."""
        if headers.get("host", "").lower() not in self.hosts:
            return self.error(421, "This address is not the one the web view was started on.")
        url = urlsplit(target)
        offered = dict(parse_qsl(url.query)).get("key", "")
        if method == "GET" and url.path == "/" and offered:
            if not self._is_key(offered):
                return self.error(403, "That key is not valid. Use the address the terminal shows now.")
            self.last_used = time.monotonic()
            cookie = "%s=%s; Path=/; HttpOnly; SameSite=Strict" % (self.cookie, self.key)
            return self._go("/", [("Set-Cookie", cookie)])
        cookies = dict(c.strip().split("=", 1) for c in headers.get("cookie", "").split(";") if "=" in c)
        if not self._is_key(cookies.get(self.cookie, "")):
            return self.error(403, "Open the full address the terminal shows. It has the key.")
        if method == "POST" and headers.get("origin", "").lower() not in {"http://" + h for h in self.hosts}:
            return self.error(403, "That form was not sent from this page.")
        self.last_used = time.monotonic()
        return None

    def _is_key(self, value: str) -> bool:
        return hmac.compare_digest(value.encode("utf-8"), self.key.encode("utf-8"))

    # ---- what is asked
    def handle(self, method: str, target: str, headers: dict, body: bytes):
        url = urlsplit(target)
        page = (GETS if method == "GET" else POSTS).get(url.path)
        if page is None:
            return self.error(404, "There is no page here.")
        try:
            form = dict(parse_qsl(url.query)) if method == "GET" else read_form(headers.get("content-type", ""), body)
            with Workspace(self.home) as ws:
                return page(self, ws, form)
        except (RunError, OutcomeError, ApprovalError, ValueError) as e:
            return self.error(400, str(e))
        except sqlite3.OperationalError:
            return self.error(503, "The workspace is busy with another command. Try again.")

    # ---- answers
    def page(self, title: str, body: str, code: int = 200):
        notice, self.notice = self.notice, ""
        said = "<p class=\"note\">%s</p>" % esc(notice) if notice else ""
        text = FRAME % (esc(title), CSS, said, esc(title), body)
        return code, _headers("text/html; charset=utf-8", PAGE_POLICY), text.encode("utf-8")

    def error(self, code: int, why: str):
        notice, self.notice = self.notice, ""  # an error never uses up the message of what was done
        answer = self.page("That didn't work", "<p class=\"bad\">%s</p>" % esc(why), code)
        self.notice = notice
        return answer

    def done(self, notice: str, to: str):
        self.notice = notice
        return self._go(to)

    def _go(self, to: str, more: list | None = None):
        return 303, _headers("text/plain; charset=utf-8", PAGE_POLICY) + [("Location", to)] + (more or []), b""

    # ---- uploads
    def hold(self, name: str, raw: bytes) -> str:
        """Keep an uploaded file in memory until the person decides, and never more than a few."""
        self._let_go()
        while len(self.held) >= MAX_HELD:
            self.held.pop(next(iter(self.held)))
        held = secrets.token_urlsafe(16)
        self.held[held] = (time.monotonic(), safe_name(name), raw)
        return held

    def _let_go(self):
        self.held = {k: v for k, v in self.held.items() if time.monotonic() - v[0] < HOLD_SECONDS}

    def with_file(self, ws: Workspace, held: str, use):
        """Call `use(path)` with a held file on disk, and delete it from disk whatever happens."""
        self._let_go()
        if held not in self.held:
            raise RunError("That file is no longer held. Choose it again.")
        _, name, raw = self.held[held]
        folder = ws.home / "uploads" / secrets.token_hex(8)
        folder.mkdir(mode=0o700, parents=True)
        try:
            (folder / name).write_bytes(raw)
            return use(folder / name)
        finally:
            shutil.rmtree(folder)

    def signed(self, form: dict) -> str:
        """The person's name, kept for the next form."""
        by = " ".join(form.get("by", "").split())
        if not by:
            raise RunError("Type your name: every decision is recorded with a person.")
        self.name = by
        return by

    def by_field(self) -> str:
        return field("Your name", "by", self.name, "autocomplete=\"name\" required")


def _headers(kind: str, policy: str) -> list:
    return [("Content-Type", kind), ("Content-Security-Policy", policy), ("Cache-Control", "no-store"),
            ("X-Content-Type-Options", "nosniff"), ("X-Frame-Options", "DENY"), ("Referrer-Policy", "same-origin"),
            ("Cross-Origin-Resource-Policy", "same-origin")]


# ---- forms ----------------------------------------------------------------------------------------

def read_form(kind: str, body: bytes) -> dict:
    """A form's fields as text. An uploaded file is under "file" as (name, bytes)."""
    m = re.fullmatch(r"multipart/form-data;\s*boundary=\"?([0-9A-Za-z'()+_,./:=?-]{1,70})\"?", kind.strip())
    if m is None:
        return dict(parse_qsl(body.decode("utf-8"), keep_blank_values=True))
    out: dict = {}
    for part in (b"\r\n" + body).split(b"\r\n--" + m.group(1).encode("ascii"))[1:-1]:
        head, sep, value = part.partition(b"\r\n\r\n")
        name = re.search(r'\bname="([^"]*)"', head.decode("utf-8", "replace"))
        if not sep or name is None:
            raise RunError("That form could not be read. Try again.")
        file = re.search(r'\bfilename="([^"]*)"', head.decode("utf-8", "replace"))
        out[name.group(1)] = (file.group(1), value) if file else value.decode("utf-8")
    return out


def field(label: str, name: str, value: str = "", more: str = "") -> str:
    """A box to type in. The label wraps it, so each names its own box however many forms a page has."""
    return "<label>%s<input name=\"%s\" value=\"%s\" %s></label>" % (esc(label), esc(name), esc(value), more)


def choice(label: str, name: str, options: list, picked: str = "", more: str = "") -> str:
    return "<label>%s<select name=\"%s\" %s>%s</select></label>" % (
        esc(label), esc(name), more, "".join("<option value=\"%s\"%s>%s</option>" % (
            esc(v), " selected" if v == picked else "", esc(text)) for v, text in options))


def tick(label: str, name: str) -> str:
    return "<label class=\"tick\"><input type=\"checkbox\" name=\"%s\" value=\"yes\">%s</label>" % (
        esc(name), esc(label))


def form_to(action: str, body: str, button: str, hidden: dict | None = None, *, quiet: bool = False,
            upload: bool = False) -> str:
    kept = "".join("<input type=\"hidden\" name=\"%s\" value=\"%s\">" % (esc(k), esc(v))
                   for k, v in (hidden or {}).items())
    kind = " enctype=\"multipart/form-data\"" if upload else ""
    return "<form method=\"post\" action=\"%s\"%s>%s%s<button%s>%s</button></form>" % (
        esc(action), kind, kept, body, " class=\"quiet\"" if quiet else "", esc(button))


def link(path: str, text: str, **query) -> str:
    return "<a href=\"%s\">%s</a>" % (esc(path + ("?" + urlencode(query) if query else "")), esc(text))


# ---- pages ----------------------------------------------------------------------------------------

def today_page(app, ws, form):
    result = today(ws, now=app.clock(), tz=app.tz)
    cards = []
    for i in result["items"]:
        steps = "".join("<p>%s</p>" % s for s in dict.fromkeys(_step(d, i["client"]) for d in i["do"]))
        cards.append("<div class=\"letter\"><span class=\"tag %s\">%s</span> <b>%s</b>%s<p>%s</p>%s</div>" % (
            {"now": "now", "today": "check"}.get(i["band"], ""), esc(i["band"]), esc(i["what"]),
            "<p class=\"muted\">Due %s</p>" % esc(i["due_text"]) if i["due_text"] else "", esc(i["why"]), steps))
    return app.page("Today", "<p class=\"muted\">%s. The software sends nothing; each step is yours to do.</p>%s"
                             "<p class=\"muted\">Prospecting messages checked today: %d of %d. %s</p>%s" % (
                                 esc(result["day"]), "".join(cards) or "<p>Nothing is waiting for you.</p>",
                                 result["prospecting_passed_today"], result["prospecting_daily_limit"],
                                 esc(result["backup_text"]),
                                 form_to("/backup", "", "Back up now", quiet=not result["backup_due"])))


def _step(command: str, client: str | None) -> str:
    """A step from `today` as a link to the page that does it, or as the command when there is none."""
    word = command.split()
    if word[:3] in (["revenue-os", "queue", "show"], ["revenue-os", "queue", "executed"]):
        return link("/proposal", "Open it", id=word[3])
    if word[:2] in (["revenue-os", "findings"], ["revenue-os", "outcome"]):
        return link("/engagement", "Open the findings", id=word[2])
    if word[:2] == ["revenue-os", "progress"]:
        return link("/upload", "Add their newer export", client=client or "", use="progress")
    if word[:2] == ["revenue-os", "payments"]:
        return link("/upload", "Add your payments export", use="fees")
    if word[:2] == ["revenue-os", "settings"]:
        return link("/settings", "Open settings")
    if command.startswith("then run the same file again"):
        return link("/upload", "Then add the same file again", client=client or "")
    return "<code>%s</code>" % esc(command)


def queue_page(app, ws, form):
    rows = {s: "".join("<div class=\"row\"><span class=\"tag %s\">%s</span>%s</div>" % (
        {PENDING: "check", BLOCKED: "now"}.get(s, "ok"), esc(s), link("/proposal", p["title"], id=p["id"]))
        for p in ws.queue.list(s)) for s in (PENDING, APPROVED, BLOCKED)}
    return app.page("Approval queue", "<p class=\"muted\">Nothing here happens until a person approves it and then "
                    "does it.</p><h2>To read</h2>%s<h2>Approved: send these yourself</h2>%s<h2>Blocked</h2>%s" % tuple(
                        rows[s] or "<p>None.</p>" for s in (PENDING, APPROVED, BLOCKED)))


def proposal_page(app, ws, form):
    p = ws.queue.get(form.get("id", ""))
    files = "".join("<li>%s · %s</li>" % (link("/file", name, id=p["id"], name=name),
                                          link("/file", "download", id=p["id"], name=name, save="yes"))
                    for name in sorted(p["payload"].get("files") or {}))
    body = ["<p><span class=\"tag\">%s</span> %s · expires %s</p>" % (
        esc(p["status"]), link("/engagement", p["engagement"], id=p["engagement"]),
        esc(local_text(from_ts(p["expires_at"]), zone_of(app.tz)))),
        "<p>%s</p>" % esc(p["payload"].get("summary", ""))]
    if p["violations"]:
        body.append("<div class=\"bad\"><b>Blocked.</b> Fix this and run the file again:<ul>%s</ul></div>" % "".join(
            "<li>%s</li>" % esc(v) for v in p["violations"]))
    if p["payload"].get("check_first"):
        n = len(p["payload"]["check_first"])
        body.append("<p>%s</p>" % link("/engagement", "%d finding%s your decision first" % (
            n, " needs" if n == 1 else "s need"), id=p["engagement"]))
    body.append("<h2>The message</h2><pre>%s</pre>" % esc(p["payload"].get("message", "")))
    if files:
        body.append("<h2>The files that go with it</h2><ul>%s</ul>" % files)
    same = {"id": p["id"], "sha256": p["payload_sha256"]}
    note = field("Note (optional; never a client's name)", "note")
    if p["status"] == PENDING:
        body += ["<h2>Your decision</h2>", form_to("/approve", app.by_field(), "Approve exactly this", same),
                 "<details><summary>Reject it</summary>%s</details>" % form_to(
                     "/reject", app.by_field() + note, "Reject", same, quiet=True),
                 "<p class=\"muted\">Content sha256 %s</p>" % esc(p["payload_sha256"])]
    elif p["status"] == APPROVED:
        body += ["<h2>Send it yourself</h2><p>Copy the message and attach the files. When it's sent, record it.</p>",
                 form_to("/executed", app.by_field(), "I sent it", same)]
    return app.page(p["title"], "".join(body))


def file_page(app, ws, form):
    p, name = ws.queue.get(form.get("id", "")), form.get("name", "")
    raw = deliverable(ws, p, name)
    headers = _headers(TYPES.get(name.rpartition(".")[2], "text/plain; charset=utf-8"), FILE_POLICY)
    if form.get("save"):
        headers.append(("Content-Disposition", "attachment; filename*=UTF-8''%s" % quote(name, safe="")))
    elif name.endswith(".csv"):  # shown, not downloaded
        headers[0] = ("Content-Type", "text/plain; charset=utf-8")
    return 200, headers, raw


def approve_form(app, ws, form):
    p = approve(ws, form.get("id", ""), by=app.signed(form), sha256=form.get("sha256", ""), at=app.clock())
    return app.done("Approved. Now send it yourself, then record it here.", "/proposal?" + urlencode({"id": p["id"]}))


def reject_form(app, ws, form):
    ws.queue.reject(form.get("id", ""), by=app.signed(form), at=app.clock(), note=form.get("note", ""))
    write_queue_page(ws)
    return app.done("Rejected.", "/")


def executed_form(app, ws, form):
    mark_executed(ws, form.get("id", ""), by=app.signed(form), at=app.clock())
    return app.done("Recorded as sent.", "/")


def clients_page(app, ws, form):
    clients: dict = {}
    for e in ws.ledger.engagements():
        if e["client"] != FORGOTTEN:
            clients.setdefault(e["client"].lower(), []).append(e)
    parts = ["<h2>%s</h2>%s" % (esc(jobs[-1]["client"]), "".join(
        "<div class=\"row\">%s<span>%s, %s</span></div>" % (
            link("/engagement", e["id"], id=e["id"]), esc(OFFERS[e["offer"]]["name"]),
            "delivered" if e["delivered_at"] else "not delivered") for e in reversed(jobs)))
        for _, jobs in sorted(clients.items())]
    return app.page("Clients", "".join(parts) or "<p>No clients yet.</p>")


def engagement_page(app, ws, form):
    e = ws.ledger.engagement(form.get("id", ""))
    known: dict = {}
    for o in ws.ledger.outcomes(e["id"]):
        known.setdefault(o["finding_key"], []).append(o["outcome"] + (
            " " + money_text(o["amount"]) if o["amount"] else ""))
    parts = ["<p>%s for %s. Fee: %s.</p>" % (esc(OFFERS[e["offer"]]["name"]), esc(e["client"]), esc(
        money_text(e["fee"]) if e["fee"] is not None else "not recorded")), "<p>%s</p>" % " · ".join(
            link("/proposal", "%s (%s)" % (p["title"], p["status"]), id=p["id"])
            for p in ws.queue.list(engagement=e["id"]))]
    items = findings(ws, e["id"])
    options = [("", "Choose")] + [(k, "%s: %s" % (k.replace("_", " "), text)) for k, (_, text) in OUTCOMES.items()]
    for decision in DECISIONS:
        mine = [d for d in items if d["decision"] == decision]
        if not mine:
            continue
        parts.append("<h2>%s (%d)</h2>" % (esc(decision.replace("_", " ").capitalize()), len(mine)))
        for d in mine:
            have = "; ".join(known.get(d["key"], []))
            parts.append("<details><summary>%s%s</summary>%s</details>" % (
                esc(d["title"]), " <span class=\"tag ok\">%s</span>" % esc(have) if have else "", form_to(
                    "/outcome", choice("What happened", "outcome", options, more="required")
                    + field("Amount received (paid or recovered only)", "amount", "", "inputmode=\"decimal\"")
                    + field("Where it's recorded: a payment ID, an invoice, a date. Never a person's name, phone or "
                            "email", "evidence", "", "required") + app.by_field(), "Record it",
                    {"id": e["id"], "finding": d["key"]})))
    return app.page(e["id"], "".join(parts))


def outcome_form(app, ws, form):
    amount = form.get("amount", "").replace("$", "").replace(",", "").strip()
    if amount and form.get("outcome") not in REVENUE:
        raise RunError("An amount goes with paid or recovered only.")
    if amount and not re.fullmatch(r"\d{1,9}(\.\d{1,2})?", amount):
        raise RunError("Write the amount as a number, e.g. 2862.00.")
    record_outcome(ws, engagement=form.get("id", ""), finding_key=form.get("finding", ""),
                   outcome=form.get("outcome", ""), by=app.signed(form), evidence=form.get("evidence", ""),
                   amount=float(amount) if amount else None, at=app.clock())
    return app.done("Recorded.", "/engagement?" + urlencode({"id": form["id"]}))


# ---- files a person adds --------------------------------------------------------------------------

def upload_page(app, ws, form):
    return app.page("Add a file", form_to(
        "/upload", "<label>The CSV file<input type=\"file\" name=\"file\" required></label>"
        + choice("What to do with it", "use", list(USES.items()), form.get("use", "intake"))
        + field("The client's business name (leave empty for our own payments)", "client", form.get("client", ""),
                "autocomplete=\"off\""), "Look at it", upload=True)
        + "<p class=\"muted\">Looking stores nothing. The file goes from this browser to this device, nowhere "
          "else.</p>")


def upload_form(app, ws, form):
    name, raw = form["file"] if isinstance(form.get("file"), tuple) else ("", b"")
    if not raw:
        raise RunError("Choose a file.")
    if len(raw) > MAX_FILE:
        raise RunError("That file is over 10 MB. Export a shorter date range.")
    if form.get("use") not in USES:
        raise RunError("Choose what to do with the file.")
    return show_file(app, ws, {**form, "held": app.hold(name, raw)})


def show_file(app, ws, form):
    """What a held file shows, with the one button that goes on from here."""
    use, client, held = form.get("use", ""), form.get("client", ""), form.get("held", "")
    same = {"held": held, "use": use, "client": client}
    if use == "intake":
        seen = app.with_file(ws, held, lambda path: look(ws, path=path, client=client, now=app.clock(), tz=app.tz,
                                                         options=_options(form)))
        return app.page("What it is", _intake(app, seen, same))
    if use == "progress":
        seen = app.with_file(ws, held, lambda path: progress(ws, path=path, client=client, now=app.clock(), tz=app.tz))
        return app.page("What changed", _progress(app, seen, same))
    seen = app.with_file(ws, held, lambda path: _payments(app, ws, path, form))
    return app.page("Payments", _matches(app, seen, same))


def _options(form: dict) -> dict:
    out: dict = {"scope_confirmed": form.get("scope_confirmed") == "yes",
                 "select": "most_recent" if form.get("most_recent") == "yes" else None}
    for name in ("stale_after_days", "response_target_minutes"):
        if text := form.get(name, "").strip():
            if not re.fullmatch(r"\d{1,6}(\.\d+)?", text):
                raise RunError("Write the team's limits as numbers.")
            out[name] = float(text)
    return out


def _intake(app, seen, same) -> str:
    parts = []
    for i in seen["fits"]:
        parts.append("<div class=\"letter\"><b>%s</b><p>%s</p>%s</div>" % (esc(i["name"]), esc(
            i["needs"] or i["shows"]), "<p class=\"muted\">%s</p>" % ", ".join(
                "%s %d" % (esc(d.replace("_", " ").lower()), i["decisions"][d]) for d in DECISIONS
                if d in i["decisions"]) if i["decisions"] else ""))
    fits = {i["offer"] for i in seen["fits"]}
    ask = ""
    if "lien_notices" in fits:
        ask += tick("The client confirmed in writing: private commercial jobs in Texas with no payment bond, hired by "
                    "a contractor, prime contract from 2022 or later. Without this, the notices stay blocked.",
                    "scope_confirmed")
    if "lead_review" in fits:
        ask += field("The team's own limit for an open lead, in days", "stale_after_days", "", "inputmode=\"decimal\"")
        ask += field("The team's own response target, in minutes", "response_target_minutes", "",
                     "inputmode=\"decimal\"")
        ask += tick("Over 50 leads: review the 50 newest", "most_recent")
    if fits:
        parts.append(form_to("/run", ask, "Run it for %s" % seen["client"], same))
    parts += ["<p class=\"muted\">Not the %s: %s</p>" % (esc(o["name"]), esc(o["why"])) for o in seen["others"]]
    return "".join(parts)


def _progress(app, seen, same) -> str:
    parts = ["<p>%d earlier findings for %s.</p>" % (seen["findings"], esc(seen["client"]))]
    for state, text in PROGRESS_STATES.items():
        mine = [i for i in seen["items"] if i["state"] == state]
        if mine:
            parts.append("<h2>%s (%d)</h2>%s" % (esc(text.capitalize()), len(mine), "".join(
                "<p>%s<br><span class=\"muted\">%s</span></p>" % (esc(i["title"]), esc(i["note"])) for i in mine)))
    if seen["suggested"]:
        parts.append("<h2>Record what the file states</h2><p>%d outcomes, %s paid. It doesn't say why.</p>%s" % (
            len(seen["suggested"]), esc(money_text(seen["paid_amount"])), form_to(
                "/record", app.by_field(), "Record exactly these", {**same, "sha256": seen["suggested_sha256"]})))
    return "".join(parts)


def _payments(app, ws, path, form) -> dict:
    picks = {k[5:]: v for k, v in form.items() if k.startswith("pick:") and v}
    return payments(ws, path=path, client=form.get("client") if form.get("use") == "paid" else None, picks=picks,
                    now=app.clock(), tz=app.tz)


def _matches(app, seen, same) -> str:
    parts = ["<p>%d payments read%s.</p>" % (seen["payments_read"], esc("".join(
        "; %d %s" % (n, why) for why, n in seen["left_out"].items())))]
    ask, picked = "", {}
    for i in seen["items"]:
        parts.append("<div class=\"letter\"><span class=\"tag %s\">%s</span> <b>%s</b><p>%s%s</p></div>" % (
            "ok" if i["payment"] else "check", esc(PAYMENT_STATES[i["state"]]), esc(money_text(i["amount"])),
            esc(i["title"]), esc(": payment %s on %s" % (i["payment"]["id"], i["payment"]["day"])) if i["payment"]
            else ""))
        if i["fits"]:
            ask += choice("Which payment is %s?" % i["title"], "pick:" + i["record"], [("", "Not sure")] + [
                (p["id"], "%s on %s" % (p["id"], p["day"])) for p in i["fits"]])
        if i["state"] == "picked":
            picked["pick:" + i["record"]] = i["payment"]["id"]
    if not seen["items"]:
        parts.append("<p>No payment is waiting to be matched.</p>")
    if ask:
        parts.append(form_to("/again", ask, "Use these", {**same, **picked}, quiet=True))
    if seen["matches"]:
        parts.append(form_to("/reconcile", app.by_field(), "Record %d matched, %s" % (
            len(seen["matches"]), money_text(seen["matched_amount"])),
            {**same, **picked, "sha256": seen["matches_sha256"]}))
    return "".join(parts)


def run_form(app, ws, form):
    def use(path):
        options = _options(form)
        seen = look(ws, path=path, client=form.get("client", ""), now=app.clock(), tz=app.tz, options=options)
        return run_all(ws, seen, path=path, now=app.clock(), tz=app.tz, options=options)
    reports = app.with_file(ws, form.get("held", ""), use)
    app.held.pop(form["held"], None)
    return app.done("Ran %s. Read each one before you approve it." % ", ".join(
        "the " + r["offer_name"] for r in reports), "/queue")


def record_form(app, ws, form):
    by = app.signed(form)

    def use(path):
        seen = progress(ws, path=path, client=form.get("client", ""), now=app.clock(), tz=app.tz)
        return record(ws, seen, sha256=form.get("sha256", ""), by=by, at=app.clock())
    done = app.with_file(ws, form.get("held", ""), use)
    app.held.pop(form["held"], None)
    return app.done("Recorded %d outcomes." % len(done), "/")


def reconcile_form(app, ws, form):
    by = app.signed(form)
    done = app.with_file(ws, form.get("held", ""), lambda path: reconcile(
        ws, _payments(app, ws, path, form), sha256=form.get("sha256", ""), by=by, at=app.clock()))
    app.held.pop(form["held"], None)
    return app.done("Recorded %d payments." % len(done), "/")


# ---- the workspace --------------------------------------------------------------------------------

def settings_page(app, ws, form):
    now = status(ws)["settings"]
    return app.page("Settings", form_to("/settings", "".join(
        field("%s %s" % (text, "Now: %s." % now[key] if now[key] else "Not set."), key, "", "autocomplete=\"off\"")
        for key, text in SETTINGS.items()), "Save what I typed") + "<p class=\"muted\">An empty box changes nothing. "
        "To clear one, use <code>revenue-os settings</code>.</p>")


def settings_form(app, ws, form):
    changed = [key for key in SETTINGS if form.get(key, "").strip()]
    for key in changed:
        ws.set_setting(key, form[key])
    return app.done("Saved." if changed else "Nothing was typed, so nothing changed.", "/settings")


def backup_form(app, ws, form):
    done = backup(ws, at=app.clock())
    if not done["audit_intact"]:
        raise RunError("Backed up, but the audit log is broken at entry %s. Stop approving, and compare the older "
                       "backups. None was deleted." % done["first_bad"])
    return app.done("Backed up and checked.", "/")


GETS = {"/": today_page, "/queue": queue_page, "/proposal": proposal_page, "/file": file_page,
        "/clients": clients_page, "/engagement": engagement_page, "/upload": upload_page, "/settings": settings_page}
POSTS = {"/approve": approve_form, "/reject": reject_form, "/executed": executed_form, "/outcome": outcome_form,
         "/upload": upload_form, "/again": show_file, "/run": run_form, "/record": record_form,
         "/reconcile": reconcile_form, "/settings": settings_form, "/backup": backup_form}
