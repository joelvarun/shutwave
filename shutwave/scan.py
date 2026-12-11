"""Read the live Service Control Manager preshutdown surface.

Everything here is read-only: EnumServicesStatusEx plus HKLM registry reads.
No administrator rights are required and no service state is changed.
"""
from __future__ import annotations

import json
from dataclasses import dataclass, asdict, field
from datetime import datetime, timezone

SERVICE_ACCEPT_PRESHUTDOWN = 0x00000100

# SCM default when a service registers for preshutdown without declaring a
# timeout (Services\<name>\PreshutdownTimeout). Documented as 3 minutes.
DEFAULT_PRESHUTDOWN_TIMEOUT_MS = 180_000

SERVICES_KEY = r"SYSTEM\CurrentControlSet\Services"


@dataclass
class Service:
    name: str
    display_name: str
    timeout_ms: int
    declared_timeout_ms: int | None
    state: int
    direct_deps: list[str] = field(default_factory=list)
    transitive_deps: list[str] = field(default_factory=list)


@dataclass
class Snapshot:
    machine: str
    services: list[Service]
    total_win32_services: int
    total_registry_services: int
    scanned_at: str = ""
    # Raw event 200 rows, carried along so a saved scan reproduces the exact
    # figure on any machine. The running preshutdown set changes over time,
    # so a live rescan will not match a saved one.
    history_rows: list = field(default_factory=list)

    def to_json(self) -> str:
        d = asdict(self)
        return json.dumps(d, indent=2)

    @classmethod
    def from_json(cls, text: str) -> "Snapshot":
        d = json.loads(text)
        d["services"] = [Service(**s) for s in d["services"]]
        return cls(**d)

    def edges(self) -> list[tuple[str, str]]:
        """Precedence edges (u, v): u must be handled before v.

        SCM stops a dependent before the service it depends on, so a
        dependency edge is also the notification-order constraint.
        """
        present = {s.name.lower(): s.name for s in self.services}
        out = []
        for s in self.services:
            for d in s.transitive_deps:
                if d in present and present[d] != s.name:
                    out.append((s.name, present[d]))
        return out


def _read_registry_graph():
    """Return (deps, groups, names) over every service key in the registry."""
    import winreg

    root = winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, SERVICES_KEY)

    def value(handle, name):
        try:
            return winreg.QueryValueEx(handle, name)[0]
        except OSError:
            return None

    def as_list(v):
        if v is None:
            return []
        if isinstance(v, str):
            v = [v]
        return [x for x in v if x]

    names, i = [], 0
    while True:
        try:
            names.append(winreg.EnumKey(root, i))
            i += 1
        except OSError:
            break

    deps, groups, timeouts = {}, {}, {}
    handles = {}
    for n in names:
        try:
            handles[n] = winreg.OpenKey(root, n)
        except OSError:
            continue
    for n, h in handles.items():
        key = n.lower()
        deps[key] = [d.lower() for d in as_list(value(h, "DependOnService"))]
        timeouts[key] = value(h, "PreshutdownTimeout")
        g = value(h, "Group")
        if g:
            groups.setdefault(g.lower(), []).append(key)
    # DependOnGroup names a load-order group, which expands to its members.
    for n, h in handles.items():
        key = n.lower()
        for g in as_list(value(h, "DependOnGroup")):
            deps[key].extend(m for m in groups.get(g.lower(), []) if m != key)
    return deps, timeouts, names


def _closure(deps: dict[str, list[str]], start: str) -> set[str]:
    seen, stack = set(), list(deps.get(start, []))
    while stack:
        cur = stack.pop()
        if cur in seen:
            continue
        seen.add(cur)
        stack.extend(deps.get(cur, []))
    return seen


def scan() -> Snapshot:
    """Scan the live machine. Windows only."""
    import win32api
    import win32service as wsv

    deps, reg_timeouts, reg_names = _read_registry_graph()

    scm = wsv.OpenSCManager(None, None, wsv.SC_MANAGER_ENUMERATE_SERVICE)
    try:
        listed = wsv.EnumServicesStatusEx(scm, wsv.SERVICE_WIN32,
                                          wsv.SERVICE_STATE_ALL)
    finally:
        wsv.CloseServiceHandle(scm)

    services = []
    for s in listed:
        if not s.get("ControlsAccepted", 0) & SERVICE_ACCEPT_PRESHUTDOWN:
            continue
        name = s["ServiceName"]
        key = name.lower()
        declared = reg_timeouts.get(key)
        declared = int(declared) if isinstance(declared, int) else None
        services.append(Service(
            name=name,
            display_name=s.get("DisplayName") or name,
            timeout_ms=declared if declared else DEFAULT_PRESHUTDOWN_TIMEOUT_MS,
            declared_timeout_ms=declared,
            state=int(s.get("CurrentState", 0)),
            direct_deps=sorted(set(deps.get(key, []))),
            transitive_deps=sorted(_closure(deps, key)),
        ))
    services.sort(key=lambda x: (-x.timeout_ms, x.name.lower()))
    return Snapshot(
        scanned_at=datetime.now(timezone.utc).isoformat(timespec="seconds"),
        machine=win32api.GetComputerName(),
        services=services,
        total_win32_services=len(listed),
        total_registry_services=len(reg_names),
    )
