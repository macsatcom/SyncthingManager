import asyncio

import httpx
import pytest
import respx
from fastapi.testclient import TestClient

from app.main import create_app
from app.notify.channels import SmsGatewayChannel, mask_url, sms_parse, sms_url
from app.notify.channels_def import ChannelDef
from app.settings import Settings
from tests.test_notify_channels import n

KEY = "s3cretkey-123456"
URL = "smsgw://s3cretkey-123456@gw:8007/+4511111111/+4522222222"
SEND = "http://gw:8007/sms/send"


def test_sms_url_build_parse_mask():
    assert URL == f"smsgw://{KEY}@gw:8007/+4511111111/+4522222222"
    assert sms_url("https://gw:8007", KEY, ["+4511111111"]).startswith("smsgws://")
    assert sms_parse(URL) == {"api": "http://gw:8007", "to": "+4511111111\n+4522222222"}
    assert sms_parse(URL.replace("smsgw://", "smsgws://"))["api"] == "https://gw:8007"
    m = mask_url(URL)
    assert KEY not in m and "gw:8007" in m and m.startswith("smsgw://")


@respx.mock
async def test_send_two_recipients():
    r = respx.post(SEND).mock(return_value=httpx.Response(202, json={"ok": True}))
    await SmsGatewayChannel("S", URL).send(n())
    assert r.call_count == 2
    import json
    msgs = [json.loads(c.request.content) for c in r.calls]
    assert [m["to"] for m in msgs] == ["+4511111111", "+4522222222"]
    assert all(m["message"] == "[SM] Audio: err\nBongo · no space" for m in msgs)
    assert all(c.request.headers["X-API-Key"] == KEY for c in r.calls)


@respx.mock
async def test_send_prefixes():
    r = respx.post(SEND).mock(return_value=httpx.Response(202, json={"ok": True}))
    await SmsGatewayChannel("S", URL).send(n(resolved=True))
    import json
    assert json.loads(r.calls[0].request.content)["message"].startswith("✅ [SM] Audio: err\n")


@respx.mock
async def test_one_recipient_fails_raises_without_key():
    def h(req):
        if b"+4522222222" in req.content:
            return httpx.Response(500, json={"ok": False})
        return httpx.Response(202, json={"ok": True})
    respx.post(SEND).mock(side_effect=h)
    with pytest.raises(RuntimeError) as e:
        await SmsGatewayChannel("S", URL).send(n())
    assert KEY not in str(e.value) and "gw:8007" not in str(e.value)


@respx.mock
async def test_ok_false_and_connect_error_raise():
    respx.post(SEND).mock(return_value=httpx.Response(200, json={"ok": False}))
    with pytest.raises(RuntimeError):
        await SmsGatewayChannel("S", URL).send(n())
    respx.post(SEND).mock(side_effect=httpx.ConnectError("boom " + KEY))
    with pytest.raises(RuntimeError) as e:
        await SmsGatewayChannel("S", URL).send(n())
    assert KEY not in str(e.value)


@respx.mock
async def test_timeout():
    respx.post(SEND).mock(side_effect=httpx.ReadTimeout("t"))
    with pytest.raises(RuntimeError):
        await SmsGatewayChannel("S", URL, timeout=0.1).send(n())


@respx.mock
async def test_test_summary_and_results():
    respx.get("http://gw:8007/status").mock(return_value=httpx.Response(200, json={
        "signal_dbm": -77, "network_registration_text": "Registered, home network"}))
    def h(req):
        return httpx.Response(500) if b"+4522222222" in req.content else httpx.Response(202, json={"ok": True})
    respx.post(SEND).mock(side_effect=h)
    ok, msg = await SmsGatewayChannel("S", URL).test()
    assert not ok
    assert "Registered, home network, −77 dBm" in msg
    assert "+4511111111: sent" in msg and "+4522222222: failed" in msg and KEY not in msg


@respx.mock
async def test_test_all_ok_and_never_raises():
    respx.get("http://gw:8007/status").mock(return_value=httpx.Response(200, json={
        "signal_dbm": -77, "network_registration_text": "Registered, home network"}))
    respx.post(SEND).mock(return_value=httpx.Response(202, json={"ok": True}))
    assert (await SmsGatewayChannel("S", URL).test())[0] is True
    respx.get("http://gw:8007/status").mock(side_effect=httpx.ConnectError("x"))
    ok, msg = await SmsGatewayChannel("S", URL).test()
    assert not ok and KEY not in msg


@pytest.fixture
def env(tmp_path):
    app = create_app(Settings(db_path=str(tmp_path / "t.db")))
    with TestClient(app, follow_redirects=False) as c:
        yield app, c


FORM = {"name": "Phone", "api": "http://gw:8007", "key": KEY, "to": "+4511111111\n+4522222222"}


def test_route_create_edit_validation(env):
    app, c = env
    assert "SMS gateway" in c.get("/notifications/channels/new?kind=sms_gateway").text
    r = c.post("/notifications/channels/new?kind=sms_gateway", data=FORM)
    assert r.status_code == 303
    ch = app.state.notify.list_channels()[0]
    assert ch.kind == "sms_gateway" and ch.url == URL
    page = c.get("/notifications/channels").text
    assert "SMS gateway" in page and KEY not in page and "gw:8007" in page
    e = c.get(f"/notifications/channels/{ch.id}/edit").text
    assert KEY not in e and "+4522222222" in e and "http://gw:8007" in e
    r = c.post(f"/notifications/channels/{ch.id}/edit", data={**FORM, "key": "", "to": "+4533333333"})
    assert r.status_code == 303
    assert app.state.notify.get_channel(ch.id).url == sms_url("http://gw:8007", KEY, ["+4533333333"])
    for bad in ({"api": "ftp://x"}, {"api": "http://gw/path"}, {"to": "12345"}, {"to": ""}):
        r = c.post(f"/notifications/channels/{ch.id}/edit", data={**FORM, **bad})
        assert r.status_code == 422 and KEY not in r.text
    r = c.post("/notifications/channels/new?kind=sms_gateway", data={**FORM, "key": ""})
    assert r.status_code == 422 and KEY not in r.text


@respx.mock
def test_route_test_button(env):
    app, c = env
    ch = app.state.notify.add_channel(ChannelDef(None, "P", "sms_gateway", URL))
    respx.get("http://gw:8007/status").mock(return_value=httpx.Response(200, json={
        "signal_dbm": -77, "network_registration_text": "Registered, home network"}))
    respx.post(SEND).mock(return_value=httpx.Response(202, json={"ok": True}))
    t = c.post(f"/notifications/channels/{ch.id}/test").text
    assert "−77 dBm" in t and KEY not in t


@respx.mock
async def test_runner_dispatches_to_sms(tmp_path):
    from tests.test_notify_runtime import failing, make
    app, ns, r = make(tmp_path)
    ch = ns.add_channel(ChannelDef(None, "P", "sms_gateway", URL))
    st = ns.load_settings()
    st.enabled["folder_failed_items"] = {"ui", f"ch:{ch.id}"}
    ns.save_settings(st)
    route = respx.post(SEND).mock(return_value=httpx.Response(202, json={"ok": True}))
    app.state.listeners[1].state = type(failing())(first_sync_done=True, online=True, config={"folders": []})
    await r.tick()
    app.state.listeners[1].state = failing()
    await r.tick()
    assert route.call_count == 2
    assert ns.list_notifications()[0].channels == [f"ch:{ch.id}", "ui"]


@respx.mock
async def test_sends_are_sequential():
    active, peak, order = 0, 0, []

    async def h(req):
        nonlocal active, peak
        active += 1
        peak = max(peak, active)
        order.append(req.content)
        await asyncio.sleep(0.05)
        active -= 1
        return httpx.Response(202, json={"ok": True})
    respx.post(SEND).mock(side_effect=h)
    await SmsGatewayChannel("S", URL).send(n())
    assert peak == 1 and b"+4511111111" in order[0] and b"+4522222222" in order[1]


@respx.mock
async def test_status_errors_report_code():
    respx.get("http://gw:8007/status").mock(return_value=httpx.Response(401))
    ok, msg = await SmsGatewayChannel("S", URL).test()
    assert not ok and "401" in msg and KEY not in msg
    respx.get("http://gw:8007/status").mock(side_effect=httpx.ConnectError(KEY))
    ok, msg = await SmsGatewayChannel("S", URL).test()
    assert not ok and "unreachable" in msg and KEY not in msg


@respx.mock
async def test_post_failure_logged_without_key(caplog):
    respx.post(SEND).mock(return_value=httpx.Response(503))
    with pytest.raises(RuntimeError):
        await SmsGatewayChannel("S", URL).send(n())
    assert "503" in caplog.text and KEY not in caplog.text


@respx.mock
async def test_special_char_key_roundtrip():
    k = "a@b:c/d?e#f"
    u = sms_url("http://gw:8007", k, ["+4511111111"])
    assert sms_parse(u) == {"api": "http://gw:8007", "to": "+4511111111"}
    r = respx.post(SEND).mock(return_value=httpx.Response(202, json={"ok": True}))
    await SmsGatewayChannel("S", u).send(n())
    assert r.calls[0].request.headers["X-API-Key"] == k


def test_route_rejects_userinfo_and_bad_port(env):
    _, c = env
    for api in ("http://u:p@gw:8007", "http://u@gw:8007", "http://gw:99999", "http://gw:abc"):
        r = c.post("/notifications/channels/new?kind=sms_gateway", data={**FORM, "api": api})
        assert r.status_code == 422, api
