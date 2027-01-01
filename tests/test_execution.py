from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from types import SimpleNamespace

import pytest
import sqlalchemy as sa
from fastapi.testclient import TestClient

from queueforge.api.routes import broker
from queueforge.config import Settings
from queueforge.execution import claim, dispatch, finish, ready, reconcile, renew
from queueforge.main import create_app
from queueforge.models.entities import Job, utc_now
from queueforge.models.tables import jobs
from queueforge.repositories.sql import SQLJobRepository
from queueforge.worker import Worker
from tests.test_sql import database


class LocalQueue:
    def __init__(self):
        self.keys = {}

    def publish(self, rows):
        self.keys.update(rows)

    def pop(self):
        if self.keys:
            key = max(self.keys, key=self.keys.get)
            del self.keys[key]
            return key

    def heartbeat(self, worker, state, ttl):
        self.state = state

    def queued(self):
        return set(self.keys)

    def health(self):
        return [{"state": self.state}]


@pytest.fixture
def runtime(database, monkeypatch):
    settings = Settings(database_url=database.url.render_as_string(hide_password=False),
                        max_retries=1, backoff_seconds=30)
    monkeypatch.setattr("queueforge.main.get_settings", lambda: settings)
    app = create_app()
    queue = LocalQueue()
    app.dependency_overrides[broker] = lambda: queue
    with TestClient(app) as client:
        yield SimpleNamespace(client=client, engine=database, cfg=settings, queue=queue,
                              worker=Worker(database, queue, settings))


def test_workflow_execution(runtime):
    client = runtime.client
    api = "/api/v1"
    parent, child, cancelled = [
        client.post(api + "/jobs", json=data).json()["id"] for data in [
            {"name": "add", "payload": {"a": 4, "b": 3}},
            {"name": "echo", "priority": 10, "payload": {"ok": True}},
            {"name": "echo"}]]
    flow = client.post(api + "/workflows", json={
        "name": "flow", "job_ids": [parent, child, cancelled],
        "dependencies": [{"job_id": child, "depends_on": parent}]}).json()["id"]
    url = f"{api}/workflows/{flow}/dispatch"
    assert client.post(url).json()["requested"] == 3
    assert client.post(url).json()["requested"] == 0
    reconcile(runtime.engine, runtime.queue, runtime.cfg)
    assert client.get(api + "/queue/stats").json()["queued"] == 2
    client.delete(f"{api}/jobs/{cancelled}")
    assert runtime.worker.run_once()
    assert client.get(f"{api}/jobs/{parent}/result").json()["result"] == 7
    assert runtime.worker.run_once()
    assert client.get(f"{api}/jobs/{child}/result").json()["result"] == {"ok": True}
    assert runtime.worker.run_once()  # stale cancelled entry
    assert not runtime.worker.run_once()
    assert client.get(f"{api}/jobs/{cancelled}/result").json()["attempts"] == 0
    assert client.get(api + "/queue/stats").json()["completed"] == 2
    assert client.get(api + "/workers").json() == [{"state": "idle"}]


def submit(runtime):
    with runtime.engine.begin() as conn:
        job = SQLJobRepository(conn).create(Job(name="unknown"))
        dispatch(conn, [job.id])
        return job.id


def test_claim_race_and_recovery(runtime):
    key = submit(runtime)

    def compete(index):
        with runtime.engine.begin() as conn:
            return claim(conn, key, str(index), runtime.cfg)

    with ThreadPoolExecutor(4) as pool:
        winners = [row for row in pool.map(compete, range(4)) if row]
    assert len(winners) == 1
    old = winners[0]
    with runtime.engine.begin() as conn:
        assert renew(conn, old, runtime.cfg)
        conn.execute(jobs.update().values(lease_until=utc_now() - timedelta(seconds=1)))
        assert not finish(conn, old, runtime.cfg, "late")
    reconcile(runtime.engine, runtime.queue, runtime.cfg)
    with runtime.engine.begin() as conn:
        assert not ready(conn)
        conn.execute(jobs.update().values(retry_at=utc_now() - timedelta(seconds=1)))
        new = claim(conn, key, "other", runtime.cfg)
        assert new.attempts == 2
        assert not finish(conn, old, runtime.cfg, "stale")
        assert finish(conn, new, runtime.cfg, "accepted")
        assert not finish(conn, new, runtime.cfg, "duplicate")
        assert conn.scalar(sa.select(jobs.c.result)) == "accepted"


def test_failure_and_backoff(runtime):
    key = submit(runtime)
    runtime.cfg.max_retries = 2
    for attempt in range(1, 4):
        assert runtime.worker.run_once()
        with runtime.engine.begin() as conn:
            row = conn.execute(sa.select(jobs)).one()
            assert row.attempts == attempt and row.error == "Unknown task"
            if attempt < 3:
                assert row.status == "Pending" and not ready(conn)
                assert (row.retry_at - row.updated_at).total_seconds() == 30 * 2 ** (attempt - 1)
                conn.execute(jobs.update().values(retry_at=utc_now() - timedelta(seconds=1)))
            else:
                assert row.status == "Failed" and row.finished_at
    assert not runtime.worker.run_once()


def test_timeout(runtime):
    runtime.cfg.max_retries = 0
    key = submit(runtime)
    with runtime.engine.begin() as conn:
        row = claim(conn, key, "slow", runtime.cfg)
        conn.execute(jobs.update().values(deadline=utc_now() - timedelta(seconds=1)))
        assert not renew(conn, row, runtime.cfg)
    reconcile(runtime.engine, runtime.queue, runtime.cfg)
    with runtime.engine.begin() as conn:
        assert conn.scalar(sa.select(jobs.c.error)) == "Execution timeout"
