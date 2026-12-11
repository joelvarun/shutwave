"""Exact concurrent preshutdown plan.

The Service Control Manager notifies preshutdown-accepting services one at a
time, waiting for each to acknowledge (or for its timeout to expire) before
moving to the next. Worst-case completion is therefore the sum of every
registered timeout.

The declared dependency graph is a partial order, not a total one. With
unlimited concurrency and precedence constraints the minimum makespan is the
weighted longest path through the dependency DAG. That is the classic
P-infinity | prec | Cmax problem, and the longest path is exactly optimal:

  Lower bound: every service on a path must finish before its successor can
  start, so any feasible schedule takes at least the path weight. The bound
  holds for the heaviest path, so Cmax >= longest path.

  Achievability: release each service the instant all of its predecessors
  have finished. By induction on topological order, service s finishes at
  exactly its longest-path-to-s weight, so Cmax equals the longest path.

So the longest path is both a lower bound and attained: it is the optimum.
"""
from __future__ import annotations

from dataclasses import dataclass


@dataclass
class Plan:
    order: list[str]                  # topological order used
    stage_of: dict[str, int]          # service -> 0-based concurrency stage
    finish_ms: dict[str, int]         # earliest finish under the optimal plan
    serial_ms: int                    # SCM behaviour: sum of all timeouts
    optimal_ms: int                   # weighted longest path
    stages: int                       # number of synchronisation rounds
    critical_path: list[str]          # the path that attains optimal_ms
    successors: dict[str, list[str]]  # transitive successors (blast radius)

    @property
    def speedup(self) -> float:
        return self.serial_ms / self.optimal_ms if self.optimal_ms else 1.0

    @property
    def serial_blocked_max(self) -> int:
        """Services delayed by a single hung handler, worst case, under SCM."""
        return max(len(self.order) - 1, 0)

    @property
    def optimal_blocked_max(self) -> int:
        """Same question under the dependency-optimal plan."""
        if not self.successors:
            return 0
        return max(len(v) for v in self.successors.values())


def _toposort(nodes: list[str], edges: list[tuple[str, str]]) -> list[str]:
    indeg = {n: 0 for n in nodes}
    adj: dict[str, list[str]] = {n: [] for n in nodes}
    for u, v in edges:
        adj[u].append(v)
        indeg[v] += 1
    ready = sorted(n for n in nodes if indeg[n] == 0)
    out = []
    while ready:
        n = ready.pop(0)
        out.append(n)
        for m in adj[n]:
            indeg[m] -= 1
            if indeg[m] == 0:
                ready.append(m)
        ready.sort()
    if len(out) != len(nodes):
        raise ValueError("dependency cycle among preshutdown services: %s"
                         % sorted(set(nodes) - set(out)))
    return out


def build(nodes: list[str], weights: dict[str, int],
          edges: list[tuple[str, str]]) -> Plan:
    """Compute the exact optimal concurrent preshutdown plan."""
    edges = sorted(set((u, v) for u, v in edges if u != v and u in weights
                       and v in weights))
    order = _toposort(nodes, edges)

    preds: dict[str, list[str]] = {n: [] for n in nodes}
    succs: dict[str, list[str]] = {n: [] for n in nodes}
    for u, v in edges:
        preds[v].append(u)
        succs[u].append(v)

    start, finish, stage, via = {}, {}, {}, {}
    for n in order:
        if preds[n]:
            best = max(preds[n], key=lambda p: finish[p])
            start[n] = finish[best]
            via[n] = best
            stage[n] = max(stage[p] for p in preds[n]) + 1
        else:
            start[n] = 0
            via[n] = None
            stage[n] = 0
        finish[n] = start[n] + weights[n]

    optimal = max(finish.values()) if finish else 0
    # Walk back from the service that attains the optimum.
    path = []
    cur = max(finish, key=lambda n: finish[n]) if finish else None
    while cur is not None:
        path.append(cur)
        cur = via[cur]
    path.reverse()

    # Transitive successors: the blast radius of one hung handler.
    trans: dict[str, list[str]] = {}
    for n in reversed(order):
        acc = set()
        for m in succs[n]:
            acc.add(m)
            acc |= set(trans[m])
        trans[n] = sorted(acc)

    return Plan(
        order=order,
        stage_of=stage,
        finish_ms=finish,
        serial_ms=sum(weights[n] for n in nodes),
        optimal_ms=optimal,
        stages=(max(stage.values()) + 1) if stage else 0,
        critical_path=path,
        successors=trans,
    )


def verify(plan: Plan, edges: list[tuple[str, str]],
           weights: dict[str, int]) -> list[str]:
    """Check the plan against every declared constraint. Empty list is a pass."""
    problems = []
    for u, v in set(edges):
        if u == v or u not in plan.finish_ms or v not in plan.finish_ms:
            continue
        start_v = plan.finish_ms[v] - weights[v]
        if start_v < plan.finish_ms[u]:
            problems.append("%s starts at %d before dependency %s finishes at %d"
                            % (v, start_v, u, plan.finish_ms[u]))
        if plan.stage_of[v] <= plan.stage_of[u]:
            problems.append("%s shares or precedes the stage of %s" % (v, u))
    # The reported optimum must equal the weight of the reported critical path.
    path_weight = sum(weights[n] for n in plan.critical_path)
    if path_weight != plan.optimal_ms:
        problems.append("critical path weight %d != reported optimum %d"
                        % (path_weight, plan.optimal_ms))
    # The optimum can never exceed the serial cost.
    if plan.optimal_ms > plan.serial_ms:
        problems.append("optimum %d exceeds serial cost %d"
                        % (plan.optimal_ms, plan.serial_ms))
    return problems
