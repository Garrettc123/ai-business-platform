"""The engagement cycle: one client file in; deliverables, decisions and proposals out.

    perceive    the offer engine reads the file and reports findings with row-level evidence  (REASON)
    navigate    best-first evidence search over the findings under a step budget           (NAVIGATION)
      memory      earlier outcomes about the same subject (spam, already handled, paid)
      relate      facts about the same subject from the client's other engagements         (HARMONY)
      estimate    the learned layer's p_recover; it can only add doubt, and only when mature
    decide      production rules per offer, adjusted by memory, relations and the estimate
    check       evidence level, scope, deadlines, data quality, memory, the estimate        (STANDARDS)
    deliberate  every decision carries its checks, its main doubt and what would change it
    remember    subjects become keyed pseudonyms in the knowledge graph (never raw values)
    act         client deliverables are written; anything that leaves the building is a proposal
    reflect     one episode per run, drift against earlier runs, procedural statistics      (FEEDBACK)

The software never sends, calls, texts, charges or files anything. It drafts, ranks and records;
a person approves each proposal by the hash of its exact content, carries it out, and records it.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from . import render
from .approvals import (APPROVED, BLOCKED, EXECUTED, OPEN, PENDING, ApprovalError, ApprovalQueue, now_utc,
                        payload_hash)
from .evidence import Level, epoch_ms
from .findings import Finding
from .offers import lead_review as lr
from .offers import lien_notices as ln
from .offers import receivables as rv
from .offers.missed_calls import check_log, none_waiting, normalize_number
from .outcomes import KEPT_DAYS, OUTCOMES, Ledger, OutcomeError
from .rhns.deliberation import Check, deliberate
from .rhns.episodes import Episodes
from .rhns.graph import KnowledgeGraph, from_ts, ts
from .rhns.learner import DOUBT_BELOW, MIN_NEGATIVES, MIN_POSITIVES, ModelStore, feature_names, hash_features
from .rhns.procedural import ProceduralMemory
from .rhns.search import StepBudget, best_first
from .rhns.store import connect, private, pseudonym, workspace_secret
from .standards import ActionClass, Contact, Violation, check_outreach
from .tables import MAX_BYTES

RECOVER_NOW, NEEDS_HUMAN, WATCH, SKIP = "RECOVER_NOW", "NEEDS_HUMAN", "WATCH", "SKIP"
DECISIONS = (RECOVER_NOW, NEEDS_HUMAN, WATCH, SKIP)
OFFERS = {
    "missed_calls": {"code": "MC", "name": "Missed-call list", "price": 97},
    "lead_review": {"code": "LR", "name": "Lead Follow-Up Review", "price": 497},
    "lien_notices": {"code": "LN", "name": "Texas lien notice dates", "price": 79},
    "receivables": {"code": "GP", "name": "Get-Paid chase list", "price": 19},
}
POSITIVE = ("paid", "recovered", "booked")
NEGATIVE = ("already_handled", "not_a_job", "spam", "lost", "written_off")  # no_answer is not an end state
NOT_A_LEAD = ("spam", "not_a_job")
FINDING_TTL_DAYS, OUTCOME_TTL_DAYS = 180, 365
DEFAULT_BUSINESS = "Garcar Enterprise"
FORGOTTEN = "(forgotten)"   # the client's name on an engagement they asked us to forget
SCHEMA = """
CREATE TABLE IF NOT EXISTS decisions (
    engagement TEXT NOT NULL, finding_key TEXT NOT NULL, offer TEXT NOT NULL, kind TEXT NOT NULL,
    decision TEXT NOT NULL, rules TEXT NOT NULL, cues TEXT NOT NULL, identities TEXT NOT NULL,
    priority REAL NOT NULL, amount REAL, at TEXT NOT NULL, PRIMARY KEY (engagement, finding_key));
CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT NOT NULL);
"""
SETTINGS = {"business_name": "Business name on every message (default %s)." % DEFAULT_BUSINESS,
            "sender": "Your name, signed on every message.",
            "payment_link_missed_calls": "The payment link sent after a client has seen their missed-call list.",
            "backup_folder": "Where backups go (default: the backups folder in the workspace)."}
DRIFT = {
    "missed_calls": {"missed": (10, "%d missed calls this run, against a usual %g."),
                     "no_callback": (5, "%d missed callers with no call back, against a usual %g.")},
    "lead_review": {"flagged_pct": (20, "%d%% of reviewed leads flagged, against a usual %g%%.")},
    "lien_notices": {"due": (2, "%d jobs need a notice mailed within 10 days, against a usual %g."),
                     "at_stake": (5000, "$%.0f can still get a notice on time, against a usual $%.0f.")},
    "receivables": {"past_due": (5000, "$%.0f past due, against a usual $%.0f."),
                    "chase": (5, "%d invoices to chase, against a usual %g.")},
}


class RunError(ValueError):
    """The file could not be read for this offer; the message says what to ask the client for."""


class Workspace:
    """One founder's private workspace: memory, models, the approval queue, the ledger, engagements."""

    def __init__(self, home):
        self.home = Path(home).expanduser()
        self.home.mkdir(mode=0o700, parents=True, exist_ok=True)
        self.secret = workspace_secret(self.home)
        self.db = connect(self.home / "revenue_os.db")
        # The folder may be one that already existed, open to other accounts. What we put in it never is.
        private(self.home / "engagements", 0o700)
        for page in ("queue.html", "today.html"):
            private(self.home / page)
        self.db.executescript(SCHEMA)
        self.graph = KnowledgeGraph(self.db)
        self.models = ModelStore(self.db)
        self.procedural = ProceduralMemory(self.db)
        self.episodes = Episodes(self.db)
        self.queue = ApprovalQueue(self.db)
        self.ledger = Ledger(self.db)
        self.db.commit()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()

    def close(self):
        self.db.close()

    def pseudo(self, kind: str, value: str) -> str:
        return pseudonym(self.secret, kind, value)

    def setting(self, key: str, default: str | None = None) -> str | None:
        row = self.db.execute("SELECT value FROM settings WHERE key = ?", (key,)).fetchone()
        return row[0] if row else default

    def set_setting(self, key: str, value: str | None):
        if key not in SETTINGS:
            raise ValueError("Unknown setting %s. Settings: %s" % (key, ", ".join(SETTINGS)))
        if value is not None and value.strip() and key.startswith("payment_link") and \
                not re.fullmatch(r"https://[^\s<>\"'\\]+", value.strip()):
            raise ValueError("A payment link must be a single https:// address.")
        if value is None or not value.strip():
            self.db.execute("DELETE FROM settings WHERE key = ?", (key,))
        else:
            self.db.execute("INSERT INTO settings (key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET "
                            "value = excluded.value", (key, value.strip()))
        self.db.commit()

    def signature(self) -> str:
        business = self.setting("business_name", DEFAULT_BUSINESS)
        person = self.setting("sender")
        return "%s, %s" % (person, business) if person else business

    def model_name(self, offer: str, client: str) -> str:
        """Each client's outcomes train their own model, named by pseudonym. Nobody else's are ever loaded for them."""
        return "p_recover:%s|%s" % (offer, self.pseudo("client", client.strip().lower()))

    def learned(self, offer: str) -> dict:
        """How much the offer's models have seen, over every client."""
        found = [self.models.load(name).describe() for name, in self.db.execute(
            "SELECT name FROM models WHERE substr(name, 1, ?) = ?", (len(offer) + 11, "p_recover:%s|" % offer))]
        return {"examples": sum(m["examples"] for m in found), "clients": len(found),
                "mature": sum(bool(m["mature"]) for m in found)}


# ---- input ---------------------------------------------------------------------------------------

def read_text(path) -> str:
    raw = Path(path).read_bytes()
    if len(raw) > MAX_BYTES:
        raise RunError("That file is over 10 MB. Export a shorter date range.")
    if raw[:2] in (b"\xff\xfe", b"\xfe\xff"):
        return raw.decode("utf-16")
    for encoding in ("utf-8-sig", "cp1252"):
        try:
            return raw.decode(encoding)
        except UnicodeDecodeError:
            continue
    return raw.decode("latin-1")


def safe_name(name: str) -> str:
    base = re.sub(r"[^A-Za-z0-9._-]+", "_", Path(name).name).strip("._") or "input.csv"
    return base[:80]


def engagement_id(offer: str, client: str, input_sha256: str, local_day: date) -> str:
    tag = hashlib.sha256(("%s|%s" % (client.strip().lower(), input_sha256)).encode("utf-8")).hexdigest()[:6]
    return "%s-%s-%s" % (OFFERS[offer]["code"], local_day.strftime("%Y%m%d"), tag.upper())


# ---- perceive: one function per offer --------------------------------------------------------------

@dataclass
class Perceived:
    findings: list
    identities: dict                 # finding key -> [(kind, raw value)], pseudonymized before storage
    files: dict                      # deliverable name -> text
    summary: dict
    status: str = "ok"
    message: str = ""
    lien_dates: dict = field(default_factory=dict)   # finding key -> mail-by date for the job


@dataclass
class Cycle:
    ws: Workspace
    eid: str
    offer: str
    client: str
    source: str
    text: str
    now: datetime
    tz: str
    today: date
    options: dict


def _missed_calls(c: Cycle) -> Perceived:
    result = check_log(c.text, source=c.source, tz=c.tz)
    summary = {"status": result["status"], "coverage": (result["coverage"] or {}).get("text"), **result["counts"],
               "no_callback": len(result["no_callback"]), "called_back": len(result["called_back"]),
               "check": len(result["check"])}
    return Perceived(result["findings"], {f.key: [("phone", f.data["number"])] for f in result["findings"]},
                     render.missed_calls(result, c.client), summary, result["status"], result.get("message", ""))


def contact_columns(headers: list) -> tuple[list, list]:
    """(the phone columns, the email columns) of a lead list."""
    return ([h for h in headers if re.search(r"phone|mobile|(?<![a-z])cell(?:ular)?(?![a-z])", h, re.I)],
            [h for h in headers if re.search(r"e-?mail", h, re.I)])


def lead_identities(headers: list, record: dict) -> list:
    """Who a lead record is about: its phone numbers and emails, or its name when it has neither. A record with
    none of them is about nobody we could know again: "row 2" of two lists is not one person."""
    values = record["values"]
    phones, emails = contact_columns(headers)
    ids = [("phone", k) for k in (normalize_number(values.get(h, ""))[1] for h in phones) if k]
    ids += [("email", v) for v in (values.get(h, "").strip().lower() for h in emails) if "@" in v]
    column = lr.column(headers, lr.NAME)
    name = values.get(headers[column], "").strip().lower() if column is not None else ""
    if not ids and name:
        ids.append(("lead", name))
    return ids


def _lead_review(c: Cycle) -> Perceived:
    o = c.options
    try:
        parsed = lr.parse_csv(c.text)
    except ValueError as e:
        if "5,000" in str(e) or "2 MB" in str(e):
            raise RunError("The lead export is too big (over 5,000 rows or 2 MB). Export one lead source or a "
                           "shorter date range; the review covers 50 records.") from None
        raise
    preview = lr.analyze_csv(parsed, now_ms=epoch_ms(c.now), tz=c.tz)
    result = lr.review(parsed, now=c.now, source=c.source, tz=c.tz, stale_after_days=o.get("stale_after_days"),
                       response_target_minutes=o.get("response_target_minutes"), select=o.get("select"))
    rules = lr.follow_up_rules(team=c.client, assign_within_minutes=o.get("assign_within_minutes"),
                               response_target_minutes=o.get("response_target_minutes"), backup=o.get("backup"),
                               stale_after_days=o.get("stale_after_days"), review_cadence=o.get("review_cadence"))
    by_row = {m["row"]: m for m in result["records"]}
    identities = {f.key: lead_identities(parsed["headers"], by_row[f.data["row"]]) for f in result["findings"]}
    count = result["count"]
    summary = {"records_in_file": count["records_in_file"], "records_reviewed": count["records_reviewed"],
               "selection": count["selection"], "flagged": count["flagged"],
               "flagged_pct": round(100 * count["flagged"] / count["records_reviewed"]) if count["records_reviewed"]
               else 0, "flags_by_kind": count["flags_by_kind"], "dates_covered": count["dates_covered"],
               "stale_after_days": count["stale_after_days"],
               "response_target_minutes": count["response_target_minutes"]}
    return Perceived(result["findings"], identities, render.lead_review(result, preview, rules, c.client), summary)


def _lien_notices(c: Cycle) -> Perceived:
    today = c.today.isoformat()
    read = ln.read_aging(c.text)
    jobs = ln.group_jobs(read["invoices"], today)
    findings = ln.findings_for(jobs, source=c.source)
    open_jobs = [j for j in jobs if j["open"]]
    summary = {"invoices": len(read["invoices"]), "jobs": len(jobs), "on_time": len(open_jobs),
               "due": sum(1 for j in open_jobs if j["next"]["status"] == "now"),
               "at_stake": round(sum(j["total"] for j in open_jobs), 2),
               "late": sum(len(j["late"]) for j in jobs), "unassigned": len(ln.unassigned(read["invoices"])),
               "credits": read["credits"], "skipped": read["skipped"],
               "scope_confirmed": bool(c.options.get("scope_confirmed"))}
    dates = {f.key: f.data["mail_by"] for f in findings if f.kind != "notice_late"}
    return Perceived(findings, {f.key: [tuple(x) for x in f.data["identity"]] for f in findings},
                     render.lien_notices(jobs, read, c.client, today), summary, lien_dates=dates)


def invoice_identities(inv: dict) -> list:
    gc, sep, rest = inv["customer"].partition(":")
    customer, job = ln._key(gc), inv["job"] or (rest if sep else "")
    ids = [("customer", customer)] if customer else []
    if customer and ln._key(job):
        ids.append(("job", customer + "|" + ln._key(job)))
    if inv["number"]:
        ids.append(("invoice", customer + "|" + ln._key(inv["number"])))
    return ids


def _receivables(c: Cycle) -> Perceived:
    read = rv.read_invoices(c.text, today=c.today, source=c.source)
    chase = rv.chase_list(read, today=c.today)
    by_row = {inv["row"]: inv for inv in read["invoices"]}
    s = chase["summary"]
    summary = {k: s[k] for k in ("as_of", "invoices_open", "owed", "past_due", "past_due_count", "retainage_held",
                                 "retainage_past_release", "not_yet_due")}
    summary.update(chase=len(chase["all"]), skipped=len(read["skipped"]))
    return Perceived(chase["findings"], {f.key: invoice_identities(by_row[f.data["row"]]) for f in chase["findings"]},
                     render.receivables(chase, c.client), summary)


OWN = {"receivables": ("invoice:",), "lien_notices": ("job:",), "missed_calls": ("phone:",),
       "lead_review": ("phone:", "email:", "lead:")}


def own_subjects(offer: str, pids: list) -> list:
    """The pseudonyms of the thing a finding is about: the invoice, not its customer, whose other invoices are
    their own findings. An outcome is remembered about these only."""
    return [p for p in pids if p.startswith(OWN[offer])]


PERCEIVE = {"missed_calls": _missed_calls, "lead_review": _lead_review, "lien_notices": _lien_notices,
            "receivables": _receivables}


# ---- navigate: best-first evidence search ----------------------------------------------------------

class Lookups:
    """Graph lookups shared by every inquiry in a run: a fact found for one subject is backed up to
    its siblings (another invoice from the same customer, another finding for the same number),
    which then get it without spending a step of their own."""

    def __init__(self, ws: Workspace, at: datetime):
        self.ws, self.at, self.cache = ws, at, {}

    def facts(self, pid: str, kind: str) -> tuple[list, int]:
        if (pid, kind) in self.cache:
            return self.cache[(pid, kind)], 0
        found = self.ws.graph.facts(pid, kind, at=self.at)
        self.cache[(pid, kind)] = found
        return found, 1


class Inquiry:
    STEPS = ("memory", "relate", "estimate")

    def __init__(self, cycle: Cycle, finding: Finding, pids: list, lookups: Lookups, model):
        self.cycle, self.f, self.pids, self.lookups, self.model = cycle, finding, pids, lookups, model
        self.started = self.done = False
        self.next = 0
        self.outcomes: set = set()
        self.seen_before: set = set()
        self.relations: list = []
        self.lien_dates: list = []
        self.lien_passed: list = []   # (deadline, engagement): this invoice's own notice date has passed
        self.p: float | None = None
        self.ended_by: str | None = None
        self.cues = cue_dict(finding)
        confidence = 0.6 if finding.level == Level.ESTIMATED else 1.0
        self.value = finding.priority * confidence

    def step(self, budget) -> int:
        self.started = True
        name = self.STEPS[self.next]
        self.next += 1
        cost = getattr(self, "_" + name)()
        budget.spend(cost)
        ended = name == "memory" and bool(self.outcomes & set(NOT_A_LEAD))
        if ended:
            self.ended_by = name
        self.done = ended or self.next >= len(self.STEPS)
        self.cycle.ws.procedural.step(name, cost, ended)
        return cost

    def _memory(self) -> int:
        cost = 0
        for pid in own_subjects(self.f.offer, self.pids):
            outcomes, spent = self.lookups.facts(pid, "outcome")
            cost += spent
            self.outcomes |= {x["value"] for x in outcomes}
        for pid in self.pids:
            found, spent = self.lookups.facts(pid, "finding")
            cost += spent
            self.seen_before |= {x["source"] for x in found if x["source"] != self.cycle.eid
                                 and x["value"].startswith(self.f.offer + ":")}
        if self.outcomes & set(POSITIVE):
            self.cues["recovered_before"] = 1
        if self.outcomes & set(NEGATIVE):
            self.cues["negative_before"] = 1
        if self.seen_before:
            self.cues["seen_before"] = 1
        return cost

    def _relate(self) -> int:
        cost = 0
        for pid in self.pids:
            found, spent = self.lookups.facts(pid, "finding")
            cost += spent
            for x in found:
                offer = x["value"].split(":", 1)[0]
                if x["source"] != self.cycle.eid and offer != self.f.offer:
                    self.relations.append((offer, x["value"], x["source"]))
            if self.f.offer == "receivables" and pid.startswith("job:"):
                dates, spent = self.lookups.facts(pid, "lien_mail_by")
                cost += spent
                today = self.cycle.today.isoformat()
                self.lien_dates += [(x["value"], x["source"]) for x in dates if x["value"] >= today]
            if self.f.offer == "receivables" and pid.startswith("invoice:"):
                passed, spent = self.lookups.facts(pid, "lien_notice_passed")
                cost += spent
                self.lien_passed += [(x["value"], x["source"]) for x in passed]
        self.relations = sorted(set(self.relations))
        for offer in {r[0] for r in self.relations}:
            self.cues["also_in"] = offer
        if self.lien_passed:
            self.cues["lien_notice_passed"] = 1
        elif self.lien_dates:
            self.cues["lien_deadline"] = 1
        return cost

    def _estimate(self) -> int:
        if not self.model.mature():
            return 0
        self.p = self.model.predict(hash_features(feature_names(self.f.kind, self.cues)))
        return 1


def cue_dict(f: Finding) -> dict:
    """The learned layer's view of a finding: categorical cues only, never the customer's values."""
    cues: dict = {}
    for c in f.cues:
        key, sep, value = c.partition(":")
        cues[key] = value if sep else 1
    cues["level"] = f.level.label
    if f.amount is not None:
        cues["amount"] = next(name for limit, name in ((100, "under_100"), (1000, "100_1k"), (10000, "1k_10k"),
                                                       (float("inf"), "over_10k")) if f.amount < limit)
    return cues


# ---- decide, check, deliberate ----------------------------------------------------------------------

def base_decision(f: Finding, scope_confirmed: bool) -> tuple[str, list]:
    rules = ["%s.%s" % (f.offer, f.kind)]
    if f.offer == "missed_calls":
        decision = RECOVER_NOW if f.kind == "no_callback" else NEEDS_HUMAN
        rules += ["missed_calls.%s" % c for c in f.cues if c in ("repeat_caller", "voicemail", "from_duration")]
    elif f.offer == "lead_review":
        if "date_unreadable" in f.cues:
            decision = NEEDS_HUMAN
            rules.append("lead_review.date_unreadable")
        else:
            decision = RECOVER_NOW if f.priority >= 3 else WATCH
            rules.append("lead_review.%s" % ("check_first" if decision == RECOVER_NOW else "check"))
    elif f.offer == "lien_notices":
        if not scope_confirmed:
            decision = NEEDS_HUMAN
            rules.append("lien_notices.scope_unconfirmed")
        elif f.kind == "notice_due":
            decision = NEEDS_HUMAN if f.data.get("days", 0) < 0 else RECOVER_NOW
            rules += ["lien_notices.mail_by_passed"] if f.data.get("days", 0) < 0 else []
        elif f.kind == "notice_upcoming":
            decision = WATCH
        else:
            decision = NEEDS_HUMAN
    else:
        rank, tier = f.data.get("rank", 0), f.data.get("tier")
        rules.append("receivables.tier:%s" % tier)
        if rank > rv.TOP:
            decision = WATCH
            rules.append("receivables.below_top")
        elif tier == "final":
            decision = NEEDS_HUMAN
            rules.append("receivables.final_notice")
        elif f.level == Level.ESTIMATED and tier in ("friendly", "reminder"):
            decision = NEEDS_HUMAN  # with an assumed due date, an invoice under 31 days may not be late at all
            rules.append("receivables.assumed_due_date")
        else:
            decision = RECOVER_NOW
    return decision, list(dict.fromkeys(rules))


def decide(inq: Inquiry, scope_confirmed: bool) -> tuple[str, list, list, list]:
    """(decision, rules fired, checks, extra reasons)."""
    f = inq.f
    decision, rules = base_decision(f, scope_confirmed)
    base = decision
    extra = []
    if inq.outcomes & set(NOT_A_LEAD):
        decision = SKIP
        rules.append("memory.not_a_lead_before")
        extra.append("Recorded before as %s; left on the client's list, not worked again." % " and ".join(
            sorted(OUTCOMES[o][1] for o in inq.outcomes & set(NOT_A_LEAD))))
    elif "already_handled" in inq.outcomes and decision == RECOVER_NOW:
        decision = WATCH
        rules.append("memory.handled_before")
        extra.append("Recorded before as already handled by the client.")
    if inq.f.kind == "retainage_due" and (inq.lien_passed or inq.lien_dates) and decision != SKIP:
        # Retainage has its own notice rules (s.53.057); neither offer works them out, so link without a date.
        source = (inq.lien_passed or inq.lien_dates)[0][1]
        rules.append("harmony.retainage_notice")
        extra.append("Retainage has its own Texas notice rules, which the lien notice dates (engagement %s) do not "
                     "cover. Ask an attorney about a retainage notice for this job." % source)
    elif inq.lien_passed and decision != SKIP:
        passed = max(inq.lien_passed)
        rules.append("harmony.lien_notice_passed")
        nxt = (" This job's next notice, due %s, leaves it out." % ln.day_text(min(inq.lien_dates)[0])
               if inq.lien_dates else "")
        extra.append("This invoice's own lien notice date passed on %s (engagement %s).%s Ask an attorney before "
                     "relying on a lien for it." % (ln.day_text(passed[0]), passed[1], nxt))
    elif inq.lien_dates and decision != SKIP:
        first = min(inq.lien_dates)
        rules.append("harmony.lien_deadline")
        extra.append("This job also has a lien notice to mail by %s (engagement %s)."
                     % (ln.day_text(first[0]), first[1]))
        if decision == WATCH:
            decision = RECOVER_NOW
    if inq.relations:
        rules.append("harmony.cross_offer")
        extra.append("Also in the client's %s engagement %s." % (
            OFFERS.get(inq.relations[0][0], {}).get("name", inq.relations[0][0]), inq.relations[0][2]))
    if inq.p is not None and inq.p < DOUBT_BELOW and decision == RECOVER_NOW:
        decision = NEEDS_HUMAN
        rules.append("learned.doubt")
    checks = _checks(inq, scope_confirmed, decision)
    if inq.p is not None and inq.p < DOUBT_BELOW and base == RECOVER_NOW:
        inq.cycle.ws.procedural.disagreement(rules[0])
    return decision, list(dict.fromkeys(rules)), checks, extra


def _checks(inq: Inquiry, scope_confirmed: bool, decision: str) -> list:
    f = inq.f
    refs = [str(e) for e in f.evidence]
    shown = ", ".join(refs[:4]) + (" and %d more" % (len(refs) - 4) if len(refs) > 4 else "")
    # Specific doubts first, most important first; the generic evidence level comes after them.
    checks = []
    days = f.data.get("days")
    if f.offer == "lien_notices" and (f.kind == "notice_late" or (days is not None and days < 0)):
        checks.append(Check("deadline", "notice date passed" if f.kind == "notice_late" else "mail-by date passed",
                            "notice deadline %s" % f.data.get("deadline", "unknown"), doubt=True,
                            would_settle="a construction attorney's advice"))
    if f.offer == "lien_notices":
        checks.append(Check("scope", "confirmed" if scope_confirmed else "not confirmed",
                            "private commercial job with no payment bond, hired by a contractor, prime contract "
                            "2022 or later",
                            doubt=not scope_confirmed, would_settle="the client's confirmation of the job type"))
    if f.kind == "check_order":
        checks.append(Check("order", "same minute", "the log can't show which call came first", doubt=True,
                            would_settle="call times with seconds"))
    if "from_duration" in f.cues:
        checks.append(Check("status", "from duration", "no answered/missed status; a 0-second call read as missed",
                            doubt=True, would_settle="the phone system's answered or missed status"))
    if "date_unreadable" in f.cues:
        checks.append(Check("dates", "unreadable", "the created date can't be read", doubt=True,
                            would_settle="the date from the lead system"))
    if f.offer == "receivables" and f.data.get("tier") == "final":
        checks.append(Check("tier", "final notice", "a final demand can end the customer relationship", doubt=True,
                            would_settle="your decision that this invoice gets a final notice"))
    if f.offer == "receivables" and "assumed_terms" in f.cues:
        checks.append(Check("terms", "Net 30 assumed", "no due date or terms in the list", doubt=True,
                            would_settle="the invoice's real due date"))
    settle = {"lien_notices": "the month the work was actually done (the invoice month was used)",
              "receivables": "the invoice's real due date"}.get(f.offer, "the real date from the client")
    checks.append(Check("evidence", f.level.label, shown or "no row reference", doubt=f.level == Level.ESTIMATED,
                        would_settle=settle if f.level == Level.ESTIMATED else ""))
    if not inq.started:
        checks.append(Check("search", "not examined", "the step budget ran out before this finding", doubt=True,
                            would_settle="a run with a larger budget"))
        return checks
    negative = inq.outcomes & set(NEGATIVE)
    checks.append(Check("memory", ", ".join(sorted(inq.outcomes)) or "no earlier outcomes",
                        "%d earlier engagement(s) with this subject" % len(inq.seen_before),
                        doubt=bool(negative) and decision != SKIP, would_settle="a fresh look at this subject"))
    if inq.relations or inq.lien_dates or inq.lien_passed:
        linked = ({"%s %s" % (r[0], r[2]) for r in inq.relations} | {"lien mail-by %s" % d for d, _ in inq.lien_dates}
                  | {"lien notice passed %s" % d for d, _ in inq.lien_passed})
        checks.append(Check("relations", "linked", "; ".join(sorted(linked))))
    model = inq.model
    if inq.p is None:
        checks.append(Check("learned", "not mature", "%d of %d positive and %d of %d negative outcomes recorded" % (
            model.positives, MIN_POSITIVES, model.negatives, MIN_NEGATIVES)))
    else:
        checks.append(Check("learned", "p_recover %.2f" % inq.p, "from %d recorded outcomes" % (
            model.positives + model.negatives), doubt=inq.p < DOUBT_BELOW,
            would_settle="an outcome on this kind of finding"))
    return checks


# ---- act: deliverables and proposals ---------------------------------------------------------------

def cover_note(offer: str, client: str, p: Perceived, signature: str) -> str:
    s = p.summary
    if offer == "missed_calls":
        if p.status == "needs_outgoing_calls":
            return ("Hi %s, thanks for the call log. It has no outgoing calls, so it can't show which missed calls "
                    "were called back. Could you send the log with the calls you made too, for the same dates?"
                    "\n\nThanks,\n%s" % (client, signature))
        if p.status != "ok":
            return ("Hi %s, thanks for the call log. I couldn't read any calls in it. Could you export it again as "
                    "CSV, with the date and time of each call, the phone number, and whether the call was incoming, "
                    "outgoing or missed?\n\nThanks,\n%s" % (client, signature))
        n, withheld = s["no_callback"], s.get("withheld_missed", 0)
        found = ("%d number%s missed you and %s no call back in this log; repeat callers are at the top." % (
            n, "" if n == 1 else "s", "has" if n == 1 else "have") if n else
            none_waiting(missed=s["missed"], check=s["check"], withheld=withheld))
        return ("Hi %s, here is your missed-call list for %s. %s The list can't tell spam apart, and callbacks from "
                "another phone or by text don't show in the log. If the list is useful, I'll send the $97 payment "
                "link separately. I delete your call log within 7 days of receiving it.\n\nThanks,\n%s" % (
                    client, s["coverage"], found, signature))
    if offer == "lead_review":
        return ("Hi %s, here is your Lead Follow-Up Review: the marked lead list (%s), the one-page count and the "
                "written follow-up rules for your team to finish. A flag means review this record; it does not mean "
                "the agent failed to call.\n\nThanks,\n%s" % (client, s["selection"], signature))
    if offer == "lien_notices":
        drafts = " and a notice draft for each job that needs mailing within 10 days" if s["due"] else ""
        n = s.get("unassigned", 0)
        unnamed = (" %d invoice%s no date yet, because the file doesn't name the job and the contractor for %s; please "
                   "send those names." % (n, " has" if n == 1 else "s have", "it" if n == 1 else "them")) if n else ""
        return ("Hi %s, here are the Texas lien notice dates for the invoices you sent%s. Mail each notice by the "
                "date shown.%s This is not legal advice; for anything past its date, talk to a construction "
                "attorney.\n\nThanks,\n%s" % (client, drafts, unnamed, signature))
    return ("Hi %s, here are the invoices to chase first, with a message draft for each one, from friendly to firm. "
            "Read each draft, fill in the blanks and send it yourself.\n\nThanks,\n%s" % (client, signature))


def _propose(ws: Workspace, *, eid: str, title: str, action: ActionClass, payload: dict, at: datetime,
             violations: list) -> dict:
    """Propose unless the same content is already waiting, approved or done (a rerun adds no duplicate)."""
    digest = payload_hash(payload)
    earlier = ws.queue.list(engagement=eid)
    for item in earlier:
        if item["payload_sha256"] == digest and item["status"] in (PENDING, APPROVED, EXECUTED, BLOCKED):
            return item
    new = ws.queue.propose(engagement=eid, title=title, action=action, payload=payload, at=at,
                           violations=violations)
    for item in earlier:  # the same kind of proposal with older content can no longer be approved, or sent
        if item["status"] in OPEN and item["payload"].get("kind") == payload.get("kind"):
            ws.queue.supersede(item["id"], at=at, by_pid=new["id"])
    return new


def _proposals(c: Cycle, p: Perceived, files: dict, check_first: list) -> list:
    ws, out = c.ws, []
    signature = ws.signature()
    note = cover_note(c.offer, c.client, p, signature)
    violations = check_outreach(note, purpose="deliverable", sender=signature)
    if c.offer == "missed_calls" and p.status != "ok":
        payload = {"kind": "request_data", "engagement": c.eid, "offer": c.offer, "client": c.client,
                   "message": note, "summary": "The log can't produce a list yet: %s" % p.message}
        out.append(_propose(ws, eid=c.eid, title="Ask %s for a complete call log" % c.client,
                            action=ActionClass.EXTERNAL_WRITE, payload=payload, at=c.now, violations=violations))
        return out
    if c.offer == "lien_notices" and not p.summary["scope_confirmed"]:
        violations.append(Violation("scope_unconfirmed", "Confirm with the client that each job is private "
                                    "commercial work with no payment bond, that a contractor hired them, and that the "
                                    "prime contract is from 2022 or later; then run again with --scope-confirmed."))
    payload = {"kind": "delivery", "engagement": c.eid, "offer": c.offer, "client": c.client,
               "files": {name: hashlib.sha256(text.encode("utf-8")).hexdigest()
                         for name, text in sorted(files.items())},
               "message": note, "summary": summary_text(c.offer, p.summary), "check_first": check_first}
    if c.offer == "lien_notices":
        payload["scope_confirmed"] = p.summary["scope_confirmed"]
    out.append(_propose(ws, eid=c.eid, title="Send the %s to %s" % (OFFERS[c.offer]["name"], c.client),
                        action=ActionClass.EXTERNAL_WRITE, payload=payload, at=c.now, violations=violations))
    if c.offer == "missed_calls":
        link = ws.setting("payment_link_missed_calls") or "[insert payment link]"
        ask = ("Hi %s, if the missed-call list was useful, here is the $97 payment link: %s\nIf it wasn't, there's "
               "nothing to pay.\n\nThanks,\n%s" % (c.client, link, signature))
        payload = {"kind": "payment_request", "engagement": c.eid, "offer": c.offer, "client": c.client,
                   "amount_usd": OFFERS[c.offer]["price"], "message": ask,
                   "summary": "Send only after the client has seen the list. The software creates no payment."}
        out.append(_propose(ws, eid=c.eid, title="Ask %s for the $97 payment" % c.client,
                            action=ActionClass.COMMERCIAL, payload=payload, at=c.now,
                            violations=check_outreach(ask, purpose="deliverable", sender=signature)))
    return out


def summary_text(offer: str, s: dict) -> str:
    if offer == "missed_calls":
        return "%s: %d missed, %d with no call back in the log, %d called back, %d to check, %d unreadable rows." % (
            s["coverage"], s["missed"], s["no_callback"], s["called_back"], s["check"], s["unreadable"])
    if offer == "lead_review":
        return "%s; %d flagged for review." % (s["selection"], s["flagged"])
    if offer == "lien_notices":
        unnamed = "; %d with no job or contractor named, so no date" % s["unassigned"] if s.get("unassigned") else ""
        return ("%d job(s) can still get a notice (%s); %d need mailing within 10 days; %d invoice(s) past the date%s."
                % (s["on_time"], ln.money_text(s["at_stake"]), s["due"], s["late"], unnamed))
    return "%s owed on %d open invoices; %s past due; %d to chase." % (
        rv.money_text(s["owed"]), s["invoices_open"], rv.money_text(s["past_due"]), s["chase"])


def write_queue_page(ws: Workspace) -> Path:
    items = ws.queue.list()
    waiting = [p for p in items if p["status"] in (PENDING, BLOCKED)]
    recent = [p for p in items if p["status"] not in (PENDING, BLOCKED)][-20:][::-1]
    path = ws.home / "queue.html"
    path.write_text(render.queue_page(waiting, recent), encoding="utf-8")
    private(path)
    return path


# ---- the cycle ------------------------------------------------------------------------------------

def zone_of(tz: str) -> ZoneInfo:
    try:
        return ZoneInfo(tz)
    except (ZoneInfoNotFoundError, ValueError):
        raise RunError("Unknown time zone %s. Use a name like America/Chicago." % tz) from None


DEFAULT_HOME = "~/.garcar-revenue-os"


def default_home() -> Path:
    """The workspace a command opens when --home doesn't name one."""
    return Path(os.environ.get("REVENUE_OS_HOME") or DEFAULT_HOME).expanduser()


def with_home(home, text: str) -> str:
    """The text, with every command in it naming this workspace when it isn't the default: a printed command that
    left it out would open another one."""
    if Path(home).expanduser().absolute() == default_home().absolute():
        return text
    return re.sub(r"\brevenue-os (?=[a-z])", lambda _: "revenue-os --home %s " % shell_word(home), text)


def shell_word(text) -> str:
    """The text as one word for a shell, so a printed command can be pasted as it is."""
    text = str(text)
    plain = text and all(c.isascii() and (c.isalnum() or c in "@%+=:,./-_") for c in text)
    return text if plain else "'%s'" % text.replace("'", "'\"'\"'")


def client_name(client: str) -> str:
    if not client or not client.strip():
        raise RunError("Name the client.")
    if client.strip().lower() == FORGOTTEN:
        raise RunError("%s marks clients who asked to be forgotten. Use a real name." % FORGOTTEN)
    return client.strip()


def client_file(path) -> tuple[str, str]:
    """(the file's text, the sha256 of its bytes)."""
    path = Path(path)
    if not path.is_file():
        raise RunError("No file at %s." % path)
    return read_text(path), hashlib.sha256(path.read_bytes()).hexdigest()


def open_cycle(ws: Workspace, *, offer: str, path, client: str, now: datetime | None = None,
               tz: str = "America/Chicago", options: dict | None = None) -> tuple[Cycle, str]:
    """The checked inputs of one engagement, and the file's sha256. Nothing is stored."""
    if offer not in OFFERS:
        raise RunError("Unknown offer %s. Offers: %s" % (offer, ", ".join(OFFERS)))
    client, zone = client_name(client), zone_of(tz)
    now = (now or now_utc()).astimezone(timezone.utc)
    text, input_sha = client_file(path)
    today = now.astimezone(zone).date()
    eid = engagement_id(offer, client, input_sha, today)
    source = safe_name(Path(path).name)
    return Cycle(ws, eid, offer, client, source, text, now, tz, today, dict(options or {})), input_sha


def perceive(cycle: Cycle) -> Perceived:
    """What the offer engine sees in the file. Reads only."""
    try:
        return PERCEIVE[cycle.offer](cycle)
    except RunError:
        raise
    except ValueError as e:
        raise RunError(str(e)) from None


def run(ws: Workspace, *, offer: str, path, client: str, now: datetime | None = None, tz: str = "America/Chicago",
        options: dict | None = None) -> dict:
    cycle, input_sha = open_cycle(ws, offer=offer, path=path, client=client, now=now, tz=tz, options=options)
    path, client, now, eid = Path(path), cycle.client, cycle.now, cycle.eid
    purge(ws, now)
    received = ws.ledger.received(client, input_sha, now)
    deleted = ws.db.execute("SELECT 1 FROM engagements WHERE id = ? AND purged_at IS NOT NULL", (eid,)).fetchone()
    if not path.is_file() or deleted or received + timedelta(days=KEPT_DAYS) <= now:
        raise RunError("This file came in on %s and is past retention, so it can't be run again. Delete your copy and "
                       "ask the client for a new export." % received.astimezone(zone_of(tz)).date().isoformat())
    perceived = perceive(cycle)

    # The deletion date is on record before the first byte of the client's file is, so a run that fails from
    # here on can't leave a copy that no purge knows about.
    ws.ledger.open_engagement(eid=eid, client=client, offer=offer, at=now, tz=tz,
                              folder="engagements/%s" % eid, input_sha256=input_sha, summary=perceived.summary)
    folder = ws.home / "engagements" / eid
    out_dir = folder / "out"
    for private_dir in (folder.parent, folder, folder / "input"):
        private_dir.mkdir(mode=0o700, exist_ok=True)
    shutil.copyfile(path, folder / "input" / cycle.source)
    if out_dir.exists():
        shutil.rmtree(out_dir)
    out_dir.mkdir(mode=0o700)
    for name, body in perceived.files.items():
        (out_dir / name).write_bytes(body.encode("utf-8"))  # exactly the bytes the proposal's sha256 covers
    with ws.db.together():
        report = _work(ws, cycle, perceived, folder, input_sha)
    write_queue_page(ws)
    return report


def _work(ws: Workspace, cycle: Cycle, perceived: Perceived, folder: Path, input_sha: str) -> dict:
    """Everything a run decides, remembers and proposes. The caller saves all of it, or none."""
    client, offer, now, tz, today, eid, options = (cycle.client, cycle.offer, cycle.now, cycle.tz, cycle.today,
                                                   cycle.eid, cycle.options)

    # NAVIGATION: the most valuable findings get their evidence steps first.
    model = ws.models.load(ws.model_name(offer, client))
    lookups = Lookups(ws, now)
    # Memory is per client: a subject in one client's records is never linked to another client's.
    tenant = client.lower()
    pids = {f.key: [ws.pseudo(kind, "%s|%s" % (tenant, value)) for kind, value in perceived.identities.get(f.key, [])]
            for f in perceived.findings}
    inquiries = [Inquiry(cycle, f, pids[f.key], lookups, model) for f in perceived.findings]
    budget = StepBudget(int(options.get("budget", 20000)))
    search = best_first(inquiries, budget, max_started=int(options.get("max_started", 5000)), start_cost=1,
                        priority=lambda n: n.value)

    scope_confirmed = bool(options.get("scope_confirmed"))
    at = ts(now)
    decisions = []
    for inq in inquiries:
        f = inq.f
        decision, rules, checks, extra = decide(inq, scope_confirmed)
        ws.procedural.fired(rules, at)
        ws.db.execute("INSERT INTO decisions (engagement, finding_key, offer, kind, decision, rules, cues, identities, "
                      "priority, amount, at) VALUES (?,?,?,?,?,?,?,?,?,?,?) ON CONFLICT(engagement, finding_key) DO "
                      "UPDATE SET decision=excluded.decision, rules=excluded.rules, cues=excluded.cues, "
                      "identities=excluded.identities, priority=excluded.priority, amount=excluded.amount, "
                      "at=excluded.at", (eid, f.key, offer, f.kind, decision, json.dumps(rules),
                                         json.dumps(inq.cues, sort_keys=True), json.dumps(inq.pids), f.priority,
                                         f.amount, at))
        decisions.append({**f.as_dict(), "decision": decision, "rules": rules, "notes": extra,
                          "deliberation": deliberate(decision, checks), "examined": inq.started,
                          "p_recover": None if inq.p is None else round(inq.p, 3)})
    # A rerun with other options can find less. What it no longer finds goes, unless an outcome is recorded on it.
    kept = {d["key"] for d in decisions} | {o["finding_key"] for o in ws.ledger.outcomes(eid)}
    for (key,) in ws.db.execute("SELECT finding_key FROM decisions WHERE engagement = ?", (eid,)).fetchall():
        if key not in kept:
            ws.db.execute("DELETE FROM decisions WHERE engagement = ? AND finding_key = ?", (eid, key))
    decisions.sort(key=lambda d: (DECISIONS.index(d["decision"]), -d["priority"], d["key"]))

    # Remember: pseudonymous subjects, linked, with facts that expire. Written after the search, so a
    # run never finds its own facts as memory.
    ws.graph.drop(eid, ("finding", "lien_mail_by", "lien_notice_passed"))
    eng_node = "engagement:" + eid
    ws.graph.node(eng_node, "engagement", now)
    for f in perceived.findings:
        ids = list(zip((k for k, _ in perceived.identities.get(f.key, [])), pids[f.key]))
        for kind, pid in ids:
            ws.graph.node(pid, kind, now)
            ws.graph.link(pid, "seen_in", eng_node, now)
            ws.graph.assert_fact(pid, "finding", "%s:%s" % (offer, f.kind), eid, now, FINDING_TTL_DAYS)
        for (_, a), (kind_b, b) in zip(ids, ids[1:]):
            ws.graph.link(a, "has_" + kind_b, b, now)
        if f.kind == "notice_late":
            for kind, pid in ids:
                if kind == "invoice":
                    ws.graph.assert_fact(pid, "lien_notice_passed", f.data["deadline"], eid, now, FINDING_TTL_DAYS)
        if f.key in perceived.lien_dates:
            mail = perceived.lien_dates[f.key]
            days = (date.fromisoformat(mail) - today).days
            for kind, pid in ids:
                if kind == "job":
                    ws.graph.assert_fact(pid, "lien_mail_by", mail, eid, now, max(1, days + 1))

    check_first = [d["key"] for d in decisions if d["decision"] == NEEDS_HUMAN][:50]
    proposals = _proposals(cycle, perceived, perceived.files, check_first)

    # Reflect: compare this run with earlier runs for the same client and offer.
    counts = {k: sum(1 for d in decisions if d["decision"] == k) for k in DECISIONS}
    episode = {k: v for k, v in perceived.summary.items() if isinstance(v, (int, float)) and not isinstance(v, bool)}
    episode.update(findings=len(decisions), **{k.lower(): v for k, v in counts.items()})
    scope = "%s|%s" % (offer, client.lower())
    drift = Episodes.drift(episode, ws.episodes.recent(scope, 7), DRIFT[offer])
    ws.episodes.record(scope, at, episode)

    described = model.describe()
    report = {
        "engagement": eid, "offer": offer, "offer_name": OFFERS[offer]["name"], "client": client,
        "at": at, "tz": tz, "today": today.isoformat(), "input": cycle.source, "input_sha256": input_sha,
        "status": perceived.status, "summary": perceived.summary, "decision_counts": counts, "drift": drift,
        "search": search, "budget_left": budget.remaining(),
        "model": "this client, this offer: %d outcomes (%d positive, %d negative), %s" % (
            described["examples"], described["positives"], described["negatives"],
            "mature: can add doubt" if described["mature"] else
            "not mature: reported only, changes nothing until %d positive and %d negative outcomes" % (
                described["needs"]["positives"], described["needs"]["negatives"])),
        "folder": str(folder), "deliverables": sorted(perceived.files),
        "proposals": [{"id": p["id"], "status": p["status"], "action_class": p["action_class"], "title": p["title"],
                       "payload_sha256": p["payload_sha256"], "violations": p["violations"]} for p in proposals],
        "decisions": decisions,
    }
    (folder / "report.json").write_text(json.dumps(report, indent=2, sort_keys=True, default=str), encoding="utf-8")
    (folder / "founder-brief.md").write_text(render.founder_brief(report), encoding="utf-8")
    return report


# ---- feedback ---------------------------------------------------------------------------------------

def record_outcome(ws: Workspace, *, engagement: str, finding_key: str, outcome: str, by: str, evidence: str,
                   amount: float | None = None, level: Level = Level.OBSERVED, note: str = "",
                   at: datetime | None = None) -> dict:
    """A person records what happened after acting on a finding. The outcome trains the learned layer
    once per finding, confirms or contradicts the rules that fired, and becomes a fact about the
    subject's pseudonym, so the next engagement remembers it. All of that is saved together."""
    at = (at or now_utc()).astimezone(timezone.utc)
    if not by.strip():
        raise OutcomeError("Say who is recording this outcome.")
    row = ws.db.execute("SELECT offer, kind, rules, cues, identities FROM decisions WHERE engagement = ? AND "
                        "finding_key = ?", (engagement, finding_key)).fetchone()
    if row is None:
        raise OutcomeError("No finding %s in engagement %s. List them with: revenue-os findings %s"
                           % (finding_key, engagement, engagement))
    offer, kind, rules, cues, ids = row[0], row[1], json.loads(row[2]), json.loads(row[3]), json.loads(row[4])
    subjects = own_subjects(offer, ids)
    trained = False
    with ws.db.together():
        recorded = ws.ledger.record(engagement=engagement, finding_key=finding_key, outcome=outcome, at=at, by=by,
                                    evidence=evidence, level=level, amount=amount, note=note)
        if outcome in POSITIVE + NEGATIVE and ws.models.claim("%s|%s" % (engagement, finding_key), ts(at)):
            name = ws.model_name(offer, ws.ledger.engagement(engagement)["client"])
            model = ws.models.load(name)
            model.fit([(hash_features(feature_names(kind, cues)), 1 if outcome in POSITIVE else 0, 1.0)])
            ws.models.save(name, model)
            trained = True
        if outcome in POSITIVE:
            ws.procedural.feedback(rules, confirmed=True)
        elif outcome == "already_handled":
            ws.procedural.feedback(rules, confirmed=False)
        for pid in subjects:
            ws.graph.assert_fact(pid, "outcome", outcome, engagement, at, OUTCOME_TTL_DAYS)
        ws.queue.audit.append(ts(at), by, "outcome", engagement,
                              {"finding": finding_key, "outcome": outcome, "amount": amount, "level": level.label})
    return {**recorded, "trained": trained, "subjects": len(subjects)}


def set_terms(ws: Workspace, engagement: str, *, by: str, at: datetime | None = None, **terms) -> dict:
    """Set an engagement's fee, cost, margin or attribution, with its audit entry."""
    with ws.db.together():
        e = ws.ledger.set_terms(engagement, **terms)
        ws.queue.audit.append(ts((at or now_utc()).astimezone(timezone.utc)), by.strip() or "founder", "terms",
                              engagement, terms)
    return e


def deliverable(ws: Workspace, p: dict, name: str) -> bytes:
    """One of a proposal's files, exactly as it was drafted. A changed or deleted file is refused."""
    if name not in p["payload"].get("files", {}):
        raise ApprovalError("%s has no file %s." % (p["id"], name))
    path = ws.home / ws.ledger.engagement(p["engagement"])["folder"] / "out" / name
    raw = path.read_bytes() if path.is_file() else None
    if raw is None:
        raise ApprovalError("%s is no longer in the workspace. Run the client's file again." % name)
    if hashlib.sha256(raw).hexdigest() != p["payload"]["files"][name]:
        raise ApprovalError("%s was changed after it was drafted, so it is not what %s proposes. Run the client's "
                            "file again." % (name, p["id"]))
    return raw


def approve(ws: Workspace, pid: str, *, by: str, sha256: str, note: str = "", at: datetime | None = None) -> dict:
    """A person approves exactly what they read: the payload by its sha256, and every file it names as it is on
    disk. Nothing is approved while the audit log is broken."""
    intact, bad, _ = ws.queue.audit.verify()
    if not intact:
        raise ApprovalError("The audit log is broken at entry %s. Find out why before approving anything." % bad)
    p = ws.queue.get(pid)
    if p["status"] == PENDING:
        for name in p["payload"].get("files", {}):
            deliverable(ws, p, name)
    item = ws.queue.approve(pid, by=by, sha256=sha256.strip().lower(), at=(at or now_utc()).astimezone(timezone.utc),
                            note=note)
    write_queue_page(ws)
    return item


def mark_executed(ws: Workspace, pid: str, *, by: str, note: str = "", at: datetime | None = None) -> dict:
    """A person reports they carried out an approved proposal. Delivery is recorded on the engagement."""
    at = (at or now_utc()).astimezone(timezone.utc)
    with ws.db.together():
        item = ws.queue.executed(pid, by=by, at=at, note=note)
        if item["payload"].get("kind") == "delivery":
            ws.ledger.delivered(item["engagement"], at)
    write_queue_page(ws)
    return item


def purge(ws: Workspace, at: datetime | None = None) -> dict:
    """Delete raw client files past retention, expired facts, old episodes and stale proposals."""
    at = (at or now_utc()).astimezone(timezone.utc)
    with ws.db.together():
        removed = ws.ledger.purge(at, ws.home)
        gone = [p["id"] for eid in removed for p in ws.queue.list(engagement=eid)
                if p["payload"].get("files") and p["status"] in OPEN]
        for pid in gone:
            ws.queue.expire_one(pid, at=at, why="the files it would send were deleted")
        forgotten = ws.graph.forget(at)
        trimmed = ws.episodes.forget()
        expired = ws.queue.expire(at) + len(gone)
    return {"engagements_purged": removed, "facts_forgotten": forgotten, "episodes_trimmed": trimmed,
            "proposals_expired": expired}


def findings(ws: Workspace, eid: str) -> list:
    """The findings of an engagement: from its report while the folder exists, else keys and decisions."""
    engagement = ws.ledger.engagement(eid)
    report = ws.home / engagement["folder"] / "report.json"
    if report.exists():
        return json.loads(report.read_text(encoding="utf-8"))["decisions"]
    return [{"key": k, "kind": kind, "decision": d, "priority": p, "amount": a, "title": "(purged)"}
            for k, kind, d, p, a in ws.db.execute(
                "SELECT finding_key, kind, decision, priority, amount FROM decisions WHERE engagement = ? "
                "ORDER BY priority DESC", (eid,))]


# ---- messages a person writes ---------------------------------------------------------------------

PROSPECTING_DAILY_LIMIT = 20


def prospecting_passed(ws: Workspace, at: datetime, zone: ZoneInfo) -> set:
    """The sha256 of each prospecting message that passed `check` on the local day of `at`."""
    return {e["detail"]["sha256"] for e in ws.queue.audit.entries("outreach")
            if e["event"] == "checked" and e["detail"].get("purpose") == "prospecting" and e["detail"].get("ok")
            and from_ts(e["at"]).astimezone(zone).date() == at.astimezone(zone).date()}


def check_message(ws: Workspace, text: str, *, purpose: str, opted_out: bool = False, bounced: bool = False,
                  tz: str = "America/Chicago", at: datetime | None = None) -> dict:
    """Hold a message a person wrote to the claims and outreach rules before anyone sends it.

    Every check is written to the audit log by the message's sha256 (never its text or recipient).
    For prospecting, the day's distinct messages that passed are counted from that log, so the 21st
    different message of a day is refused: the daily limit does not depend on anyone's memory. The
    same text checked again counts once: the log can't tell a second look from a second recipient."""
    if not text.strip():
        raise RunError("The message is empty.")
    zone = zone_of(tz)
    at = (at or now_utc()).astimezone(timezone.utc)
    digest = hashlib.sha256(text.encode("utf-8")).hexdigest()
    passed_today = prospecting_passed(ws, at, zone) - {digest}
    signature = ws.signature()
    violations = check_outreach(text, purpose=purpose, sender=signature,
                                contact=Contact(opted_out=opted_out, bounced=bounced),
                                sent_today=len(passed_today), daily_limit=PROSPECTING_DAILY_LIMIT)
    ok = not violations
    ws.queue.audit.append(ts(at), "founder", "checked", "outreach",
                          {"purpose": purpose, "sha256": digest, "ok": ok, "violations": [v.rule for v in violations]})
    ws.db.commit()
    return {"purpose": purpose, "sha256": digest, "ok": ok, "violations": [str(v) for v in violations],
            "signature": signature, "prospecting_passed_today": len(passed_today) + (ok and purpose == "prospecting"),
            "daily_limit": PROSPECTING_DAILY_LIMIT}


def first_pass(ws: Workspace) -> dict:
    """Proposals approved as first proposed, against proposals rejected or replaced by a rerun."""
    events = [e["event"] for e in ws.queue.audit.entries()]
    approved = len(ws.queue.list(APPROVED)) + len(ws.queue.list(EXECUTED))
    redone = events.count("rejected") + events.count("superseded")
    return {"approved": approved, "rejected_or_replaced": redone,
            "rate": round(approved / (approved + redone), 2) if approved + redone else None}


def status(ws: Workspace) -> dict:
    ok, bad, n = ws.queue.audit.verify()
    proc = ws.procedural.report()
    return {
        "home": str(ws.home),
        "engagements": [{k: e[k] for k in ("id", "client", "offer", "created_at", "delivered_at", "purge_after",
                                           "purged_at")} for e in ws.ledger.engagements()],
        "proposals": {s: len(ws.queue.list(s)) for s in (PENDING, BLOCKED, APPROVED, EXECUTED, "rejected", "expired")},
        "first_pass": first_pass(ws),
        "audit": {"intact": ok, "first_bad": bad, "entries": n},
        "models": {o: ws.learned(o) for o in OFFERS},
        "rules_to_review": proc["rules_to_review"], "busiest_rules": proc["busiest_rules"],
        "memory": ws.graph.counts(), "episodes": ws.episodes.count(),
        "settings": {k: ("set" if k.startswith("payment_link") and ws.setting(k) else ws.setting(k))
                     for k in SETTINGS},
    }


__all__ = ["Workspace", "RunError", "run", "open_cycle", "perceive", "record_outcome", "mark_executed", "purge",
           "findings", "status", "check_message", "first_pass", "OFFERS", "DECISIONS", "write_queue_page"]
