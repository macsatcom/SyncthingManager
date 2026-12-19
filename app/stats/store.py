import sqlite3
from dataclasses import astuple, dataclass, fields

from app.migrations import migrate


@dataclass
class Sample:
    time: float
    rss_mib: float | None
    in_bytes: int | None
    out_bytes: int | None
    global_bytes: int | None
    need_bytes: int | None


@dataclass
class Info:
    num_cpu: int | None
    memory_mib: int | None
    hash_perf: float | None
    platform: str | None
    time: float


_S = [f.name for f in fields(Sample)]
_I = [f.name for f in fields(Info)]


class StatsStore:
    def __init__(self, path: str):
        self.path = path
        migrate(path)

    def _run(self, sql, args=(), fetch=False):
        c = sqlite3.connect(self.path)
        try:
            with c:
                cur = c.execute(sql, args)
                return cur.fetchall() if fetch else None
        finally:
            c.close()

    def add(self, instance_id: int, s: Sample) -> None:
        self._run(f"INSERT OR REPLACE INTO stats_samples (instance_id, {','.join(_S)}) VALUES (?{',?' * len(_S)})",
                  (instance_id, *astuple(s)))

    def set_info(self, instance_id: int, i: Info) -> None:
        self._run(f"INSERT OR REPLACE INTO stats_info (instance_id, {','.join(_I)}) VALUES (?{',?' * len(_I)})",
                  (instance_id, *astuple(i)))

    def get_info(self, instance_id: int) -> Info | None:
        r = self._run(f"SELECT {','.join(_I)} FROM stats_info WHERE instance_id=?", (instance_id,), True)
        return Info(*r[0]) if r else None

    def samples(self, instance_id: int, since: float) -> list[Sample]:
        rows = self._run(f"SELECT {','.join(_S)} FROM stats_samples WHERE instance_id=? AND time>=? ORDER BY time",
                         (instance_id, since), True)
        return [Sample(*r) for r in rows]

    def latest(self, instance_ids) -> dict[int, list[Sample]]:
        out = {}
        for iid in instance_ids:
            rows = self._run(f"SELECT {','.join(_S)} FROM stats_samples WHERE instance_id=? ORDER BY time DESC LIMIT 2",
                             (iid,), True)
            if rows:
                out[iid] = [Sample(*r) for r in reversed(rows)]
        return out

    def prune(self, older_than: float) -> None:
        self._run("DELETE FROM stats_samples WHERE time<?", (older_than,))

    def delete_instance(self, instance_id: int) -> None:
        self._run("DELETE FROM stats_samples WHERE instance_id=?", (instance_id,))
        self._run("DELETE FROM stats_info WHERE instance_id=?", (instance_id,))
