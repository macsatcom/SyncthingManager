import httpx
import pytest
import respx
from fastapi.testclient import TestClient

from app.main import create_app
from app.settings import Settings
from app.state import InstanceState


class FakeListener:
    def __init__(self, state):
        self.state = state


@pytest.fixture
def started(monkeypatch):
    calls = {"start": [], "stop": []}

    async def fake_start(app, instance):
        calls["start"].append(instance)
        l = FakeListener(InstanceState())
        app.state.listeners[instance.id] = l
        return l

    async def fake_stop(app, iid):
        calls["stop"].append(iid)
        app.state.listeners.pop(iid, None)

    monkeypatch.setattr("app.routes.instances.start_listener", fake_start)
    monkeypatch.setattr("app.routes.instances.stop_listener", fake_stop)
    monkeypatch.setattr("app.main.start_listener", fake_start)
    monkeypatch.setattr("app.main.stop_listener", fake_stop)
    return calls


@pytest.fixture
def client(tmp_path, started):
    app = create_app(Settings(db_path=str(tmp_path / "t.db")))
    with TestClient(app, follow_redirects=False) as c:
        yield c


FORM = {
    "name": "alpha",
    "base_url": "http://localhost:8384",
    "api_key": "k",
    "host_header": "localhost",
    "peer_address": "tcp://a:22000",
    "base_folder": "/data",
}


def test_add_instance_form_creates_and_starts_listener(client, started):
    r = client.post("/instances/new", data=FORM)
    assert r.status_code == 303
    items = client.app.state.store.list()
    assert len(items) == 1 and items[0].name == "alpha"
    assert items[0].verify_tls is False
    assert items[0].peer_address == "tcp://a:22000"
    assert [i.id for i in started["start"]] == [items[0].id]


def test_list_shows_down_instance_with_error_kind(client):
    r = client.post("/instances/new", data=FORM)
    iid = client.app.state.store.list()[0].id
    st = client.app.state.listeners[iid].state
    st.online, st.error = False, "hostcheck: HTTP 403: Host check error"
    html = client.get("/instances").text
    assert "alpha" in html and "down" in html and "hostcheck" in html


def test_list_shows_online_instance(client):
    client.post("/instances/new", data=FORM)
    iid = client.app.state.store.list()[0].id
    st = client.app.state.listeners[iid].state
    st.online, st.version, st.my_id = True, "v2.0.1", "ABCDEFG-HIJKLMN"
    html = client.get("/instances").text
    assert "online" in html and "v2.0.1" in html and "ABCDEFG" in html


def test_edit_restarts_listener_and_delete_stops(client, started):
    client.post("/instances/new", data=FORM)
    iid = client.app.state.store.list()[0].id
    r = client.post(f"/instances/{iid}/edit", data={**FORM, "name": "beta", "verify_tls": "on"})
    assert r.status_code == 303
    i = client.app.state.store.get(iid)
    assert i.name == "beta" and i.verify_tls is True
    assert len(started["start"]) == 2
    assert client.get(f"/instances/{iid}/edit").status_code == 200
    r = client.post(f"/instances/{iid}/delete")
    assert r.status_code == 303
    assert client.app.state.store.get(iid) is None
    assert started["stop"] == [iid]


def test_root_redirects(client):
    assert client.get("/").headers["location"] == "/instances"


@respx.mock
def test_test_connection_endpoint(client):
    respx.get("http://localhost:8384/rest/system/version").mock(
        return_value=httpx.Response(200, json={"version": "v2.0.3"})
    )
    r = client.post("/instances/test", data=FORM)
    assert r.status_code == 200 and "v2.0.3" in r.text


@respx.mock
def test_test_connection_reports_error_kind(client):
    respx.get("http://localhost:8384/rest/system/version").mock(
        return_value=httpx.Response(403, text="Host check error")
    )
    r = client.post("/instances/test", data=FORM)
    assert "hostcheck" in r.text


@pytest.mark.parametrize("bad", ["localhost:8384", "ftp://x", "http://", "nonsense"])
def test_invalid_base_url_rejected_on_new(client, bad):
    r = client.post("/instances/new", data={**FORM, "base_url": bad})
    assert r.status_code == 422 and "base URL" in r.text
    assert client.app.state.store.list() == []


def test_invalid_base_url_rejected_on_edit(client):
    client.post("/instances/new", data=FORM)
    iid = client.app.state.store.list()[0].id
    r = client.post(f"/instances/{iid}/edit", data={**FORM, "base_url": "nope"})
    assert r.status_code == 422
    assert client.app.state.store.get(iid).base_url == "http://localhost:8384"


def test_test_endpoint_invalid_url_returns_fragment(client):
    r = client.post("/instances/test", data={**FORM, "base_url": "nope"})
    assert r.status_code == 200 and "pill bad" in r.text


def test_name_with_quote_renders_safely(client):
    client.post("/instances/new", data={**FORM, "name": "o'x\"<script>"})
    html = client.get("/instances").text
    assert "<script>" not in html.split("</nav>")[1]
    assert "onsubmit=\"return confirm('Delete o'x" not in html
