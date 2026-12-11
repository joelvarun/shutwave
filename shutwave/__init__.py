"""shutwave: exact concurrent preshutdown planning for Windows services."""
from .scan import Service, Snapshot, scan
from .plan import Plan, build, verify
from .history import PhaseStats, read_shutdowns, stats_from_rows
from .report import render

__all__ = ["Service", "Snapshot", "scan", "Plan", "build", "verify",
           "PhaseStats", "read_shutdowns", "stats_from_rows", "render"]
__version__ = "1.0.0"
