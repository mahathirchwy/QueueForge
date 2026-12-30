"""Workflow use cases."""

from uuid import UUID

from queueforge.models.entities import Workflow
from queueforge.repositories.base import JobRepository, WorkflowRepository
from queueforge.schemas.workflows import WorkflowCreate
from queueforge.services.jobs import ResourceNotFound


def create_workflow(data: WorkflowCreate, repository: WorkflowRepository, jobs: JobRepository) -> Workflow:
    if len(data.job_ids) != len(set(data.job_ids)):
        raise ValueError("job_ids must not contain duplicates")
    missing = [job_id for job_id in data.job_ids if jobs.get(job_id) is None]
    if missing:
        raise ResourceNotFound("Job", missing[0])
    return repository.create(Workflow(**data.model_dump()))


def get_workflow(workflow_id: UUID, repository: WorkflowRepository) -> Workflow:
    workflow = repository.get(workflow_id)
    if workflow is None:
        raise ResourceNotFound("Workflow", workflow_id)
    return workflow
