"""Versioned API routes."""

import logging
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Request, status

from queueforge.models.entities import Job, Workflow
from queueforge.repositories.base import JobRepository, WorkflowRepository
from queueforge.schemas.jobs import JobCreate, JobRead
from queueforge.schemas.workflows import WorkflowCreate, WorkflowRead
from queueforge.services.jobs import cancel_job, create_job, get_job
from queueforge.services.workflows import create_workflow, get_workflow, workflow_schedule
from queueforge.repositories.sql import SQLJobRepository, SQLWorkflowRepository

logger = logging.getLogger("queueforge.api")
router = APIRouter()
health_router = APIRouter()


def repositories(request: Request):
    state = request.app.state
    if state.engine is None:
        yield state.job_repository, state.workflow_repository
    else:
        with state.engine.begin() as connection:
            yield SQLJobRepository(connection), SQLWorkflowRepository(connection)


# FastAPI caches this dependency per request and commits before sending the response.
Repositories = Annotated[
    tuple[JobRepository, WorkflowRepository], Depends(repositories, scope="function")
]


def job_repository(pair: Repositories) -> JobRepository:
    return pair[0]


def workflow_repository(pair: Repositories) -> WorkflowRepository:
    return pair[1]


Jobs = Annotated[JobRepository, Depends(job_repository)]
Workflows = Annotated[WorkflowRepository, Depends(workflow_repository)]


@health_router.get("/health", tags=["health"])
def health() -> dict[str, str]:
    return {"status": "ok"}


@router.post("/jobs", response_model=JobRead, status_code=status.HTTP_201_CREATED, tags=["jobs"])
def post_job(data: JobCreate, repository: Jobs) -> Job:
    job = create_job(data, repository)
    logger.info("job created", extra={"job_id": str(job.id), "priority": job.priority})
    return job


@router.get("/jobs", response_model=list[JobRead], tags=["jobs"])
def list_jobs(repository: Jobs) -> list[Job]:
    return repository.list()


@router.get("/jobs/{job_id}", response_model=JobRead, tags=["jobs"])
def read_job(job_id: UUID, repository: Jobs) -> Job:
    return get_job(job_id, repository)


@router.delete("/jobs/{job_id}", response_model=JobRead, tags=["jobs"])
def delete_job(job_id: UUID, repository: Jobs) -> Job:
    job = cancel_job(job_id, repository)
    logger.info("job cancelled", extra={"job_id": str(job.id)})
    return job


@router.post("/workflows", response_model=WorkflowRead, status_code=status.HTTP_201_CREATED, tags=["workflows"])
def post_workflow(data: WorkflowCreate, repository: Workflows, jobs: Jobs) -> Workflow:
    workflow = create_workflow(data, repository, jobs)
    logger.info("workflow created", extra={"workflow_id": str(workflow.id), "job_count": len(workflow.job_ids)})
    return workflow


@router.get("/workflows", response_model=list[WorkflowRead], tags=["workflows"])
def list_workflows(repository: Workflows) -> list[Workflow]:
    return repository.list()


@router.get("/workflows/{workflow_id}", response_model=WorkflowRead, tags=["workflows"])
def read_workflow(workflow_id: UUID, repository: Workflows) -> Workflow:
    return get_workflow(workflow_id, repository)


@router.get("/workflows/{workflow_id}/execution-order", tags=["workflows"])
def execution_order(workflow_id: UUID, repository: Workflows, jobs: Jobs) -> list[UUID]:
    order, _ = workflow_schedule(get_workflow(workflow_id, repository), jobs)
    return order


@router.get("/workflows/{workflow_id}/runnable-jobs", response_model=list[JobRead], tags=["workflows"])
def runnable_jobs(workflow_id: UUID, repository: Workflows, jobs: Jobs) -> list[Job]:
    _, runnable = workflow_schedule(get_workflow(workflow_id, repository), jobs)
    return runnable
