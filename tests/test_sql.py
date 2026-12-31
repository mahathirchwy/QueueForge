"""Run identical repository checks on temporary SQLite and opt-in PostgreSQL."""

import os
from uuid import uuid4

import pytest
import sqlalchemy as sa
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient

from queueforge.config import Settings
from queueforge.main import create_app
from queueforge.models.entities import Dependency, Job, Workflow
from queueforge.repositories.sql import SQLJobRepository, SQLWorkflowRepository


@pytest.fixture(params=["sqlite", pytest.param("postgres", marks=pytest.mark.postgres)])
def database(request, tmp_path):
    admin = None
    if request.param == "postgres":
        value = os.getenv("QUEUEFORGE_TEST_DATABASE_URL")
        if not value:
            pytest.skip("Set QUEUEFORGE_TEST_DATABASE_URL to run PostgreSQL tests")
        url = sa.make_url(value)
        assert url.get_backend_name() == "postgresql"
        admin = sa.create_engine(url)
        schema = "qf_test_" + uuid4().hex
        with admin.begin() as conn:
            conn.execute(sa.schema.CreateSchema(schema))
        url = url.update_query_dict({"options": "-csearch_path=" + schema})
    else:
        url = sa.make_url("sqlite:///" + str(tmp_path / "test.db"))
    engine = sa.create_engine(url)
    if admin is None:
        @sa.event.listens_for(engine, "connect")
        def enable_fk(dbapi, record):
            dbapi.execute("PRAGMA foreign_keys=ON")

    config = Config("alembic.ini")
    config.attributes["url"] = url
    try:
        command.upgrade(config, "head")
        yield engine
        command.downgrade(config, "base")
    finally:
        engine.dispose()
        if admin is not None:
            with admin.begin() as conn:
                conn.execute(sa.schema.DropSchema(schema, cascade=True))
            admin.dispose()


def test_round_trip(database):
    a, b = Job(name="a", payload={"args": [1]}), Job(name="b")
    flow = Workflow(name="flow", job_ids=[b.id, a.id],
                    dependencies=[Dependency(job_id=b.id, depends_on=a.id)])
    with database.begin() as conn:
        jobs = SQLJobRepository(conn)
        jobs.create(a)
        jobs.create(b)
        SQLWorkflowRepository(conn).create(flow)
    with database.begin() as conn:
        jobs = SQLJobRepository(conn)
        assert jobs.get(a.id).payload == a.payload
        assert len(jobs.list()) == 2
        flows = SQLWorkflowRepository(conn)
        assert flows.get(flow.id).job_ids == flow.job_ids
        assert flows.list()[0].dependencies == flow.dependencies
        if database.dialect.name == "postgresql":
            assert flows.get(flow.id) == flow
            assert jobs.get(a.id) == a


def test_invalid_priority_rolls_back(database):
    job = Job(name="first")
    with pytest.raises(sa.exc.IntegrityError):
        with database.begin() as conn:
            jobs = SQLJobRepository(conn)
            jobs.create(job)
            jobs.create(Job(name="bad", priority=11))
    with database.connect() as conn:
        assert SQLJobRepository(conn).get(job.id) is None


def test_nonmember_dependency_rolls_back(database):
    a, b = Job(name="a"), Job(name="b")
    flow = Workflow(name="bad", job_ids=[a.id],
                    dependencies=[Dependency(job_id=a.id, depends_on=b.id)])
    with pytest.raises(sa.exc.IntegrityError):
        with database.begin() as conn:
            SQLJobRepository(conn).create(a)
            SQLJobRepository(conn).create(b)
            SQLWorkflowRepository(conn).create(flow)
    with database.connect() as conn:
        assert SQLWorkflowRepository(conn).get(flow.id) is None


def test_api_restart(database, monkeypatch):
    settings = Settings(database_url=database.url.render_as_string(hide_password=False))
    monkeypatch.setattr("queueforge.main.get_settings", lambda: settings)
    with TestClient(create_app()) as client:
        key = client.post("/api/v1/jobs", json={"name": "task"}).json()["id"]
        assert client.delete("/api/v1/jobs/" + key).status_code == 200
    with TestClient(create_app()) as client:
        assert client.get("/api/v1/jobs/" + key).json()["status"] == "Cancelled"
