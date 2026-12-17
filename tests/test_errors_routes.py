import pytest
from fastapi.testclient import TestClient

from app.db import Instance
from app.issues import FailedGroup
from app.main import create_app
from app.settings import Settings
from app.st_client import SyncthingError
from app.state import InstanceState


class FC:
    def __init__(self, fail=False):
        self.calls = []
        self.fail = fail

    async def post(self, path, json=None, **p):
        if self.fail:
            raise SyncthingError("connection refused", "unreachable")
        self.calls.append(("POST", path))


class FL:
    def __init__(self, state, client=None):
        self.state = state
        self.client = client or FC()

    async def stop(self):
        pass


CFG = {"folders": [{"id": "f1", "label": "Photos"}], "devices": []}


@pytest.fixture
def env(tmp_path):
    app = create_app(Settings(db_path=str(tmp_path / "t.db")))
    with TestClient(app, follow_redirects=False) as c:
        a = app.state.store.add(Instance(None, "alpha", "http://x:1", "k"))
        b = app.state.store.add(Instance(None, "beta", "http://y:1", "k"))
        d = app.state.store.add(Instance(None, "delta", "http://z:1", "k"))
        sa = InstanceState(online=True, config=CFG, restart_required=True,
                           system_errors=[{"when": "t1", "message": "boom <script>alert(1)</script>"}],
                           failed_items={"f1": [FailedGroup("permission denied", 5000, [f"/p/{i}" for i in range(5)])]})
        sb = InstanceState(online=True, config={"folders": [], "devices": []})
        app.state.listeners[a.id] = FL(sa)
        app.state.listeners[b.id] = FL(sb)
        app.state.listeners[d.id] = FL(InstanceState(online=True, config={"folders": [], "devices": []}))
        yield c, a.id, b.id, app, sa


def test_errors_page_groups_by_instance_and_severity(env):
    c, a, b, app, sa = env
    t = c.get("/errors").text
    f = c.get("/errors/fragment").text
    assert 'id="instance-%d"' % a in f
    assert "All good" in f and "beta" in f and "delta" in f
    assert 'id="instance-%d"' % b not in f
    assert f.index("boom") < f.index("Restart required")
    assert f'href="/i/{a}/folders/f1"' in f and "Photos" in f
    assert 'hx-get="/errors/fragment"' in t


def test_failed_items_render_reason_count_samples(env):
    c, a, b, app, sa = env
    f = c.get("/errors/fragment").text
    assert "permission denied" in f and "5000" in f
    assert f.count("/p/") == 5 and "<details" in f


def test_nav_badge_counts(env):
    c, a, b, app, sa = env
    t = c.get("/errors/badge").text
    assert "badge-err" in t and ">2<" in t and "badge-warn" in t and ">1<" in t
    for s in list(app.state.listeners.values()):
        s.state.system_errors = []
        s.state.failed_items = {}
        s.state.restart_required = False
    assert c.get("/errors/badge").text.strip() == ""
    assert "/errors/badge" in c.get("/instances").text


def test_overview_card_links_to_errors(env):
    c, a, b, app, sa = env
    assert f'href="/errors#instance-{a}"' in c.get("/overview/instances").text


def test_clear_system_errors_calls_api_and_clears_state(env):
    c, a, b, app, sa = env
    q = app.state.bus.subscribe()
    r = c.post(f"/instances/{a}/errors/clear", headers={"HX-Request": "true"})
    assert r.status_code == 200
    assert app.state.listeners[a].client.calls == [("POST", "/rest/system/error/clear")]
    assert sa.system_errors == []
    assert q.get_nowait()["type"] == "state"
    assert "boom" not in r.text
    r = c.post(f"/instances/{a}/errors/clear")
    assert r.status_code == 303 and r.headers["location"] == "/errors"


def test_clear_when_down_shows_error_not_500(env):
    c, a, b, app, sa = env
    app.state.listeners[a].client.fail = True
    r = c.post(f"/instances/{a}/errors/clear", headers={"HX-Request": "true"})
    assert r.status_code == 200 and "connection refused" in r.text
    assert len(sa.system_errors) == 1
    r = c.post(f"/instances/{a}/errors/clear")
    assert r.status_code == 200 and "connection refused" in r.text
    assert c.post("/instances/999/errors/clear").status_code == 404


def test_untrusted_message_escaped(env):
    c, a, b, app, sa = env
    f = c.get("/errors/fragment").text
    assert "<script>alert(1)" not in f and "&lt;script&gt;" in f


def test_details_guard_only_cancels_section_own_refresh(env):
    c = env[0]
    assert "event.detail.elt === this" in c.get("/errors").text
