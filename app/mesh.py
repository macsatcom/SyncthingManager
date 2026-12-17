from app.db import Instance
from app.state import InstanceState


def _short(dev_id: str) -> str:
    return dev_id.split("-")[0]


def build_mesh(states: dict[int, InstanceState], instances: list[Instance]) -> dict:
    by_id = {i.id: i for i in instances}
    managed: dict[str, int] = {}
    names: dict[str, str] = {}
    for iid, st in states.items():
        if iid in by_id and st.my_id:
            managed[st.my_id] = iid
    for st in states.values():
        for d in (st.config or {}).get("devices", []):
            if d.get("name") and d["deviceID"] not in names:
                names[d["deviceID"]] = d["name"]

    nodes: dict[str, dict] = {}

    def node(dev: str) -> None:
        if dev in nodes:
            return
        iid = managed.get(dev)
        nodes[dev] = {
            "device_id": dev,
            "name": by_id[iid].name if iid is not None else names.get(dev) or _short(dev),
            "managed": iid is not None,
            "instance_id": iid,
            "online": bool(states[iid].online) if iid is not None else False,
        }

    for dev in managed:
        node(dev)

    edges: dict[frozenset, dict] = {}
    folders: dict[str, dict] = {}
    for dev, iid in managed.items():
        st = states[iid]
        cfg = st.config or {}
        known = {d["deviceID"] for d in cfg.get("devices", [])}
        for other in known - {dev}:
            node(other)
            c = bool((st.connections.get(other) or {}).get("connected"))
            key = frozenset((dev, other))
            if key in edges:
                edges[key]["connected"] = edges[key]["connected"] or c
            else:
                edges[key] = {"a": dev, "b": other, "connected": c}
        for f in cfg.get("folders", []):
            fo = folders.setdefault(f["id"], {"folder_id": f["id"], "label": f.get("label") or f["id"], "members": {}})
            fs = st.folder_status.get(f["id"]) or {}
            fo["members"][dev] = {
                "device_id": dev, "instance_id": iid, "path": f.get("path"), "type": f.get("type"),
                "state": fs.get("state"), "need_bytes": fs.get("needBytes"),
            }
            for d in f.get("devices", []):
                node(d["deviceID"])
                fo["members"].setdefault(d["deviceID"], {
                    "device_id": d["deviceID"], "instance_id": managed.get(d["deviceID"]),
                    "path": None, "type": None, "state": None, "need_bytes": None,
                })
    out_folders = []
    for fo in folders.values():
        fo["members"] = list(fo["members"].values())
        out_folders.append(fo)
    return {"nodes": list(nodes.values()), "edges": list(edges.values()), "folders": out_folders}
