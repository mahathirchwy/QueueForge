"""Versioned API routes."""

import logging
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy import select

from queueforge.execution import dispatch, eligible, now
from queueforge.models.tables import jobs as job_table
from queueforge.queue import RedisQueue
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


def connection(repo: Jobs):
    if not isinstance(repo, SQLJobRepository):
        raise HTTPException(503, "Execution requires a database")
    return repo.connection


def broker(request: Request):
    try:
        from redis.exceptions import RedisError
        queue = RedisQueue(request.app.state.settings)
    except ImportError:
        raise HTTPException(503, "Install redis-py")
    try:
        yield queue
    except RedisError:
        raise HTTPException(503, "Redis unavailable")
    finally:
        queue.client.close()


@router.post("/jobs/{job_id}/dispatch", status_code=202, tags=["execution"])
def dispatch_job(job_id: UUID, repository: Jobs, conn=Depends(connection)):
    job = get_job(job_id, repository)
    if job.status != "Pending":
        raise ValueError("Only pending jobs can be dispatched")
    return {"requested": dispatch(conn, [job_id])}


@router.post("/workflows/{workflow_id}/dispatch", status_code=202, tags=["execution"])
def dispatch_workflow(workflow_id: UUID, repository: Workflows, conn=Depends(connection)):
    workflow = get_workflow(workflow_id, repository)
    return {"requested": dispatch(conn, workflow.job_ids)}


@router.get("/jobs/{job_id}/result", tags=["execution"])
def job_result(job_id: UUID, repository: Jobs, conn=Depends(connection)):
    get_job(job_id, repository)
    fields = ("id", "status", "requested_at", "attempts", "started_at", "finished_at",
              "retry_at", "worker_id", "result", "error")
    return dict(conn.execute(select(*(job_table.c[field] for field in fields))
                             .where(job_table.c.id == job_id)).mappings().one())


@router.get("/workers", tags=["execution"])
def workers(queue=Depends(broker)):
    return list(queue.health())


@router.get("/queue/stats", tags=["execution"])
def statistics(conn=Depends(connection), queue=Depends(broker)):
    counts = dict.fromkeys(("queued", "awaiting_publish", "pending", "running",
                            "completed", "failed", "cancelled"), 0)
    queued = queue.queued()
    snapshot = select(job_table.c.id, job_table.c.status, eligible(now(conn)))
    for key, state, runnable in conn.execute(snapshot):
        bucket = state.lower()
        if runnable:
            bucket = "queued" if key in queued else "awaiting_publish"
        counts[bucket] += 1
    return counts
