import secrets
import sqlite3
from typing import Callable


def _v1(c: sqlite3.Connection) -> None:
    # Baseline: the POC schema. IF NOT EXISTS lets pre-versioning databases adopt it unchanged.
    c.execute(
        """CREATE TABLE IF NOT EXISTS instances (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        name TEXT NOT NULL, base_url TEXT NOT NULL, api_key TEXT NOT NULL,
        host_header TEXT NOT NULL DEFAULT 'localhost',
        verify_tls INTEGER NOT NULL DEFAULT 0,
        peer_address TEXT, base_folder TEXT)""")
    c.execute("CREATE TABLE IF NOT EXISTS notify_kv (key TEXT PRIMARY KEY, value TEXT NOT NULL)")
    c.execute(
        """CREATE TABLE IF NOT EXISTS notifications (
        id INTEGER PRIMARY KEY AUTOINCREMENT, time REAL NOT NULL, type TEXT NOT NULL,
        severity TEXT NOT NULL, instance_id INTEGER NOT NULL, instance_name TEXT NOT NULL,
        folder_id TEXT, folder_label TEXT, key TEXT NOT NULL, title TEXT NOT NULL,
        text TEXT NOT NULL, resolved INTEGER NOT NULL, reminder INTEGER NOT NULL,
        channels TEXT NOT NULL)""")
    c.execute(
        """CREATE TABLE IF NOT EXISTS notify_channels (
        id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL, kind TEXT NOT NULL,
        url TEXT NOT NULL, enabled INTEGER NOT NULL DEFAULT 1)""")


def _v2(c: sqlite3.Connection) -> None:
    c.execute("CREATE TABLE meta (key TEXT PRIMARY KEY, value BLOB NOT NULL)")


def _v3(c: sqlite3.Connection) -> None:
    c.execute("""CREATE TABLE stats_samples (instance_id INTEGER NOT NULL, time REAL NOT NULL, rss_mib REAL,
        in_bytes INTEGER, out_bytes INTEGER, global_bytes INTEGER, need_bytes INTEGER,
        PRIMARY KEY (instance_id, time))""")
    c.execute("""CREATE TABLE stats_info (instance_id INTEGER PRIMARY KEY, num_cpu INTEGER, memory_mib INTEGER,
        hash_perf REAL, platform TEXT, time REAL)""")


def _v4(c: sqlite3.Connection) -> None:
    c.execute("ALTER TABLE notifications ADD COLUMN duration_s REAL")


MIGRATIONS: list[Callable[[sqlite3.Connection], None]] = [_v1, _v2, _v3, _v4]


def migrate(path: str) -> int:
    c = sqlite3.connect(path, isolation_level=None)
    try:
        c.execute("PRAGMA journal_mode=WAL")
        version = c.execute("PRAGMA user_version").fetchone()[0]
        for n in range(version, len(MIGRATIONS)):
            c.execute("BEGIN IMMEDIATE")
            try:
                if c.execute("PRAGMA user_version").fetchone()[0] != n:
                    c.execute("ROLLBACK")
                    continue
                MIGRATIONS[n](c)
                c.execute(f"PRAGMA user_version = {n + 1}")
                c.execute("COMMIT")
            except BaseException:
                c.execute("ROLLBACK")
                raise
        return c.execute("PRAGMA user_version").fetchone()[0]
    finally:
        c.close()


def get_or_create_secret(path: str) -> bytes:
    c = sqlite3.connect(path)
    try:
        with c:
            c.execute("INSERT OR IGNORE INTO meta (key, value) VALUES ('session_secret', ?)",
                      (secrets.token_bytes(32),))
            return bytes(c.execute("SELECT value FROM meta WHERE key='session_secret'").fetchone()[0])
    finally:
        c.close()
