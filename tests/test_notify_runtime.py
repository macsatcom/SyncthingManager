import asyncio
from types import SimpleNamespace

from app.bus import EventBus
from app.db import Instance, InstanceStore
from app.issues import FailedGroup
from app.notify.channels import Dispatcher, UIChannel
from app.notify.engine import IssueState, Notification
from app.notify.runner import NotifyRunner
from app.notify.store import NotifyStore
from app.notify.types import default_settings
from app.state import InstanceState


def note(t=0.0, key="k", channels=("ui",), iid=1, name="Bongo", typ="folder_error"):
    return Notification(t, typ, "error", iid, name, None, None, key, "T", "X", False, False, list(channels))


def failing():
    return InstanceState(first_sync_done=True, online=True, config={"folders": [{"id": "audio", "label": "Audio"}]},
                         failed_items={"audio": [FailedGroup("no space", 812, ["a"])]})


def make(tmp_path, issues=True, clock=None):
    db = str(tmp_path / "t.db")
    istore = InstanceStore(db)
    if not istore.list():
        istore.add(Instance(id=None, name="Bongo", base_url="http://x", api_key="k"))
    app = SimpleNamespace(state=SimpleNamespace(
        store=istore, bus=EventBus(),
        listeners={1: SimpleNamespace(state=failing() if issues else InstanceState(first_sync_done=True,
            online=True, config={"folders": []}))}))
    ns = NotifyStore(db)
    r = NotifyRunner(app, ns, Dispatcher({"ui": UIChannel(ns)}), clock=clock or (lambda: 1000.0))
    return app, ns, r


def test_store_roundtrip_state_settings_notifications(tmp_path):
    s = NotifyStore(str(tmp_path / "n.db"))
    assert s.load_state() == {} and s.load_sent_log() == [] and not s.is_seeded()
    st = {"a": IssueState("a", "folder_error", 1, 5.0, ["ui"], 6.0, None, {"x": 1})}
    s.save_state(st)
    assert s.load_state() == st
    s.save_sent_log([(1.0, "folder_error"), (2.0, "suppressed:folder_error")])
    assert s.load_sent_log() == [(1.0, "folder_error"), (2.0, "suppressed:folder_error")]
    s.set_seeded()
    assert s.is_seeded()
    d = default_settings()
    assert s.load_settings() == d
    d.enabled["restart_required"] = {"ui"}
    d.delay_s["folder_error"] = 99
    d.retention_days = 7
    s.save_settings(d)
    assert s.load_settings() == d
    i = s.add_notification(note(1, iid=0, name=""))
    s.add_notification(note(2))
    rows = s.list_notifications()
    assert i and [r.time for r in rows] == [2, 1]
    assert s.list_notifications(limit=1, offset=1)[0].time == 1
    assert rows[0].channels == ["ui"] and rows[0].id


def test_prune_retention(tmp_path):
    s = NotifyStore(str(tmp_path / "n.db"))
    for t in (1, 50, 100):
        s.add_notification(note(t))
    s.prune(older_than=50)
    assert [r.time for r in s.list_notifications()] == [100, 50]


async def test_dispatcher_channel_error_isolated(tmp_path, caplog):
    ns = NotifyStore(str(tmp_path / "n.db"))
    got = []

    class Boom:
        name = "boom"

        async def send(self, n):
            raise RuntimeError("x")

    class Ok:
        name = "ok"

        async def send(self, n):
            got.append(n)

    d = Dispatcher({"boom": Boom(), "ok": Ok(), "ui": UIChannel(ns)})
    await d.dispatch([note(channels=("boom", "ok", "ui"))])
    assert len(got) == 1
    assert ns.list_notifications()[0].channels == ["ok", "ui"]
    assert "boom" in caplog.text


async def test_runner_tick_persists_and_dispatches(tmp_path):
    app, ns, r = make(tmp_path, issues=True)
    app.state.listeners[1].state = InstanceState(first_sync_done=True, online=True, config={"folders": []})
    await r.tick()
    assert ns.seeded_instances() == {1} and ns.list_notifications() == []
    app.state.listeners[1].state = failing()
    await r.tick()
    rows = ns.list_notifications()
    assert len(rows) == 1 and "812" in rows[0].title
    assert ns.load_state() and ns.load_sent_log()
    await r.tick()
    assert len(ns.list_notifications()) == 1


async def test_runner_restart_silent(tmp_path):
    _, ns, r1 = make(tmp_path)
    await r1.tick()
    _, ns2, r2 = make(tmp_path)
    await r2.tick()
    await r2.tick()
    assert ns2.list_notifications() == []


async def test_deleted_instance_state_dropped(tmp_path):
    app, ns, r = make(tmp_path)
    await r.tick()
    assert ns.load_state()
    app.state.store.delete(1)
    app.state.listeners.clear()
    await r.tick()
    assert ns.load_state() == {} and ns.list_notifications() == []


async def test_unseeded_waits_for_listener_first_sync(tmp_path):
    app, ns, r = make(tmp_path)
    st = InstanceState(online=True, config={"folders": []})
    app.state.listeners[1].state = st
    await r.tick()
    assert ns.seeded_instances() == set() and ns.load_state() == {} and ns.list_notifications() == []
    st.first_sync_done = True
    st.config = {"folders": [{"id": "audio", "label": "Audio"}]}
    st.failed_items = {"audio": [FailedGroup("no space", 812, ["a"])]}
    await r.tick()
    assert ns.seeded_instances() == {1} and ns.load_state() and ns.list_notifications() == []


async def test_zero_instances_seed_immediately(tmp_path):
    app, ns, r = make(tmp_path)
    app.state.store.delete(1)
    app.state.listeners.clear()
    await r.tick()
    assert ns.seeded_instances() == set()


async def test_runner_publishes_notification_event(tmp_path):
    app, ns, r = make(tmp_path, issues=False)
    await r.tick()
    q = app.state.bus.subscribe()
    app.state.listeners[1].state = failing()
    await r.tick()
    msgs = []
    while not q.empty():
        msgs.append(q.get_nowait()["type"])
    assert "notification" in msgs
    await r.tick()
    assert q.empty()


def _add(app, name):
    iid = app.state.store.add(Instance(id=None, name=name, base_url="http://x", api_key="k"))
    iid = getattr(iid, "id", iid)
    app.state.listeners[iid] = SimpleNamespace(state=failing())
    return iid


async def test_instances_added_later_seed_silently(tmp_path):
    app, ns, r = make(tmp_path)
    app.state.store.delete(1)
    app.state.listeners.clear()
    await r.tick()
    a = _add(app, "A")
    await r.tick()
    assert ns.list_notifications() == [] and ns.seeded_instances() == {a}
    app.state.listeners[a].state.failed_items["audio"].append(FailedGroup("new reason", 1, ["x"]))
    await r.tick()
    assert len(ns.list_notifications()) == 1
    b = _add(app, "B")
    await r.tick()
    assert len(ns.list_notifications()) == 1 and ns.seeded_instances() == {a, b}


async def test_legacy_global_seeded_migrates(tmp_path):
    app, ns, r = make(tmp_path, issues=False)
    ns.set_seeded()
    await r.tick()
    assert ns.seeded_instances() == {1}


async def test_deleted_instance_removed_from_seeded(tmp_path):
    app, ns, r = make(tmp_path)
    await r.tick()
    app.state.store.delete(1)
    app.state.listeners.clear()
    await r.tick()
    assert ns.seeded_instances() == set()
