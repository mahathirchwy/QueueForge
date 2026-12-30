"""Job use cases."""

from dataclasses import replace
from datetime import datetime, timezone
from uuid import UUID

from queueforge.models.entities import ExecutionStatus, Job
from queueforge.repositories.base import JobRepository
from queueforge.schemas.jobs import JobCreate


class ResourceNotFound(Exception):
    def __init__(self, resource: str, resource_id: UUID) -> None:
        self.resource = resource
        self.resource_id = resource_id
        super().__init__(f"{resource} '{resource_id}' was not found")


def create_job(data: JobCreate, repository: JobRepository) -> Job:
    return repository.create(Job(**data.model_dump()))


def get_job(job_id: UUID, repository: JobRepository) -> Job:
    job = repository.get(job_id)
    if job is None:
        raise ResourceNotFound("Job", job_id)
    return job


def cancel_job(job_id: UUID, repository: JobRepository) -> Job:
    job = get_job(job_id, repository)
    if job.status == ExecutionStatus.CANCELLED:
        return job
    if job.status != ExecutionStatus.PENDING:
        raise ValueError(f"Only pending jobs can be cancelled (current status: {job.status.value})")
    cancelled = job.model_copy(update={"status": ExecutionStatus.CANCELLED, "updated_at": datetime.now(timezone.utc)})
    return repository.save(cancelled)
