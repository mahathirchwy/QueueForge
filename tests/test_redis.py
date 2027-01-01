"""Opt-in live redis-py tests. Only keys under a unique prefix are removed."""
import os
from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4

import pytest

from queueforge.config import Settings
from queueforge.queue import RedisQueue
from queueforge.worker import Worker
from queueforge.execution import dispatch
from queueforge.models.entities import Job
from queueforge.repositories.sql import SQLJobRepository
from tests.test_sql import database


pytestmark = pytest.mark.redis


@pytest.fixture
def queue():
    url = os.getenv("QUEUEFORGE_TEST_REDIS_URL")
    if not url:
        pytest.skip("Set QUEUEFORGE_TEST_REDIS_URL")
    queue = RedisQueue(Settings(redis_url=url, redis_prefix=uuid4().hex))
    try:
        yield queue
    finally:
        queue.client.delete(*queue.keys, queue.workers + "test")
        queue.client.close()


def test_priority_fifo_atomic_pop_and_health(queue):
    a, b, c = uuid4(), uuid4(), uuid4()
    queue.publish([(a, 1), (b, 10), (c, 10), (a, 1)])
    assert [queue.pop(), queue.pop()] == [b, c]
    with ThreadPoolExecutor(8) as pool:
        results = list(pool.map(lambda _: queue.pop(), range(16)))
    assert results.count(a) == 1 and results.count(None) == 15
    queue.heartbeat("test", "idle", 15)
    assert list(queue.health()) == [{"worker_id": "test", "state": "idle"}]
    queue.offline("test")
    assert not list(queue.health())


def test_two_workers_share_queue(queue, database):
    with database.begin() as conn:
        repo = SQLJobRepository(conn)
        ids = [repo.create(Job(name="echo", payload={"i": i})).id for i in range(3)]
        dispatch(conn, ids)
    workers = [Worker(database, queue, Settings(timeout_seconds=60)) for _ in range(2)]

    def drain(worker):
        try:
            while worker.run_once():
                pass
        finally:
            queue.offline(worker.id)

    with ThreadPoolExecutor(2) as pool:
        list(pool.map(drain, workers))
    from queueforge.models.tables import jobs
    with database.connect() as conn:
        rows = conn.execute(jobs.select()).all()
        assert len(rows) == 3
        assert all(row.attempts == 1 and row.status == "Completed" for row in rows)
        assert {row.result["i"] for row in rows} == {0, 1, 2}
