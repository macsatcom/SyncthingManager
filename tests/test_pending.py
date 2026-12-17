import copy

import pytest
from fastapi.testclient import TestClient

from app.db import Instance
from app.main import create_app
from app.settings import Settings
from app.state import InstanceState

ME, B, C = "AAAAAAA-1", "BBBBBBB-2", "CCCCCCC-3"


class FC:
    def __init__(self, folders=None):
        self.calls = []
        self.folders = folders or []
        self.devices = set()
        self.dev_error = False

    async def get(self, path, **p):
        if path == "/rest/config/defaults/device":
            return {"addresses": ["dynamic"], "compression": "metadata"}
        if path == "/rest/config/defaults/folder":
            return {"path": "~", "type": "sendreceive", "devices": []}
        if path.startswith("/rest/config/devices/"):
            from app.st_client import SyncthingError
            if path.rsplit("/", 1)[1] in self.devices:
                return {"deviceID": path.rsplit("/", 1)[1]}
            if self.dev_error:
                raise SyncthingError("boom", "unreachable")
            raise SyncthingError("HTTP 404", "http", 404)
        for f in self.folders:
            if path == "/rest/config/folders/" + f["id"]:
                return dict(f)
        if path.startswith("/rest/config/folders/"):
            from app.st_client import SyncthingError
            raise SyncthingError("HTTP 404", "http", 404)
        raise AssertionError(path)

    async def post(self, path, json=None, **p):
        self.calls.append(("POST", path, json))

    async def put(self, path, json):
        self.calls.append(("PUT", path, json))

    async def delete(self, path, **p):
        self.calls.append(("DELETE", path, p))


class FL:
    def __init__(self, client, pd=None, pf=None):
        self.client = client
        self.state = InstanceState(online=True, my_id=ME, pending_devices=pd or {}, pending_folders=pf or {},
                                   config={"devices": [{"deviceID": ME, "name": "me"}, {"deviceID": C, "name": "carol"}]})

    async def stop(self):
        pass


PD = {B: {"time": "2026-01-01T00:00:00Z", "name": "bob", "address": "1.2.3.4:22000"}}
PF = {"f9": {"offeredBy": {C: {"time": "t", "label": "Pics", "receiveEncrypted": False, "remoteEncrypted": False}}}}


@pytest.fixture
def env(tmp_path):
    app = create_app(Settings(db_path=str(tmp_path / "t.db")))
    with TestClient(app, follow_redirects=False) as c:
        a = app.state.store.add(Instance(None, "alpha", "http://x:1", "k", base_folder="/srv"))
        b = app.state.store.add(Instance(None, "beta", "http://y:1", "k"))
        fa, fb = FC(), FC()
        app.state.listeners[a.id] = FL(fa, copy.deepcopy(PD), copy.deepcopy(PF))
        app.state.listeners[b.id] = FL(fb, {C: {"time": "t", "name": "carolb", "address": "z"}}, {})
        yield c, a.id, b.id, fa, fb, app


def test_inbox_aggregates_all_instances(env):
    c, a, b, fa, fb, app = env
    t = c.get("/pending").text
    assert "alpha" in t and "beta" in t and "bob" in t and "carolb" in t
    assert "Pics" in t and "f9" in t and "carol" in t
    assert 'value="/srv/Pics"' in t
    assert 'title="%s"' % B in t


def test_accept_device_posts_to_config_devices(env):
    c, a, b, fa, fb, app = env
    r = c.post(f"/pending/{a}/devices/{B}/accept")
    assert r.status_code == 303
    assert fa.calls == [("POST", "/rest/config/devices",
                         {"addresses": ["dynamic"], "compression": "metadata", "deviceID": B, "name": "bob"})]
    assert fb.calls == []


def test_accept_folder_requires_path_and_posts_folder_shared_with_offerer(env):
    c, a, b, fa, fb, app = env
    url = f"/pending/{a}/folders/f9/{C}/accept"
    r = c.post(url, data={"path": "  ", "type": "sendonly", "label": "Pics"})
    assert r.status_code == 422 and fa.calls == []
    r = c.post(url, data={"path": "/srv/Pics", "type": "sendonly", "label": "Pics"})
    assert r.status_code == 303
    (m, p, body), = fa.calls
    assert (m, p) == ("POST", "/rest/config/folders")
    assert body["id"] == "f9" and body["label"] == "Pics" and body["path"] == "/srv/Pics" and body["type"] == "sendonly"
    assert body["devices"] == [{"deviceID": ME}, {"deviceID": C}]


def test_accept_folder_existing_adds_offerer(env):
    c, a, b, fa, fb, app = env
    fa.folders = [{"id": "f9", "path": "/x", "devices": [{"deviceID": ME}]}]
    app.state.listeners[a].state.config["folders"] = [{"id": "f9"}]
    c.post(f"/pending/{a}/folders/f9/{C}/accept", data={"path": "/p", "type": "sendreceive"})
    assert fa.calls == [("PUT", "/rest/config/folders/f9",
                         {"id": "f9", "path": "/x", "devices": [{"deviceID": ME}, {"deviceID": C}]})]


def test_dismiss_calls_delete_pending(env):
    c, a, b, fa, fb, app = env
    assert c.post(f"/pending/{a}/devices/{B}/dismiss").status_code == 303
    assert c.post(f"/pending/{a}/folders/f9/{C}/dismiss").status_code == 303
    assert fa.calls == [("DELETE", "/rest/cluster/pending/devices", {"device": B}),
                        ("DELETE", "/rest/cluster/pending/folders", {"folder": "f9", "device": C})]
    assert app.state.listeners[a].state.pending_devices == {}
    assert app.state.listeners[a].state.pending_folders == {}


def test_nav_badge_count(env):
    c, *_ = env
    t = c.get("/pending").text
    assert '<span class="badge">3</span>' in t


def test_accept_folder_fresh_get_existing_not_in_cache_puts(env):
    c, a, b, fa, fb, app = env
    fa.folders = [{"id": "f9", "path": "/x", "devices": [{"deviceID": ME}, {"deviceID": B}]}]
    assert "f9" not in str(app.state.listeners[a].state.config)
    r = c.post(f"/pending/{a}/folders/f9/{C}/accept", data={"path": "/p", "type": "sendreceive"})
    assert r.status_code == 303
    assert fa.calls == [("PUT", "/rest/config/folders/f9",
                         {"id": "f9", "path": "/x", "devices": [{"deviceID": ME}, {"deviceID": B}, {"deviceID": C}]})]


def test_accept_folder_non_404_error_writes_nothing(env):
    c, a, b, fa, fb, app = env
    from app.st_client import SyncthingError

    async def boom(path, **p):
        raise SyncthingError("x", "http", 500)
    fa.get = boom
    r = c.post(f"/pending/{a}/folders/f9/{C}/accept", data={"path": "/p"})
    assert r.status_code == 502 and fa.calls == []


def test_accept_folder_my_id_unknown_422(env):
    c, a, b, fa, fb, app = env
    app.state.listeners[a].state.my_id = None
    r = c.post(f"/pending/{a}/folders/f9/{C}/accept", data={"path": "/p"})
    assert r.status_code == 422 and fa.calls == []


def test_pending_page_survives_defaults_failure_and_slash_ids(env):
    c, a, b, fa, fb, app = env
    from app.st_client import SyncthingError
    st = app.state.listeners[a].state
    st.pending_folders = {"a/b": {"offeredBy": {C: {"label": "L"}}}}

    async def down(path, **p):
        raise SyncthingError("down", "unreachable")
    fa.get = down
    r = c.get("/pending")
    assert r.status_code == 200 and "Could not fetch folder defaults" in r.text and 'value="/srv/L"' in r.text
    fa.get = None
    r = c.post(f"/pending/{a}/folders/a/b/{C}/dismiss")
    assert r.status_code == 303 and fa.calls[-1] == ("DELETE", "/rest/cluster/pending/folders", {"folder": "a/b", "device": C})


def test_accept_folder_with_slash_in_id_is_rejected_without_writes(env):
    # Real Syncthing: GET /rest/config/folders/a%2Fb is 404 even when the folder exists, so POSTing could clobber it.
    c, a, b, fa, fb, app = env
    r = c.post(f"/pending/{a}/folders/x/y/{C}/accept", data={"path": "/srv/xy"})
    assert r.status_code == 422 and fa.calls == []


def test_accept_device_existing_does_not_write(env):
    c, a, b, fa, fb, app = env
    fa.devices.add(B)
    r = c.post(f"/pending/{a}/devices/{B}/accept")
    assert r.status_code == 303 and "already" in r.headers["location"]
    assert fa.calls == [("DELETE", "/rest/cluster/pending/devices", {"device": B})]
    assert B not in app.state.listeners[a].state.pending_devices


def test_accept_device_lookup_error_no_write(env):
    c, a, b, fa, fb, app = env
    fa.dev_error = True
    r = c.post(f"/pending/{a}/devices/{B}/accept")
    assert r.status_code == 502 and fa.calls == []
