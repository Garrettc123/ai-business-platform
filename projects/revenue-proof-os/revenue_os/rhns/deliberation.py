"""System 2 deliberation: explicit checks for every finding sent to a person.

Each check has a verdict, the evidence behind it, and whether it is a doubt. The main doubt is
the first doubtful check, in the order the checks are given (most important first), and every
doubt says what evidence would settle it. Nothing here changes a decision on its own: it makes
the reasoning inspectable before a person acts.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass


@dataclass(frozen=True)
class Check:
    name: str
    verdict: str
    evidence: str
    doubt: bool = False
    would_settle: str = ""


def deliberate(decision: str, checks: list) -> dict:
    doubts = [c for c in checks if c.doubt]
    return {
        "decision": decision,
        "checks": [asdict(c) for c in checks],
        "main_doubt": ("%s: %s (%s)" % (doubts[0].name, doubts[0].verdict, doubts[0].evidence)) if doubts else None,
        "would_change": list(dict.fromkeys(c.would_settle for c in doubts if c.would_settle)),
        "confidence": round((len(checks) - len(doubts)) / len(checks), 2) if checks else 0.0,
    }
