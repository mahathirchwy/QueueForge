"""Workflow-local priority scheduling. Higher numbers run first."""

from heapq import heappop, heappush
from uuid import UUID

from queueforge.models.entities import ExecutionStatus, Job, Workflow


def priority_order(jobs: list[Job]) -> list[Job]:
    heap = []
    for index, job in enumerate(jobs):
        heappush(heap, (-job.priority, index, job))
    return [heappop(heap)[2] for _ in range(len(heap))]


def schedule(workflow: Workflow, jobs: list[Job]) -> tuple[list[UUID], list[Job]]:
    """Return the full Kahn order and a snapshot of currently runnable jobs."""
    members = workflow.job_ids
    by_id = {job.id: job for job in jobs}
    if len(set(members)) != len(members):
        raise ValueError("job_ids must not contain duplicates")
    if not by_id.keys() >= set(members):
        raise ValueError("Missing workflow job")
    children = {key: [] for key in members}
    degree = dict.fromkeys(members, 0)
    blocked = set()
    if len(set(workflow.dependencies)) != len(workflow.dependencies):
        raise ValueError("Duplicate dependency")
    for edge in workflow.dependencies:
        parent, child = edge.depends_on, edge.job_id
        if parent not in degree or child not in degree:
            raise ValueError("Dependency endpoints must belong to this workflow")
        children[parent].append(child)
        degree[child] += 1
        if by_id[parent].status != ExecutionStatus.COMPLETED:
            blocked.add(child)

    ready = []
    sequence = 0

    def enqueue(key: UUID) -> None:
        nonlocal sequence
        heappush(ready, (-by_id[key].priority, sequence, key))
        sequence += 1

    for key in members:
        if degree[key] == 0:
            enqueue(key)
    order = []
    while ready:
        key = heappop(ready)[2]
        order.append(key)
        for child in children[key]:
            degree[child] -= 1
            if degree[child] == 0:
                enqueue(child)
    if len(order) != len(members):
        raise ValueError("Workflow dependencies contain a cycle")
    runnable = [
        by_id[key] for key in members
        if key not in blocked and by_id[key].status == ExecutionStatus.PENDING
    ]
    return order, priority_order(runnable)
