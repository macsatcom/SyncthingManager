import asyncio
import copy
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from app.db import Instance
from app.main import create_app
from app.settings import Settings
from app.st_client import SyncthingError
from app.state import InstanceState
from app.wizard import Participant, Step, build_plan, execute, suggest_path

A, B, U = "AAAAAAA-1", "BBBBBBB-2", "UUUUUUU-9"
IA = Instance(1, "alpha", "http://x:1", "k", peer_address="tcp://a:22000")
IB = Instance(2, "beta", "http://y:1", "k")
DEFS = {1: {"folder": {"path": "~", "type": "sendreceive", "devices": []}, "device": {"compression": "metadata", "addresses": ["dynamic"]}},
        2: {"folder": {"path": "~", "type": "sendreceive", "devices": []}, "device": {"compression": "metadata", "addresses": ["dynamic"]}}}


def states(a_devs=None, b_devs=None, a_folders=None):
    return {
        1: InstanceState(online=True, my_id=A, config={"devices": a_devs if a_devs is not None else [{"deviceID": A}],
                                                      "folders": a_folders or []}),
        2: InstanceState(online=True, my_id=B, config={"devices": b_devs if b_devs is not None else [{"deviceID": B}], "folders": []}),
    }


def parts(paths=("/pa", "/pb")):
    return [Participant(1, A, paths[0], "sendreceive"), Participant(2, B, paths[1], "sendonly")]


def plan(p=None, st=None):
    return build_plan("f-1", "Docs", p or parts(), st or states(), [IA, IB], DEFS)


def test_suggest_path_prefers_base_folder_then_defaults():
    i = SimpleNamespace(base_folder="/srv/st/")
    assert suggest_path(i, {"path": "~"}, "Docs") == "/srv/st/Docs"
    j = SimpleNamespace(base_folder=None)
    assert suggest_path(j, {"path": "~"}, "Docs") == "~/Docs"
    assert suggest_path(j, {"path": "/d/"}, "Docs") == "/d/Docs"
    assert suggest_path(j, {}, "Docs") == "Docs"
    assert suggest_path(j, {"path": "/d"}, "") == "/d"


def test_plan_adds_missing_devices_only():
    existing = {"deviceID": B, "name": "custom", "addresses": ["tcp://z"]}
    steps, _ = plan(st=states(a_devs=[{"deviceID": A}, existing]))
    dev = [s for s in steps if s.action == "add_device"]
    assert [(s.instance_id, s.payload["deviceID"]) for s in dev] == [(2, A)]


def test_device_address_dynamic_unless_peer_address():
    steps, _ = plan()
    by = {(s.instance_id, s.payload["deviceID"]): s.payload for s in steps if s.action == "add_device"}
    assert by[(2, A)]["addresses"] == ["tcp://a:22000"] and by[(2, A)]["name"] == "alpha"
    assert by[(1, B)]["addresses"] == ["dynamic"] and by[(1, B)]["compression"] == "metadata"


def test_devices_steps_before_folder_steps():
    steps, _ = plan()
    acts = [s.action for s in steps]
    assert acts == sorted(acts, key=lambda a: a != "add_device")
    assert acts.count("add_folder") == 2


def test_folder_shared_with_all_other_participants():
    p = parts() + [Participant(None, U, None, "sendreceive")]
    steps, _ = plan(p)
    f = {s.instance_id: s.payload for s in steps if s.action == "add_folder"}
    assert f[1]["devices"] == [{"deviceID": A}, {"deviceID": B}, {"deviceID": U}]
    assert f[2]["devices"] == [{"deviceID": B}, {"deviceID": A}, {"deviceID": U}]
    assert f[1]["id"] == "f-1" and f[1]["label"] == "Docs" and f[2]["type"] == "sendonly"


def test_unmanaged_participant_gets_no_steps():
    p = parts() + [Participant(None, U, None, "sendreceive")]
    steps, _ = plan(p)
    assert {s.instance_id for s in steps} == {1, 2}
    assert any(s.payload.get("deviceID") == U and s.payload.get("addresses") == ["dynamic"]
               for s in steps if s.action == "add_device")


def test_existing_folder_id_flagged_and_skipped():
    steps, warns = plan(st=states(a_folders=[{"id": "f-1", "path": "/old"}]))
    fs = {s.instance_id: s for s in steps if s.action == "add_folder"}
    assert fs[1].status == "skipped" and fs[2].status == "pending"
    assert any("alpha" in w and "f-1" in w for w in warns)


def test_paths_are_per_instance_no_shared_assumption():
    steps, _ = plan()
    f = {s.instance_id: s.payload["path"] for s in steps if s.action == "add_folder"}
    assert f == {1: "/pa", 2: "/pb"}


def test_unknown_my_id_refuses():
    st = states()
    st[1].my_id = None
    with pytest.raises(ValueError):
        plan(st=st)


class Rec:
    def __init__(self, fail_on=None):
        self.calls, self.fail_on = [], fail_on

    async def get(self, path, **p):
        if path in getattr(self, "exists", ()):
            return {}
        raise SyncthingError("404", "http", 404)

    async def post(self, path, json=None, **p):
        self.calls.append((path, json))
        if self.fail_on and self.fail_on(path, json):
            raise SyncthingError("boom", "http", 500)


def test_execute_continues_after_failure_and_marks_failed():
    steps = [Step(1, "add_device", {"deviceID": B}), Step(1, "add_folder", {"id": "x"}), Step(2, "add_folder", {"id": "x"}, status="skipped")]
    c1 = Rec(fail_on=lambda p, j: p.endswith("devices"))
    out = asyncio.run(execute(steps, {1: c1, 2: Rec()}))
    assert [s.status for s in out] == ["failed", "ok", "skipped"]
    assert "boom" in out[0].error and len(c1.calls) == 2


def test_retry_runs_only_failed_steps():
    steps = [Step(1, "add_device", {"deviceID": B}, status="ok"), Step(1, "add_folder", {"id": "x"}, status="failed", error="e")]
    c = Rec()
    out = asyncio.run(execute(steps, {1: c}))
    assert c.calls == [("/rest/config/folders", {"id": "x"})]
    assert [s.status for s in out] == ["ok", "ok"] and out[1].error is None


# ---- routes ----
class FC:
    def __init__(self, cfg, fail_folder_times=0):
        self.cfg, self.calls, self.fail = cfg, [], fail_folder_times

    async def get(self, path, **p):
        if path == "/rest/config":
            return copy.deepcopy(self.cfg)
        if path == "/rest/config/defaults/folder":
            return {"path": "~", "type": "sendreceive", "devices": []}
        if path == "/rest/config/defaults/device":
            return {"addresses": ["dynamic"], "compression": "metadata"}
        if path.startswith("/rest/config/folders/") or path.startswith("/rest/config/devices/"):
            kind, key = path.rsplit("/", 2)[-2:]
            items = self.cfg["folders" if kind == "folders" else "devices"]
            if any(x.get("id", x.get("deviceID")) == key for x in items):
                return {}
            raise SyncthingError("404", "http", 404)
        if path == "/rest/system/browse":
            return ["/srv/a/", "/srv/b/"]
        raise AssertionError(path)

    async def post(self, path, json=None, **p):
        self.calls.append((path, json))
        if path == "/rest/config/folders" and self.fail > 0:
            self.fail -= 1
            raise SyncthingError("nope", "http", 500)


class FL:
    def __init__(self, client, my_id, name):
        self.client = client
        self.state = InstanceState(online=True, my_id=my_id, config=client.cfg)

    async def stop(self):
        pass


@pytest.fixture
def env(tmp_path):
    app = create_app(Settings(db_path=str(tmp_path / "t.db")))
    with TestClient(app, follow_redirects=False) as c:
        a = app.state.store.add(Instance(None, "alpha", "http://x:1", "k", base_folder="/srv"))
        b = app.state.store.add(Instance(None, "beta", "http://y:1", "k"))
        fa = FC({"devices": [{"deviceID": A, "name": "alpha"}], "folders": []})
        fb = FC({"devices": [{"deviceID": B, "name": "beta"}], "folders": []}, fail_folder_times=1)
        app.state.listeners[a.id] = FL(fa, A, "alpha")
        app.state.listeners[b.id] = FL(fb, B, "beta")
        yield c, a.id, b.id, fa, fb, app


def form(a, b, **over):
    d = {"folder_id": "f-1", "label": "Docs", "participants": [A, B],
         f"path__{A}": "/srv/Docs", f"path__{B}": "/data/Docs", f"type__{A}": "sendreceive", f"type__{B}": "sendreceive"}
    d.update(over)
    return d


def meta(html):
    import re
    return {"plan_id": re.search(r'"plan_id": "([^"]+)"', html).group(1),
            "fingerprint": re.search(r'"fingerprint": "([^"]+)"', html).group(1)}


def test_wizard_page_lists_participants_and_prefills(env):
    c, a, b, *_ = env
    t = c.get("/wizard?label=Docs").text
    assert "alpha" in t and "beta" in t and 'value="/srv/Docs"' in t and 'value="~/Docs"' in t


def test_browse_proxies_instance(env):
    c, a, b, *_ = env
    t = c.get(f"/wizard/browse?instance_id={a}&current=/srv/").text
    assert '<option value="/srv/a/">' in t


def test_preview_apply_retry_flow(env):
    c, a, b, fa, fb, app = env
    r = c.post("/wizard/preview", data=form(a, b))
    assert r.status_code == 200 and "add_folder" in r.text and fa.calls == [] and fb.calls == []
    r = c.post("/wizard/apply", data=form(a, b, **meta(r.text)))
    assert r.status_code == 200 and "failed" in r.text and "nope" in r.text
    assert [p for p, _ in fa.calls] == ["/rest/config/devices", "/rest/config/folders"]
    assert [p for p, _ in fb.calls] == ["/rest/config/devices", "/rest/config/folders"]
    (pid, steps), = app.state.wizard_plans.items()
    assert [s.status for s in steps if s.instance_id == b and s.action == "add_folder"] == ["failed"]
    n_a = len(fa.calls)
    r = c.post(f"/wizard/retry/{pid}")
    assert r.status_code == 200 and len(fa.calls) == n_a and len(fb.calls) == 3
    assert all(s.status == "ok" for s in app.state.wizard_plans[pid])


def test_apply_skips_existing_folder_and_validates(env):
    c, a, b, fa, fb, app = env
    fa.cfg["folders"] = [{"id": "f-1"}]
    r = c.post("/wizard/preview", data=form(a, b))
    c.post("/wizard/apply", data=form(a, b, **meta(r.text)))
    assert "/rest/config/folders" not in [p for p, _ in fa.calls]
    assert c.post("/wizard/preview", data=form(a, b, folder_id="a b")).status_code == 422
    assert c.post("/wizard/preview", data=form(a, b, participants=[A])).status_code == 422
    assert c.post("/wizard/preview", data=form(a, b, participants=[U])).status_code == 422


def test_apply_fingerprint_mismatch_no_writes_and_repreview(env):
    c, a, b, fa, fb, app = env
    r = c.post("/wizard/preview", data=form(a, b))
    m = meta(r.text)
    fa.cfg["devices"].append({"deviceID": B})
    r = c.post("/wizard/apply", data=form(a, b, **m))
    assert "Configuration changed since preview" in r.text and "Apply" in r.text
    assert fa.calls == [] and fb.calls == []
    assert c.post("/wizard/apply", data=form(a, b)).status_code == 200 and fa.calls == [] and "Configuration changed" in c.post("/wizard/apply", data=form(a, b)).text


def test_execute_skips_folder_that_appeared_after_plan():
    c = Rec()
    c.exists = ["/rest/config/folders/f%2F1"]
    out = asyncio.run(execute([Step(1, "add_folder", {"id": "f/1"})], {1: c}))
    assert out[0].status == "skipped" and "already exists" in out[0].error and c.calls == []


def test_retry_add_device_now_existing_is_skipped():
    c = Rec()
    c.exists = ["/rest/config/devices/" + B]
    out = asyncio.run(execute([Step(1, "add_device", {"deviceID": B}, status="failed", error="x")], {1: c}))
    assert out[0].status == "skipped" and c.calls == []


def test_existence_check_error_marks_failed():
    class C(Rec):
        async def get(self, path, **p):
            raise SyncthingError("down", "unreachable")
    c = C()
    out = asyncio.run(execute([Step(1, "add_folder", {"id": "x"})], {1: c}))
    assert out[0].status == "failed" and c.calls == []


def test_plan_dedupes_participants_and_caps_store(env):
    steps, _ = plan(parts() + parts())
    assert len([s for s in steps if s.action == "add_folder"]) == 2
    c, a, b, fa, fb, app = env
    for _ in range(55):
        c.post("/wizard/preview", data=form(a, b))
    assert len(app.state.wizard_plans) == 50


def test_preview_rejects_slash_in_folder_id(env):
    c, a, b, *_ = env
    assert c.post("/wizard/preview", data=form(a, b, folder_id="a/b")).status_code == 422


def test_apply_ignores_client_supplied_plan_id(env):
    c, a, b, fa, fb, app = env
    r = c.post("/wizard/preview", data=form(a, b))
    c.post("/wizard/apply", data=form(a, b, **meta(r.text)) | {"plan_id": "../evil"})
    assert "../evil" not in app.state.wizard_plans
