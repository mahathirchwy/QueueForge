from uuid import uuid4

import pytest

from queueforge.models.entities import Dependency, ExecutionStatus, Job, Workflow
from queueforge.services.scheduling import priority_order, schedule


def test_priority_fifo():
    a, b, c = [Job(name=str(p), priority=p) for p in (3, 9, 3)]
    assert priority_order([a, b, c]) == [b, a, c]


def graph(jobs, pairs):
    return Workflow(name="flow", job_ids=[j.id for j in jobs], dependencies=[
        Dependency(job_id=child.id, depends_on=parent.id) for parent, child in pairs
    ])


def test_kahn_fifo_and_join():
    a, b, c, d = [Job(name=name) for name in "abcd"]
    flow = graph([d, c, a, b], [(a, c), (c, d), (b, d)])
    assert schedule(flow, [a, b, c, d]) == ([a.id, b.id, c.id, d.id], [a, b])


@pytest.mark.parametrize("status", list(ExecutionStatus))
def test_join_requires_every_success(status):
    a = Job(name="a", status=status)
    b = Job(name="b", status="Completed")
    c = Job(name="c")
    _, ready = schedule(graph([a, b, c], [(a, c), (b, c)]), [a, b, c])
    assert ready == {"Pending": [a], "Completed": [c]}.get(status, [])


def test_invalid_graphs():
    a, b = Job(name="a"), Job(name="b")
    for pairs in [[(a, b), (b, a)], [(a, a)], [(a, b), (a, b)], [(a, Job(name="outside"))]]:
        with pytest.raises(ValueError):
            schedule(graph([a, b], pairs), [a, b])
    with pytest.raises(ValueError, match="Missing"):
        schedule(Workflow(name="missing", job_ids=[uuid4()]), [])
