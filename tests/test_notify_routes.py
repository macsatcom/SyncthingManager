import pytest
from fastapi.testclient import TestClient

from app.main import create_app
from app.notify.engine import Notification
from app.notify.types import TYPES
from app.settings import Settings
from app.routes.sse import UI_EVENTS


@pytest.fixture
def env(tmp_path):
    app = create_app(Settings(db_path=str(tmp_path / "t.db")))
    with TestClient(app, follow_redirects=False) as c:
        yield app, c


def add(app, t, title="T", iid=1, resolved=False, reminder=False, text="x"):
    app.state.notify.add_notification(Notification(
        t, "folder_error", "error", iid, "Bongo" if iid else "", None, None, "k", title, text,
        resolved, reminder, ["ui"]))


def test_feed_lists_newest_first_and_escapes(env):
    app, c = env
    assert "No notifications yet." in c.get("/notifications").text
    add(app, 1, "oldest-one")
    add(app, 2, "<script>alert(1)</script>", resolved=True)
    add(app, 3, "newest", iid=0, reminder=True)
    t = c.get("/notifications").text
    assert t.index("newest") < t.index("oldest-one")
    assert "<script>alert(1)</script>" not in t and "&lt;script&gt;" in t
    assert "resolved" in t and "reminder" in t and "—" in t
    assert "newest" in c.get("/notifications/fragment").text


def test_settings_form_shows_defaults(env):
    _, c = env
    t = c.get("/notifications/settings").text
    assert "default: 15 min" in t and "default: 24 h" in t and "default: 10" in t and "default: 30" in t
    assert 'name="en_system_error_ui"' in t and "Suppressed summary" not in t


def test_settings_save_and_validate(env):
    app, c = env
    form = {"delay_instance_unreachable": "5", "reminder_instance_unreachable": "0", "cap_system_error": "3",
            "retention_days": "7", "en_folder_error_ui": "on"}
    r = c.post("/notifications/settings", data=form)
    assert r.status_code in (200, 303)
    s = app.state.notify.load_settings()
    assert s.delay_s["instance_unreachable"] == 300 and s.reminder_s["instance_unreachable"] == 0
    assert s.hourly_cap["system_error"] == 3 and s.retention_days == 7
    assert s.enabled["folder_error"] == {"ui"} and s.enabled["system_error"] == set()
    r = c.post("/notifications/settings", data={**form, "retention_days": "-1", "delay_folder_error": "abc"})
    assert r.status_code == 422 and "non-negative" in r.text
    assert app.state.notify.load_settings().retention_days == 7


def test_nav_has_notifications(env):
    _, c = env
    assert 'href="/notifications"' in c.get("/").text


def test_notification_in_ui_events():
    assert "notification" in UI_EVENTS
    assert "'notification'" in open("app/static/events.js").read()


def test_cap_and_retention_must_be_positive(env):
    app, c = env
    for bad in ({"cap_system_error": "0"}, {"retention_days": "0"}):
        r = c.post("/notifications/settings", data=bad)
        assert r.status_code == 422


TOKEN = "123456:ABC-secretTOKENvalue"


def mk_tg(c, name="Tg", token=TOKEN, chat="-100"):
    return c.post("/notifications/channels/new?kind=telegram",
                  data={"name": name, "token": token, "chat_id": chat})


def test_channels_crud_pages(env):
    app, c = env
    assert c.get("/notifications/channels").status_code == 200
    assert c.get("/notifications/channels/new?kind=signal").status_code == 200
    r = mk_tg(c)
    assert r.status_code == 303
    r = c.post("/notifications/channels/new?kind=signal", data={
        "name": "Sig", "api": "http://127.0.0.1:9922", "from_no": "+4511111111", "to": "+4522222222\n+4533333333"})
    assert r.status_code == 303
    r = c.post("/notifications/channels/new?kind=apprise", data={"name": "Cu", "url": "json://localhost/x"})
    assert r.status_code == 303
    chans = app.state.notify.list_channels()
    assert [x.kind for x in chans] == ["telegram", "signal", "apprise"]
    assert chans[1].url == "signal://127.0.0.1:9922/+4511111111/+4522222222/+4533333333"
    t = c.get("/notifications/channels").text
    assert "Tg" in t and "Sig" in t and "Cu" in t
    cid = chans[0].id
    assert "-100" in c.get(f"/notifications/channels/{cid}/edit").text
    assert c.post(f"/notifications/channels/{cid}/toggle").status_code == 303
    assert not app.state.notify.get_channel(cid).enabled
    assert c.post(f"/notifications/channels/{cid}/delete").status_code == 303
    assert app.state.notify.get_channel(cid) is None
    assert c.post("/notifications/channels/new?kind=telegram",
                  data={"name": "x", "token": "bad", "chat_id": "1"}).status_code == 422
    assert c.post("/notifications/channels/new?kind=apprise",
                  data={"name": "x", "url": "nope://"}).status_code == 422
    assert c.post("/notifications/channels/new?kind=signal", data={
        "name": "x", "api": "ftp://h", "from_no": "1", "to": "z"}).status_code == 422
    assert len(app.state.notify.list_channels()) == 2


def test_edit_blank_token_keeps_old(env):
    app, c = env
    mk_tg(c)
    ch = app.state.notify.list_channels()[0]
    r = c.post(f"/notifications/channels/{ch.id}/edit", data={"name": "Tg2", "token": "", "chat_id": "-200"})
    assert r.status_code == 303
    ch = app.state.notify.get_channel(ch.id)
    assert ch.name == "Tg2" and ch.url == f"tgram://{TOKEN}/-200"


def test_test_button_success_and_failure(env, monkeypatch):
    from app.notify.channels import AppriseChannel
    app, c = env
    mk_tg(c)
    cid = app.state.notify.list_channels()[0].id

    async def ok(self):
        return True, "Sent"

    async def bad(self):
        return False, "<b>boom</b>"
    monkeypatch.setattr(AppriseChannel, "test", ok)
    assert "✓ Sent" in c.post(f"/notifications/channels/{cid}/test").text
    monkeypatch.setattr(AppriseChannel, "test", bad)
    t = c.post(f"/notifications/channels/{cid}/test").text
    assert "✗" in t and "&lt;b&gt;boom" in t and "<b>" not in t


def test_matrix_has_channel_columns_unticked(env):
    app, c = env
    mk_tg(c, name="MyTelegram")
    cid = app.state.notify.list_channels()[0].id
    t = c.get("/notifications/settings").text
    assert "MyTelegram" in t and f'name="en_folder_error_ch:{cid}"' in t
    assert f'name="en_folder_error_ch:{cid}" checked' not in t
    assert 'name="en_folder_error_ui"' in t


def test_secrets_not_rendered(env):
    app, c = env
    mk_tg(c)
    cid = app.state.notify.list_channels()[0].id
    for p in ("/notifications/channels", f"/notifications/channels/{cid}/edit", "/notifications/settings"):
        assert TOKEN not in c.get(p).text and "secretTOKENvalue" not in c.get(p).text


def test_resolve_after_setting_saved(env):
    app, c = env
    assert "default: 5 min" in c.get("/notifications/settings").text
    data = {"resolve_folder_error": "7"}
    r = c.post("/notifications/settings", data=data)
    assert r.status_code == 303
    assert app.state.notify.load_settings().resolve_after_s["folder_error"] == 420
    assert c.post("/notifications/settings", data={"resolve_folder_error": "x"}).status_code == 422


def test_feed_maps_channel_names(env):
    app, c = env
    mk_tg(c, name="MyTelegram")
    cid = app.state.notify.list_channels()[0].id
    app.state.notify.add_notification(Notification(
        1, "folder_error", "error", 0, "", None, None, "k", "T", "x", False, False, ["ui", f"ch:{cid}", "ch:999"]))
    t = c.get("/notifications").text
    assert "MyTelegram" in t and "deleted channel" in t


def test_telegram_chat_id_validation(env):
    app, c = env
    for ok in ("-1001234567890", "12345", "@mychan", "-100123:5"):
        assert mk_tg(c, name="n" + ok, chat=ok).status_code == 303, ok
    for bad in ("a?b", "x#y", "", "@"):
        assert mk_tg(c, chat=bad).status_code == 422, bad


def test_signal_recipient_validation(env):
    app, c = env

    def sig(to):
        return c.post("/notifications/channels/new?kind=signal", data={
            "name": "S", "api": "http://127.0.0.1:9922", "from_no": "+4511111111", "to": to}).status_code
    assert sig("group.AbC_d=-1\n+4522222222") == 303
    assert sig("group.ab+cd") == 422
    assert sig("group.ab/cd") == 422
    assert sig("+12") == 422


def test_feed_shows_how_long_resolved_issue_lasted(env):
    app, c = env
    app.state.notify.add_notification(Notification(
        5, "instance_unreachable", "error", 1, "Bongo", None, None, "k", "Resolved: Bongo: unreachable", "",
        True, False, ["ui"], duration_s=8040))
    add(app, 6, "old-resolved", resolved=True)
    t = c.get("/notifications").text
    assert "lasted 2h 14m" in t
    assert t.count("lasted ") == 1
