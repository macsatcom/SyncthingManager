import json

import pytest
from fastapi.testclient import TestClient

import app.notify.channels as channels
from app.main import create_app
from app.notify.channels import MqttChannel, make_channel, mask_url, mqtt_parse, mqtt_payload, mqtt_url
from app.notify.channels_def import ChannelDef
from app.settings import Settings
from tests.test_notify_channels import n

PW = "br0ker-s3cret"
URL = "mqtt://homeuser:br0ker-s3cret@broker.lan:1883/sm/notifications?qos=1"


class RC:
    def __init__(self, failure=False, text="Success"):
        self.is_failure, self.text = failure, text

    def __str__(self):
        return self.text


class Info:
    def __init__(self, ok):
        self.ok = ok

    def wait_for_publish(self, timeout=None):
        pass

    def is_published(self):
        return self.ok


class FakeClient:
    made = []
    rc = RC()
    connect_error = None
    published = True

    def __init__(self, api, client_id=None):
        self.client_id, self.creds, self.tls, self.pubs, self.closed = client_id, None, False, [], False
        self.on_connect = None
        FakeClient.made.append(self)

    def username_pw_set(self, u, p):
        self.creds = (u, p)

    def tls_set(self):
        self.tls = True

    def connect(self, host, port, keepalive=60):
        if FakeClient.connect_error:
            raise FakeClient.connect_error
        self.addr = (host, port)

    def loop_start(self):
        self.on_connect(self, None, None, FakeClient.rc, None)

    def publish(self, topic, payload, qos=0, retain=False):
        self.pubs.append((topic, payload, qos, retain))
        return Info(FakeClient.published)

    def disconnect(self):
        self.closed = True

    def loop_stop(self):
        pass


@pytest.fixture(autouse=True)
def fake(monkeypatch):
    FakeClient.made, FakeClient.rc, FakeClient.connect_error, FakeClient.published = [], RC(), None, True
    monkeypatch.setattr(channels.mqtt, "Client", FakeClient)


def test_url_build_parse_mask():
    assert mqtt_url("broker.lan", 1883, False, "homeuser", PW, "sm/notifications", 1) == URL
    assert mqtt_url("b", 8883, True, "", "", "t", 0) == "mqtts://b:8883/t?qos=0"
    assert mqtt_url("b", 1883, False, "u@x", "p/w:", "a/b", 0) == "mqtt://u%40x:p%2Fw%3A@b:1883/a/b?qos=0"
    assert mqtt_parse(URL) == {"host": "broker.lan", "port": "1883", "tls": False, "user": "homeuser",
                               "topic": "sm/notifications", "qos": "1"}
    assert mqtt_parse("mqtts://b:8883/t?qos=0")["tls"] is True
    m = mask_url(URL)
    assert PW not in m and "homeuser" not in m and m == "mqtt://broker.lan:1883/sm/notifications"


def test_payload_is_json_ready():
    p = mqtt_payload(n())
    assert p["type"] == "folder_error" and p["severity"] == "error" and p["instance"] == "Bongo"
    assert p["title"] == "Audio: err" and p["text"] == "no space" and p["folder"] is None
    assert p["resolved"] is False and p["reminder"] is False and p["duration_s"] is None
    assert p["time"].startswith("1970-01-01T")
    m = n(resolved=True)
    m.duration_s = 120
    assert mqtt_payload(m)["duration_s"] == 120 and mqtt_payload(m)["resolved"] is True


async def test_send_publishes_json():
    await MqttChannel("m", URL).send(n())
    c = FakeClient.made[0]
    assert c.addr == ("broker.lan", 1883) and c.creds == ("homeuser", PW) and not c.tls
    topic, payload, qos, retain = c.pubs[0]
    assert topic == "sm/notifications" and qos == 1 and retain is False
    assert json.loads(payload)["title"] == "Audio: err"
    assert c.closed


async def test_tls_and_anonymous():
    await MqttChannel("m", "mqtts://b:8883/t?qos=0").send(n())
    c = FakeClient.made[0]
    assert c.tls and c.creds is None and c.pubs[0][2] == 0


async def test_auth_failure_raises_without_password():
    FakeClient.rc = RC(True, "Not authorized")
    with pytest.raises(RuntimeError) as e:
        await MqttChannel("m", URL).send(n())
    assert PW not in str(e.value) and "Not authorized" in str(e.value)
    ok, msg = await MqttChannel("m", URL).test()
    assert ok is False and msg == "Broker refused connection: Not authorized" and PW not in msg


async def test_unreachable_and_unpublished():
    FakeClient.connect_error = ConnectionRefusedError(f"refused {PW}")
    ok, msg = await MqttChannel("m", URL).test()
    assert ok is False and msg == "Broker unreachable (ConnectionRefusedError)" and PW not in msg
    FakeClient.connect_error = None
    FakeClient.published = False
    with pytest.raises(RuntimeError):
        await MqttChannel("m", URL).send(n())


async def test_test_publishes_test_message():
    ok, msg = await MqttChannel("m", URL).test()
    assert ok and msg == "Published to sm/notifications"
    assert json.loads(FakeClient.made[0].pubs[0][1])["type"] == "test"


def test_make_channel():
    assert isinstance(make_channel(ChannelDef(1, "m", "mqtt", URL)), MqttChannel)


@pytest.fixture
def env(tmp_path):
    app = create_app(Settings(db_path=str(tmp_path / "t.db")))
    with TestClient(app, follow_redirects=False) as c:
        yield app, c


FORM = {"name": "Broker", "host": "broker.lan", "port": "1883", "user": "homeuser", "password": PW,
        "topic": "sm/notifications", "qos": "1"}


def test_route_create_edit_validation(env):
    app, c = env
    assert "MQTT" in c.get("/notifications/channels").text
    assert "Topic" in c.get("/notifications/channels/new?kind=mqtt").text
    r = c.post("/notifications/channels/new?kind=mqtt", data=FORM)
    assert r.status_code == 303
    ch = app.state.notify.list_channels()[0]
    assert ch.kind == "mqtt" and ch.url == URL
    page = c.get("/notifications/channels").text
    assert PW not in page and "broker.lan:1883" in page
    e = c.get(f"/notifications/channels/{ch.id}/edit").text
    assert PW not in e and "sm/notifications" in e and "homeuser" in e
    r = c.post(f"/notifications/channels/{ch.id}/edit", data={**FORM, "password": "", "topic": "x/y", "tls": "on",
                                                              "port": "8883"})
    assert r.status_code == 303
    assert app.state.notify.get_channel(ch.id).url == mqtt_url("broker.lan", 8883, True, "homeuser", PW, "x/y", 1)
    r = c.post(f"/notifications/channels/{ch.id}/edit", data={**FORM, "password": "", "user": ""})
    assert app.state.notify.get_channel(ch.id).url == mqtt_url("broker.lan", 1883, False, "", "", "sm/notifications", 1)
    for bad in ({"host": ""}, {"host": "a b"}, {"port": "0"}, {"port": "x"}, {"topic": ""}, {"topic": "a/#"},
                {"topic": "a/+/b"}, {"qos": "2"}):
        r = c.post(f"/notifications/channels/{ch.id}/edit", data={**FORM, **bad})
        assert r.status_code == 422, bad
        assert PW not in r.text


def test_route_test_button(env):
    app, c = env
    ch = app.state.notify.add_channel(ChannelDef(None, "B", "mqtt", URL))
    t = c.post(f"/notifications/channels/{ch.id}/test").text
    assert "Published to sm/notifications" in t and PW not in t
