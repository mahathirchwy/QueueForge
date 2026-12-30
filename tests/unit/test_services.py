from uuid import uuid4

import pytest

from queueforge.models.entities import ExecutionStatus, Job
from queueforge.repositories.memory import InMemoryJobRepository, InMemoryWorkflowRepository
from queueforge.schemas.jobs import JobCreate
from queueforge.schemas.workflows import WorkflowCreate
from queueforge.services.jobs import ResourceNotFound, cancel_job, create_job
from queueforge.services.workflows import create_workflow


def test_cancel_pending_job_is_idempotent() -> None:
    repository = InMemoryJobRepository()
    job = repository.create(Job(name="cancel me"))
    cancelled = cancel_job(job.id, repository)
    assert cancelled.status is ExecutionStatus.CANCELLED
    assert cancel_job(job.id, repository) == cancelled


def test_cancel_non_pending_job_conflicts() -> None:
    repository = InMemoryJobRepository()
    job = repository.create(Job(name="running", status=ExecutionStatus.RUNNING))
    with pytest.raises(ValueError):
        cancel_job(job.id, repository)


def test_cancel_missing_job_raises_not_found() -> None:
    with pytest.raises(ResourceNotFound):
        cancel_job(uuid4(), InMemoryJobRepository())


def test_workflow_requires_existing_unique_jobs() -> None:
    jobs = InMemoryJobRepository()
    workflows = InMemoryWorkflowRepository()
    with pytest.raises(ResourceNotFound):
        create_workflow(WorkflowCreate(name="missing", job_ids=[uuid4()]), workflows, jobs)
    job = create_job(JobCreate(name="known"), jobs)
    with pytest.raises(ValueError):
        create_workflow(WorkflowCreate(name="duplicate", job_ids=[job.id, job.id]), workflows, jobs)
    workflow = create_workflow(WorkflowCreate(name="valid", job_ids=[job.id]), workflows, jobs)
    assert workflow.job_ids == (job.id,)
