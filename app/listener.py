import asyncio
import logging
import time

from app.bus import EventBus
from app.db import Instance
from app.st_client import SyncthingClient, SyncthingError
from app.issues import group_failed_items
from app.state import InstanceState

log = logging.getLogger(__name__)


class InstanceListener:
    def __init__(self, instance: Instance, bus: EventBus, client=None, sleep=asyncio.sleep, clock=time.monotonic):
        self.instance = instance
        self.bus = bus
        self.client = client or SyncthingClient(instance)
        self._sleep = sleep
        self._clock = clock
        self._last_error_refresh = clock()
        self.state = InstanceState()
        self._task: asyncio.Task | None = None
        self._needs_resync = True

    def _pub(self, type_: str, data=None) -> None:
        self.bus.publish({"instance_id": self.instance.id, "type": type_, "data": data if data is not None else {}})

    async def _refresh_folder_errors(self, folder_id: str) -> None:
        try:
            r = await self.client.get("/rest/folder/errors", folder=folder_id, perpage=100000)
        except SyncthingError as e:
            if e.kind != "http":
                raise
            return
        self.state.failed_items[folder_id] = group_failed_items((r or {}).get("errors"))

    def _error_snapshot(self):
        s = self.state
        return (s.system_errors, s.listener_errors, s.discovery_errors, s.discovery_total,
                {k: list(v) for k, v in s.failed_items.items()})

    async def refresh_errors(self, status: dict | None = None) -> None:
        g, s = self.client.get, self.state
        s.system_errors = list(((await g("/rest/system/error")) or {}).get("errors") or [])
        if status is None:
            status = await g("/rest/system/status")
        status = status or {}
        s.listener_errors = {k: v["error"] for k, v in (status.get("connectionServiceStatus") or {}).items()
                             if v.get("error")}
        disc = status.get("discoveryStatus") or {}
        s.discovery_total = len(disc)
        s.discovery_errors = {k: v["error"] for k, v in disc.items() if v.get("error")}
        folders = [f["id"] for f in (s.config or {}).get("folders", [])]
        await asyncio.gather(*(self._refresh_folder_errors(fid) for fid in folders))
        s.failed_items = {k: v for k, v in s.failed_items.items() if k in folders}

    async def resync(self) -> None:
        g = self.client.get
        s = self.state
        latest = await g("/rest/events", since=0, limit=1, timeout=0)
        if latest:
            s.last_event_id = latest[-1]["id"]
        status = await g("/rest/system/status")
        version = await g("/rest/system/version")
        config = await g("/rest/config")
        conns = await g("/rest/system/connections")
        fstatus = {}
        for f in (config or {}).get("folders", []):
            try:
                fstatus[f["id"]] = await g("/rest/db/status", folder=f["id"])
            except SyncthingError as e:
                if e.kind != "http":
                    raise
        pdev = await g("/rest/cluster/pending/devices")
        pfol = await g("/rest/cluster/pending/folders")
        rr = await g("/rest/config/restart-required")
        s.my_id = status.get("myID")
        s.uptime = status.get("uptime")
        s.version = version.get("version")
        s.config = config
        s.connections = (conns or {}).get("connections", {})
        s.folder_status = fstatus
        s.pending_devices = pdev or {}
        s.pending_folders = pfol or {}
        s.restart_required = bool((rr or {}).get("requiresRestart"))
        s.gui_no_password = self._no_password(config)
        await self.refresh_errors(status)
        self._last_error_refresh = self._clock()
        s.online, s.error = True, None
        s.first_sync_done = True
        self._needs_resync = False
        self._pub("state")

    @staticmethod
    def _no_password(config) -> bool:
        gui = (config or {}).get("gui") or {}
        return not gui.get("user") and gui.get("authMode") != "ldap"

    async def _handle(self, ev: dict) -> None:
        t, d, g, s = ev.get("type"), ev.get("data") or {}, self.client.get, self.state
        if t == "ConfigSaved":
            s.config = await g("/rest/config")
            s.gui_no_password = self._no_password(s.config)
            s.restart_required = bool((await g("/rest/config/restart-required") or {}).get("requiresRestart"))
        elif t in ("PendingDevicesChanged", "PendingFoldersChanged"):
            s.pending_devices = await g("/rest/cluster/pending/devices") or {}
            s.pending_folders = await g("/rest/cluster/pending/folders") or {}
        elif t == "FolderErrors" and d.get("folder"):
            await self._refresh_folder_errors(d["folder"])
        elif t == "FolderSummary" and d.get("folder"):
            s.folder_status[d["folder"]] = d.get("summary")
        elif t in ("DeviceConnected", "DeviceDisconnected"):
            s.connections = (await g("/rest/system/connections") or {}).get("connections", {})
        else:
            self._pub(t, d)
            return
        self._pub(t, d)
        self._pub("state")

    async def poll_once(self) -> None:
        if self._needs_resync:
            await self.resync()
        s = self.state
        events = await self.client.events(s.last_event_id, 60)
        if not events:
            status = await self.client.get("/rest/system/status")
            up = (status or {}).get("uptime")
            if up is not None and s.uptime is not None and up < s.uptime:
                s.last_event_id = 0
                await self.resync()
            else:
                if up is not None:
                    s.uptime = up
                await self._periodic_refresh(status)
            return
        ids = [e["id"] for e in events]
        if s.last_event_id and (min(ids) <= s.last_event_id or max(ids) < s.last_event_id):
            s.last_event_id = 0
            await self.resync()
            return
        for ev in events:
            await self._handle(ev)
            s.last_event_id = ev["id"]
        if self._clock() - self._last_error_refresh >= 60:
            await self._periodic_refresh()

    async def _periodic_refresh(self, status=None) -> None:
        before = self._error_snapshot()
        await self.refresh_errors(status)
        self._last_error_refresh = self._clock()
        if self._error_snapshot() != before:
            self._pub("state")

    async def _run(self) -> None:
        backoff = 1
        while True:
            try:
                await self.poll_once()
                backoff = 1
            except asyncio.CancelledError:
                raise
            except SyncthingError as e:
                self.state.online, self.state.error = False, f"{e.kind}: {e}"
                self.state.first_sync_done = True
                self._needs_resync = True
                self._pub("state")
                await self._sleep(backoff)
                backoff = min(backoff * 2, 30)
            except Exception as e:  # keep listener alive
                log.exception("listener error")
                self.state.online, self.state.error = False, str(e)
                self.state.first_sync_done = True
                self._needs_resync = True
                self._pub("state")
                await self._sleep(backoff)
                backoff = min(backoff * 2, 30)

    def start(self) -> None:
        if self._task is None:
            self._task = asyncio.create_task(self._run())

    async def stop(self) -> None:
        if self._task:
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass
            self._task = None
        await self.client.aclose()


async def start_listener(app, instance: Instance) -> InstanceListener:
    old = app.state.listeners.pop(instance.id, None)
    if old:
        await old.stop()
    l = InstanceListener(instance, app.state.bus)
    app.state.listeners[instance.id] = l
    l.start()
    return l


async def stop_listener(app, instance_id: int) -> None:
    l = app.state.listeners.pop(instance_id, None)
    if l:
        await l.stop()
