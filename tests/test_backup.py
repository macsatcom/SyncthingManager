import os
import sqlite3
import stat
from datetime import datetime, timedelta

from app.backup import backup
from app.db import Instance, InstanceStore


def _db(tmp_path):
    p = str(tmp_path / "m.db")
    InstanceStore(p).add(Instance(id=None, name="a", base_url="http://x", api_key="k"))
    return p


def test_backup_is_valid_copy(tmp_path):
    out = backup(_db(tmp_path), str(tmp_path / "b"))
    c = sqlite3.connect(out)
    assert c.execute("SELECT name FROM instances").fetchall() == [("a",)]
    c.close()


def test_backup_rotation(tmp_path):
    p, d = _db(tmp_path), str(tmp_path / "b")
    t0 = datetime(2026, 1, 1)
    outs = [backup(p, d, keep=2, now=t0 + timedelta(hours=i)) for i in range(4)]
    assert sorted(os.listdir(d)) == sorted(os.path.basename(o) for o in outs[2:])


def test_backup_mode_0600(tmp_path):
    out = backup(_db(tmp_path), str(tmp_path / "b"))
    assert stat.S_IMODE(os.stat(out).st_mode) == 0o600
