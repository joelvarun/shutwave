"""Human-readable report for a scanned snapshot and its optimal plan."""
from __future__ import annotations

from .scan import DEFAULT_PRESHUTDOWN_TIMEOUT_MS, Snapshot
from .plan import Plan


def ms(v: float) -> str:
    if v >= 60_000:
        return "%.1f min" % (v / 60_000.0)
    return "%.1f s" % (v / 1000.0)


def render(snap: Snapshot, plan: Plan, problems: list[str], hist=None) -> str:
    L: list[str] = []
    add = L.append
    svc = {s.name: s for s in snap.services}
    n = len(snap.services)

    add("shutwave: concurrent preshutdown plan for %s" % snap.machine)
    add("=" * 68)
    add("")
    add("Registry service keys ............ %d" % snap.total_registry_services)
    add("Win32 services enumerated ........ %d" % snap.total_win32_services)
    add("Accepting SERVICE_CONTROL_PRESHUTDOWN %d" % n)
    add("")
    add("Preshutdown surface (SCM notifies these one at a time)")
    add("-" * 68)
    add("  %-32s %10s  %-8s %s" % ("service", "timeout", "source", "stage"))
    for name in sorted(snap.services, key=lambda s: -s.timeout_ms):
        src = "declared" if name.declared_timeout_ms else "default"
        add("  %-32s %10s  %-8s %d"
            % (name.name[:32], ms(name.timeout_ms), src,
               plan.stage_of[name.name]))
    add("")
    add("Dependency structure")
    add("-" * 68)
    edges = snap.edges()
    add("  Precedence edges between preshutdown services: %d" % len(edges))
    for u, v in edges:
        add("    %s must be handled before %s" % (u, v))
    if not edges:
        add("    None. Every preshutdown service is independent of the others,")
        add("    so the serial notification order is not required by any")
        add("    declared dependency.")
    add("  Minimum synchronisation stages: %d" % plan.stages)
    add("")
    add("Worst-case completion of the preshutdown phase")
    add("-" * 68)
    add("  SCM, strictly serial ............ %s (%d ms)"
        % (ms(plan.serial_ms), plan.serial_ms))
    add("  Dependency-optimal concurrency .. %s (%d ms)"
        % (ms(plan.optimal_ms), plan.optimal_ms))
    add("  Reduction ....................... %.2fx" % plan.speedup)
    add("  Critical path ................... %s"
        % (" -> ".join(plan.critical_path) or "(empty)"))
    add("")
    add("Blast radius of one hung handler")
    add("-" * 68)
    add("  Services delayed, SCM serial .... %d" % plan.serial_blocked_max)
    add("  Services delayed, optimal ....... %d" % plan.optimal_blocked_max)
    add("")
    add("Plan verification")
    add("-" * 68)
    if problems:
        for p in problems:
            add("  FAIL %s" % p)
    else:
        add("  PASS %d precedence constraints satisfied, critical path weight"
            % len(set(edges)))
        add("       equals the reported optimum, optimum <= serial cost.")
    add("")

    # Timeouts that only ever cost wall clock: nothing waits behind them in
    # the dependency-optimal plan, and they exceed the SCM default.
    gratuitous = [s for s in snap.services
                  if not plan.successors.get(s.name)
                  and s.timeout_ms > DEFAULT_PRESHUTDOWN_TIMEOUT_MS]
    add("Not load-bearing for ordering")
    add("-" * 68)
    if gratuitous:
        extra = sum(s.timeout_ms for s in gratuitous)
        add("  These declare more than the %s SCM default and have no"
            % ms(DEFAULT_PRESHUTDOWN_TIMEOUT_MS))
        add("  preshutdown service waiting on them, so the only effect of the")
        add("  extra time is worst-case shutdown delay:")
        for s in sorted(gratuitous, key=lambda x: -x.timeout_ms):
            add("    %-32s %s  (%s)"
                % (s.name[:32], ms(s.timeout_ms), s.display_name[:28]))
        add("  Combined serial exposure from these: %s" % ms(extra))
    else:
        add("  None: every declared timeout is at or below the SCM default.")
    add("")

    if hist is not None and hist.n:
        add("Measured shutdowns on this machine (event 200, n=%d)" % hist.n)
        add("-" * 68)
        add("  Total shutdown .............. median %s, mean %s, max %s"
            % (ms(hist.total["median"]), ms(hist.total["mean"]),
               ms(hist.total["max"])))
        add("  Preshutdown notifications ... median %s, mean %s, max %s"
            % (ms(hist.preshutdown["median"]), ms(hist.preshutdown["mean"]),
               ms(hist.preshutdown["max"])))
        add("  Share of total shutdown ..... median %.0f%%, mean %.0f%%"
            % (hist.share_pct["median"], hist.share_pct["mean"]))
        add("  The median is small and the maximum is %.0fx larger: the cost of"
            % (hist.preshutdown["max"] / max(hist.preshutdown["median"], 1.0)))
        add("  this phase lives entirely in the tail, which is what a serial")
        add("  notification order produces.")
        add("")
    return "\n".join(L)
