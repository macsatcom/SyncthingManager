import hashlib
from dataclasses import asdict, dataclass, field

from app.db import Instance
from app.issues import collect_issues, normalise_reason
from app.notify.types import DEFAULT_HOURLY_CAP, DEFAULT_RESOLVE_AFTER_S, TYPES, Settings
from app.state import InstanceState

WINDOW_S = 3600
KIND_TYPE = {
    "unreachable": "instance_unreachable",
    "folder_error": "folder_error",
    "system_error": "system_error",
    "restart_required": "restart_required",
    "gui_no_password": "security_warning",
}


@dataclass
class NIssue:
    key: str
    type: str
    severity: str
    instance_id: int
    instance_name: str
    folder_id: str | None
    folder_label: str | None
    title: str
    text: str


@dataclass
class IssueState:
    key: str
    type: str
    instance_id: int
    first_seen: float
    sent_channels: list[str] = field(default_factory=list)
    notified_at: float | None = None
    last_reminder: float | None = None
    snapshot: dict = field(default_factory=dict)
    cleared_at: float | None = None


@dataclass
class Notification:
    time: float
    type: str
    severity: str
    instance_id: int
    instance_name: str
    folder_id: str | None
    folder_label: str | None
    key: str
    title: str
    text: str
    resolved: bool
    reminder: bool
    channels: list[str]
    duration_s: float | None = None


def format_duration(s: float) -> str:
    m = int(s // 60)
    if m < 1:
        return "<1m"
    d, h, m = m // 1440, m % 1440 // 60, m % 60
    if d:
        return f"{d}d {h}h"
    return f"{h}h {m}m" if h else f"{m}m"


def _join(*parts) -> str:
    return " · ".join(p for p in parts if p)


def current_issues(
    instances: list[Instance], states: dict[int, InstanceState]
) -> tuple[dict[str, NIssue], set[int]]:
    out: dict[str, NIssue] = {}
    down: set[int] = set()
    names = {i.id: i.name for i in instances}
    labels: dict[int, dict[str, str]] = {}

    def add(key, typ, iid, title, text, folder_id=None):
        label = labels.get(iid, {}).get(folder_id) if folder_id else None
        out[key] = NIssue(key, typ, TYPES[typ].severity, iid, names[iid], folder_id, label, title, text)

    for inst in instances:
        s = states.get(inst.id)
        if s is not None and s.online:
            labels[inst.id] = {
                f["id"]: (f.get("label") or f["id"]) for f in (s.config or {}).get("folders", [])
            }
        else:
            down.add(inst.id)
    unsynced = {i.id for i in instances
                if states.get(i.id) is None or not states[i.id].first_sync_done}

    for i in collect_issues(instances, states):
        typ = KIND_TYPE.get(i.kind)
        if typ is None or (typ == "instance_unreachable" and i.instance_id in unsynced):
            continue
        iid, name = i.instance_id, i.instance_name
        if typ == "instance_unreachable":
            add(f"{typ}:{iid}", typ, iid, f"{name}: unreachable", i.detail or "")
        elif typ == "folder_error":
            lbl = labels[iid].get(i.folder_id, i.folder_id)
            add(f"{typ}:{iid}:{i.folder_id}", typ, iid, f"{lbl}: folder error", _join(name, i.detail), i.folder_id)
        elif typ == "system_error":
            h = hashlib.sha1(normalise_reason(i.title).encode()).hexdigest()[:12]
            add(f"{typ}:{iid}:{h}", typ, iid, f"{name}: system error", i.title)
        elif typ == "restart_required":
            add(f"{typ}:{iid}", typ, iid, f"{name}: restart required", "")
        else:
            add(f"{typ}:{iid}", typ, iid, f"{name}: GUI has no password", "")

    for inst in instances:
        s = states.get(inst.id)
        if inst.id in down or s is None:
            continue
        iid, name = inst.id, inst.name
        for fid, groups in s.failed_items.items():
            if fid not in labels[iid]:
                continue
            for g in groups:
                add(
                    f"folder_failed_items:{iid}:{fid}:{g.reason}",
                    "folder_failed_items", iid,
                    f"{labels[iid][fid]}: {g.count} items failing", _join(name, g.reason), fid,
                )
        for addr, err in s.listener_errors.items():
            add(f"discovery_listener:{iid}:listener:{addr}", "discovery_listener", iid,
                f"{name}: listener {addr} failing", err or "")
        for srv, err in s.discovery_errors.items():
            add(f"discovery_listener:{iid}:discovery:{srv}", "discovery_listener", iid,
                f"{name}: discovery {srv} failing", err or "")
        for dev, info in s.pending_devices.items():
            who = (info or {}).get("name") or dev
            add(f"pending_request:{iid}:device:{dev}", "pending_request", iid,
                f"{name}: new device request", f"{who} wants to connect")
        for fid, info in s.pending_folders.items():
            offers = (info or {}).get("offeredBy") or {"": {}}
            for dev, o in offers.items():
                label = (o or {}).get("label") or fid
                add(f"pending_request:{iid}:folder:{fid}:{dev}", "pending_request", iid,
                    f"{name}: new folder offered", f"{label}" + (f" offered by {dev}" if dev else ""))
    return dict(sorted(out.items())), down


def _channels(settings: Settings, typ: str) -> list[str]:
    en = settings.enabled.get(typ, set(TYPES[typ].default_channels))
    return sorted(en, key=lambda c: (c != "ui", c))


def evaluate(
    now: float,
    issues: dict[str, NIssue],
    down_instances: set[int],
    state: dict[str, IssueState],
    settings: Settings,
    sent_log: list[tuple[float, str]],
    seeded: set[int],
    seed_now: set[int] = frozenset(),
) -> tuple[list[Notification], dict[str, IssueState], list[tuple[float, str]]]:
    log = [e for e in sent_log if e[0] > now - WINDOW_S]
    new: dict[str, IssueState] = {}

    for key, iss in sorted(issues.items()):
        if iss.instance_id in seed_now and iss.instance_id not in seeded:
            ch = _channels(settings, iss.type)
            new[key] = IssueState(key, iss.type, iss.instance_id, now, ch, now, None, asdict(iss))
    issues = {k: v for k, v in issues.items() if v.instance_id in seeded}
    state = {k: v for k, v in state.items() if v.instance_id in seeded}

    notes: list[Notification] = []
    suppressed: dict[str, list[NIssue]] = {}

    def note(iss_or_snap, typ, title, text, resolved, reminder, channels, sev=None, duration_s=None):
        d = iss_or_snap if isinstance(iss_or_snap, dict) else asdict(iss_or_snap)
        notes.append(Notification(
            now, typ, sev or d["severity"], d["instance_id"], d["instance_name"], d["folder_id"],
            d["folder_label"], d["key"], title, text, resolved, reminder, list(channels), duration_s))

    def cap_left(typ):
        cap = settings.hourly_cap.get(typ, DEFAULT_HOURLY_CAP)
        return sum(1 for _, t in log if t == typ) < cap

    for key, iss in sorted(issues.items()):
        typ = iss.type
        st = state.get(key)
        if st is None:
            st = IssueState(key, typ, iss.instance_id, now)
        st.snapshot = asdict(iss)
        st.cleared_at = None
        new[key] = st
        ch = _channels(settings, typ)
        if st.notified_at is not None:
            rem = settings.reminder_s.get(typ, TYPES[typ].default_reminder_s)
            if rem > 0 and st.sent_channels and now - (st.last_reminder or st.notified_at) >= rem:
                if cap_left(typ):
                    note(iss, typ, iss.title, iss.text, False, True, st.sent_channels)
                    log.append((now, typ))
                    st.last_reminder = now
                else:
                    suppressed.setdefault(typ, []).append(iss)
            continue
        delay = settings.delay_s.get(typ, TYPES[typ].default_delay_s)
        if now - st.first_seen < delay:
            continue
        if not ch:
            st.notified_at = now
            continue
        if not cap_left(typ):
            suppressed.setdefault(typ, []).append(iss)
            continue
        note(iss, typ, iss.title, iss.text, False, False, ch)
        log.append((now, typ))
        st.notified_at = now
        st.sent_channels = ch

    for key, st in sorted(state.items()):
        if key in issues:
            continue
        if st.instance_id in down_instances:
            new[key] = st
            continue
        if st.notified_at is None or not st.sent_channels:
            continue
        if st.cleared_at is None:
            st.cleared_at = now
        hold = settings.resolve_after_s.get(st.type, DEFAULT_RESOLVE_AFTER_S)
        if now - st.cleared_at >= hold:
            snap = st.snapshot
            note(snap, st.type, f"Resolved: {snap['title']}", snap["text"], True, False, st.sent_channels,
                 duration_s=st.cleared_at - st.first_seen)
        else:
            new[key] = st

    for typ, items in sorted(suppressed.items()):
        ch = _channels(settings, typ)
        if not ch or any(t == f"suppressed:{typ}" for _, t in log):
            continue
        n = len(items)
        title = f"{n} more {typ} notifications suppressed"
        notes.append(Notification(now, "suppressed", "info", 0, "", None, None, f"suppressed:{typ}",
                                  title, "Hourly cap reached", False, False, ch))
        log.append((now, f"suppressed:{typ}"))

    return notes, new, log
