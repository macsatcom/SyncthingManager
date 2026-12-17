import sqlite3
from dataclasses import dataclass, fields


@dataclass
class Instance:
    id: int | None
    name: str
    base_url: str
    api_key: str
    host_header: str = "localhost"
    verify_tls: bool = False
    peer_address: str | None = None
    base_folder: str | None = None


_COLS = [f.name for f in fields(Instance) if f.name != "id"]


class InstanceStore:
    def __init__(self, path: str):
        self.path = path
        with self._conn() as c:
            c.execute(
                """CREATE TABLE IF NOT EXISTS instances (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL, base_url TEXT NOT NULL, api_key TEXT NOT NULL,
                host_header TEXT NOT NULL DEFAULT 'localhost',
                verify_tls INTEGER NOT NULL DEFAULT 0,
                peer_address TEXT, base_folder TEXT)"""
            )

    def _conn(self):
        c = sqlite3.connect(self.path)
        c.row_factory = sqlite3.Row
        return c

    @staticmethod
    def _row(r) -> Instance:
        d = dict(r)
        d["verify_tls"] = bool(d["verify_tls"])
        return Instance(**d)

    @staticmethod
    def _vals(i: Instance):
        return [int(getattr(i, k)) if k == "verify_tls" else getattr(i, k) for k in _COLS]

    def add(self, i: Instance) -> Instance:
        conn = self._conn()
        try:
            with conn:
                cur = conn.execute(
                    f"INSERT INTO instances ({','.join(_COLS)}) VALUES ({','.join('?' * len(_COLS))})",
                    self._vals(i),
                )
            return self.get(cur.lastrowid)
        finally:
            conn.close()

    def get(self, id: int) -> Instance | None:
        conn = self._conn()
        try:
            r = conn.execute("SELECT * FROM instances WHERE id=?", (id,)).fetchone()
            return self._row(r) if r else None
        finally:
            conn.close()

    def list(self) -> list[Instance]:
        conn = self._conn()
        try:
            return [self._row(r) for r in conn.execute("SELECT * FROM instances ORDER BY id")]
        finally:
            conn.close()

    def update(self, i: Instance) -> None:
        conn = self._conn()
        try:
            with conn:
                conn.execute(
                    f"UPDATE instances SET {','.join(k + '=?' for k in _COLS)} WHERE id=?",
                    self._vals(i) + [i.id],
                )
        finally:
            conn.close()

    def delete(self, id: int) -> None:
        conn = self._conn()
        try:
            with conn:
                conn.execute("DELETE FROM instances WHERE id=?", (id,))
        finally:
            conn.close()
