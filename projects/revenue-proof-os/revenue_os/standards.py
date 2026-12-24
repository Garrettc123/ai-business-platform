"""STANDARDS: what the system may do on its own, what needs a person, and what it never says.

Action authority (Revenue Proof OS):
    observe          read a customer's records            authorized access to the source
    analyze          work on them internally              none; every run is logged
    draft            write something for a person         none; a draft is never sent automatically
    internal_write   change internal records              policy approval
    external_write   anything a client or third party sees   a person approves this exact content
    commercial       price, discount, scope, contract, invoice, payment plan   commercial authority
    money            charge, refund, transfer             approval for this exact transaction
    prohibited       deceptive, coercive or unauthorized   never; rejected and logged

The software performs only the first three. Everything else is proposed to the approval queue,
and a person carries it out and records that they did.

The claim rules hold every external text to its evidence: no guarantees, no accusations the
records cannot support, no ROI without a cost or below attribution tier 2, no profit without a
margin, no "incremental" below attribution tier 2, no "verified" without verified evidence, no public claim without the
client's permission, no invented urgency, and no legal conclusions.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from enum import Enum

from .evidence import Level


class ActionClass(Enum):
    OBSERVE = "observe"
    ANALYZE = "analyze"
    DRAFT = "draft"
    INTERNAL_WRITE = "internal_write"
    EXTERNAL_WRITE = "external_write"
    COMMERCIAL = "commercial"
    MONEY = "money"
    PROHIBITED = "prohibited"

    @property
    def authority(self) -> str:
        return AUTHORITY[self]

    @property
    def needs_approval(self) -> bool:
        return self in (ActionClass.INTERNAL_WRITE, ActionClass.EXTERNAL_WRITE, ActionClass.COMMERCIAL,
                        ActionClass.MONEY)

    @property
    def software_may_perform(self) -> bool:
        return self in (ActionClass.OBSERVE, ActionClass.ANALYZE, ActionClass.DRAFT)


AUTHORITY = {
    ActionClass.OBSERVE: "authorized access to the source",
    ActionClass.ANALYZE: "none; logged",
    ActionClass.DRAFT: "none; never sent automatically",
    ActionClass.INTERNAL_WRITE: "policy approval",
    ActionClass.EXTERNAL_WRITE: "a person approves this exact content",
    ActionClass.COMMERCIAL: "commercial authority",
    ActionClass.MONEY: "approval for this exact transaction",
    ActionClass.PROHIBITED: "not allowed",
}


@dataclass(frozen=True)
class Violation:
    rule: str
    message: str
    text: str = ""

    def __str__(self) -> str:
        return "%s: %s%s" % (self.rule, self.message, " (%r)" % self.text if self.text else "")


@dataclass
class ClaimContext:
    """What the evidence behind a text supports. Defaults support nothing beyond observation."""
    evidence: Level = Level.OBSERVED
    attribution_tier: int = 0          # 0 none, 1 traceable, 2 comparative baseline, 3 controlled holdout
    direct_cost: float | None = None
    margin_evidence: bool = False
    public: bool = False
    client_permission: bool = False
    reviewer_approved: bool = False
    real_deadline: bool = False        # a deadline taken from the records, e.g. a lien mail-by date
    extra: dict = field(default_factory=dict)


# Where one statement ends and another begins, so that "No upfront fee; we guarantee results" is not read as "no
# guarantee": the end of a sentence or clause, a blank line or a new list item, or a joining word and a new subject.
_NEW_STATEMENT = re.compile(r"[.!?;:\u2013\u2014]|\s-+\s|\n\s*[\n*\u2022-]|\bbut\b"
                            r"|(?:,|\band\b|\bso\b|\byet\b|\bbecause\b)\s*"
                            r"(?:we|i|you|they|it|our|your|this|garcar)\b", re.I)
_NEGATION = re.compile(r"\b(no|not|never|cannot|can't|cant|won't|don't|doesn't|isn't|without|nor)\b.{0,40}$",
                       re.I | re.S)


def _negated(text: str, start: int) -> bool:
    before = text[max(0, start - 60):start].replace("\u2019", "'")
    return bool(_NEGATION.search(_NEW_STATEMENT.split(before)[-1]))


def _asserted(rx, text: str):
    """The first match that is not negated. A caveat early in a message excuses only itself."""
    return next((m for m in rx.finditer(text) if not _negated(text, m.start())), None)


RULES = (
    ("guarantee", r"\bguarantee[sd]?\b|\brisk[- ]free\b|\b100\s?% (?:recovery|success|guaranteed)\b"
                  r"|\bwill (?:recover|bring in|make you|earn you|get you) \$?[0-9a-z]", True,
     "No guarantees of results."),
    ("promise_results", r"\bpromise[sd]?\b[^.!?]{0,40}\b(?:jobs?|revenue|sales|deals?|results?|money|customers?)\b",
     True, "No promises of jobs, revenue or results."),
    ("accusation", r"\b(?:nobody|no one|no-one) (?:called|answered|followed up)\b|\bnever (?:called|got called)\b"
                   r"|\b(?:agents?|staff|team|you) (?:ignored|failed to (?:call|follow up))\b", True,
     "Say what the records show (\"no call back in this log\", \"cannot tell from this list\"), not that nobody "
     "called."),
    ("false_urgency", r"\bact now\b|\blimited time\b|\bonly [0-9]+ (?:spots?|slots?|left)\b|\blast chance\b"
                      r"|\bexpires? (?:today|tonight|soon)\b|\btoday only\b|\bhurry\b|\bbefore it'?s too late\b",
     False, "No invented urgency or scarcity."),
    ("testimonial", r"\b(?:clients?|customers?) (?:say|said|love)\b|\btestimonials?\b|\b[0-9]+ (?:happy|satisfied) "
                    r"(?:clients|customers)\b", False,
     "No testimonials or customer counts without records behind them."),
    ("legal_conclusion", r"\byou (?:have|hold|own) a (?:valid )?lien\b|\b(?:your|the) lien is valid\b"
                         r"|\byou are (?:legally )?entitled\b|\bthis is legal advice\b", True,
     "No legal conclusions; the tools apply calendar rules and are not legal advice."),
    ("threat", r"\b(?:we|i)(?: will|'ll) (?:sue|take (?:legal )?action|report you|send (?:this|you|it) to "
               r"collections?|file a lien|ruin)\b", True,
     "Don't threaten an action; state the facts and ask for payment or a date."),
)
_COMPILED = [(name, re.compile(rx, re.I), negatable, msg) for name, rx, negatable, msg in RULES]

_ROI = re.compile(r"\bROI\b|\breturn on (?:investment|spend)\b|\b[0-9.]+x return\b|\bpaid for itself\b", re.I)
_PROFIT = re.compile(r"\bprofit(?:s|able|ability)?\b|\bgross margin\b|\bnet contribution\b", re.I)
_INCREMENTAL = re.compile(r"\bincremental\b|\bwould not have (?:happened|come in|been)\b|\bbecause of (?:us|garcar)\b"
                          r"|\bcaused by (?:us|garcar|the program)\b|\bgenerated by (?:us|garcar|the program)\b", re.I)
_VERIFIED = re.compile(r"\b(?:verified|proven|proved)\b", re.I)
_EARNINGS = re.compile(r"\b(?:earn|make|made|recover(?:ed)?|bring in) (?:you )?(?:up to |over |about )?"
                       r"\$[0-9][0-9,]*(?:\.[0-9]+)?k?\b", re.I)
_PLACEHOLDER = re.compile(r"\{[a-z_]+\}|_{4,}|\[(?:insert|name|date|amount)[^\]]*\]", re.I)


def check_claims(text: str, ctx: ClaimContext | None = None) -> list[Violation]:
    ctx = ctx or ClaimContext()
    found: list[Violation] = []
    for name, rx, negatable, msg in _COMPILED:
        if name == "false_urgency" and ctx.real_deadline:
            continue
        if m := _asserted(rx, text) if negatable else rx.search(text):
            found.append(Violation(name, msg, m.group(0)))
    if (m := _ROI.search(text)) and not (ctx.direct_cost and ctx.direct_cost > 0):
        found.append(Violation("roi_without_cost", "No ROI figure without a documented direct program cost above zero.",
                               m.group(0)))
    elif m and ctx.attribution_tier < 2:
        found.append(Violation("roi_below_tier_2", "No ROI figure below attribution tier 2: ROI says the program "
                                                   "caused the return.", m.group(0)))
    if (m := _PROFIT.search(text)) and not ctx.margin_evidence:
        found.append(Violation("profit_without_margin", "No profit figure without margin evidence.", m.group(0)))
    if (m := _asserted(_INCREMENTAL, text)) and ctx.attribution_tier < 2:
        found.append(Violation("incremental_below_tier_2", "No incremental or causal language below attribution "
                                                           "tier 2.", m.group(0)))
    if (m := _asserted(_VERIFIED, text)) and ctx.evidence != Level.VERIFIED:
        found.append(Violation("verified_without_evidence", "No \"verified\" or \"proven\" without verified "
                                                            "evidence.", m.group(0)))
    if ctx.public and not (ctx.client_permission and ctx.reviewer_approved):
        found.append(Violation("public_without_permission", "No public claim without the client's permission and "
                                                            "reviewer approval."))
    return found


def unfilled(text: str) -> list[str]:
    """Placeholders a person still has to fill in: {contact}, ________ or [insert ...]."""
    return sorted({m.group(0) for m in _PLACEHOLDER.finditer(text)})


@dataclass
class Contact:
    """What is known about a recipient before anything is sent to them."""
    opted_out: bool = False
    bounced: bool = False
    is_client: bool = False


def check_outreach(text: str, *, purpose: str, sender: str | None, contact: Contact | None = None,
                   sent_today: int = 0, daily_limit: int = 20, ctx: ClaimContext | None = None) -> list[Violation]:
    """Behavioral integrity for a message a person might send.

    purpose: prospecting (selling an offer), deliverable (work for a client) or client_draft (a draft the
    client sends to their own customer). Prospecting must identify the sender, offer a way to decline,
    stay under the daily limit, and never go to someone who opted out or bounced."""
    contact = contact or Contact()
    found = check_claims(text, ctx)
    if purpose not in ("prospecting", "deliverable", "client_draft"):
        raise ValueError("purpose must be prospecting, deliverable or client_draft")
    if contact.opted_out:
        found.append(Violation("opted_out", "This person asked not to be contacted."))
    if contact.bounced:
        found.append(Violation("bounced", "The last message to this address bounced; check the address first."))
    if purpose != "client_draft":
        if not sender or sender.lower() not in text.lower():
            found.append(Violation("sender_not_identified", "The message must say who is sending it."))
    if purpose == "prospecting":
        if not re.search(r"\b(?:reply|write back|text back)\b[^.]{0,40}\b(?:no|stop|not interested)\b"
                         r"|\bunsubscribe\b|\bopt[- ]out\b|\bwon'?t (?:write|contact|email) (?:you )?again\b",
                         text, re.I):
            found.append(Violation("no_decline_path", "Prospecting must give a plain way to decline."))
        if m := _asserted(_EARNINGS, text):
            found.append(Violation("earnings", "No earnings or recovery figures when selling an offer.", m.group(0)))
        if sent_today >= daily_limit:
            found.append(Violation("daily_limit", "Prospecting is limited to %d messages a day; no bulk sending."
                                   % daily_limit))
    for p in unfilled(text):
        found.append(Violation("unfilled", "A placeholder is still in the text.", p))
    return found
