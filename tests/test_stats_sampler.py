import asyncio

import httpx
import respx
from fastapi.testclient import TestClient

from app.db import Instance
from app.main import create_app
from app.migrations import migrate
from app.settings import Settings
from app.st_client import SyncthingClient
from app.state import InstanceState
from app.stats.sampler import StatsSampler, collect
from app.stats.store import Info, Sample, StatsStore

REPORT = {"processRSSMiB": 41, "numCPU": 4, "memorySize": 11704, "hashPerf": 1913.6, "platform": "linux-amd64"}
CONN = {"connections": {}, "total": {"inBytesTotal": 100, "outBytesTotal": 50}}


class FL:
    def __init__(self, inst, online=True):
        self.state = InstanceState(online=online, folder_status={
            "a": {"globalBytes": 10, "needBytes": 1}, "b": {"globalBytes": 5, "needBytes": 0}})
        self.client = SyncthingClient(inst)


class FakeApp:
    def __init__(self, path):
        from types import SimpleNamespace
        from app.db import InstanceStore
        self.state = SimpleNamespace(store=InstanceStore(path), listeners={})


def _setup(tmp_path):
    p = str(tmp_path / "s.db")
    migrate(p)
    app, store = FakeApp(p), StatsStore(p)
    return app, store


def _add(app, url, online=True):
    inst = app.state.store.add(Instance(None, url, url, "k"))
    app.state.listeners[inst.id] = FL(inst, online)
    return inst


@respx.mock
async def test_collect_maps_fields(tmp_path):
    respx.get("http://a/rest/svc/report").respond(json=REPORT)
    respx.get("http://a/rest/system/connections").respond(json=CONN)
    app, _ = _setup(tmp_path)
    inst = _add(app, "http://a")
    s, i = await collect(app.state.listeners[inst.id].client, app.state.listeners[inst.id].state, 1000.0)
    assert s == Sample(1000.0, 41, 100, 50, 15, 1)
    assert i == Info(4, 11704, 1913.6, "linux-amd64", 1000.0)


@respx.mock
async def test_tick_skips_offline_and_failing(tmp_path):
    respx.get("http://b/rest/svc/report").respond(500)
    respx.get("http://b/rest/system/connections").respond(json=CONN)
    app, store = _setup(tmp_path)
    a, b = _add(app, "http://a", online=False), _add(app, "http://b")
    await StatsSampler(app, store, clock=lambda: 1000.0).tick()
    assert store.samples(a.id, 0) == [] and store.samples(b.id, 0) == []


@respx.mock
async def test_start_ticks_immediately(tmp_path):
    respx.get("http://a/rest/svc/report").respond(json=REPORT)
    respx.get("http://a/rest/system/connections").respond(json=CONN)
    app, store = _setup(tmp_path)
    a = _add(app, "http://a")
    s = StatsSampler(app, store, clock=lambda: 1000.0, initial_delay=0)
    await s.start()
    for _ in range(20):
        await asyncio.sleep(0.01)
        if store.samples(a.id, 0):
            break
    await s.stop()
    assert len(store.samples(a.id, 0)) == 1
    assert store.get_info(a.id).num_cpu == 4


@respx.mock
async def test_tick_prunes_old(tmp_path):
    app, store = _setup(tmp_path)
    store.add(1, Sample(1000.0 - 604801, 1, 1, 1, 1, 1))
    store.add(1, Sample(1000.0 - 10, 1, 1, 1, 1, 1))
    await StatsSampler(app, store, clock=lambda: 1000.0).tick()
    assert [s.time for s in store.samples(1, 0)] == [990.0]


def test_latest_returns_last_two(tmp_path):
    _, store = _setup(tmp_path)
    for t in (1, 2, 3):
        store.add(7, Sample(float(t), t, t, t, t, t))
    assert [s.time for s in store.latest([7, 8])[7]] == [2.0, 3.0]
    assert store.latest([7, 8]).get(8, []) == []


def test_delete_instance_removes_samples(tmp_path):
    app = create_app(Settings(db_path=str(tmp_path / "t.db")))
    with TestClient(app, follow_redirects=False) as c:
        inst = app.state.store.add(Instance(None, "a", "http://127.0.0.1:1", "k"))
        app.state.stats.add(inst.id, Sample(1.0, 1, 1, 1, 1, 1))
        app.state.stats.set_info(inst.id, Info(1, 1, 1.0, "x", 1.0))
        assert c.post(f"/instances/{inst.id}/delete").status_code == 303
        assert app.state.stats.samples(inst.id, 0) == [] and app.state.stats.get_info(inst.id) is None


def test_default_initial_delay_waits_for_listeners(tmp_path):
    app, store = _setup(tmp_path)
    assert StatsSampler(app, store).initial_delay == 30


async def test_tick_skips_instance_deleted_during_collect(tmp_path, monkeypatch):
    import app.stats.sampler as sm
    app, store = _setup(tmp_path)
    a = _add(app, "http://a")

    async def fake(client, state, now):
        app.state.store.delete(a.id)
        return Sample(now, 1, 1, 1, 1, 1), Info(1, 1, 1.0, "x", now)
    monkeypatch.setattr(sm, "collect", fake)
    await StatsSampler(app, store, clock=lambda: 1000.0).tick()
    assert store.samples(a.id, 0) == [] and store.get_info(a.id) is None


@respx.mock
async def test_collect_only_configured_folders_and_gap_when_missing(tmp_path):
    respx.get("http://a/rest/svc/report").respond(json=REPORT)
    respx.get("http://a/rest/system/connections").respond(json=CONN)
    app, _ = _setup(tmp_path)
    inst = _add(app, "http://a")
    l = app.state.listeners[inst.id]
    l.state.config = {"folders": [{"id": "a"}]}
    s, _ = await collect(l.client, l.state, 1.0)
    assert (s.global_bytes, s.need_bytes) == (10, 1)
    l.state.config = {"folders": [{"id": "a"}, {"id": "gone"}]}
    s, _ = await collect(l.client, l.state, 1.0)
    assert (s.global_bytes, s.need_bytes) == (None, None)
