import sqlite3

from fastapi.testclient import TestClient

from app.main import create_app
from app.migrations import MIGRATIONS, get_or_create_secret, migrate
from app.settings import Settings

POC_DDL = [
    """CREATE TABLE instances (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL, base_url TEXT NOT NULL, api_key TEXT NOT NULL,
    host_header TEXT NOT NULL DEFAULT 'localhost',
    verify_tls INTEGER NOT NULL DEFAULT 0,
    peer_address TEXT, base_folder TEXT)""",
    "CREATE TABLE notify_kv (key TEXT PRIMARY KEY, value TEXT NOT NULL)",
    """CREATE TABLE notifications (
    id INTEGER PRIMARY KEY AUTOINCREMENT, time REAL NOT NULL, type TEXT NOT NULL,
    severity TEXT NOT NULL, instance_id INTEGER NOT NULL, instance_name TEXT NOT NULL,
    folder_id TEXT, folder_label TEXT, key TEXT NOT NULL, title TEXT NOT NULL,
    text TEXT NOT NULL, resolved INTEGER NOT NULL, reminder INTEGER NOT NULL,
    channels TEXT NOT NULL)""",
    """CREATE TABLE notify_channels (
    id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL, kind TEXT NOT NULL,
    url TEXT NOT NULL, enabled INTEGER NOT NULL DEFAULT 1)""",
]


def _tables(p):
    c = sqlite3.connect(p)
    try:
        return {r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    finally:
        c.close()


def test_fresh_db_reaches_latest(tmp_path):
    p = str(tmp_path / "m.db")
    assert migrate(p) == len(MIGRATIONS) == 4
    assert {"instances", "notify_kv", "notifications", "notify_channels", "meta", "stats_samples", "stats_info"} <= _tables(p)


def test_poc_db_upgraded_without_data_loss(tmp_path):
    p = str(tmp_path / "m.db")
    c = sqlite3.connect(p)
    with c:
        for d in POC_DDL:
            c.execute(d)
        c.execute("INSERT INTO instances (name, base_url, api_key) VALUES ('a', 'http://x', 'k')")
        c.execute("INSERT INTO notifications (time, type, severity, instance_id, instance_name, key, title, text,"
                  " resolved, reminder, channels) VALUES (1, 't', 'warn', 1, 'a', 'k', 'T', 'x', 0, 0, '[]')")
    c.close()
    assert migrate(p) == 4
    c = sqlite3.connect(p)
    assert c.execute("SELECT name FROM instances").fetchall() == [("a",)]
    assert c.execute("SELECT count(*) FROM notifications").fetchone() == (1,)
    assert c.execute("PRAGMA user_version").fetchone() == (4,)
    c.close()


def test_migrate_idempotent(tmp_path):
    p = str(tmp_path / "m.db")
    assert migrate(p) == migrate(p) == 4


def test_secret_persistent(tmp_path):
    p = str(tmp_path / "m.db")
    migrate(p)
    a, b = get_or_create_secret(p), get_or_create_secret(p)
    assert a == b and isinstance(a, bytes) and len(a) == 32


def _app(tmp_path, pw):
    return TestClient(create_app(Settings(db_path=str(tmp_path / "t.db"), password=pw)), follow_redirects=False)


def _cookie(tmp_path, pw="pw"):
    with _app(tmp_path, pw) as c:
        c.post("/login", data={"password": pw}, headers={"Origin": "http://testserver"})
        return c.cookies.get("sm_session")


def test_session_survives_restart(tmp_path):
    tok = _cookie(tmp_path)
    with _app(tmp_path, "pw") as c:
        c.cookies.set("sm_session", tok)
        assert c.get("/instances").status_code == 200


def test_password_change_invalidates(tmp_path):
    tok = _cookie(tmp_path)
    with _app(tmp_path, "other") as c:
        c.cookies.set("sm_session", tok)
        assert c.get("/instances").status_code == 303
