import copy
from dataclasses import dataclass
from typing import Literal
from urllib.parse import quote

from app.st_client import SyncthingError


def suggest_path(instance, defaults_folder: dict, label: str) -> str:
    base = getattr(instance, "base_folder", None) or (defaults_folder or {}).get("path") or ""
    label = (label or "").strip().strip("/")
    if not base:
        return label
    if not label:
        return base
    return base.rstrip("/") + "/" + label


@dataclass
class Participant:
    instance_id: int | None
    device_id: str
    path: str | None
    folder_type: str


@dataclass
class Step:
    instance_id: int
    action: Literal["add_device", "add_folder"]
    payload: dict
    status: Literal["pending", "ok", "failed", "skipped"] = "pending"
    error: str | None = None


def _short(dev: str) -> str:
    return dev.split("-")[0]


def build_plan(folder_id, label, participants, states, instances, defaults):
    """Pure planner. `states` must hold FRESH per-instance state (my_id + config with devices/folders);
    `defaults[iid]` = {"folder": {...}, "device": {...}}. Raises ValueError if a managed my_id is unknown."""
    by_inst = {i.id: i for i in instances}
    participants = list({p.device_id: p for p in participants}.values())
    managed = [p for p in participants if p.instance_id is not None]
    for p in managed:
        st = states.get(p.instance_id)
        if not st or not st.my_id:
            raise ValueError(f"Device ID of instance '{by_inst[p.instance_id].name}' is not known yet (is it online?).")
    known_names: dict[str, str] = {}
    for st in states.values():
        for d in (st.config or {}).get("devices", []):
            if d.get("name") and d["deviceID"] not in known_names:
                known_names[d["deviceID"]] = d["name"]
    dev_inst = {p.device_id: p.instance_id for p in managed}

    def name_of(dev: str) -> str:
        iid = dev_inst.get(dev)
        return by_inst[iid].name if iid is not None else known_names.get(dev) or _short(dev)

    warnings: list[str] = []
    dev_steps: list[Step] = []
    folder_steps: list[Step] = []
    for p in managed:
        iid = p.instance_id
        inst = by_inst[iid]
        cfg = states[iid].config or {}
        have = {d["deviceID"] for d in cfg.get("devices", [])}
        dd = (defaults.get(iid) or {})
        for q in participants:
            if q.device_id == p.device_id or q.device_id in have:
                continue
            peer = by_inst[q.instance_id].peer_address if q.instance_id is not None else None
            payload = copy.deepcopy(dd.get("device") or {})
            payload.update({"deviceID": q.device_id, "name": name_of(q.device_id), "addresses": [peer] if peer else ["dynamic"]})
            dev_steps.append(Step(iid, "add_device", payload))
        payload = copy.deepcopy(dd.get("folder") or {})
        payload.update({
            "id": folder_id, "label": label, "path": p.path, "type": p.folder_type,
            "devices": [{"deviceID": states[iid].my_id}] + [{"deviceID": q.device_id} for q in participants if q.device_id != p.device_id],
        })
        step = Step(iid, "add_folder", payload)
        if folder_id in {f["id"] for f in cfg.get("folders", [])}:
            step.status = "skipped"
            warnings.append(f"Folder ID '{folder_id}' already exists on '{inst.name}'; it will not be touched.")
        folder_steps.append(step)
    return dev_steps + folder_steps, warnings


async def execute(plan: list[Step], clients) -> list[Step]:
    for s in plan:
        if s.status not in ("pending", "failed"):
            continue
        kind, key = ("devices", s.payload.get("deviceID")) if s.action == "add_device" else ("folders", s.payload.get("id"))
        c = clients[s.instance_id]
        try:
            try:
                await c.get(f"/rest/config/{kind}/{quote(str(key), safe='')}")
                s.status, s.error = "skipped", "already exists"
                continue
            except SyncthingError as e:
                if e.status != 404:
                    raise
            await c.post(f"/rest/config/{kind}", json=s.payload)
            s.status, s.error = "ok", None
        except Exception as e:
            s.status, s.error = "failed", str(e)
    return plan
