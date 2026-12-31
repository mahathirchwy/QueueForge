"""Workflow API schemas."""

from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from queueforge.models.entities import Dependency, ExecutionStatus


class WorkflowCreate(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    name: str = Field(min_length=1, max_length=200)
    description: str | None = Field(default=None, max_length=2000)
    job_ids: list[UUID] = Field(default_factory=list)
    dependencies: tuple[Dependency, ...] = ()
    priority: int = Field(default=5, ge=1, le=10)


class WorkflowRead(BaseModel):
    id: UUID
    name: str
    description: str | None
    job_ids: tuple[UUID, ...]
    dependencies: tuple[Dependency, ...] = ()
    priority: int
    status: ExecutionStatus
    created_at: datetime
    updated_at: datetime
