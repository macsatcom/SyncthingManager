import asyncio

from app.bus import EventBus
from app.db import Instance
from app.listener import InstanceListener
from app.st_client import SyncthingError


def inst():
    return Instance(id=1, name="a", base_url="http://x", api_key="k", host_header="localhost",
                    verify_tls=False, peer_address=None, base_folder=None)


class Fake:
    def __init__(self, batches=None):
        self.batches = list(batches or [])
        self.calls = []
        self.since = []
        self.fail = 0
        self.data = {
            "/rest/events": [],
            "/rest/system/status": {"myID": "ME", "uptime": 5},
            "/rest/system/version": {"version": "v2.0.0"},
            "/rest/config": {"folders": [{"id": "f1"}], "devices": []},
            "/rest/system/connections": {"connections": {"D1": {"connected": True}}},
            "/rest/db/status": {"state": "idle"},
            "/rest/cluster/pending/devices": {"D2": {}},
            "/rest/cluster/pending/folders": {"f9": {}},
            "/rest/config/restart-required": {"requiresRestart": True},
            "/rest/system/error": {"errors": None},
            "/rest/folder/errors": {"folder": "f1", "errors": None, "page": 1, "perpage": 100000},
        }

    async def get(self, path, **params):
        self.calls.append((path, params))
        if self.fail:
            self.fail -= 1
            raise SyncthingError("down", "unreachable")
        return self.data[path]

    async def events(self, since, timeout=60):
        self.since.append(since)
        if self.fail:
            self.fail -= 1
            raise SyncthingError("down", "unreachable")
        if self.batches:
            return self.batches.pop(0)
        await asyncio.sleep(0.01)
        return []

    async def aclose(self):
        pass


def mk(fake, sleeps=None, clock=None):
    async def sleep(s):
        if sleeps is not None:
            sleeps.append(s)
        await asyncio.sleep(0)
    return InstanceListener(inst(), EventBus(), client=fake, sleep=sleep, clock=clock) if clock else InstanceListener(inst(), EventBus(), client=fake, sleep=sleep)


async def test_initial_resync_populates_state():
    l = mk(Fake())
    q = l.bus.subscribe()
    await l.resync()
    s = l.state
    assert s.online and s.error is None
    assert (s.my_id, s.version, s.uptime) == ("ME", "v2.0.0", 5)
    assert s.connections == {"D1": {"connected": True}}
    assert s.folder_status == {"f1": {"state": "idle"}}
    assert s.pending_devices == {"D2": {}} and s.pending_folders == {"f9": {}}
    assert s.restart_required is True
    assert q.get_nowait()["type"] == "state"


async def test_event_id_reset_triggers_resync():
    f = Fake(batches=[[{"id": 3, "type": "Foo", "data": {}}], [{"id": 1, "type": "Foo", "data": {}}]])
    l = mk(f)
    await l.resync()
    await l.poll_once()
    assert l.state.last_event_id == 3
    n = len(f.calls)
    await l.poll_once()
    assert len(f.calls) > n
    assert l.state.last_event_id == 0
    await l.poll_once()
    assert f.since[-1] == 0


async def test_unreachable_sets_offline_and_retries():
    f = Fake()
    f.fail = 4
    sleeps = []
    l = mk(f, sleeps)
    l.start()
    for _ in range(50):
        await asyncio.sleep(0.01)
        if l.state.online:
            break
    await l.stop()
    assert sleeps[:3] == [1, 2, 4]
    assert l.state.online


async def test_backoff_caps_at_30():
    f = Fake()
    f.fail = 10**6
    sleeps = []
    l = mk(f, sleeps)
    l.start()
    for _ in range(100):
        await asyncio.sleep(0)
    await l.stop()
    assert max(sleeps) == 30 and not l.state.online and l.state.error


async def test_relevant_events_trigger_partial_refresh():
    f = Fake(batches=[[
        {"id": 1, "type": "ConfigSaved", "data": {}},
        {"id": 2, "type": "PendingDevicesChanged", "data": {}},
        {"id": 3, "type": "FolderSummary", "data": {"folder": "f1", "summary": {"state": "syncing"}}},
        {"id": 4, "type": "DeviceDisconnected", "data": {}},
    ]])
    l = mk(f)
    q = l.bus.subscribe()
    f.data["/rest/config"] = {"folders": [], "devices": [1]}
    f.data["/rest/system/connections"] = {"connections": {}}
    await l.poll_once()
    assert l.state.config == {"folders": [], "devices": [1]}
    assert l.state.pending_devices == {"D2": {}}
    assert l.state.folder_status["f1"] == {"state": "syncing"}
    assert l.state.connections == {}
    assert l.state.last_event_id == 4
    types = []
    while not q.empty():
        types.append(q.get_nowait()["type"])
    assert "ConfigSaved" in types and "state" in types


async def test_uptime_drop_on_empty_poll_triggers_resync():
    f = Fake()
    l = mk(f)
    await l.resync()
    l.state.uptime = 1000
    l.state.last_event_id = 7
    n = len([c for c in f.calls if c[0] == "/rest/config"])
    await l.poll_once()
    assert len([c for c in f.calls if c[0] == "/rest/config"]) == n + 1
    assert l.state.last_event_id == 0 and l.state.uptime == 5


async def test_resync_sets_last_event_id_to_latest():
    f = Fake()
    f.data["/rest/events"] = [{"id": 42, "type": "Foo", "data": {}}]
    l = mk(f)
    await l.resync()
    assert l.state.last_event_id == 42
    assert ("/rest/events", {"since": 0, "limit": 1, "timeout": 0}) in f.calls


def _err_data(f):
    f.data["/rest/system/error"] = {"errors": [{"when": "t", "message": "m"}]}
    f.data["/rest/system/status"] = {
        "myID": "ME", "uptime": 5,
        "connectionServiceStatus": {"tcp://:22000": {"error": "bind"}, "quic://:22000": {"error": None}},
        "discoveryStatus": {"global": {"error": "x"}, "local": {"error": None}},
    }
    f.data["/rest/folder/errors"] = {"folder": "f1", "errors": [{"path": "a", "error": "e"}, {"path": "b", "error": "e"}]}
    f.data["/rest/config"] = {"folders": [{"id": "f1"}], "devices": [], "gui": {"user": ""}}


async def test_resync_fetches_error_data():
    f = Fake()
    _err_data(f)
    l = mk(f)
    await l.resync()
    s = l.state
    assert s.system_errors == [{"when": "t", "message": "m"}]
    assert s.listener_errors == {"tcp://:22000": "bind"}
    assert s.discovery_errors == {"global": "x"} and s.discovery_total == 2
    assert s.gui_no_password is True
    assert s.failed_items["f1"][0].count == 2
    assert ("/rest/folder/errors", {"folder": "f1", "perpage": 100000}) in f.calls


async def test_folder_errors_event_refreshes_that_folder():
    f = Fake(batches=[[{"id": 2, "type": "FolderErrors", "data": {"folder": "f1", "errors": []}}]])
    _err_data(f)
    l = mk(f)
    await l.resync()
    f.data["/rest/folder/errors"] = {"errors": None}
    f.calls.clear()
    await l.poll_once()
    assert l.state.failed_items["f1"] == []
    assert [c for c in f.calls if c[0] == "/rest/folder/errors"] == [("/rest/folder/errors", {"folder": "f1", "perpage": 100000})]


async def test_empty_poll_publishes_state_only_on_change():
    f = Fake()
    _err_data(f)
    l = mk(f)
    await l.resync()
    q = l.bus.subscribe()
    await l.poll_once()
    assert q.empty()
    f.data["/rest/system/error"] = {"errors": None}
    await l.poll_once()
    assert q.get_nowait()["type"] == "state"


async def test_busy_poll_refreshes_errors_after_60s():
    now = [0.0]
    f = Fake(batches=[[{"id": 1, "type": "Other", "data": {}}], [{"id": 2, "type": "Other", "data": {}}]])
    _err_data(f)
    l = mk(f, clock=lambda: now[0])
    await l.resync()
    q = l.bus.subscribe()
    await l.poll_once()
    assert not [c for c in f.calls if c[0] == "/rest/system/error"][1:]
    f.data["/rest/system/error"] = {"errors": [{"when": "t", "message": "boom"}]}
    now[0] = 61
    await l.poll_once()
    assert l.state.system_errors
    types = []
    while not q.empty():
        types.append(q.get_nowait()["type"])
    assert "state" in types


async def test_gui_no_password_ldap_not_flagged():
    f = Fake()
    _err_data(f)
    f.data["/rest/config"] = {"folders": [], "gui": {"user": "", "authMode": "ldap"}}
    l = mk(f)
    await l.resync()
    assert l.state.gui_no_password is False
    f.data["/rest/config"] = {"folders": [], "gui": {"user": "", "authMode": "static"}}
    l2 = mk(f)
    await l2.resync()
    assert l2.state.gui_no_password is True
