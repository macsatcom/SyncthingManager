import base64
import json
import ssl

import pytest
from fastapi.testclient import TestClient

import app.notify.channels as channels
from app.main import create_app
from app.notify.channels import KafkaChannel, kafka_parse, kafka_url, make_channel, mask_url
from app.notify.channels_def import ChannelDef
from app.settings import Settings
from tests.test_notify_channels import n

PW = "k4fka-s3cret"
URL = ("kafka://svc:k4fka-s3cret@b1.example.com:9093,b2.example.com:9093/sm.notifications"
       "?security=sasl_ssl&mechanism=SCRAM-SHA-512")
CA = "-----BEGIN CERTIFICATE-----\nMIIBfake\n-----END CERTIFICATE-----\n"


class FakeProducer:
    made = []
    start_error = None
    send_error = None

    def __init__(self, **kw):
        self.kw, self.sent, self.stopped = kw, [], False
        FakeProducer.made.append(self)

    async def start(self):
        if FakeProducer.start_error:
            raise FakeProducer.start_error

    async def send_and_wait(self, topic, value=None, key=None):
        if FakeProducer.send_error:
            raise FakeProducer.send_error
        self.sent.append((topic, value, key))

    async def stop(self):
        self.stopped = True


class AuthErr(Exception):
    pass


@pytest.fixture(autouse=True)
def fake(monkeypatch):
    FakeProducer.made, FakeProducer.start_error, FakeProducer.send_error = [], None, None
    monkeypatch.setattr(channels, "AIOKafkaProducer", FakeProducer)
    monkeypatch.setattr(channels, "_kafka_ssl_context", lambda ca: ("ctx", ca))


def test_url_build_parse_mask():
    u = kafka_url(["b1.example.com:9093", "b2.example.com:9093"], "sm.notifications", "sasl_ssl",
                  "SCRAM-SHA-512", "svc", PW, "")
    assert u == URL
    assert kafka_url(["k:9092"], "t", "plaintext", "", "", "", "") == "kafka://k:9092/t?security=plaintext"
    with_ca = kafka_url(["k:9093"], "t", "ssl", "", "", "", CA)
    assert kafka_parse(with_ca)["ca"] == CA
    assert kafka_url(["k:9092"], "t", "sasl_plaintext", "PLAIN", "u@x", "p/w:", "").startswith(
        "kafka://u%40x:p%2Fw%3A@k:9092/t?")
    assert kafka_parse(URL) == {"servers": "b1.example.com:9093, b2.example.com:9093", "topic": "sm.notifications",
                                "security": "sasl_ssl", "mechanism": "SCRAM-SHA-512", "user": "svc", "ca": ""}
    m = mask_url(URL)
    assert PW not in m and "svc" not in m
    assert m == "kafka://b1.example.com:9093,b2.example.com:9093/sm.notifications (sasl_ssl)"
    assert base64.urlsafe_b64encode(CA.encode()).decode() not in mask_url(with_ca)


async def test_send_sasl_ssl_keyed_json():
    await KafkaChannel("k", URL).send(n())
    p = FakeProducer.made[0]
    assert p.kw["bootstrap_servers"] == ["b1.example.com:9093", "b2.example.com:9093"]
    assert p.kw["security_protocol"] == "SASL_SSL" and p.kw["sasl_mechanism"] == "SCRAM-SHA-512"
    assert p.kw["sasl_plain_username"] == "svc" and p.kw["sasl_plain_password"] == PW
    assert p.kw["ssl_context"] == ("ctx", "")
    topic, value, key = p.sent[0]
    assert topic == "sm.notifications" and key == b"k" and json.loads(value)["title"] == "Audio: err"
    assert p.stopped


async def test_plaintext_has_no_auth_or_tls():
    await KafkaChannel("k", "kafka://k:9092/t?security=plaintext").send(n())
    kw = FakeProducer.made[0].kw
    assert kw["security_protocol"] == "PLAINTEXT"
    assert "sasl_mechanism" not in kw and "ssl_context" not in kw


async def test_ssl_with_custom_ca():
    await KafkaChannel("k", kafka_url(["k:9093"], "t", "ssl", "", "", "", CA)).send(n())
    kw = FakeProducer.made[0].kw
    assert kw["security_protocol"] == "SSL" and kw["ssl_context"] == ("ctx", CA)


async def test_failures_never_leak_password():
    FakeProducer.start_error = AuthErr(f"SASL auth failed for svc/{PW}")
    with pytest.raises(RuntimeError) as e:
        await KafkaChannel("k", URL).send(n())
    assert PW not in str(e.value) and "AuthErr" in str(e.value)
    ok, msg = await KafkaChannel("k", URL).test()
    assert ok is False and PW not in msg and msg == "Could not connect or authenticate (AuthErr)"
    assert all(p.stopped for p in FakeProducer.made)
    FakeProducer.start_error = None
    FakeProducer.send_error = AuthErr("topic authorization failed")
    ok, msg = await KafkaChannel("k", URL).test()
    assert ok is False and msg == "Could not publish to sm.notifications (AuthErr)"


async def test_test_publishes_test_message():
    ok, msg = await KafkaChannel("k", URL).test()
    assert ok and msg == "Published to sm.notifications"
    topic, value, key = FakeProducer.made[0].sent[0]
    assert json.loads(value)["type"] == "test" and key == b"test"


def test_make_channel():
    assert isinstance(make_channel(ChannelDef(1, "k", "kafka", URL)), KafkaChannel)


def test_real_ssl_context_loads_custom_ca_or_rejects_garbage(monkeypatch):
    monkeypatch.undo()
    assert isinstance(channels._kafka_ssl_context(""), ssl.SSLContext)
    with pytest.raises(ssl.SSLError):
        channels._kafka_ssl_context(CA)


@pytest.fixture
def env(tmp_path):
    app = create_app(Settings(db_path=str(tmp_path / "t.db")))
    with TestClient(app, follow_redirects=False) as c:
        yield app, c


FORM = {"name": "Kafka", "servers": "b1.example.com:9093, b2.example.com:9093", "topic": "sm.notifications",
        "security": "sasl_ssl", "mechanism": "SCRAM-SHA-512", "user": "svc", "password": PW, "ca": ""}


def test_route_create_edit_validation(env):
    app, c = env
    assert "Kafka" in c.get("/notifications/channels").text
    assert "Bootstrap servers" in c.get("/notifications/channels/new?kind=kafka").text
    r = c.post("/notifications/channels/new?kind=kafka", data=FORM)
    assert r.status_code == 303
    ch = app.state.notify.list_channels()[0]
    assert ch.kind == "kafka" and ch.url == URL
    page = c.get("/notifications/channels").text
    assert PW not in page and "b1.example.com:9093" in page
    e = c.get(f"/notifications/channels/{ch.id}/edit").text
    assert PW not in e and "sm.notifications" in e and "svc" in e
    r = c.post(f"/notifications/channels/{ch.id}/edit", data={**FORM, "password": "", "topic": "other"})
    assert r.status_code == 303
    assert app.state.notify.get_channel(ch.id).url == URL.replace("/sm.notifications?", "/other?")
    r = c.post(f"/notifications/channels/{ch.id}/edit", data={**FORM, "security": "plaintext", "password": ""})
    assert app.state.notify.get_channel(ch.id).url == "kafka://b1.example.com:9093,b2.example.com:9093/sm.notifications?security=plaintext"
    for bad in ({"servers": ""}, {"servers": "nohost"}, {"servers": "h:0"}, {"servers": "a b:9092"},
                {"topic": ""}, {"topic": "bad topic"}, {"topic": "x" * 250}, {"security": "nope"},
                {"mechanism": "GSSAPI"}, {"user": ""}, {"ca": "not a cert"}):
        r = c.post("/notifications/channels/new?kind=kafka", data={**FORM, **bad})
        assert r.status_code == 422, bad
        assert PW not in r.text


def test_route_keeps_password_and_ca_when_blank(env):
    app, c = env
    url = kafka_url(["k:9093"], "t", "sasl_ssl", "PLAIN", "svc", PW, CA)
    ch = app.state.notify.add_channel(ChannelDef(None, "K", "kafka", url))
    e = c.get(f"/notifications/channels/{ch.id}/edit").text
    assert "MIIBfake" not in e and "custom CA certificate is set" in e
    r = c.post(f"/notifications/channels/{ch.id}/edit", data={**FORM, "servers": "k:9093", "topic": "t",
                                                              "mechanism": "PLAIN", "password": "", "ca": ""})
    assert r.status_code == 303 and app.state.notify.get_channel(ch.id).url == url
    r = c.post(f"/notifications/channels/{ch.id}/edit", data={**FORM, "servers": "k:9093", "topic": "t",
                                                              "mechanism": "PLAIN", "password": "", "ca": "",
                                                              "clear_ca": "on"})
    assert kafka_parse(app.state.notify.get_channel(ch.id).url)["ca"] == ""


def test_route_test_button(env):
    app, c = env
    ch = app.state.notify.add_channel(ChannelDef(None, "K", "kafka", URL))
    t = c.post(f"/notifications/channels/{ch.id}/test").text
    assert "Published to sm.notifications" in t and PW not in t
