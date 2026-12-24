"""Findings: what an offer engine saw in a customer's records, with the evidence for it.

A finding is an observation, not a conclusion. Its reasons say only what the source shows
("no owner in the list"), never what it cannot show ("nobody called"). The engine ranks
findings, proposes actions for them, and a person decides.
"""
from __future__ import annotations

import hashlib
from dataclasses import dataclass, field

from .evidence import Level, SourceRef


@dataclass
class Finding:
    offer: str                       # missed_calls | lead_review | lien_notice | receivables
    kind: str                        # what was seen, e.g. no_callback, sat_too_long, notice_due
    subject: str                     # the customer's own label: a number, a lead, a job, an invoice
    title: str                       # one line a person can act on
    reasons: list[str]               # each one backed by the evidence below
    evidence: list[SourceRef]
    level: Level = Level.OBSERVED
    amount: float | None = None      # dollars the source itself shows; never estimated
    due: str | None = None           # YYYY-MM-DD when the source implies a deadline
    priority: float = 0.0            # the offer engine's own ordering; higher first
    cues: tuple[str, ...] = ()       # features for the learned layer
    caveats: tuple[str, ...] = ()
    data: dict = field(default_factory=dict)

    @property
    def key(self) -> str:
        """Stable across runs over the same file, so feedback and approvals attach to the same finding."""
        basis = "|".join([self.offer, self.kind, self.subject] + [str(e) for e in self.evidence])
        return hashlib.sha256(basis.encode("utf-8")).hexdigest()[:16]

    def as_dict(self) -> dict:
        return {"key": self.key, "offer": self.offer, "kind": self.kind, "subject": self.subject,
                "title": self.title, "reasons": list(self.reasons), "evidence": [str(e) for e in self.evidence],
                "level": self.level.label, "amount": self.amount, "due": self.due, "priority": self.priority,
                "cues": list(self.cues), "caveats": list(self.caveats), "data": self.data}
