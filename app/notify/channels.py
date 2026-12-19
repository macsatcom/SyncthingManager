import asyncio
import logging
import re
from dataclasses import replace
from typing import Protocol
from urllib.parse import quote, unquote, urlsplit

import apprise
import httpx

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


def mask_url(url: str) -> str:
    """Keep scheme and a short hint; hide token/number/credential parts."""
    m = re.match(r"^([A-Za-z][A-Za-z0-9+.-]*)://(.*)$", url)
    if not m:
        return "***"
    scheme, rest = m.groups()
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


def make_channel(c: ChannelDef):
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
