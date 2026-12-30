from uuid import uuid4

import pytest

from queueforge.models.entities import Job, Workflow
from queueforge.repositories.memory import InMemoryJobRepository, InMemoryWorkflowRepository


def test_job_repository_create_get_list_and_save() -> None:
    repository = InMemoryJobRepository()
    job = Job(name="unit job")
    repository.create(job)
    assert repository.get(job.id) == job
    assert repository.list() == [job]

    updated = job.model_copy(update={"name": "updated"})
    assert repository.save(updated) == updated
    assert repository.get(job.id) == updated


def test_job_repository_save_requires_existing_item() -> None:
    with pytest.raises(KeyError):
        InMemoryJobRepository().save(Job(id=uuid4(), name="missing"))


def test_workflow_repository_create_get_list() -> None:
    repository = InMemoryWorkflowRepository()
    workflow = Workflow(name="unit workflow")
    repository.create(workflow)
    assert repository.get(workflow.id) == workflow
    assert repository.list() == [workflow]
