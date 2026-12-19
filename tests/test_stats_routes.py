import time

from fastapi.testclient import TestClient

from app.db import Instance
from app.main import create_app
from app.settings import Settings
from app.state import InstanceState
from app.stats.store import Info, Sample


class FL:
    def __init__(self):
        self.state = InstanceState(online=True, version="v2.2.0", uptime=60)
        self.client = None

    async def stop(self):
        pass


def make(tmp_path, password=None):
    app = create_app(Settings(db_path=str(tmp_path / "t.db"), password=password))
    c = TestClient(app, follow_redirects=False)
    c.__enter__()
    inst = app.state.store.add(Instance(None, "alpha", "http://127.0.0.1:1", "k"))
    app.state.listeners[inst.id] = FL()
    return c, app, inst.id


def fill(app, iid, n=3):
    now = time.time()
    for k in range(n):
        t = now - (n - 1 - k) * 300
        app.state.stats.add(iid, Sample(t, 41.0 + k, 1000 * k * 300, 500 * k * 300, 2 ** 30, 0))
    app.state.stats.set_info(iid, Info(4, 11704, 1913.6, "linux-amd64", now))


def test_stats_fragment_no_data(tmp_path):
    c, _, iid = make(tmp_path)
    assert "No data yet" in c.get(f"/i/{iid}/stats").text


def test_stats_fragment_24h(tmp_path):
    c, app, iid = make(tmp_path)
    fill(app, iid)
    r = c.get(f"/i/{iid}/stats")
    assert r.status_code == 200
    assert "Syncthing memory" in r.text and "43 MiB" in r.text
    assert r.text.count("<svg") == 5
    assert "4 CPUs" in r.text and "11.4 GiB" in r.text and "linux-amd64" in r.text


def test_stats_fragment_7d_and_bad_range(tmp_path):
    c, app, iid = make(tmp_path)
    fill(app, iid)
    assert c.get(f"/i/{iid}/stats?range=7d").status_code == 200
    r = c.get(f"/i/{iid}/stats?range=evil")
    assert 'data-range="24h" aria-current="true"' in r.text


def test_overview_tab_loads_stats(tmp_path):
    c, _, iid = make(tmp_path)
    assert f'hx-get="/i/{iid}/stats"' in c.get(f"/i/{iid}").text


def test_overview_card_shows_stats_line(tmp_path):
    c, app, iid = make(tmp_path)
    fill(app, iid, 2)
    r = c.get("/overview/instances")
    assert "42 MiB" in r.text and "/s" in r.text


def test_stats_unknown_instance_404(tmp_path):
    c, _, _ = make(tmp_path)
    assert c.get("/i/999/stats").status_code == 404


def test_stats_requires_auth(tmp_path):
    c, _, iid = make(tmp_path, password="pw")
    assert c.get(f"/i/{iid}/stats", headers={"HX-Request": "true"}).status_code == 401
