from app.db import Instance
from app.mesh import build_mesh
from app.state import InstanceState

A, B, C = "AAAAAAA-1", "BBBBBBB-2", "CCCCCCC-3"


def _setup():
    insts = [Instance(1, "alpha", "http://a", "k"), Instance(2, "beta", "http://b", "k")]
    fa = {"id": "f1", "label": "Docs", "path": "/a/docs", "type": "sendreceive", "devices": [{"deviceID": A}, {"deviceID": B}, {"deviceID": C}]}
    fb = {"id": "f1", "label": "Docs", "path": "/b/docs", "type": "receiveonly", "devices": [{"deviceID": A}, {"deviceID": B}]}
    sa = InstanceState(online=True, my_id=A, config={"folders": [fa], "devices": [
        {"deviceID": A, "name": "a"}, {"deviceID": B, "name": "b"}, {"deviceID": C, "name": "gamma"}]},
        connections={B: {"connected": False}, C: {"connected": False}},
        folder_status={"f1": {"state": "idle", "needBytes": 0}})
    sb = InstanceState(online=True, my_id=B, config={"folders": [fb], "devices": [{"deviceID": A, "name": "a"}, {"deviceID": B, "name": "b"}]},
                       connections={A: {"connected": True}},
                       folder_status={"f1": {"state": "syncing", "needBytes": 5}})
    return {1: sa, 2: sb}, insts


def test_managed_instances_dedup_by_device_id():
    states, insts = _setup()
    m = build_mesh(states, insts)
    ids = [n["device_id"] for n in m["nodes"]]
    assert sorted(ids) == sorted([A, B, C]) and len(ids) == 3
    assert {n["name"] for n in m["nodes"] if n["managed"]} == {"alpha", "beta"}


def test_unmanaged_device_appears_readonly():
    states, insts = _setup()
    n = next(n for n in build_mesh(states, insts)["nodes"] if n["device_id"] == C)
    assert n["managed"] is False and n["instance_id"] is None and n["name"] == "gamma"


def test_folder_membership_merged_by_folder_id():
    states, insts = _setup()
    fl = build_mesh(states, insts)["folders"]
    assert len(fl) == 1 and fl[0]["folder_id"] == "f1"
    mem = {x["device_id"]: x for x in fl[0]["members"]}
    assert mem[A]["path"] == "/a/docs" and mem[B]["state"] == "syncing" and mem[B]["need_bytes"] == 5
    assert mem[C]["instance_id"] is None and mem[C]["state"] is None


def test_edge_connected_from_connections():
    states, insts = _setup()
    edges = build_mesh(states, insts)["edges"]
    ab = [e for e in edges if {e["a"], e["b"]} == {A, B}]
    assert len(ab) == 1 and ab[0]["connected"] is True
    ac = [e for e in edges if {e["a"], e["b"]} == {A, C}]
    assert len(ac) == 1 and ac[0]["connected"] is False


def test_overview_routes_render(tmp_path):
    from fastapi.testclient import TestClient
    from app.main import create_app
    from app.settings import Settings
    from app.listener import InstanceListener
    from app.bus import EventBus
    states, insts = _setup()
    app = create_app(Settings(db_path=str(tmp_path / "t.db")))
    posted = []

    class FC:
        async def post(self, p, **k):
            posted.append(p)

    for i in insts:
        i = app.state.store.add(i)
        l = InstanceListener(i, app.state.bus, client=FC())
        l.state = states[i.id] if i.id in states else states[1]
        app.state.listeners[i.id] = l
    app.state.listeners[1].state.restart_required = True
    c = TestClient(app)
    assert "restart required" in c.get("/overview/instances").text
    assert "Docs" in c.get("/overview/folders").text
    assert len(c.get("/overview/mesh.json").json()["nodes"]) == 3
    assert c.post("/instances/1/restart").status_code == 200 and posted == ["/rest/system/restart"]
