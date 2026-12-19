import asyncio
import logging
import time

from app.stats.store import Info, Sample, StatsStore

log = logging.getLogger(__name__)


async def collect(client, state, now: float) -> tuple[Sample, Info]:
    rep = await client.get("/rest/svc/report")
    tot = (await client.get("/rest/system/connections")).get("total") or {}
    ids = [f["id"] for f in (state.config or {}).get("folders", [])] if state.config else list(state.folder_status)
    fs = [state.folder_status.get(i) for i in ids]
    if all(v and "globalBytes" in v for v in fs):
        glob, need = sum(v["globalBytes"] for v in fs), sum(v.get("needBytes") or 0 for v in fs)
    else:  # a folder without status: record a gap rather than a misleading total
        glob = need = None
    sample = Sample(now, rep.get("processRSSMiB"), tot.get("inBytesTotal"), tot.get("outBytesTotal"), glob, need)
    info = Info(rep.get("numCPU"), rep.get("memorySize"), rep.get("hashPerf"), rep.get("platform"), now)
    return sample, info


class StatsSampler:
    def __init__(self, app, store: StatsStore, interval: float = 300, retention: float = 604800, clock=time.time,
                 initial_delay: float = 30):
        self.app, self.store = app, store
        self.interval, self.retention, self.clock = interval, retention, clock
        self.initial_delay = initial_delay  # let listeners connect before the first reading
        self._task: asyncio.Task | None = None

    async def tick(self) -> None:
        now = self.clock()
        for inst in self.app.state.store.list():
            l = self.app.state.listeners.get(inst.id)
            if l is None or l.state is None or not l.state.online:
                continue
            try:
                sample, info = await collect(l.client, l.state, now)
                if self.app.state.store.get(inst.id) is None:
                    continue
                self.store.add(inst.id, sample)
                self.store.set_info(inst.id, info)
            except Exception as e:
                log.warning("stats sample failed for %s: %s", inst.name, e)
        self.store.prune(now - self.retention)

    async def _loop(self) -> None:
        await asyncio.sleep(self.initial_delay)
        while True:
            try:
                await self.tick()
            except Exception:
                log.exception("stats tick failed")
            await asyncio.sleep(self.interval)

    async def start(self) -> None:
        self._task = asyncio.create_task(self._loop())

    async def stop(self) -> None:
        if self._task:
            self._task.cancel()
            await asyncio.gather(self._task, return_exceptions=True)
            self._task = None
