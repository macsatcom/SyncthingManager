import asyncio
import time

import apprise
import pytest

from app.notify import channels as chmod
from app.notify.channels import AppriseChannel, mask_url, signal_url, telegram_url
from app.notify.channels_def import ChannelDef
from app.notify.engine import Notification
from app.notify.store import NotifyStore


def n(resolved=False, reminder=False, sev="error"):
    return Notification(0, "folder_error", sev, 1, "Bongo", None, None, "k", "Audio: err", "no space",
                        resolved, reminder, ["ch:1"])


class FakeApprise:
    calls = []
    valid = True
    result = True
    delay = 0

    def add(self, url):
        self.url = url
        return self.valid

    def notify(self, **kw):
        time.sleep(self.delay)
        FakeApprise.calls.append(kw)
        return self.result


@pytest.fixture(autouse=True)
def fake(monkeypatch):
    FakeApprise.calls, FakeApprise.valid, FakeApprise.result, FakeApprise.delay = [], True, True, 0
    monkeypatch.setattr(apprise, "Apprise", FakeApprise)


def test_telegram_url():
    assert telegram_url("123:ABC", "-100") == "tgram://123:ABC/-100"


def test_signal_url_http_https_multi():
    assert signal_url("http://host:9922", "+45111", ["+45222"]) == "signal://host:9922/+45111/+45222"
    assert signal_url("https://h.example", "+1", ["+2", "+3"]) == "signals://h.example/+1/+2/+3"


def test_mask_url_hides_secrets():
    m = mask_url("tgram://123456:SECRETTOKEN/-1001234")
    assert "SECRETTOKEN" not in m and m.startswith("tgram://")
    m = mask_url("signal://host:9922/+4511112222/+4533334444")
    assert "host:9922" in m and "4511112222" not in m and "4533334444" not in m


async def test_apprise_channel_send_formats_title_body_type():
    ch = AppriseChannel("x", "tgram://a/b")
    await ch.send(n())
    await ch.send(n(resolved=True))
    await ch.send(n(reminder=True, sev="warning"))
    a, b, c = FakeApprise.calls
    assert a["title"] == "[SM] Audio: err" and a["body"] == "Bongo · no space"
    assert a["notify_type"] == apprise.NotifyType.FAILURE
    assert b["title"] == "✅ [SM] Audio: err" and b["notify_type"] == apprise.NotifyType.SUCCESS
    assert c["title"] == "⏰ [SM] Audio: err" and c["notify_type"] == apprise.NotifyType.WARNING


async def test_apprise_channel_failure_raises():
    FakeApprise.result = False
    with pytest.raises(RuntimeError):
        await AppriseChannel("x", "u").send(n())
    ok, msg = await AppriseChannel("x", "u").test()
    assert not ok
    FakeApprise.valid = False
    assert await AppriseChannel("x", "u").test() == (False, "Invalid Apprise URL")


async def test_apprise_channel_timeout():
    FakeApprise.delay = 0.5
    t = time.monotonic()
    with pytest.raises(asyncio.TimeoutError):
        await AppriseChannel("x", "u", timeout=0.05).send(n())
    assert time.monotonic() - t < 0.4
    ok, _ = await AppriseChannel("x", "u", timeout=0.05).test()
    assert ok is False


def test_store_channels_crud_and_delete_cleans_routing(tmp_path):
    s = NotifyStore(str(tmp_path / "n.db"))
    c = s.add_channel(ChannelDef(None, "TG", "telegram", "tgram://a/b"))
    assert c.id and s.get_channel(c.id) == c and s.list_channels() == [c]
    c.enabled = False
    s.update_channel(c)
    assert s.get_channel(c.id).enabled is False
    st = s.load_settings()
    st.enabled["folder_error"] |= {"ui", f"ch:{c.id}"}
    s.save_settings(st)
    s.delete_channel(c.id)
    assert s.list_channels() == [] and s.get_channel(c.id) is None
    assert s.load_settings().enabled["folder_error"] == {"ui"}


def test_old_settings_get_resolve_default(tmp_path):
    s = NotifyStore(str(tmp_path / "n.db"))
    s._set("settings", {"delay_s": {"folder_error": 5}})
    assert s.load_settings().resolve_after_s["folder_error"] == 300


async def test_runner_dispatches_to_enabled_apprise_channels(tmp_path, monkeypatch):
    from tests.test_notify_runtime import failing, make
    app, ns, r = make(tmp_path)
    on = ns.add_channel(ChannelDef(None, "On", "apprise", "x://on"))
    off = ns.add_channel(ChannelDef(None, "Off", "apprise", "x://off", enabled=False))
    st = ns.load_settings()
    st.enabled["folder_failed_items"] = {"ui", f"ch:{on.id}", f"ch:{off.id}", "ch:999"}
    ns.save_settings(st)
    sent = []
    monkeypatch.setattr(FakeApprise, "notify", lambda self, **kw: sent.append((self.url, kw["title"])) or True)
    app.state.listeners[1].state = type(failing())(first_sync_done=True, online=True, config={"folders": []})
    await r.tick()
    app.state.listeners[1].state = failing()
    await r.tick()
    assert [u for u, _ in sent] == ["x://on"]
    assert ns.list_notifications()[0].channels == [f"ch:{on.id}", "ui"]


async def test_dispatch_concurrent_and_isolated():
    from app.notify.channels import Dispatcher

    class Slow:
        name = "slow"

        async def send(self, x):
            await asyncio.sleep(0.5)

    class Fast:
        name = "fast"

        def __init__(self):
            self.got = []

        async def send(self, x):
            self.got.append(x)

    class Bad:
        name = "bad"

        async def send(self, x):
            raise RuntimeError("boom")

    class UI:
        name = "ui"

        def __init__(self):
            self.rows = []

        async def send(self, x):
            self.rows.append(x)

    fast, ui = Fast(), UI()
    d = Dispatcher({"slow": Slow(), "fast": fast, "bad": Bad(), "ui": ui})
    ns = [Notification(i, "folder_error", "error", 1, "B", None, None, f"k{i}", "t", "x",
                       False, False, ["slow", "fast", "bad", "ui"]) for i in range(5)]
    t = time.monotonic()
    await d.dispatch(ns)
    assert time.monotonic() - t < 1
    assert len(fast.got) == 5 and len(ui.rows) == 5
    assert all(r.channels == ["slow", "fast", "ui"] for r in ui.rows)


async def test_resolved_message_includes_duration():
    FakeApprise.calls.clear()
    ch = AppriseChannel("x", "tgram://a/b")
    m = n(resolved=True)
    m.duration_s = 3 * 86400 + 5 * 3600
    await ch.send(m)
    assert FakeApprise.calls[-1]["body"] == "Bongo · no space · lasted 3d 5h"


def test_format_duration():
    from app.notify.engine import format_duration
    assert [format_duration(s) for s in (0, 45, 60, 8040, 90000, 3 * 86400 + 5 * 3600 + 59)] == \
        ["<1m", "<1m", "1m", "2h 14m", "1d 1h", "3d 5h"]
