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

import heapq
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
    """Priorities are read again when a node reaches the top and after each of its own steps, so one that falls
    while it waits is put back in its place. One that rises is noticed when it reaches the top."""
    nodes = list(nodes)
    # A heap, so a file with 100,000 findings costs a few comparisons a step, not a pass over all of them.
    # The position breaks ties: of equals, the first in the caller's order wins.
    frontier = [(-priority(n), i) for i, n in enumerate(nodes) if not n.done]
    heapq.heapify(frontier)
    stats = {"candidates": len(frontier), "expansions": 0, "started": 0, "deadline_hit": False}
    while frontier:
        rank, i = heapq.heappop(frontier)
        node = nodes[i]
        if node.done:  # a sibling's step ended it
            continue
        if -priority(node) > rank:
            heapq.heappush(frontier, (-priority(node), i))
            continue
        if not node.started:
            if deadline is not None and clock() >= deadline:
                stats["deadline_hit"] = True
                continue
            if stats["started"] >= max_started or budget.remaining() < start_cost:
                continue  # neither ever becomes possible again, so it leaves the search
            stats["started"] += 1
        spent = node.step(budget)
        stats["expansions"] += 1
        if on_step is not None:
            on_step(node, spent)
        if not node.done:
            heapq.heappush(frontier, (-priority(node), i))
    return stats
