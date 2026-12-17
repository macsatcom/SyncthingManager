import asyncio
import logging
import time

from app.notify.channels import AppriseChannel, Dispatcher
from app.notify.engine import current_issues, evaluate
from app.notify.store import NotifyStore

log = logging.getLogger(__name__)
PRUNE_EVERY_S = 3600


def channel_keys(store: NotifyStore) -> list[str]:
    return ["ui"] + [f"ch:{c.id}" for c in store.list_channels()]


class NotifyRunner:
    def __init__(self, app, store: NotifyStore, dispatcher: Dispatcher, interval=30, debounce=5,
                 clock=time.time):
        self.app, self.store, self.dispatcher = app, store, dispatcher
        self.interval, self.debounce, self.clock = interval, debounce, clock
        self._lock = asyncio.Lock()
        self._tasks: list[asyncio.Task] = []
        self._pending: asyncio.Task | None = None
        self._queue = None
        self._last_prune = float("-inf")

    async def tick(self) -> None:
        async with self._lock:
            now = self.clock()
            instances = self.app.state.store.list()
            ids = {i.id for i in instances}
            states = {iid: l.state for iid, l in self.app.state.listeners.items()}
            state = {k: v for k, v in self.store.load_state().items() if v.instance_id in ids}
            settings = self.store.load_settings()
            seeded = self.store.seeded_instances(ids) & ids
            seed_now = {iid for iid, st in states.items()
                        if iid in ids and iid not in seeded and st is not None
                        and st.first_sync_done and st.online}
            issues, down = current_issues(instances, states)
            notes, new, log_ = evaluate(now, issues, down, state, settings, self.store.load_sent_log(),
                                        seeded, seed_now)
            self.store.save_state(new)
            self.store.save_sent_log(log_)
            self.store.save_seeded_instances(seeded | seed_now)
            if now - self._last_prune >= PRUNE_EVERY_S:
                self.store.prune(now - settings.retention_days * 86400)
                self._last_prune = now
            ui = self.dispatcher.channels.get("ui")
            chans = {"ch:%d" % c.id: AppriseChannel(c.name, c.url)
                     for c in self.store.list_channels() if c.enabled}
            self.dispatcher.channels = ({"ui": ui} if ui is not None else {}) | chans
            await self.dispatcher.dispatch(notes)
            if notes:
                self.app.state.bus.publish({"instance_id": 0, "type": "notification", "data": {}})

    async def _safe_tick(self) -> None:
        try:
            await self.tick()
        except Exception:
            log.exception("notification tick failed")

    async def _periodic(self) -> None:
        while True:
            await asyncio.sleep(self.interval)
            await self._safe_tick()

    async def _debounced(self) -> None:
        await asyncio.sleep(self.debounce)
        self._pending = None
        await self._safe_tick()

    async def _listen(self) -> None:
        while True:
            msg = await self._queue.get()
            if msg.get("type") == "state" and self._pending is None:
                self._pending = asyncio.create_task(self._debounced())

    async def start(self) -> None:
        self._queue = self.app.state.bus.subscribe()
        self._tasks = [asyncio.create_task(self._periodic()), asyncio.create_task(self._listen())]

    async def stop(self) -> None:
        tasks = self._tasks + ([self._pending] if self._pending else [])
        for t in tasks:
            t.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        self._tasks, self._pending = [], None
        if self._queue is not None:
            self.app.state.bus.unsubscribe(self._queue)
            self._queue = None
