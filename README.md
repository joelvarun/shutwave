# shutwave

Measures how much of the Windows preshutdown phase is serialised for no declared reason, and computes the provably optimal concurrent plan from the machine's own service dependency graph.

## The problem

When Windows shuts down, the Service Control Manager does not stop every service at once. Services that register for `SERVICE_CONTROL_PRESHUTDOWN` get a privileged early notification so they can flush state before the normal shutdown sequence begins. SCM sends that notification to **one service at a time**, and waits for each service to stop or for its `PreshutdownTimeout` to elapse before moving to the next one.

That design makes the worst case additive. If seventeen services register for preshutdown, the phase cannot finish faster than the slowest one, and in the worst case it takes the **sum** of all seventeen timeouts. A single wedged handler does not just cost its own timeout, it pushes every service behind it in the queue.

Windows exposes no tool that answers the obvious question: does anything actually require that order? `sc qc` prints one service's dependencies. Task Manager shows a startup impact label. Neither builds the graph, and neither tells you what the serialisation is costing.

## What this does

`shutwave` reads the live machine (read-only, no administrator rights required) and:

1. Enumerates every Win32 service and finds the ones whose `ControlsAccepted` mask includes `SERVICE_ACCEPT_PRESHUTDOWN`.
2. Reads each one's effective preshutdown timeout: the declared `PreshutdownTimeout` value, or the documented 3 minute SCM default.
3. Builds the full service dependency graph from `DependOnService` and `DependOnGroup` across all 876 registry service keys, expanding load order groups to their members, and takes the transitive closure.
4. Induces the precedence relation on the preshutdown set only. If `u` depends on `v`, SCM must handle `u` before `v`, so that is a real ordering constraint.
5. Solves for the optimal concurrent plan: the weighted longest path through that DAG.
6. Verifies the plan against every declared constraint and against its own reported optimum.
7. Reports the gap, names the timeouts that are not load-bearing, and cross-checks the result against the machine's own recorded shutdown history.

The planner is exact, not a heuristic. With unlimited concurrency and precedence constraints, minimum makespan is the weighted longest path:

- **Lower bound.** Every service on a path must finish before its successor starts, so any feasible schedule costs at least that path's weight. Taking the heaviest path, `Cmax >= longest path`.
- **Achievability.** Release each service the instant all its predecessors finish. By induction on topological order, each service finishes at exactly its longest path weight, so `Cmax` equals the longest path.

Both directions hold, so the longest path is the optimum, and `verify()` re-checks the certificate on every run.

## Why it is interesting

The measured result on the test machine is stronger than expected: **there are zero precedence edges between the seventeen preshutdown services.** Not one of them transitively depends on another. They depend on `RpcSs`, `Mup`, `nsi` and similar infrastructure, none of which registers for preshutdown.

So the entire serial order is gratuitous. The declared dependency graph permits a single concurrent stage. Windows spends a notification queue seventeen deep enforcing an order that nothing asked for, and the cost of that choice is a worst case that grows with every service that registers.

The second finding is directly actionable. Three services declare timeouts far above the SCM default (`DeviceInstall` and `UsoSvc` at 60 minutes each, `gpsvc` at 15) and nothing in the preshutdown set waits on any of them. Those 135 minutes of combined exposure buy no ordering guarantee at all. `PreshutdownTimeout` is a supported registry value, so that part is a knob a machine owner can actually turn.

## Architecture

FigJam board: https://www.figma.com/board/gvvAkAgalR7csiZOd3jSR7

The diagram shows how the live SCM enumeration, the registry dependency graph, and the boot performance event log feed the exact planner, and how the planner output fans out into the verifier, the text report, and the before/after chart.

Algorithm flow:

```mermaid
graph TD
  A["Enumerate Win32 services"] --> B{"Accepts PRESHUTDOWN?"}
  B -->|"no"| C["Ignore"]
  B -->|"yes"| D["Effective timeout: declared or 3 min default"]
  D --> E["Transitive dependency closure over all 876 service keys"]
  E --> F["Induce precedence edges on the preshutdown set"]
  F --> G["Topological order"]
  G --> H["Weighted longest path = exact optimum"]
  H --> I["Verify every edge and the path certificate"]
  I --> J["Report, remediation, chart"]
```

## Results

![Before vs After](docs/before_after.png)

Every number in that figure comes from one scan of a live Windows 11 machine. Nothing is simulated.

The metric is **worst-case completion time of the preshutdown notification phase**: how long the phase can take if each service uses its full registered timeout. That is the quantity SCM's serial design bounds, and it is computed from the seventeen real services, their real `PreshutdownTimeout` values, and their real dependency graph.

- **Baseline (what SCM does today): 177.0 minutes.** One notification at a time, so the bound is the sum of all seventeen timeouts.
- **Result (dependency-optimal concurrency): 60.0 minutes.** The weighted longest path, which here is the single heaviest service, `DeviceInstall`. A **2.95x** reduction.
- **Blast radius: 16 services down to 0.** Under the serial order a single hung handler delays every service queued behind it. Under the optimal plan nothing waits on anything, because there is nothing to wait for.
- **Synchronisation stages: 17 down to 1.**

The fourth panel is the honesty check, and it is the reason the worst case matters. Across 34 shutdowns recorded in this machine's own `Microsoft-Windows-Diagnostics-Performance` event 200 history, the preshutdown phase has a median of 1.6 seconds, a mean of 34.3 seconds, and a maximum of 342.7 seconds. The maximum is 212 times the median. The phase is usually free and occasionally enormous, which is exactly the shape a serial queue with per-item timeouts produces: almost always nobody stalls, and when somebody does, everyone behind them pays.

Two caveats stated plainly. First, 177.0 minutes is a bound, not a typical shutdown, and the figure labels it as such. Second, SCM's dispatcher is not user-replaceable, so `shutwave` is a measurement and planning tool, not a patch. What it changes is what you know: which services are on the preshutdown surface, which timeouts are load-bearing, and what the serial order is costing you in the tail.

## How to run it

Requires Windows and Python 3.10 or newer.

```
pip install -r requirements.txt
python demo.py
```

That scans the live machine, prints the report, and writes `docs/before_after.png`.

Other modes:

```
python demo.py --save examples/snapshot.json    scan and save the raw scan
python demo.py --snapshot examples/snapshot-laptop.json
python demo.py --no-chart                       report only
python demo.py --no-history                     skip the event log read
python tests/test_plan.py                       check the planner
```

The committed scan reproduces the committed chart byte for byte:

```
python demo.py --snapshot examples/snapshot-laptop.json --out /tmp/repro.png
```

This matters because the preshutdown set is the set of services **currently running** that accept preshutdown. User-profile services such as `UnistoreSvc` and `gpsvc` start and stop during normal use, so two live scans minutes apart can legitimately report a different service count. A saved snapshot pins the run.

`python tests/test_plan.py` checks the planner against graphs with a hand-computed optimum: independent nodes collapsing to one stage, a chain that cannot be compressed, a diamond where the optimum takes the heavy branch, and a cycle that must be rejected.

## Example output

Full report in `examples/report.txt`. Abridged:

```
Registry service keys ............ 876
Win32 services enumerated ........ 320
Accepting SERVICE_CONTROL_PRESHUTDOWN 17

Dependency structure
--------------------------------------------------------------------
  Precedence edges between preshutdown services: 0
    None. Every preshutdown service is independent of the others,
    so the serial notification order is not required by any
    declared dependency.
  Minimum synchronisation stages: 1

Worst-case completion of the preshutdown phase
--------------------------------------------------------------------
  SCM, strictly serial ............ 177.0 min (10620000 ms)
  Dependency-optimal concurrency .. 60.0 min (3600000 ms)
  Reduction ....................... 2.95x
  Critical path ................... DeviceInstall

Blast radius of one hung handler
--------------------------------------------------------------------
  Services delayed, SCM serial .... 16
  Services delayed, optimal ....... 0

Plan verification
--------------------------------------------------------------------
  PASS 0 precedence constraints satisfied, critical path weight
       equals the reported optimum, optimum <= serial cost.

Not load-bearing for ordering
--------------------------------------------------------------------
    DeviceInstall                    60.0 min  (Device Install Service)
    UsoSvc                           60.0 min  (Update Orchestrator Service)
    gpsvc                            15.0 min  (Group Policy Client)
  Combined serial exposure from these: 135.0 min

Measured shutdowns on this machine (event 200, n=34)
--------------------------------------------------------------------
  Preshutdown notifications ... median 1.6 s, mean 34.3 s, max 5.7 min
  The median is small and the maximum is 212x larger.
```

On a machine where preshutdown services do depend on each other, the edge list is printed, `stages` rises above 1, and the critical path names the chain that forces it.

## Layout

```
shutwave/scan.py      live SCM and registry probe, read-only
shutwave/plan.py      exact weighted longest path planner plus verifier
shutwave/history.py   event 200 shutdown phase timings via wevtutil
shutwave/report.py    text report and remediation list
shutwave/chart.py     before/after figure
demo.py               end to end entry point
tests/test_plan.py    planner checks against known optima
examples/             committed scan, report, reproducible chart input
```

## License

MIT
