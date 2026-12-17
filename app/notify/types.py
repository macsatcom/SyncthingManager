from dataclasses import dataclass, field

@dataclass(frozen=True)
class TypeDef:
    key: str
    label: str
    severity: str
    default_delay_s: int = 0
    default_reminder_s: int = 0
    default_channels: frozenset = frozenset()


_UI = frozenset({"ui"})
_NONE = frozenset()
DAY = 86400

TYPES: dict[str, TypeDef] = {
    t.key: t
    for t in [
        TypeDef("instance_unreachable", "Instance unreachable", "error", 900, DAY, _UI),
        TypeDef("folder_failed_items", "Folder failed items", "error", 0, DAY, _UI),
        TypeDef("folder_error", "Folder error", "error", 0, DAY, _UI),
        TypeDef("system_error", "System error", "error", 0, 0, _UI),
        TypeDef("pending_request", "Pending request", "warning", 0, 0, _UI),
        TypeDef("restart_required", "Restart required", "warning", 0, 0, _NONE),
        TypeDef("discovery_listener", "Discovery / listener error", "warning", 0, 0, _NONE),
        TypeDef("security_warning", "Security warning", "warning", 0, 0, _NONE),
        TypeDef("suppressed", "Suppressed summary", "info", 0, 0, _UI),
    ]
}

DEFAULT_HOURLY_CAP = 10
DEFAULT_RESOLVE_AFTER_S = 300


@dataclass
class Settings:
    enabled: dict[str, set[str]] = field(default_factory=dict)
    delay_s: dict[str, int] = field(default_factory=dict)
    reminder_s: dict[str, int] = field(default_factory=dict)
    hourly_cap: dict[str, int] = field(default_factory=dict)
    resolve_after_s: dict[str, int] = field(default_factory=dict)
    retention_days: int = 30


def default_settings() -> Settings:
    return Settings(
        enabled={k: set(t.default_channels) for k, t in TYPES.items()},
        delay_s={k: t.default_delay_s for k, t in TYPES.items()},
        reminder_s={k: t.default_reminder_s for k, t in TYPES.items()},
        hourly_cap={k: DEFAULT_HOURLY_CAP for k in TYPES},
        resolve_after_s={k: DEFAULT_RESOLVE_AFTER_S for k in TYPES},
    )
