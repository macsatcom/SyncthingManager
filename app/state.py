from dataclasses import dataclass, field


@dataclass
class InstanceState:
    online: bool = False
    error: str | None = None
    my_id: str | None = None
    version: str | None = None
    uptime: int | None = None
    config: dict | None = None
    connections: dict = field(default_factory=dict)
    folder_status: dict[str, dict] = field(default_factory=dict)
    pending_devices: dict = field(default_factory=dict)
    pending_folders: dict = field(default_factory=dict)
    restart_required: bool = False
    last_event_id: int = 0
