"""Job API schemas."""

from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from queueforge.models.entities import ExecutionStatus


class JobCreate(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    name: str = Field(min_length=1, max_length=200)
    payload: dict[str, object] = Field(default_factory=dict)
    priority: int = Field(default=5, ge=1, le=10)


class JobRead(BaseModel):
    id: UUID
    name: str
    payload: dict[str, object]
    priority: int
    status: ExecutionStatus
    created_at: datetime
    updated_at: datetime
