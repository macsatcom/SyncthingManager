import re
from dataclasses import dataclass, field
from typing import Literal

from app.db import Instance
from app.state import InstanceState

MAX_SAMPLES = 5


@dataclass
class FailedGroup:
    reason: str
    count: int
    samples: list[str]


@dataclass
class Issue:
    instance_id: int
    instance_name: str
    severity: Literal["error", "warning"]
    kind: str
    title: str
    detail: str | None = None
    folder_id: str | None = None
    count: int | None = None
    samples: list[str] = field(default_factory=list)
    link: str | None = None


def normalise_reason(msg: str) -> str:
    m = re.sub(r'"[^"]*"', "", msg or "")
    m = re.sub(r"\([^)]*\)", "", m)
    m = re.sub(r"[A-Za-z]:\\[^\s:]*", "", m)
    m = re.sub(r"(?<!\w)/[^\s:]*", "", m)
    m = re.sub(r"\s*:\s*[^:]*\d[^:]*$", "", m)
    m = re.sub(r"\d+(\.\d+)?", "N", m)
    return re.sub(r"\s+", " ", m).strip()


def group_failed_items(errors: list[dict] | None) -> list[FailedGroup]:
    groups: dict[str, FailedGroup] = {}
    for e in errors or []:
        r = normalise_reason(e.get("error", ""))
        g = groups.setdefault(r, FailedGroup(r, 0, []))
        g.count += 1
        if len(g.samples) < MAX_SAMPLES:
            g.samples.append(e.get("path", ""))
    return sorted(groups.values(), key=lambda g: -g.count)


def collect_issues(instances: list[Instance], states: dict[int, InstanceState]) -> list[Issue]:
    out: list[Issue] = []
    for inst in instances:
        s = states.get(inst.id)
        mk = lambda sev, kind, title, **kw: out.append(Issue(inst.id, inst.name, sev, kind, title, **kw))
        if s is None or not s.online:
            mk("error", "unreachable", "Instance unreachable", detail=(s.error if s else None) or "not connected yet")
            continue
        for e in s.system_errors:
            mk("error", "system_error", e.get("message", ""), detail=e.get("when"))
        folders = {f["id"]: f for f in (s.config or {}).get("folders", [])}
        for fid, st in s.folder_status.items():
            if fid in folders and st and (st.get("state") == "error" or st.get("error")):
                mk("error", "folder_error", f"Folder {folders[fid].get('label') or fid} in error state",
                   detail=st.get("error"), folder_id=fid)
        for fid, groups in s.failed_items.items():
            if fid not in folders:
                continue
            for g in groups:
                mk("error", "failed_items", g.reason, folder_id=fid, count=g.count, samples=list(g.samples))
        for addr, err in s.listener_errors.items():
            mk("warning", "listener", f"Listener {addr} failing", detail=err)
        if s.discovery_errors:
            mk("warning", "discovery", f"Discovery: {len(s.discovery_errors)}/{s.discovery_total} failing",
               detail="; ".join(f"{k}: {v}" for k, v in s.discovery_errors.items()))
        if s.restart_required:
            mk("warning", "restart_required", "Restart required")
        n = len(s.pending_devices) + len(s.pending_folders)
        if n:
            mk("warning", "pending", f"{n} pending device/folder request(s)", count=n, link="/pending")
        if s.gui_no_password:
            mk("warning", "gui_no_password", "GUI has no password set")
    return out


def count_issues(issues: list[Issue]) -> tuple[int, int]:
    e = sum(1 for i in issues if i.severity == "error")
    return e, len(issues) - e
