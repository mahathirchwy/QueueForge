"""Workflow use cases."""

from uuid import UUID

from queueforge.models.entities import Job, Workflow
from queueforge.repositories.base import JobRepository, WorkflowRepository
from queueforge.schemas.workflows import WorkflowCreate
from queueforge.services.jobs import ResourceNotFound, get_job
from queueforge.services.scheduling import schedule


def create_workflow(data: WorkflowCreate, repository: WorkflowRepository, jobs: JobRepository) -> Workflow:
    if len(data.job_ids) != len(set(data.job_ids)):
        raise ValueError("job_ids must not contain duplicates")
    workflow = Workflow(**data.model_dump())
    workflow_schedule(workflow, jobs)
    return repository.create(workflow)


def workflow_schedule(workflow: Workflow, jobs: JobRepository) -> tuple[list[UUID], list[Job]]:
    return schedule(workflow, [get_job(key, jobs) for key in workflow.job_ids])


def get_workflow(workflow_id: UUID, repository: WorkflowRepository) -> Workflow:
    workflow = repository.get(workflow_id)
    if workflow is None:
        raise ResourceNotFound("Workflow", workflow_id)
    return workflow
