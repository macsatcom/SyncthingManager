import httpx
import pytest
import respx

from app.db import Instance
from app.st_client import SyncthingClient, SyncthingError

BASE = "http://127.0.0.1:8384"


def make():
    return SyncthingClient(Instance(id=1, name="a", base_url=BASE, api_key="KEY"))


@respx.mock
async def test_sends_api_key_and_host_header():
    route = respx.get(f"{BASE}/rest/system/status").respond(json={"ok": 1})
    c = make()
    assert await c.get("/rest/system/status") == {"ok": 1}
    req = route.calls[0].request
    assert req.headers["X-API-Key"] == "KEY"
    assert req.headers["Host"] == "localhost"
    await c.aclose()


@respx.mock
async def test_403_hostcheck_maps_kind():
    respx.get(f"{BASE}/rest/x").respond(403, text="Host check error")
    c = make()
    with pytest.raises(SyncthingError) as e:
        await c.get("/rest/x")
    assert e.value.kind == "hostcheck" and e.value.status == 403
    await c.aclose()


@respx.mock
async def test_403_other_is_auth():
    respx.get(f"{BASE}/rest/x").respond(403, text="CSRF Error")
    c = make()
    with pytest.raises(SyncthingError) as e:
        await c.get("/rest/x")
    assert e.value.kind == "auth"
    await c.aclose()


@respx.mock
async def test_connect_error_is_unreachable():
    respx.get(f"{BASE}/rest/x").mock(side_effect=httpx.ConnectError("boom"))
    c = make()
    with pytest.raises(SyncthingError) as e:
        await c.get("/rest/x")
    assert e.value.kind == "unreachable" and e.value.status is None
    await c.aclose()


@respx.mock
async def test_events_passes_since_and_timeout():
    route = respx.get(f"{BASE}/rest/events").respond(json=[{"id": 5}])
    c = make()
    assert await c.events(4, timeout=30) == [{"id": 5}]
    p = route.calls[0].request.url.params
    assert p["since"] == "4" and p["timeout"] == "30"
    await c.aclose()


@respx.mock
async def test_empty_body_returns_none_and_500_is_http():
    respx.post(f"{BASE}/rest/a").respond(200, content=b"")
    respx.get(f"{BASE}/rest/b").respond(500, text="err")
    c = make()
    assert await c.post("/rest/a", json={}) is None
    with pytest.raises(SyncthingError) as e:
        await c.get("/rest/b")
    assert e.value.kind == "http" and e.value.status == 500
    await c.aclose()
