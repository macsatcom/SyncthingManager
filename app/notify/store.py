import json
import sqlite3
from dataclasses import asdict, dataclass, fields, replace

from app.notify.engine import IssueState, Notification
from app.notify.channels_def import ChannelDef
from app.notify.types import Settings, default_settings


@dataclass
class StoredNotification(Notification):
    id: int = 0


_NCOLS = [f.name for f in fields(Notification)]


class NotifyStore:
    def __init__(self, path: str):
        self.path = path
        with self._conn() as c:
            c.execute("CREATE TABLE IF NOT EXISTS notify_kv (key TEXT PRIMARY KEY, value TEXT NOT NULL)")
            c.execute(
                """CREATE TABLE IF NOT EXISTS notifications (
                id INTEGER PRIMARY KEY AUTOINCREMENT, time REAL NOT NULL, type TEXT NOT NULL,
                severity TEXT NOT NULL, instance_id INTEGER NOT NULL, instance_name TEXT NOT NULL,
                folder_id TEXT, folder_label TEXT, key TEXT NOT NULL, title TEXT NOT NULL,
                text TEXT NOT NULL, resolved INTEGER NOT NULL, reminder INTEGER NOT NULL,
                channels TEXT NOT NULL)"""
            )
            c.execute(
                """CREATE TABLE IF NOT EXISTS notify_channels (
                id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL, kind TEXT NOT NULL,
                url TEXT NOT NULL, enabled INTEGER NOT NULL DEFAULT 1)""")
        c.close()

    def _conn(self):
        c = sqlite3.connect(self.path)
        c.row_factory = sqlite3.Row
        return c

    def _get(self, key, default):
        c = self._conn()
        try:
            r = c.execute("SELECT value FROM notify_kv WHERE key=?", (key,)).fetchone()
            return json.loads(r["value"]) if r else default
        finally:
            c.close()

    def _set(self, key, value):
        c = self._conn()
        try:
            with c:
                c.execute("INSERT OR REPLACE INTO notify_kv (key, value) VALUES (?, ?)", (key, json.dumps(value)))
        finally:
            c.close()

    def load_state(self) -> dict[str, IssueState]:
        return {k: IssueState(**v) for k, v in self._get("state", {}).items()}

    def save_state(self, state: dict[str, IssueState]) -> None:
        self._set("state", {k: asdict(v) for k, v in state.items()})

    def load_sent_log(self) -> list[tuple[float, str]]:
        return [(t, ty) for t, ty in self._get("sent_log", [])]

    def save_sent_log(self, log: list[tuple[float, str]]) -> None:
        self._set("sent_log", [list(e) for e in log])

    def is_seeded(self) -> bool:
        return bool(self._get("seeded", False))

    def seeded_instances(self, known_ids=()) -> set[int]:
        v = self._get("seeded_instances", None)
        if v is None:
            return set(known_ids) if self.is_seeded() else set()
        return set(v)

    def save_seeded_instances(self, ids) -> None:
        self._set("seeded_instances", sorted(ids))

    def set_seeded(self) -> None:
        self._set("seeded", True)

    def load_settings(self) -> Settings:
        s = default_settings()
        o = self._get("settings", {})
        for k, v in (o.get("enabled") or {}).items():
            s.enabled[k] = set(v)
        for name in ("delay_s", "reminder_s", "hourly_cap", "resolve_after_s"):
            getattr(s, name).update(o.get(name) or {})
        s.retention_days = o.get("retention_days", s.retention_days)
        return s

    def save_settings(self, s: Settings) -> None:
        self._set("settings", {
            "enabled": {k: sorted(v) for k, v in s.enabled.items()},
            "delay_s": s.delay_s, "reminder_s": s.reminder_s, "hourly_cap": s.hourly_cap,
            "resolve_after_s": s.resolve_after_s,
            "retention_days": s.retention_days,
        })

    def _chan(self, r) -> ChannelDef:
        return ChannelDef(r["id"], r["name"], r["kind"], r["url"], bool(r["enabled"]))

    def list_channels(self) -> list[ChannelDef]:
        c = self._conn()
        try:
            return [self._chan(r) for r in c.execute("SELECT * FROM notify_channels ORDER BY id")]
        finally:
            c.close()

    def get_channel(self, id: int) -> ChannelDef | None:
        c = self._conn()
        try:
            r = c.execute("SELECT * FROM notify_channels WHERE id=?", (id,)).fetchone()
            return self._chan(r) if r else None
        finally:
            c.close()

    def add_channel(self, ch: ChannelDef) -> ChannelDef:
        c = self._conn()
        try:
            with c:
                cur = c.execute("INSERT INTO notify_channels (name, kind, url, enabled) VALUES (?,?,?,?)",
                                (ch.name, ch.kind, ch.url, int(ch.enabled)))
            return replace(ch, id=cur.lastrowid)
        finally:
            c.close()

    def update_channel(self, ch: ChannelDef) -> None:
        c = self._conn()
        try:
            with c:
                c.execute("UPDATE notify_channels SET name=?, kind=?, url=?, enabled=? WHERE id=?",
                          (ch.name, ch.kind, ch.url, int(ch.enabled), ch.id))
        finally:
            c.close()

    def delete_channel(self, id: int) -> None:
        c = self._conn()
        try:
            with c:
                c.execute("DELETE FROM notify_channels WHERE id=?", (id,))
        finally:
            c.close()
        s = self.load_settings()
        for v in s.enabled.values():
            v.discard(f"ch:{id}")
        self.save_settings(s)

    def add_notification(self, n: Notification) -> int:
        d = asdict(n)
        d["channels"] = json.dumps(d["channels"])
        d["resolved"], d["reminder"] = int(d["resolved"]), int(d["reminder"])
        c = self._conn()
        try:
            with c:
                cur = c.execute(
                    f"INSERT INTO notifications ({','.join(_NCOLS)}) VALUES ({','.join('?' * len(_NCOLS))})",
                    [d[k] for k in _NCOLS])
            return cur.lastrowid
        finally:
            c.close()

    def list_notifications(self, limit: int = 200, offset: int = 0) -> list[StoredNotification]:
        c = self._conn()
        try:
            rows = c.execute("SELECT * FROM notifications ORDER BY time DESC, id DESC LIMIT ? OFFSET ?",
                             (limit, offset)).fetchall()
        finally:
            c.close()
        out = []
        for r in rows:
            d = dict(r)
            d["channels"] = json.loads(d["channels"])
            d["resolved"], d["reminder"] = bool(d["resolved"]), bool(d["reminder"])
            out.append(StoredNotification(**d))
        return out

    def prune(self, older_than: float) -> None:
        c = self._conn()
        try:
            with c:
                c.execute("DELETE FROM notifications WHERE time < ?", (older_than,))
        finally:
            c.close()
