import os
from dataclasses import dataclass, field


@dataclass
class Settings:
    port: int = field(default_factory=lambda: int(os.environ.get("SM_PORT", "8400")))
    db_path: str = field(default_factory=lambda: os.environ.get("SM_DB_PATH", "/data/manager.db"))
    password: str | None = field(default_factory=lambda: os.environ.get("SM_PASSWORD") or None)
    cookie_secure: bool = field(default_factory=lambda: os.environ.get("SM_COOKIE_SECURE", "0") == "1")
    session_hours: int = field(default_factory=lambda: int(os.environ.get("SM_SESSION_HOURS", "168")))
