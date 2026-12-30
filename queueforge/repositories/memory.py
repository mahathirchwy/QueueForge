"""Thread-safe in-memory repository implementations."""

from threading import RLock
from uuid import UUID

from queueforge.models.entities import Job, Workflow


class InMemoryJobRepository:
    def __init__(self) -> None:
        self._items: dict[UUID, Job] = {}
        self._lock = RLock()

    def create(self, job: Job) -> Job:
        with self._lock:
            self._items[job.id] = job
        return job

    def get(self, job_id: UUID) -> Job | None:
        with self._lock:
            return self._items.get(job_id)

    def list(self) -> list[Job]:
        with self._lock:
            return sorted(self._items.values(), key=lambda item: (item.created_at, str(item.id)))

    def save(self, job: Job) -> Job:
        with self._lock:
            if job.id not in self._items:
                raise KeyError(job.id)
            self._items[job.id] = job
        return job


class InMemoryWorkflowRepository:
    def __init__(self) -> None:
        self._items: dict[UUID, Workflow] = {}
        self._lock = RLock()

    def create(self, workflow: Workflow) -> Workflow:
        with self._lock:
            self._items[workflow.id] = workflow
        return workflow

    def get(self, workflow_id: UUID) -> Workflow | None:
        with self._lock:
            return self._items.get(workflow_id)

    def list(self) -> list[Workflow]:
        with self._lock:
            return sorted(self._items.values(), key=lambda item: (item.created_at, str(item.id)))
