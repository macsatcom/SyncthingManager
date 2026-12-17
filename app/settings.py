import os
from dataclasses import dataclass, field


@dataclass
class Settings:
    port: int = field(default_factory=lambda: int(os.environ.get("SM_PORT", "8400")))
    db_path: str = field(default_factory=lambda: os.environ.get("SM_DB_PATH", "/data/manager.db"))
