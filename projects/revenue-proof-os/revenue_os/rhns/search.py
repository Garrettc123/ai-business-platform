"""Recursive best-first evidence search, in the spirit of Language Agent Tree Search (LATS).

Each finding worth a closer look is a node; its children are its next evidence steps (memory of
earlier outcomes, other sources about the same subject, data quality, deadlines). The search
repeatedly selects the node with the highest priority, expands it by one step, lets the engine
evaluate it again, and backs up what the step learned: a fact found for one subject is shared
with its siblings, which can end their progression without spending their own steps. It stops
when the step budget, the number of nodes allowed to start, or the deadline runs out; nodes
already started are finished first.

A node needs: .done, .started, .step(budget) -> steps spent.
A budget needs: .remaining() -> int.
"""
from __future__ import annotations

import time


class StepBudget:
    def __init__(self, steps: int):
        self.left = int(steps)

    def remaining(self) -> int:
        return self.left

    def spend(self, n: int = 1):
        self.left -= n


def best_first(nodes, budget, *, max_started: int, start_cost: int, priority, deadline: float | None = None,
               on_step=None, clock=time.monotonic) -> dict:
    frontier = [n for n in nodes if not n.done]
    stats = {"candidates": len(frontier), "expansions": 0, "started": 0, "deadline_hit": False}
    while frontier:
        late = deadline is not None and clock() >= deadline
        if late and any(not n.started for n in frontier):
            stats["deadline_hit"] = True
        can_start = not late and stats["started"] < max_started and budget.remaining() >= start_cost
        options = [n for n in frontier if n.started or can_start]
        if not options:
            break
        node = max(options, key=priority)  # the first of equals wins: ties keep the caller's order
        if not node.started:
            stats["started"] += 1
        spent = node.step(budget)
        stats["expansions"] += 1
        if on_step is not None:
            on_step(node, spent)
        frontier = [n for n in frontier if not n.done]
    return stats
