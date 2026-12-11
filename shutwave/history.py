"""Real shutdown phase timings from the machine's own boot performance log.

Microsoft-Windows-Diagnostics-Performance/Operational event 200 records one
row per shutdown with the phase breakdown in milliseconds. Read with
wevtutil, which is roughly two orders of magnitude faster than Get-WinEvent.
"""
from __future__ import annotations

import statistics
import subprocess
import xml.etree.ElementTree as ET
from dataclasses import dataclass

CHANNEL = "Microsoft-Windows-Diagnostics-Performance/Operational"
NS = "{http://schemas.microsoft.com/win/2004/08/events/event}"

FIELDS = (
    "ShutdownTime",
    "ShutdownPreShutdownNotificationsTime",
    "ShutdownServicesTime",
    "ShutdownSystemSessionsTime",
    "ShutdownUserSessionTime",
)


@dataclass
class PhaseStats:
    n: int
    total: dict[str, float]
    preshutdown: dict[str, float]
    share_pct: dict[str, float]
    rows: list[dict[str, int]]


def _summary(values: list[int]) -> dict[str, float]:
    vals = sorted(values)
    if not vals:
        return {"min": 0.0, "median": 0.0, "mean": 0.0, "p90": 0.0, "max": 0.0}
    return {
        "min": float(vals[0]),
        "median": float(statistics.median(vals)),
        "mean": float(statistics.fmean(vals)),
        "p90": float(vals[min(len(vals) - 1, int(0.9 * len(vals)))]),
        "max": float(vals[-1]),
    }


def stats_from_rows(rows: list[dict]) -> PhaseStats:
    """Summarise already-parsed event 200 rows."""
    totals = [r["ShutdownTime"] for r in rows]
    pre = [r.get("ShutdownPreShutdownNotificationsTime", 0) for r in rows]
    shares = [100.0 * p / t for p, t in zip(pre, totals) if t > 0]
    return PhaseStats(
        n=len(rows),
        total=_summary(totals),
        preshutdown=_summary(pre),
        share_pct=_summary([int(s) for s in shares]),
        rows=rows,
    )


def read_shutdowns(limit: int = 500) -> PhaseStats:
    """Parse event 200 records. Returns empty stats if the channel is absent."""
    cmd = ["wevtutil", "qe", CHANNEL, "/q:*[System[(EventID=200)]]",
           "/f:xml", "/c:%d" % limit, "/e:Root"]
    try:
        raw = subprocess.run(cmd, capture_output=True, text=True,
                             timeout=120).stdout
    except (OSError, subprocess.SubprocessError):
        raw = ""
    rows: list[dict[str, int]] = []
    if raw.strip():
        try:
            root = ET.fromstring(raw)
        except ET.ParseError:
            root = None
        if root is not None:
            for ev in root.findall(NS + "Event"):
                data = ev.find(NS + "EventData")
                if data is None:
                    continue
                vals = {}
                for d in data.findall(NS + "Data"):
                    name = d.get("Name")
                    if name in FIELDS:
                        try:
                            vals[name] = int(d.text or 0)
                        except ValueError:
                            pass
                if "ShutdownTime" in vals:
                    rows.append(vals)

    return stats_from_rows(rows)
