import logging
from dataclasses import replace
from typing import Protocol

from app.notify.engine import Notification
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


class Dispatcher:
    """Non-UI channels are sent first; the UI row is stored last with n.channels
    rewritten to the channels that actually delivered (plus "ui" itself)."""

    def __init__(self, channels: dict[str, Channel]):
        self.channels = channels

    async def dispatch(self, notifs: list[Notification]) -> None:
        for n in notifs:
            delivered = []
            for name in n.channels:
                ch = self.channels.get(name)
                if ch is None or name == "ui":
                    continue
                try:
                    await ch.send(n)
                    delivered.append(name)
                except Exception:
                    log.exception("notification channel %s failed", name)
            ui = self.channels.get("ui")
            if "ui" in n.channels and ui is not None:
                try:
                    await ui.send(replace(n, channels=delivered + ["ui"]))
                except Exception:
                    log.exception("notification channel ui failed")
