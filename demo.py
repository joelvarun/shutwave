"""End-to-end run: scan the live machine, plan, verify, report, chart.

    python demo.py                      scan this machine
    python demo.py --snapshot s.json    reuse a saved scan
    python demo.py --save s.json        scan and save the raw snapshot
    python demo.py --no-chart           skip docs/before_after.png
"""
from __future__ import annotations

import argparse
import os
import sys

from shutwave import (build, read_shutdowns, render, scan,
                      stats_from_rows, verify)
from shutwave.scan import Snapshot


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Concurrent preshutdown planner.")
    ap.add_argument("--snapshot", help="load a previously saved scan")
    ap.add_argument("--save", help="write the raw scan to this path")
    ap.add_argument("--no-chart", action="store_true")
    ap.add_argument("--no-history", action="store_true")
    ap.add_argument("--out", default=os.path.join("docs", "before_after.png"))
    args = ap.parse_args(argv)

    if args.snapshot:
        with open(args.snapshot, encoding="utf-8") as fh:
            snap = Snapshot.from_json(fh.read())
        print("loaded snapshot for %s" % snap.machine)
    else:
        if sys.platform != "win32":
            print("scanning requires Windows; pass --snapshot instead")
            return 2
        snap = scan()

    hist = None
    if args.no_history:
        pass
    elif snap.history_rows:
        hist = stats_from_rows(snap.history_rows)
    elif sys.platform == "win32":
        hist = read_shutdowns()
        snap.history_rows = hist.rows

    if args.save:
        with open(args.save, "w", encoding="utf-8") as fh:
            fh.write(snap.to_json())
        print("snapshot written to %s" % args.save)

    names = [s.name for s in snap.services]
    weights = {s.name: s.timeout_ms for s in snap.services}
    edges = snap.edges()

    if not names:
        print("no service on this machine accepts SERVICE_CONTROL_PRESHUTDOWN")
        return 0

    plan = build(names, weights, edges)
    problems = verify(plan, edges, weights)

    print()
    print(render(snap, plan, problems, hist))

    if not args.no_chart:
        from shutwave.chart import draw
        path = draw(snap, plan, hist, args.out)
        print("chart written to %s" % path)

    return 1 if problems else 0


if __name__ == "__main__":
    raise SystemExit(main())
