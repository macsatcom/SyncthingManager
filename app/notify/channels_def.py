from dataclasses import dataclass
from typing import Literal


@dataclass
class ChannelDef:
    id: int | None
    name: str
    kind: Literal["telegram", "signal", "apprise", "sms_gateway", "mqtt"]
    url: str
    enabled: bool = True
