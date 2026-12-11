"""Before/after figure. Every number comes from the live scan and plan."""
from __future__ import annotations

import os

SURFACE = "#fcfcfb"
INK = "#0b0b0b"
INK_2 = "#52514e"
MUTED = "#898781"
GRID = "#e1e0d9"
AXIS = "#c3c2b7"
BEFORE = "#2a78d6"   # categorical slot 1
AFTER = "#eb6834"    # categorical slot 2

LBL_BEFORE = "SCM, strictly serial"
LBL_AFTER = "shutwave plan"


def _style(ax):
    ax.set_facecolor(SURFACE)
    ax.grid(axis="y", color=GRID, linewidth=0.8, zorder=0)
    ax.set_axisbelow(True)
    for side in ("top", "right"):
        ax.spines[side].set_visible(False)
    for side in ("left", "bottom"):
        ax.spines[side].set_color(AXIS)
        ax.spines[side].set_linewidth(1.0)
    ax.tick_params(colors=MUTED, labelsize=9, length=0)
    for t in ax.get_xticklabels():
        t.set_color(INK_2)


def _pair(ax, before, after, unit, fmt="%.1f"):
    bars = ax.bar([0, 1], [before, after], width=0.52, linewidth=0,
                  color=[BEFORE, AFTER], zorder=3)
    ax.set_xticks([0, 1])
    ax.set_xticklabels([LBL_BEFORE, LBL_AFTER], fontsize=8.5)
    ax.set_ylabel(unit, color=INK_2, fontsize=9)
    top = max(before, after, 1e-9)
    ax.set_ylim(0, top * 1.28)
    for b, v in zip(bars, (before, after)):
        ax.text(b.get_x() + b.get_width() / 2, v + top * 0.035, fmt % v,
                ha="center", va="bottom", fontsize=10.5, color=INK,
                fontweight="bold")
    return bars


def draw(snap, plan, hist, out_path: str) -> str:
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    fig, axes = plt.subplots(2, 2, figsize=(11.6, 8.2))
    fig.patch.set_facecolor(SURFACE)
    (a1, a2), (a3, a4) = axes
    for ax in (a1, a2, a3, a4):
        _style(ax)

    n = len(snap.services)

    # 1. worst-case completion of the whole preshutdown phase
    _pair(a1, plan.serial_ms / 60000.0, plan.optimal_ms / 60000.0, "minutes")
    a1.set_title("Worst-case preshutdown completion\n%d services, real registered timeouts"
                 % n, fontsize=10.5, color=INK, loc="left", pad=10)
    a1.text(0.5, 0.945, "%.2fx lower worst case" % plan.speedup,
            transform=a1.transAxes, ha="center", va="top", fontsize=10,
            color=INK_2)

    # 2. blast radius of a single hung handler
    _pair(a2, plan.serial_blocked_max, plan.optimal_blocked_max,
          "services delayed", fmt="%.0f")
    a2.set_title("Blast radius of one hung handler\nservices whose notification waits behind it",
                 fontsize=10.5, color=INK, loc="left", pad=10)

    # 3. completion time of the k-th notification
    tos = sorted((s.timeout_ms for s in snap.services), reverse=True)
    serial, run = [], 0
    for t in tos:
        run += t
        serial.append(run / 60000.0)
    conc = [t / 60000.0 for t in tos]
    x = range(1, n + 1)
    a3.step(x, serial, where="mid", color=BEFORE, linewidth=2.0,
            label=LBL_BEFORE, zorder=3)
    a3.step(x, conc, where="mid", color=AFTER, linewidth=2.0,
            label=LBL_AFTER, zorder=3)
    a3.scatter([n], [serial[-1]], s=42, color=BEFORE, zorder=4,
               edgecolor=SURFACE, linewidth=2)
    a3.scatter([1], [conc[0]], s=42, color=AFTER, zorder=4,
               edgecolor=SURFACE, linewidth=2)
    a3.text(n, serial[-1], "  %.0f min" % serial[-1], ha="right", va="bottom",
            fontsize=10, color=INK, fontweight="bold")
    a3.text(n * 0.32, conc[0] * 1.06, "%.0f min ceiling" % conc[0], ha="left",
            va="bottom", fontsize=10, color=INK, fontweight="bold")
    a3.set_xlabel("notification index", color=INK_2, fontsize=9)
    a3.set_ylabel("minutes until it completes", color=INK_2, fontsize=9)
    a3.set_title("When each notification can finish\nserial order accumulates, concurrency does not",
                 fontsize=10.5, color=INK, loc="left", pad=10)
    a3.legend(frameon=False, fontsize=9, labelcolor=INK_2, loc="upper left")

    # 4. observed evidence that this phase really does have a tail
    if hist is not None and hist.n:
        keys = ("median", "mean", "max")
        vals = [hist.preshutdown[k] / 1000.0 for k in keys]
        bars = a4.bar(range(3), vals, width=0.52, linewidth=0, color=BEFORE,
                      zorder=3)
        a4.set_yscale("log")
        a4.set_xticks(range(3))
        a4.set_xticklabels(["median", "mean", "max"], fontsize=9)
        a4.set_ylabel("seconds (log)", color=INK_2, fontsize=9)
        a4.set_ylim(max(min(vals) * 0.4, 0.2), max(vals) * 4.0)
        for b, v in zip(bars, vals):
            a4.text(b.get_x() + b.get_width() / 2, v * 1.15, "%.1f s" % v,
                    ha="center", va="bottom", fontsize=10.5, color=INK,
                    fontweight="bold")
        a4.set_title("Measured preshutdown phase, %d recorded shutdowns\nthis machine's own event 200 history"
                     % hist.n, fontsize=10.5, color=INK, loc="left", pad=10)
        a4.grid(axis="y", color=GRID, linewidth=0.8, which="major", zorder=0)
        a4.grid(axis="y", which="minor", visible=False)
    else:
        a4.axis("off")

    fig.suptitle("shutwave: Windows preshutdown notifications, serial versus dependency-optimal",
                 fontsize=13.5, color=INK, x=0.012, ha="left", y=0.975)
    fig.text(0.012, 0.012,
             "Host %s. %d of %d Win32 services accept SERVICE_CONTROL_PRESHUTDOWN; "
             "%d declared precedence edges between them."
             % (snap.machine, n, snap.total_win32_services, len(snap.edges())),
             fontsize=8.5, color=MUTED, ha="left")
    fig.tight_layout(rect=(0, 0.03, 1, 0.935))

    d = os.path.dirname(out_path)
    if d:
        os.makedirs(d, exist_ok=True)
    fig.savefig(out_path, dpi=150, facecolor=SURFACE)
    return out_path
