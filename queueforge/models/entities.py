"""Domain entities independent of the HTTP layer."""

from datetime import datetime, timezone
from enum import StrEnum
from uuid import UUID, uuid4

from pydantic import BaseModel, ConfigDict, Field


class ExecutionStatus(StrEnum):
    PENDING = "Pending"
    RUNNING = "Running"
    COMPLETED = "Completed"
    FAILED = "Failed"
    CANCELLED = "Cancelled"


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


class Job(BaseModel):
    model_config = ConfigDict(frozen=True)

    id: UUID = Field(default_factory=uuid4)
    name: str
    payload: dict[str, object] = Field(default_factory=dict)
    priority: int = 5
    status: ExecutionStatus = ExecutionStatus.PENDING
    created_at: datetime = Field(default_factory=utc_now)
    updated_at: datetime = Field(default_factory=utc_now)


class Dependency(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    job_id: UUID
    depends_on: UUID


class Workflow(BaseModel):
    model_config = ConfigDict(frozen=True)

    id: UUID = Field(default_factory=uuid4)
    name: str
    description: str | None = None
    job_ids: tuple[UUID, ...] = ()
    dependencies: tuple[Dependency, ...] = ()
    priority: int = 5
    status: ExecutionStatus = ExecutionStatus.PENDING
    created_at: datetime = Field(default_factory=utc_now)
    updated_at: datetime = Field(default_factory=utc_now)
