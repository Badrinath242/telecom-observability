from typing import Annotated

from pydantic import BaseModel, Field, StringConstraints, AwareDatetime

NonEmptyStr = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]


class TelecomEvent(BaseModel):
    tower_id:NonEmptyStr
    region:NonEmptyStr
    latency_ms:float = Field(ge=0)
    packet_loss:float = Field(ge=0.0, le=100.0)
    throughput_mbps:float = Field(ge=0)
    active_users:int = Field(ge=0)
    timestamp:AwareDatetime

class BTS(BaseModel):
    tower_id: NonEmptyStr
    region: NonEmptyStr



