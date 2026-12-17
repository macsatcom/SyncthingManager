import copy
import re

import pytest
from fastapi.testclient import TestClient

from app.db import Instance
from app.main import create_app
from app.settings import Settings
from app.state import InstanceState

ME, B, C = "AAAAAAA-1", "BBBBBBB-2", "CCCCCCC-3"

FOLDER = {
    "id": "f1", "label": "Docs", "path": "/data/docs", "type": "sendreceive", "paused": False,
    "rescanIntervalS": 3600, "fsWatcherEnabled": True, "ignorePerms": False, "minDiskFree": {"value": 1, "unit": "%"},
    "devices": [{"deviceID": ME}, {"deviceID": B, "encryptionPassword": "pw", "introducedBy": ""}],
    "versioning": {"type": "", "params": {}, "cleanupIntervalS": 3600, "fsPath": "", "fsType": "basic"},
}
FOLDER_DEFAULTS = {"label": "", "path": "~", "type": "sendreceive", "paused": False,
                   "rescanIntervalS": 3600, "fsWatcherEnabled": True, "ignorePerms": False}
DEVICE = {"deviceID": B, "name": "bob", "addresses": ["dynamic"], "compression": "metadata", "introducer": False,
          "autoAcceptFolders": False, "paused": False, "maxSendKbps": 0, "maxRecvKbps": 0, "certName": "",
          "ignoredFolders": [{"id": "x"}]}
DEVICE_DEFAULTS = {"addresses": ["dynamic"], "compression": "metadata", "introducer": False, "maxSendKbps": 0, "certName": ""}


class FakeClient:
    def __init__(self):
        self.folder = copy.deepcopy(FOLDER)
        self.device = copy.deepcopy(DEVICE)
        self.ignores = ["*.tmp"]
        self.calls = []

    async def get(self, path, **params):
        if path == "/rest/config/folders/f1":
            return copy.deepcopy(self.folder)
        if path == "/rest/config/devices/" + B:
            return copy.deepcopy(self.device)
        if path == "/rest/config/defaults/folder":
            return FOLDER_DEFAULTS
        if path == "/rest/config/defaults/device":
            return DEVICE_DEFAULTS
        if path == "/rest/db/ignores":
            return {"ignore": list(self.ignores), "expanded": []}
        raise AssertionError(path)

    async def put(self, path, json):
        self.calls.append(("PUT", path, json))

    async def post(self, path, json=None, **params):
        self.calls.append(("POST", path, json, params))


class FakeListener:
    async def stop(self):
        pass

    def __init__(self, client):
        self.client = client
        self.state = InstanceState(online=True, my_id=ME, config={
            "folders": [FOLDER], "devices": [{"deviceID": ME, "name": "me"}, DEVICE, {"deviceID": C, "name": "carol"}]})


@pytest.fixture
def env(tmp_path):
    app = create_app(Settings(db_path=str(tmp_path / "t.db")))
    fc = FakeClient()
    with TestClient(app, follow_redirects=False) as c:
        inst = app.state.store.add(Instance(None, "alpha", "http://x:1", "k"))
        app.state.listeners[inst.id] = FakeListener(fc)
        yield c, fc, inst.id


def apply(c, url, data):
    pv = c.post(url.replace("/apply", "/preview"), data=data)
    m = re.search(r'name="fingerprint" value="([0-9a-f]+)"', pv.text)
    return c.post(url, data=data | ({"fingerprint": m.group(1)} if m else {}))


def base_form():
    return {"label": "Docs", "path": "/data/docs", "type": "sendreceive", "devices": [B],
            "share_candidates": [B, C], "v_type": "", "v_params": "", "v_cleanup": "3600", "ignores": "*.tmp",
            "_adv": ["rescanIntervalS", "fsWatcherEnabled", "ignorePerms"],
            "adv__rescanIntervalS": "3600", "adv__fsWatcherEnabled": "on"}


def test_form_groups_and_defaults_highlight(env):
    c, fc, iid = env
    fc.folder["rescanIntervalS"] = 60
    r = c.get(f"/i/{iid}/folders/f1")
    assert r.status_code == 200
    t = r.text
    for g in ("Basics", "Sharing", "Versioning", "Ignores", "Advanced"):
        assert g in t
    assert "changed from default: 3600" in t
    assert t.count("changed from default") == 1
    assert "carol" in t and 'value="%s"' % C in t
    assert 'value="%s"' % ME not in t
    assert "*.tmp" in t


def test_apply_puts_full_object(env):
    c, fc, iid = env
    form = base_form() | {"label": "Docs2", "devices": [B, C], "adv__rescanIntervalS": "60"}
    r = c.post(f"/i/{iid}/folders/f1/preview", data=form)
    assert "folder-diff" in r.text and "Docs2" in r.text and "rescanIntervalS" in r.text
    r = apply(c, f"/i/{iid}/folders/f1/apply", form)
    assert r.status_code == 303
    puts = [x for x in fc.calls if x[0] == "PUT"]
    assert len(puts) == 1 and puts[0][1] == "/rest/config/folders/f1"
    expected = copy.deepcopy(FOLDER)
    expected["label"] = "Docs2"
    expected["rescanIntervalS"] = 60
    expected["devices"] = FOLDER["devices"] + [{"deviceID": C}]
    expected["ignorePerms"] = False
    assert puts[0][2] == expected
    assert not [x for x in fc.calls if x[0] == "POST"]


def test_unchecking_keeps_self_and_extra_fields(env):
    c, fc, iid = env
    apply(c, f"/i/{iid}/folders/f1/apply", base_form() | {"devices": []})
    body = [x for x in fc.calls if x[0] == "PUT"][0][2]
    assert body["devices"] == [{"deviceID": ME}]
    assert body["minDiskFree"] == FOLDER["minDiskFree"]


def test_ignores_saved_via_db_ignores(env):
    c, fc, iid = env
    form = base_form() | {"ignores": "*.tmp\n.DS_Store"}
    r = apply(c, f"/i/{iid}/folders/f1/apply", form)
    assert r.status_code == 303
    assert ("POST", "/rest/db/ignores", {"ignore": ["*.tmp", ".DS_Store"]}, {"folder": "f1"}) in fc.calls
    assert not [x for x in fc.calls if x[0] == "PUT"]


def test_no_changes(env):
    c, fc, iid = env
    r = c.post(f"/i/{iid}/folders/f1/preview", data=base_form())
    assert "No changes" in r.text
    assert fc.calls == []


def test_versioning_params(env):
    c, fc, iid = env
    form = base_form() | {"v_type": "staggered", "v_params": "maxAge=86400\n", "v_cleanup": "600"}
    apply(c, f"/i/{iid}/folders/f1/apply", form)
    v = [x for x in fc.calls if x[0] == "PUT"][0][2]["versioning"]
    assert v == {"type": "staggered", "params": {"maxAge": "86400"}, "cleanupIntervalS": 600, "fsPath": "", "fsType": "basic"}


def test_device_edit(env):
    c, fc, iid = env
    r = c.get(f"/i/{iid}/devices/{B}")
    assert r.status_code == 200 and "bob" in r.text
    form = {"name": "bobby", "addresses": "tcp://b:22000\ndynamic", "compression": "always", "introducer": "on",
            "maxSendKbps": "100", "maxRecvKbps": "0", "_adv": ["certName"], "adv__certName": ""}
    apply(c, f"/i/{iid}/devices/{B}/apply", form)
    body = [x for x in fc.calls if x[0] == "PUT"][0]
    assert body[1] == f"/rest/config/devices/{B}"
    exp = copy.deepcopy(DEVICE) | {"name": "bobby", "addresses": ["tcp://b:22000", "dynamic"], "compression": "always",
                                   "introducer": True, "maxSendKbps": 100}
    assert body[2] == exp


def test_instance_page_links(env):
    c, fc, iid = env
    assert f"/i/{iid}/folders/f1" in c.get(f"/i/{iid}?tab=folders").text
    assert f"/i/{iid}/devices/{B}" in c.get(f"/i/{iid}?tab=devices").text


def test_my_id_unknown_refused_and_nothing_written(env):
    c, fc, iid = env
    c.app.state.listeners[iid].state.my_id = None
    for ep in ("preview", "apply"):
        r = c.post(f"/i/{iid}/folders/f1/{ep}", data=base_form() | {"label": "X"})
        assert r.status_code == 422 and "not known" in r.text
    assert fc.calls == []


def test_unoffered_devices_preserved(env):
    c, fc, iid = env
    fc.folder["devices"].append({"deviceID": "ZZZ-9", "introducedBy": "q"})
    apply(c, f"/i/{iid}/folders/f1/apply", base_form() | {"devices": []})
    body = [x for x in fc.calls if x[0] == "PUT"][0][2]
    assert body["devices"] == [{"deviceID": ME}, {"deviceID": "ZZZ-9", "introducedBy": "q"}]


def test_ignores_blank_lines_untouched_no_diff(env):
    c, fc, iid = env
    fc.ignores = ["// c", "", "  indented", "*.tmp", ""]
    raw = "// c\r\n\r\n  indented\r\n*.tmp\r\n\r\n"
    r = c.post(f"/i/{iid}/folders/f1/preview", data=base_form() | {"ignores": raw})
    assert "No changes" in r.text
    r = apply(c, f"/i/{iid}/folders/f1/apply", base_form() | {"ignores": raw})
    assert fc.calls == []


def test_versioning_untouched_no_diff_when_keys_absent(env):
    c, fc, iid = env
    fc.folder["versioning"] = {"type": ""}
    r = c.post(f"/i/{iid}/folders/f1/preview", data=base_form() | {"v_cleanup": "0"})
    assert "No changes" in r.text


def test_folder_apply_stale_is_refused(env):
    c, fc, iid = env
    form = base_form() | {"label": "Docs2"}
    pv = c.post(f"/i/{iid}/folders/f1/preview", data=form)
    fp = re.search(r'name="fingerprint" value="([0-9a-f]+)"', pv.text).group(1)
    fc.folder["rescanIntervalS"] = 99
    r = c.post(f"/i/{iid}/folders/f1/apply", data=form | {"fingerprint": fp})
    assert r.status_code == 200 and "Configuration changed since preview" in r.text
    assert fc.calls == []
    fp2 = re.search(r'name="fingerprint" value="([0-9a-f]+)"', r.text).group(1)
    assert fp2 != fp
    r = c.post(f"/i/{iid}/folders/f1/apply", data=form | {"fingerprint": fp2})
    assert r.status_code == 303


def test_folder_apply_stale_ignores_refused(env):
    c, fc, iid = env
    form = base_form() | {"label": "Docs2"}
    pv = c.post(f"/i/{iid}/folders/f1/preview", data=form)
    fp = re.search(r'name="fingerprint" value="([0-9a-f]+)"', pv.text).group(1)
    fc.ignores = ["*.tmp", "x"]
    r = c.post(f"/i/{iid}/folders/f1/apply", data=form | {"fingerprint": fp})
    assert "Configuration changed since preview" in r.text and fc.calls == []


def test_apply_missing_fingerprint_refused(env):
    c, fc, iid = env
    r = c.post(f"/i/{iid}/folders/f1/apply", data=base_form() | {"label": "Docs2"})
    assert "Configuration changed since preview" in r.text and fc.calls == []


def test_device_apply_stale_is_refused(env):
    c, fc, iid = env
    form = {"name": "bob2", "addresses": "dynamic", "compression": "metadata"}
    url = f"/i/{iid}/devices/{B}"
    pv = c.post(url + "/preview", data=form)
    fp = re.search(r'name="fingerprint" value="([0-9a-f]+)"', pv.text).group(1)
    fc.device["addresses"] = ["tcp://1.2.3.4"]
    r = c.post(url + "/apply", data=form | {"fingerprint": fp})
    assert "Configuration changed since preview" in r.text and fc.calls == []
