import glob
import os
import sqlite3
import sys
from datetime import datetime


def backup(db_path: str, dest_dir: str, keep: int = 14, now: datetime | None = None) -> str:
    os.makedirs(dest_dir, mode=0o700, exist_ok=True)
    out = os.path.join(dest_dir, f"manager-{(now or datetime.now()):%Y%m%d-%H%M%S}.db")
    os.close(os.open(out, os.O_CREAT | os.O_WRONLY | os.O_TRUNC, 0o600))
    os.chmod(out, 0o600)
    src, dst = sqlite3.connect(db_path), sqlite3.connect(out)
    try:
        src.backup(dst)
    finally:
        dst.close()
        src.close()
    for old in sorted(glob.glob(os.path.join(dest_dir, "manager-*.db")))[:-keep]:
        os.remove(old)
    return out


if __name__ == "__main__":
    print(backup(os.environ.get("SM_DB_PATH", "/data/manager.db"), sys.argv[1] if len(sys.argv) > 1 else "/data/backups"))
