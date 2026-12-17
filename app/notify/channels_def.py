from dataclasses import dataclass
from typing import Literal


@dataclass
class ChannelDef:
    id: int | None
    name: str
    kind: Literal["telegram", "signal", "apprise"]
    url: str
    enabled: bool = True
