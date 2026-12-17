import copy
import re

import pytest
from fastapi.testclient import TestClient

from app.db import Instance
from app.main import create_app
from app.settings import Settings
from app.st_client import SyncthingError
from app.state import InstanceState

ME = "AAAAAAA-1"
OPTIONS = {"listenAddresses": ["default"], "globalAnnounceServers": ["default"], "globalAnnounceEnabled": True,
           "localAnnounceEnabled": True, "relaysEnabled": True, "natEnabled": True, "maxSendKbps": 0,
           "maxRecvKbps": 0, "limitBandwidthInLan": False, "urAccepted": 3, "startBrowser": True,
           "databaseTuning": "auto", "unackedNotificationID": "x", "alsoList": ["a"]}
GUI = {"enabled": True, "address": "127.0.0.1:8384", "user": "u", "password": "$2a$hash", "useTLS": False,
       "apiKey": "SECRETKEY", "theme": "default", "authMode": "static", "insecureSkipHostcheck": False}
DEV = {"deviceID": ME, "name": "me", "addresses": ["dynamic"], "compression": "metadata", "paused": False}
D_FOLDER = {"label": "", "path": "~", "type": "sendreceive", "paused": False, "rescanIntervalS": 3600,
            "devices": [], "versioning": {"type": ""}}
D_DEVICE = {"addresses": ["dynamic"], "compression": "metadata", "introducer": False, "autoAcceptFolders": False,
            "paused": False, "maxSendKbps": 0, "maxRecvKbps": 0, "certName": ""}


class FC:
    def __init__(self):
        self.d = {"/rest/config/options": OPTIONS, "/rest/config/gui": GUI, "/rest/config/devices/" + ME: DEV,
                  "/rest/config/defaults/folder": D_FOLDER, "/rest/config/defaults/device": D_DEVICE,
                  "/rest/config/defaults/ignores": {"lines": ["a", "", "b"]},
                  "/rest/config/restart-required": {"requiresRestart": False}}
        self.d = copy.deepcopy(self.d)
        self.calls = []
        self.fail = False

    async def get(self, path, **p):
        if self.fail:
            raise SyncthingError("offline", "unreachable")
        return copy.deepcopy(self.d[path])

    async def put(self, path, json):
        self.calls.append((path, json))
        self.d[path] = copy.deepcopy(json)


class FL:
    async def stop(self):
        pass

    def __init__(self, c, my_id=ME):
        self.client = c
        self.state = InstanceState(online=True, my_id=my_id, config={})


@pytest.fixture
def env(tmp_path):
    app = create_app(Settings(db_path=str(tmp_path / "t.db")))
    fc = FC()
    with TestClient(app, follow_redirects=False) as c:
        inst = app.state.store.add(Instance(None, "alpha", "http://x:1", "k"))
        app.state.listeners[inst.id] = FL(fc)
        yield c, fc, inst.id, app


def go(c, iid, sec, data):
    u = f"/i/{iid}/settings/{sec}"
    pv = c.post(u + "/preview", data=data)
    m = re.search(r'name="fingerprint" value="([0-9a-f]+)"', pv.text)
    tok = re.search(r'name="password_token" value="([^"]+)"', pv.text)
    d = data | ({"fingerprint": m.group(1)} if m else {})
    d = {k: v for k, v in d.items() if k != "password"} | ({"password_token": tok.group(1)} if tok else {})
    return pv, c.post(u + "/apply", data=d)


def put_of(fc, path):
    assert len(fc.calls) == 1, fc.calls
    assert fc.calls[0][0] == path
    return fc.calls[0][1]


def test_general(env):
    c, fc, iid, _ = env
    _, r = go(c, iid, "general", {"name": "new"})
    assert r.status_code == 303 and "tab=settings" in r.headers["location"]
    assert put_of(fc, "/rest/config/devices/" + ME) == DEV | {"name": "new"}


def test_general_unknown_id_refused(env):
    c, fc, iid, app = env
    app.state.listeners[iid].state.my_id = None
    assert c.get(f"/i/{iid}/settings/general").status_code == 422
    assert c.post(f"/i/{iid}/settings/general/apply", data={"name": "x"}).status_code == 422
    assert not fc.calls


CONN_FORM = {"listenAddresses": "default", "globalAnnounceServers": "default", "globalAnnounceEnabled": "on",
             "localAnnounceEnabled": "on", "relaysEnabled": "on", "natEnabled": "on"}


def test_connections(env):
    c, fc, iid, _ = env
    form = {k: v for k, v in CONN_FORM.items() if k != "natEnabled"} | {"listenAddresses": "tcp://:1\nquic://:2\n"}
    _, r = go(c, iid, "connections", form)
    assert r.status_code == 303
    assert put_of(fc, "/rest/config/options") == OPTIONS | {"listenAddresses": ["tcp://:1", "quic://:2"], "natEnabled": False}


def test_list_fields_untouched_no_diff(env):
    c, fc, iid, _ = env
    pv, r = go(c, iid, "connections", CONN_FORM)
    assert "No changes" in pv.text
    assert not fc.calls


def test_bandwidth(env):
    c, fc, iid, _ = env
    _, r = go(c, iid, "bandwidth", {"maxSendKbps": "100", "maxRecvKbps": "0", "limitBandwidthInLan": "on"})
    assert put_of(fc, "/rest/config/options") == OPTIONS | {"maxSendKbps": 100, "limitBandwidthInLan": True}


def test_gui_theme_user(env):
    c, fc, iid, _ = env
    _, r = go(c, iid, "gui", {"user": "u", "theme": "dark", "password": ""})
    assert put_of(fc, "/rest/config/gui") == GUI | {"theme": "dark"}


def test_gui_readonly_fields_never_written(env):
    c, fc, iid, _ = env
    go(c, iid, "gui", {"user": "x", "theme": "dark", "address": "0.0.0.0:1", "useTLS": "on", "apiKey": "evil",
                       "authMode": "ldap"})
    body = put_of(fc, "/rest/config/gui")
    for k in ("address", "useTLS", "apiKey", "authMode"):
        assert body[k] == GUI[k]
    assert body["user"] == "x"


def test_gui_form_masks_apikey_and_no_password(env):
    c, _, iid, _ = env
    t = c.get(f"/i/{iid}/settings/gui").text
    assert "SECRETKEY" not in t and "$2a$hash" not in t
    assert "disconnect the manager" in t


def test_gui_password_blank_unchanged_and_masked(env):
    c, fc, iid, _ = env
    pv, _r = go(c, iid, "gui", {"user": "u", "theme": "default", "password": ""})
    assert "No changes" in pv.text and not fc.calls
    pv, r = go(c, iid, "gui", {"user": "u", "theme": "default", "password": "hunter2"})
    assert "hunter2" not in pv.text and "(changed)" in pv.text
    assert put_of(fc, "/rest/config/gui") == GUI | {"password": "hunter2"}


def test_defaults_folder(env):
    c, fc, iid, _ = env
    _, r = go(c, iid, "defaults-folder", {"label": "", "path": "/x", "type": "sendreceive"})
    assert put_of(fc, "/rest/config/defaults/folder") == D_FOLDER | {"path": "/x"}


def test_defaults_device(env):
    c, fc, iid, _ = env
    _, r = go(c, iid, "defaults-device", {"addresses": "dynamic", "compression": "always", "maxSendKbps": "0",
                                          "maxRecvKbps": "0"})
    assert put_of(fc, "/rest/config/defaults/device") == D_DEVICE | {"compression": "always"}


def test_defaults_ignores_blank_lines_preserved(env):
    c, fc, iid, _ = env
    t = c.get(f"/i/{iid}/settings/defaults-ignores").text
    assert "a\n\nb" in t
    pv, _r = go(c, iid, "defaults-ignores", {"lines": "a\n\nb\n"})
    assert "No changes" in pv.text
    _, r = go(c, iid, "defaults-ignores", {"lines": "a\n\nb\n\nc"})
    assert put_of(fc, "/rest/config/defaults/ignores") == {"lines": ["a", "", "b", "", "c"]}


def test_advanced(env):
    c, fc, iid, _ = env
    t = c.get(f"/i/{iid}/settings/advanced").text
    assert "urAccepted" in t and "alsoList" not in t and "natEnabled" not in t
    _, r = go(c, iid, "advanced", {"_adv": ["urAccepted", "startBrowser", "databaseTuning"], "adv__urAccepted": "-1",
                                   "adv__databaseTuning": "large"})
    assert put_of(fc, "/rest/config/options") == OPTIONS | {"urAccepted": -1, "startBrowser": False,
                                                            "databaseTuning": "large"}


def test_fingerprint_mismatch_no_write(env):
    c, fc, iid, _ = env
    r = c.post(f"/i/{iid}/settings/bandwidth/apply", data={"maxSendKbps": "5", "maxRecvKbps": "0", "fingerprint": "bad"})
    assert r.status_code == 200 and "changed since preview" in r.text
    r = c.post(f"/i/{iid}/settings/bandwidth/apply", data={"maxSendKbps": "5", "maxRecvKbps": "0"})
    assert "changed since preview" in r.text
    assert not fc.calls


def test_restart_flash(env):
    c, fc, iid, _ = env
    fc.d["/rest/config/restart-required"] = {"requiresRestart": True}
    _, r = go(c, iid, "bandwidth", {"maxSendKbps": "5", "maxRecvKbps": "0"})
    assert "Restart" in r.headers["location"]


def test_offline_instance_error_not_500(env):
    c, fc, iid, _ = env
    fc.fail = True
    for m, u in (("get", "gui"), ("post", "gui/preview"), ("post", "gui/apply")):
        r = getattr(c, m)(f"/i/{iid}/settings/{u}")
        assert r.status_code == 502, u
    assert c.get(f"/i/{iid}?tab=settings").status_code == 200


def test_unknown_section_404(env):
    c, _, iid, _ = env
    assert c.get(f"/i/{iid}/settings/nope").status_code == 404


def _preview_tok(c, iid):
    pv = c.post(f"/i/{iid}/settings/gui/preview", data={"user": "u", "theme": "default", "password": "hunter2"})
    fp = re.search(r'name="fingerprint" value="([0-9a-f]+)"', pv.text).group(1)
    return re.search(r'name="password_token" value="([^"]+)"', pv.text).group(1), fp


def test_token_scoped_to_instance(env):
    c, fc, iid, app = env
    other = app.state.store.add(Instance(None, "beta", "http://y:1", "k"))
    app.state.listeners[other.id] = FL(fc)
    tok, fp = _preview_tok(c, iid)
    r = c.post(f"/i/{other.id}/settings/gui/apply", data={"user": "u", "theme": "default",
                                                         "password_token": tok, "fingerprint": fp})
    assert not fc.calls and "re-enter" in r.text.lower()


def test_token_expired(env, monkeypatch):
    import app.routes.settings_edit as se
    c, fc, iid, app = env
    tok, fp = _preview_tok(c, iid)
    t = se.time.monotonic()
    monkeypatch.setattr(se.time, "monotonic", lambda: t + 601)
    r = c.post(f"/i/{iid}/settings/gui/apply", data={"user": "u", "theme": "default",
                                                    "password_token": tok, "fingerprint": fp})
    assert not fc.calls and "re-enter" in r.text.lower()


def test_token_cap(env):
    c, fc, iid, app = env
    for _ in range(40):
        _preview_tok(c, iid)
    assert len(app.state.pending_pw) == 32


def test_checkbox_missing_key_not_added(env):
    c, fc, iid, _ = env
    del fc.d["/rest/config/options"]["natEnabled"]
    del fc.d["/rest/config/options"]["limitBandwidthInLan"]
    go(c, iid, "connections", {"listenAddresses": "default", "globalAnnounceServers": "default",
                               "globalAnnounceEnabled": "on", "localAnnounceEnabled": "on", "relaysEnabled": "on"})
    go(c, iid, "bandwidth", {"maxSendKbps": "5", "maxRecvKbps": "0"})
    assert all("natEnabled" not in j and "limitBandwidthInLan" not in j for _, j in fc.calls)


def test_apply_failure_mentions_reenter(env):
    c, fc, iid, _ = env
    tok, fp = _preview_tok(c, iid)

    async def boom(path, json):
        raise SyncthingError("offline", "unreachable")
    fc.put = boom
    r = c.post(f"/i/{iid}/settings/gui/apply", data={"user": "u", "theme": "default",
                                                    "password_token": tok, "fingerprint": fp})
    assert "re-enter" in r.text.lower()
