import pytest
from fastapi.testclient import TestClient

from app.db import Instance
from app.main import create_app
from app.settings import Settings
from app.state import InstanceState

ME, B, C = "AAAAAAA-1", "BBBBBBB-2", "CCCCCCC-3"
FOLDERS = [
    {"id": "f1", "label": "Docs", "path": "/data/docs", "devices": [{"deviceID": ME}, {"deviceID": B}]},
    {"id": "a/b", "label": "Slash", "path": "/data/s", "devices": [{"deviceID": ME}]},
]


class FL:
    def __init__(self, state):
        self.state = state
        self.client = None

    async def stop(self):
        pass


def make(tmp_path, state):
    app = create_app(Settings(db_path=str(tmp_path / "t.db")))
    c = TestClient(app, follow_redirects=False)
    c.__enter__()
    inst = app.state.store.add(Instance(None, "alpha", "http://x:1", "k"))
    app.state.listeners[inst.id] = FL(state)
    return c, inst.id


@pytest.fixture
def env(tmp_path):
    st = InstanceState(
        online=True, my_id=ME, restart_required=True,
        config={"folders": FOLDERS, "devices": [
            {"deviceID": ME, "name": "me", "addresses": ["dynamic"]},
            {"deviceID": B, "name": "bob", "addresses": ["tcp://b:22000"]},
            {"deviceID": C, "name": "carol", "addresses": ["dynamic"]}]},
        connections={B: {"connected": True}, C: {"connected": False}},
        folder_status={"f1": {"state": "syncing", "needBytes": 2048}, "a/b": {"state": "idle", "needBytes": 0}},
        failed_items={"f1": [type("G", (), {"reason": "x", "count": 3, "samples": []})()]},
    )
    c, iid = make(tmp_path, st)
    yield c, iid
    c.__exit__(None, None, None)


def test_instances_list_links_and_expands_folders(env):
    c, iid = env
    t = c.get("/instances").text
    assert f'href="/i/{iid}"' in t
    assert "<details" in t
    assert "Docs" in t and f'/i/{iid}/folders/f1' in t
    assert f'/i/{iid}/folders/a%2Fb' in t
    assert "st-syncing" in t
    assert "3 failed" in t


def test_detail_overview_tab_counts_and_restart(env):
    c, iid = env
    t = c.get(f"/i/{iid}").text
    assert "restart required" in t.lower()
    assert f'hx-post="/instances/{iid}/restart"' in t
    assert "2 folders" in t and "3 devices" in t
    assert f"/i/{iid}?tab=folders" in t


def test_detail_folders_tab_columns(env):
    c, iid = env
    t = c.get(f"/i/{iid}?tab=folders").text
    for h in ("Label", "Path", "State", "Need", "Failed", "Shared with"):
        assert h in t
    assert "bob" in t and "2.0 KiB" in t and "/data/docs" in t
    assert f"/i/{iid}/folders/a%2Fb" in t


def test_detail_devices_tab_marks_self_and_connected(env):
    c, iid = env
    t = c.get(f"/i/{iid}?tab=devices").text
    assert "(this instance)" in t
    assert t.count("connected</span>") >= 2 and "tcp://b:22000" in t
    assert "disconnected" in t


def test_detail_settings_tab_links(env):
    c, iid = env
    t = c.get(f"/i/{iid}?tab=settings").text
    for s in ("general", "connections", "bandwidth", "gui", "defaults-folder", "defaults-device",
              "defaults-ignores", "advanced"):
        assert f"/i/{iid}/settings/{s}" in t


def test_detail_connection_tab_embeds_instance_form(env):
    c, iid = env
    t = c.get(f"/i/{iid}?tab=connection").text
    assert f'action="/instances/{iid}/edit"' in t and 'name="next"' in t
    assert f"/instances/{iid}/delete" in t
    r = c.post(f"/instances/{iid}/edit", data={"name": "n", "base_url": "http://y:1", "api_key": "k",
                                               "next": f"/i/{iid}?tab=connection"})
    assert r.headers["location"] == f"/i/{iid}?tab=connection"
    r = c.post(f"/instances/{iid}/edit", data={"name": "n", "base_url": "http://y:1", "api_key": "k",
                                               "next": "http://evil"})
    assert r.headers["location"] == "/instances"


def test_detail_offline_renders_notice(tmp_path):
    c, iid = make(tmp_path, InstanceState(online=False, error="boom"))
    try:
        for tab in ("overview", "folders", "devices", "settings", "connection"):
            r = c.get(f"/i/{iid}?tab={tab}")
            assert r.status_code == 200 and "boom" in r.text
    finally:
        c.__exit__(None, None, None)
