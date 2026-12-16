"""Procedural memory: statistics for the production rules and evidence steps.

Each symbolic rule counts its firings. An outcome a person records confirms a rule (the caller
really had not been called back) or contradicts it (they had, from another phone), and the
learned layer can disagree with it. Rules never switch themselves off: a rule that outcomes say
is often wrong is listed in the self-audit for a person to review. Evidence steps record their
cost and how often they ended a finding's progression, which is what the search trades off.
"""
from __future__ import annotations


class ProceduralMemory:
    def __init__(self, con):
        self.con = con
        con.execute("CREATE TABLE IF NOT EXISTS rule_stats (rule TEXT PRIMARY KEY, fires INTEGER DEFAULT 0, "
                    "confirmed INTEGER DEFAULT 0, contradicted INTEGER DEFAULT 0, disagreements INTEGER DEFAULT 0, "
                    "last_fired TEXT)")
        con.execute("CREATE TABLE IF NOT EXISTS step_stats (step TEXT PRIMARY KEY, expansions INTEGER DEFAULT 0, "
                    "cost INTEGER DEFAULT 0, ended INTEGER DEFAULT 0)")

    def _bump(self, rule: str, column: str, at: str | None = None):
        self.con.execute("INSERT INTO rule_stats (rule) VALUES (?) ON CONFLICT(rule) DO NOTHING", (rule,))
        self.con.execute("UPDATE rule_stats SET %s=%s+1%s WHERE rule=?" % (
            column, column, ", last_fired=?" if at else ""), ((at, rule) if at else (rule,)))

    def fired(self, rules, at: str):
        for r in sorted(set(rules)):
            self._bump(r, "fires", at)

    def feedback(self, rules, confirmed: bool):
        for r in sorted(set(rules)):
            self._bump(r, "confirmed" if confirmed else "contradicted")

    def disagreement(self, rule: str):
        self._bump(rule, "disagreements")

    def step(self, step: str, cost: int, ended: bool):
        self.con.execute("INSERT INTO step_stats (step) VALUES (?) ON CONFLICT(step) DO NOTHING", (step,))
        self.con.execute("UPDATE step_stats SET expansions=expansions+1, cost=cost+?, ended=ended+? WHERE step=?",
                         (int(cost), int(bool(ended)), step))

    def report(self) -> dict:
        rules = {}
        for rule, fires, conf, contra, dis in self.con.execute(
                "SELECT rule,fires,confirmed,contradicted,disagreements FROM rule_stats"):
            rules[rule] = {"fires": fires, "confirmed": conf, "contradicted": contra, "disagreements": dis,
                           "precision": round((conf + 1) / (conf + contra + 2), 2)}
        # Review a rule once outcomes contradict it at least twice and more often than they confirm it.
        review = sorted((r for r, s in rules.items() if s["contradicted"] >= 2 and s["contradicted"] > s["confirmed"]),
                        key=lambda r: (rules[r]["confirmed"] - rules[r]["contradicted"], r))
        steps = {step: {"expansions": n, "cost": cost, "ended": e, "end_rate": round(e / n, 2) if n else 0.0}
                 for step, n, cost, e in self.con.execute("SELECT step,expansions,cost,ended FROM step_stats")}
        busiest = sorted(rules, key=lambda r: (-rules[r]["fires"], r))[:10]
        return {"rules_to_review": review, "busiest_rules": {r: rules[r]["fires"] for r in busiest}, "steps": steps,
                "rules": rules}
