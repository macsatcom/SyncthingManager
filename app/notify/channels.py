import asyncio
import base64
import json
import logging
import re
import ssl
import threading
import uuid
from datetime import datetime
from dataclasses import replace
from typing import Protocol
from urllib.parse import parse_qs, quote, unquote, urlencode, urlsplit

import apprise
import httpx
import paho.mqtt.client as mqtt
from aiokafka import AIOKafkaProducer

from app.notify.channels_def import ChannelDef  # noqa: F401
from app.notify.engine import Notification, format_duration
from app.notify.store import NotifyStore

log = logging.getLogger(__name__)


class Channel(Protocol):
    name: str

    async def send(self, n: Notification) -> None: ...


class UIChannel:
    name = "ui"

    def __init__(self, store: NotifyStore):
        self.store = store

    async def send(self, n: Notification) -> None:
        self.store.add_notification(n)


def telegram_url(token: str, chat_id: str) -> str:
    return f"tgram://{token}/{chat_id}"


def signal_url(api: str, from_no: str, to: list[str]) -> str:
    u = urlsplit(api if "//" in api else f"http://{api}")
    scheme = "signals" if u.scheme == "https" else "signal"
    path = "/".join(quote(x.strip(), safe="+") for x in [from_no, *to])
    return f"{scheme}://{u.netloc}/{path}"


def sms_url(api: str, key: str, to: list[str]) -> str:
    u = urlsplit(api if "//" in api else f"http://{api}")
    scheme = "smsgws" if u.scheme == "https" else "smsgw"
    path = "/".join(quote(x.strip(), safe="+") for x in to)
    return f"{scheme}://{quote(key, safe='')}@{u.netloc}/{path}"


def sms_parse(url: str) -> dict:
    u = urlsplit(url)
    host = u.netloc.rsplit("@", 1)[-1]
    to = [unquote(x) for x in u.path.split("/") if x]
    return {"api": f"{'https' if u.scheme == 'smsgws' else 'http'}://{host}", "to": "\n".join(to)}


def mqtt_url(host: str, port: int, tls: bool, user: str, password: str, topic: str, qos: int) -> str:
    auth = ""
    if user:
        auth = quote(user, safe="") + (f":{quote(password, safe='')}" if password else "") + "@"
    return f"{'mqtts' if tls else 'mqtt'}://{auth}{host}:{port}/{topic}?qos={qos}"


def mqtt_parse(url: str) -> dict:
    u = urlsplit(url)
    return {"host": u.hostname or "", "port": str(u.port or ""), "tls": u.scheme == "mqtts",
            "user": unquote(u.username or ""), "topic": unquote(u.path.lstrip("/")),
            "qos": parse_qs(u.query).get("qos", ["0"])[0]}


KAFKA_SECURITY = ("plaintext", "ssl", "sasl_plaintext", "sasl_ssl")
KAFKA_MECHANISMS = ("PLAIN", "SCRAM-SHA-256", "SCRAM-SHA-512")


def kafka_url(servers: list[str], topic: str, security: str, mechanism: str, user: str, password: str,
              ca: str) -> str:
    sasl = security.startswith("sasl")
    auth = f"{quote(user, safe='')}:{quote(password, safe='')}@" if sasl else ""
    q = {"security": security}
    if sasl:
        q["mechanism"] = mechanism
    if ca and security.endswith("ssl"):
        q["ca"] = base64.urlsafe_b64encode(ca.encode()).decode()
    return f"kafka://{auth}{','.join(servers)}/{quote(topic, safe='')}?{urlencode(q)}"


def _kafka_split(url: str) -> dict:
    rest = url.split("://", 1)[1]
    netloc, _, tail = rest.partition("/")
    path, _, query = tail.partition("?")
    userinfo, _, hosts = netloc.rpartition("@")
    user, _, password = userinfo.partition(":")
    q = {k: v[0] for k, v in parse_qs(query).items()}
    ca = base64.urlsafe_b64decode(q["ca"]).decode() if q.get("ca") else ""
    return {"servers": hosts.split(","), "topic": unquote(path), "security": q.get("security", "plaintext"),
            "mechanism": q.get("mechanism", ""), "user": unquote(user), "password": unquote(password), "ca": ca}


def kafka_parse(url: str) -> dict:
    d = _kafka_split(url)
    return {"servers": ", ".join(d["servers"]), "topic": d["topic"], "security": d["security"],
            "mechanism": d["mechanism"], "user": d["user"], "ca": d["ca"]}


def mask_url(url: str) -> str:
    """Keep scheme and a short hint; hide token/number/credential parts."""
    m = re.match(r"^([A-Za-z][A-Za-z0-9+.-]*)://(.*)$", url)
    if not m:
        return "***"
    scheme, rest = m.groups()
    if scheme == "kafka":
        d = _kafka_split(url)
        return f"kafka://{','.join(d['servers'])}/{d['topic']} ({d['security']})"
    if scheme in ("mqtt", "mqtts"):
        u = urlsplit(url)
        return f"{scheme}://{u.hostname}:{u.port}{u.path}"
    if scheme in ("signal", "signals", "smsgw", "smsgws"):
        host, _, tail = rest.partition("/")
        host = host.rsplit("@", 1)[-1]
        parts = [_hide(p) for p in tail.split("/") if p]
        return f"{scheme}://{host}/" + "/".join(parts)
    parts = rest.split("/")
    return f"{scheme}://" + "/".join(_hide(p) for p in parts if p)


def _hide(p: str) -> str:
    return "***" + p[-3:] if len(p) > 6 else "***"


_TYPES = {"error": "FAILURE", "warning": "WARNING", "info": "INFO"}


class AppriseChannel:
    def __init__(self, name: str, url: str, timeout: float = 15):
        self.name, self.url, self.timeout = name, url, timeout

    def _notify(self, title: str, body: str, ntype) -> bool:
        a = apprise.Apprise()
        if not a.add(self.url):
            raise ValueError("Invalid Apprise URL")
        return a.notify(title=title, body=body, notify_type=ntype)

    async def _run(self, title: str, body: str, ntype) -> bool:
        return await asyncio.wait_for(
            asyncio.to_thread(self._notify, title, body, ntype), self.timeout)

    async def send(self, n: Notification) -> None:
        if n.resolved:
            title, ntype = f"✅ [SM] {n.title}", apprise.NotifyType.SUCCESS
        else:
            ntype = getattr(apprise.NotifyType, _TYPES.get(n.severity, "INFO"))
            title = f"{'⏰ ' if n.reminder else ''}[SM] {n.title}"
        body = " · ".join(p for p in (n.instance_name, n.text, _lasted(n)) if p)
        if not await self._run(title, body, ntype):
            raise RuntimeError(f"Apprise delivery failed for {self.name}")

    async def test(self) -> tuple[bool, str]:
        try:
            if await self._run("[SM] Test", "Test from SyncthingManager", apprise.NotifyType.INFO):
                return True, "Sent"
            return False, "Delivery failed"
        except ValueError:
            return False, "Invalid Apprise URL"
        except asyncio.TimeoutError:
            return False, "Timed out"
        except Exception as e:
            return False, f"Error: {type(e).__name__}"


def _lasted(n: Notification) -> str:
    return f"lasted {format_duration(n.duration_s)}" if n.resolved and n.duration_s is not None else ""


class SmsGatewayChannel:
    def __init__(self, name: str, url: str, timeout: float = 15):
        self.name, self.url, self.timeout = name, url, timeout
        u = urlsplit(url)
        self._base = f"{'https' if u.scheme == 'smsgws' else 'http'}://{u.netloc.rsplit('@', 1)[-1]}"
        self._key = unquote(u.netloc.rpartition("@")[0])
        self._to = [unquote(x) for x in u.path.split("/") if x]

    async def _post(self, client: httpx.AsyncClient, to: str, message: str) -> bool:
        try:
            r = await client.post(f"{self._base}/sms/send", json={"to": to, "message": message},
                                  headers={"X-API-Key": self._key})
            if r.is_success and r.json().get("ok") is True:
                return True
            log.error("sms gateway %s: send to %s failed (HTTP %s)", self.name, to, r.status_code)
        except Exception as e:
            log.error("sms gateway %s: send to %s failed (%s)", self.name, to, type(e).__name__)
        return False

    async def _send_all(self, message: str) -> list[bool]:
        async with httpx.AsyncClient(timeout=self.timeout) as client:
            return [await self._post(client, t, message) for t in self._to]

    async def send(self, n: Notification) -> None:
        if n.resolved:
            title = f"✅ [SM] {n.title}"
        else:
            title = f"{'⏰ ' if n.reminder else ''}[SM] {n.title}"
        body = " · ".join(p for p in (n.instance_name, n.text, _lasted(n)) if p)
        res = await self._send_all(f"{title}\n{body}")
        if not all(res):
            raise RuntimeError(f"SMS delivery failed for {self.name} ({res.count(False)}/{len(res)} recipients)")

    async def test(self) -> tuple[bool, str]:
        try:
            try:
                async with httpx.AsyncClient(timeout=self.timeout) as client:
                    r = await client.get(f"{self._base}/status", headers={"X-API-Key": self._key})
                    r.raise_for_status()
                    d = r.json()
                dbm = d.get("signal_dbm")
                status = str(d.get("network_registration_text") or "Unknown")
                if dbm is not None:
                    status += f", {str(dbm).replace('-', '−')} dBm"
            except httpx.HTTPStatusError as e:
                return False, f"Gateway returned {e.response.status_code}"
            except Exception:
                return False, "Gateway unreachable or bad status response"
            res = await self._send_all("Test from SyncthingManager")
            parts = [f"{t}: {'sent' if ok else 'failed'}" for t, ok in zip(self._to, res)]
            return all(res), f"{status}. " + "; ".join(parts)
        except Exception as e:
            return False, f"Error: {type(e).__name__}"


def mqtt_payload(n: Notification) -> dict:
    return {"time": datetime.fromtimestamp(n.time).astimezone().isoformat(), "type": n.type,
            "severity": n.severity, "instance": n.instance_name or None, "folder": n.folder_label or n.folder_id,
            "title": n.title, "text": n.text, "resolved": n.resolved, "reminder": n.reminder,
            "duration_s": n.duration_s}


def _test_payload() -> dict:
    return {"time": datetime.now().astimezone().isoformat(), "type": "test", "severity": "info", "instance": None,
            "folder": None, "title": "Test from SyncthingManager", "text": "", "resolved": False, "reminder": False,
            "duration_s": None}


class MqttRefused(RuntimeError):
    pass


class MqttChannel:
    def __init__(self, name: str, url: str, timeout: float = 10):
        self.name, self.timeout = name, timeout
        u = urlsplit(url)
        self.host, self.port, self.tls = u.hostname, u.port or (8883 if u.scheme == "mqtts" else 1883), u.scheme == "mqtts"
        self.user, self.password = unquote(u.username or ""), unquote(u.password or "")
        self.topic = unquote(u.path.lstrip("/"))
        self.qos = int(parse_qs(u.query).get("qos", ["0"])[0])

    def _publish_sync(self, payload: str) -> None:
        c = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=f"syncthingmanager-{uuid.uuid4().hex[:8]}")
        if self.user:
            c.username_pw_set(self.user, self.password or None)
        if self.tls:
            c.tls_set()
        connected, result = threading.Event(), {}

        def on_connect(client, userdata, flags, reason_code, properties):
            result["rc"] = reason_code
            connected.set()

        c.on_connect = on_connect
        c.connect(self.host, self.port, keepalive=30)
        c.loop_start()
        try:
            if not connected.wait(self.timeout):
                raise TimeoutError("no answer from broker")
            if result["rc"].is_failure:
                raise MqttRefused(str(result["rc"]))
            info = c.publish(self.topic, payload, qos=self.qos, retain=False)
            info.wait_for_publish(timeout=self.timeout)
            if not info.is_published():
                raise RuntimeError("Message was not published")
        finally:
            c.disconnect()
            c.loop_stop()

    async def _publish(self, payload: dict) -> None:
        await asyncio.wait_for(asyncio.to_thread(self._publish_sync, json.dumps(payload)), self.timeout + 5)

    async def send(self, n: Notification) -> None:
        try:
            await self._publish(mqtt_payload(n))
        except MqttRefused as e:
            raise RuntimeError(f"MQTT broker refused {self.name}: {e}") from None
        except Exception as e:
            raise RuntimeError(f"MQTT delivery failed for {self.name} ({type(e).__name__})") from None

    async def test(self) -> tuple[bool, str]:
        payload = _test_payload()
        try:
            await self._publish(payload)
            return True, f"Published to {self.topic}"
        except MqttRefused as e:
            return False, f"Broker refused connection: {e}"
        except (OSError, TimeoutError, asyncio.TimeoutError) as e:
            return False, f"Broker unreachable ({type(e).__name__})"
        except Exception as e:
            return False, f"Error: {type(e).__name__}"


def _kafka_ssl_context(ca: str) -> ssl.SSLContext:
    ctx = ssl.create_default_context()
    if ca:
        ctx.load_verify_locations(cadata=ca)
    return ctx


class KafkaChannel:
    def __init__(self, name: str, url: str, timeout: float = 15):
        self.name, self.timeout = name, timeout
        self.cfg = _kafka_split(url)
        self.topic = self.cfg["topic"]

    def _producer(self) -> AIOKafkaProducer:
        c, ms = self.cfg, int(self.timeout * 1000)
        kw = {"bootstrap_servers": c["servers"], "client_id": "syncthingmanager",
              "security_protocol": c["security"].upper(), "request_timeout_ms": ms, "acks": "all"}
        if c["security"].endswith("ssl"):
            kw["ssl_context"] = _kafka_ssl_context(c["ca"])
        if c["security"].startswith("sasl"):
            kw.update(sasl_mechanism=c["mechanism"], sasl_plain_username=c["user"],
                      sasl_plain_password=c["password"])
        return AIOKafkaProducer(**kw)

    async def _publish(self, payload: dict, key: str) -> None:
        p = self._producer()
        try:
            try:
                await asyncio.wait_for(p.start(), self.timeout)
            except Exception as e:
                raise _KafkaConnect(type(e).__name__) from None
            await asyncio.wait_for(
                p.send_and_wait(self.topic, value=json.dumps(payload).encode(), key=key.encode()), self.timeout)
        finally:
            try:
                await asyncio.wait_for(p.stop(), 5)
            except Exception:
                pass

    async def send(self, n: Notification) -> None:
        try:
            await self._publish(mqtt_payload(n), n.key)
        except Exception as e:
            kind = str(e) if isinstance(e, _KafkaConnect) else type(e).__name__
            raise RuntimeError(f"Kafka delivery failed for {self.name} ({kind})") from None

    async def test(self) -> tuple[bool, str]:
        payload = _test_payload()
        try:
            await self._publish(payload, "test")
            return True, f"Published to {self.topic}"
        except _KafkaConnect as e:
            return False, f"Could not connect or authenticate ({e})"
        except Exception as e:
            return False, f"Could not publish to {self.topic} ({type(e).__name__})"


class _KafkaConnect(Exception):
    pass


def make_channel(c: ChannelDef):
    if c.kind == "kafka":
        return KafkaChannel(c.name, c.url)
    if c.kind == "mqtt":
        return MqttChannel(c.name, c.url)
    if c.kind == "sms_gateway":
        return SmsGatewayChannel(c.name, c.url)
    return AppriseChannel(c.name, c.url)


class Dispatcher:
    """Non-UI channels are sent first; the UI row is stored last with n.channels
    rewritten to the channels that actually delivered (plus "ui" itself)."""

    def __init__(self, channels: dict[str, Channel]):
        self.channels = channels

    async def dispatch(self, notifs: list[Notification]) -> None:
        pairs = [(n, name) for n in notifs for name in n.channels
                 if name != "ui" and self.channels.get(name) is not None]
        results = await asyncio.gather(
            *(self.channels[name].send(n) for n, name in pairs), return_exceptions=True)
        delivered: dict[int, list[str]] = {id(n): [] for n in notifs}
        for (n, name), res in zip(pairs, results):
            if isinstance(res, BaseException):
                log.error("notification channel %s failed: %s", name, type(res).__name__)
            else:
                delivered[id(n)].append(name)
        ui = self.channels.get("ui")
        for n in notifs:
            if "ui" in n.channels and ui is not None:
                try:
                    await ui.send(replace(n, channels=delivered[id(n)] + ["ui"]))
                except Exception:
                    log.exception("notification channel ui failed")
