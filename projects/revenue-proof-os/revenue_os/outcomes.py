"""FEEDBACK: engagements, observed outcomes, the evidence memorandum, and the retention purge.

An outcome is what a person saw happen after acting on a finding: a missed caller booked a job,
an invoice got paid, a number was spam. Outcomes train the learned layer and feed the Profit and
ROI Evidence Memorandum:

    gross profit     = attributed revenue x documented margin
    net contribution = gross profit - direct program cost
    ROI              = net contribution / direct program cost x 100

and the memorandum states a figure only when its evidence exists:
    no ROI without a direct program cost above zero; no profit without margin evidence;
    no "incremental" below attribution tier 2; no "verified" without verified evidence;
    no public use without the client's permission and a second person's review.
Missing figures are printed as "Not stated" with the reason, never estimated.
"""
from __future__ import annotations

import json
import math
import shutil
import sqlite3
from datetime import datetime, timedelta
from pathlib import Path

from .evidence import Level
from .rhns.graph import from_ts, ts

OUTCOMES = {
    "paid": (True, "money received"),
    "recovered": (True, "money recovered"),
    "booked": (True, "a job or appointment booked"),
    "already_handled": (False, "the customer had already handled it"),
    "no_answer": (False, "called, no answer"),
    "not_a_job": (False, "not a job"),
    "spam": (False, "spam or a wrong number"),
    "lost": (False, "lost to someone else"),
    "written_off": (False, "written off"),
}
REVENUE = ("paid", "recovered")
ATTRIBUTION = {0: "none: outcomes are listed, not attributed",
               1: "traceable: each outcome follows an approved action on the same record",
               2: "comparative: measured against a documented baseline",
               3: "controlled: measured against a randomized holdout"}
RETENTION_DAYS = 7   # what clients are promised: their file is deleted within this many days of receipt
KEPT_DAYS = 6        # how long it is kept, so that a purge once a day always keeps the promise
SCHEMA = """
CREATE TABLE IF NOT EXISTS engagements (
    id TEXT PRIMARY KEY, client TEXT NOT NULL, offer TEXT NOT NULL, created_at TEXT NOT NULL, tz TEXT NOT NULL,
    folder TEXT NOT NULL, input_sha256 TEXT NOT NULL, fee REAL, direct_cost REAL, margin REAL, margin_evidence TEXT,
    attribution_tier INTEGER NOT NULL DEFAULT 0, delivered_at TEXT, purge_after TEXT, purged_at TEXT,
    summary TEXT NOT NULL DEFAULT '{}');
CREATE TABLE IF NOT EXISTS outcomes (
    id INTEGER PRIMARY KEY AUTOINCREMENT, engagement TEXT NOT NULL, finding_key TEXT NOT NULL, outcome TEXT NOT NULL,
    amount REAL, at TEXT NOT NULL, level TEXT NOT NULL, evidence TEXT NOT NULL, recorded_by TEXT NOT NULL,
    note TEXT NOT NULL DEFAULT '', UNIQUE (engagement, finding_key, outcome));
CREATE TABLE IF NOT EXISTS payments (
    payment TEXT PRIMARY KEY, engagement TEXT NOT NULL, finding_key TEXT NOT NULL, amount REAL NOT NULL,
    at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS public_use (
    engagement TEXT PRIMARY KEY, evidence TEXT NOT NULL, permission_by TEXT NOT NULL, permission_at TEXT NOT NULL,
    reviewed_by TEXT, reviewed_at TEXT, reviewed_sha256 TEXT);
"""


class OutcomeError(ValueError):
    pass


class Ledger:
    def __init__(self, db: sqlite3.Connection):
        self.db = db
        db.executescript(SCHEMA)

    # ---- engagements
    def open_engagement(self, *, eid: str, client: str, offer: str, at: datetime, tz: str, folder: str,
                        input_sha256: str, summary: dict) -> dict:
        # The retention clock starts when the file is received, whether or not the deliverable has gone out, and
        # running the same file again, on a later day or for another offer, never restarts it.
        self.db.execute("INSERT INTO engagements(id, client, offer, created_at, tz, folder, input_sha256, summary, "
                        "purge_after) VALUES (?,?,?,?,?,?,?,?,?) "
                        "ON CONFLICT(id) DO UPDATE SET summary=excluded.summary",
                        (eid, client, offer, ts(at), tz, folder, input_sha256, json.dumps(summary, sort_keys=True),
                         ts(self.received(client, input_sha256, at) + timedelta(days=KEPT_DAYS))))
        self.db.commit()
        return self.engagement(eid)

    def received(self, client: str, input_sha256: str, at: datetime) -> datetime:
        """When this client's file first arrived: the first run on it, or `at` when there is none."""
        first = [from_ts(created) for name, created in self.db.execute(
            "SELECT client, created_at FROM engagements WHERE input_sha256 = ?", (input_sha256,))
            if name.strip().lower() == client.strip().lower()]
        return min(first + [at])

    def engagement(self, eid: str) -> dict:
        cur = self.db.execute("SELECT * FROM engagements WHERE id = ?", (eid,))
        row = cur.fetchone()
        if row is None:
            raise OutcomeError("No engagement %s." % eid)
        item = dict(zip([d[0] for d in cur.description], row))
        item["summary"] = json.loads(item["summary"])
        return item

    def engagements(self) -> list[dict]:
        return [self.engagement(r[0]) for r in self.db.execute("SELECT id FROM engagements ORDER BY created_at, id")]

    def set_terms(self, eid: str, **terms) -> dict:
        allowed = {"fee", "direct_cost", "margin", "margin_evidence", "attribution_tier"}
        bad = set(terms) - allowed
        if bad:
            raise OutcomeError("Unknown engagement terms: %s" % ", ".join(sorted(bad)))
        if "margin" in terms and terms["margin"] is not None and not 0 < terms["margin"] <= 1:
            raise OutcomeError("Margin is a fraction between 0 and 1, e.g. 0.35 for 35%.")
        if "margin" in terms and terms["margin"] is not None and not (terms.get("margin_evidence") or
                                                                      self.engagement(eid)["margin_evidence"]):
            raise OutcomeError("Give the margin's evidence too (where the number comes from).")
        for k, name in (("fee", "fee"), ("direct_cost", "direct cost")):
            if terms.get(k) is not None and not (math.isfinite(terms[k]) and terms[k] >= 0):
                raise OutcomeError("The %s must be an amount of zero or more." % name)
        if "attribution_tier" in terms and terms["attribution_tier"] not in ATTRIBUTION:
            raise OutcomeError("Attribution tier is 0, 1, 2 or 3.")
        self.engagement(eid)
        for k, v in terms.items():
            self.db.execute("UPDATE engagements SET %s = ? WHERE id = ?" % k, (v, eid))
        self.db.commit()
        return self.engagement(eid)

    def delivered(self, eid: str, at: datetime, retention_days: int = KEPT_DAYS) -> dict:
        """Record delivery. Delivery never extends retention: the purge date stays the earlier of the two."""
        self.engagement(eid)
        until = ts(at + timedelta(days=retention_days))
        self.db.execute("UPDATE engagements SET delivered_at = ?, purge_after = CASE WHEN purge_after IS NOT NULL "
                        "AND purge_after < ? THEN purge_after ELSE ? END WHERE id = ?", (ts(at), until, until, eid))
        self.db.commit()
        return self.engagement(eid)

    # ---- outcomes
    def record(self, *, engagement: str, finding_key: str, outcome: str, at: datetime, by: str, evidence: str,
               level: Level = Level.OBSERVED, amount: float | None = None, note: str = "") -> dict:
        if outcome not in OUTCOMES:
            raise OutcomeError("Outcome must be one of: %s" % ", ".join(OUTCOMES))
        if amount is not None and not math.isfinite(amount):
            raise OutcomeError("The amount must be a number.")
        if outcome in REVENUE and (amount is None or amount <= 0):
            raise OutcomeError("A %s outcome needs the amount received." % outcome)
        if outcome in REVENUE:  # "paid" and "recovered" both add to revenue: one receipt must not count twice
            already = self.db.execute("SELECT outcome FROM outcomes WHERE engagement = ? AND finding_key = ? AND "
                                      "outcome != ? AND outcome IN (%s)" % ",".join("?" * len(REVENUE)),
                                      (engagement, finding_key, outcome, *REVENUE)).fetchone()
            if already:
                raise OutcomeError("Money is already recorded for this finding, as %s. Recording it again would count "
                                   "it twice." % already[0])
        if not evidence.strip():
            raise OutcomeError("Say where this outcome is recorded (a payment record, an invoice, a note).")
        if level in (Level.RECONCILED, Level.VERIFIED) and outcome in REVENUE and "payment" not in evidence.lower() \
                and "stripe" not in evidence.lower() and "deposit" not in evidence.lower():
            raise OutcomeError("Reconciled or verified revenue must point to a payment record.")
        self.engagement(engagement)
        try:
            self.db.execute("INSERT INTO outcomes(engagement, finding_key, outcome, amount, at, level, evidence, "
                            "recorded_by, note) VALUES (?,?,?,?,?,?,?,?,?)",
                            (engagement, finding_key, outcome, amount, ts(at), level.label, evidence, by, note))
        except sqlite3.IntegrityError:
            raise OutcomeError("That outcome is already recorded for this finding.") from None
        self.db.commit()
        return {"engagement": engagement, "finding_key": finding_key, "outcome": outcome, "amount": amount}

    def reconcile(self, engagement: str, finding_key: str, outcome: str, *, evidence: str):
        """Raise a recorded outcome to reconciled: its amount was matched to a payment record. The caller commits."""
        if self.db.execute("UPDATE outcomes SET level = ?, evidence = evidence || '; ' || ? WHERE engagement = ? AND "
                           "finding_key = ? AND outcome = ?", (Level.RECONCILED.label, evidence, engagement,
                                                               finding_key, outcome)).rowcount != 1:
            raise OutcomeError("No %s outcome is recorded for %s in %s." % (outcome, finding_key, engagement))

    def outcomes(self, engagement: str | None = None) -> list[dict]:
        cur = self.db.execute("SELECT * FROM outcomes" + (" WHERE engagement = ?" if engagement else "") +
                              " ORDER BY at, id", (engagement,) if engagement else ())
        cols = [d[0] for d in cur.description]
        return [dict(zip(cols, r)) for r in cur]

    # ---- the memorandum
    def memorandum(self, eid: str) -> dict:
        """The figures. Whether they may be used publicly is decided in publish.py."""
        e = self.engagement(eid)
        rows = self.outcomes(eid)
        revenue_rows = [r for r in rows if r["outcome"] in REVENUE]
        revenue = round(sum(r["amount"] for r in revenue_rows), 2)
        levels = [Level.parse(r["level"]) for r in revenue_rows]
        weakest = min(levels, key=lambda lv: lv.value) if levels else None
        tier = e["attribution_tier"]
        cost = e["direct_cost"]
        figures, blocked = {}, {}
        figures["revenue"] = revenue
        figures["revenue_label"] = ("Incremental revenue attributed to the program" if tier >= 2 else
                                    "Revenue recorded on records the program touched (not attributed)")
        if e["margin"] is not None and e["margin_evidence"]:
            gross = round(revenue * e["margin"], 2)
            figures["gross_profit"] = gross
        else:
            gross = None
            blocked["gross_profit"] = "no documented margin"
        if cost is None or cost <= 0:
            blocked["net_contribution"] = blocked["roi_percent"] = "no direct program cost above zero"
        elif gross is None:
            blocked["net_contribution"] = blocked["roi_percent"] = "no documented margin"
        elif tier < 2:
            figures["net_contribution"] = round(gross - cost, 2)
            blocked["roi_percent"] = "attribution below tier 2: revenue is not shown to be caused by the program"
        else:
            net = round(gross - cost, 2)
            figures["net_contribution"] = net
            figures["roi_percent"] = round(net / cost * 100, 1)
        verified = bool(levels) and all(lv == Level.VERIFIED for lv in levels)
        counts = {k: sum(1 for r in rows if r["outcome"] == k) for k in OUTCOMES}
        return {"engagement": eid, "offer": e["offer"], "client": e["client"], "fee": e["fee"], "direct_cost": cost,
                "margin": e["margin"], "margin_evidence": e["margin_evidence"], "attribution_tier": tier,
                "attribution": ATTRIBUTION[tier], "figures": figures, "not_stated": blocked, "outcomes": counts,
                "revenue_rows": len(revenue_rows), "weakest_evidence": weakest.label if weakest else None,
                "may_say_verified": verified, "may_publish": False, "publish_blocked": "not reviewed"}

    # ---- retention
    @staticmethod
    def delete_folder(home, folder: str):
        """Delete an engagement's folder, and only inside the workspace's engagements folder."""
        path = (Path(home) / folder).resolve()
        root = (Path(home) / "engagements").resolve()
        if root in path.parents and path.exists():
            shutil.rmtree(path)

    def purge(self, at: datetime, home: Path) -> list[str]:
        """Delete the raw inputs and customer deliverables of engagements past their purge date.
        Counts, outcomes and the audit log stay; they hold no customer rows."""
        done = []
        for eid, folder in self.db.execute("SELECT id, folder FROM engagements WHERE purge_after IS NOT NULL AND "
                                           "purge_after <= ? AND purged_at IS NULL", (ts(at),)).fetchall():
            self.delete_folder(home, folder)
            self.db.execute("UPDATE engagements SET purged_at = ? WHERE id = ?", (ts(at), eid))
            done.append(eid)
        self.db.commit()
        return done


def memorandum_text(memo: dict) -> str:
    money = lambda x: "${:,.2f}".format(x)  # noqa: E731
    f, ns = memo["figures"], memo["not_stated"]

    def line(label, key, fmt=money):
        return "| %s | %s |" % (label, fmt(f[key]) if key in f else "Not stated: %s" % ns.get(key, "no evidence"))

    out = ["# Profit and ROI Evidence Memorandum", "",
           "Engagement %s (%s). Every figure below comes from recorded outcomes; a figure without evidence is "
           "not stated." % (memo["engagement"], memo["offer"]), "",
           "| Figure | Value |", "|---|---|",
           "| %s | %s |" % (f["revenue_label"], money(f["revenue"])),
           line("Gross profit (revenue x documented margin)", "gross_profit"),
           line("Net contribution (gross profit - direct program cost)", "net_contribution"),
           line("ROI (net contribution / direct program cost)", "roi_percent", lambda x: "%.1f%%" % x), "",
           "- Direct program cost: %s" % (money(memo["direct_cost"]) if memo["direct_cost"] else "not recorded"),
           "- Margin: %s" % ("%.0f%% (%s)" % (memo["margin"] * 100, memo["margin_evidence"])
                             if memo["margin"] is not None else "not documented"),
           "- Attribution: tier %d, %s" % (memo["attribution_tier"], memo["attribution"]),
           "- Revenue outcomes: %d; weakest evidence level: %s" % (memo["revenue_rows"],
                                                                   memo["weakest_evidence"] or "none"),
           "- Outcomes: " + ", ".join("%s %d" % (k.replace("_", " "), v) for k, v in memo["outcomes"].items() if v),
           "- Evidence status: %s" % ("verified" if memo["may_say_verified"] else "not verified"),
           "- Public use: %s" % (
               "permitted" if memo["may_publish"] else "not permitted (%s)" % memo["publish_blocked"]),
           *(["- Memorandum sha256: %s" % memo["memo_sha256"]] if "memo_sha256" in memo else []), ""]
    return "\n".join(out)
