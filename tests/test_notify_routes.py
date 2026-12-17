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
