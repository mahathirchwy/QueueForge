from uuid import uuid4


def test_health_and_openapi(client) -> None:
    assert client.get("/health").json() == {"status": "ok"}
    spec = client.get("/openapi.json").json()
    assert "/api/v1/jobs" in spec["paths"]
    assert "/api/v1/workflows/{workflow_id}" in spec["paths"]


def test_job_create_list_get_and_cancel(client) -> None:
    created = client.post("/api/v1/jobs", json={"name": "send report", "payload": {"to": "ops"}, "priority": 8})
    assert created.status_code == 201
    job = created.json()
    assert job["status"] == "Pending"
    assert job["priority"] == 8
    assert client.get("/api/v1/jobs").json() == [job]
    assert client.get(f"/api/v1/jobs/{job['id']}").json() == job

    cancelled = client.delete(f"/api/v1/jobs/{job['id']}")
    assert cancelled.status_code == 200
    assert cancelled.json()["status"] == "Cancelled"
    assert client.get(f"/api/v1/jobs/{job['id']}").json()["status"] == "Cancelled"


def test_job_validation_errors_are_consistent(client) -> None:
    response = client.post("/api/v1/jobs", json={"name": "", "priority": 11, "unexpected": True})
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "validation_error"
    assert "details" in response.json()["error"]


def test_job_missing_and_malformed_ids(client) -> None:
    missing = client.get(f"/api/v1/jobs/{uuid4()}")
    assert missing.status_code == 404
    assert missing.json()["error"]["code"] == "not_found"
    malformed = client.get("/api/v1/jobs/not-a-uuid")
    assert malformed.status_code == 422
    assert malformed.json()["error"]["code"] == "validation_error"


def test_cannot_cancel_running_job(client) -> None:
    # Execution state can be constructed at the repository boundary for this edge case.
    from queueforge.models.entities import ExecutionStatus, Job

    client.app.state.job_repository.create(Job(name="running", status=ExecutionStatus.RUNNING))
    job = client.app.state.job_repository.list()[0]
    response = client.delete(f"/api/v1/jobs/{job.id}")
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "invalid_operation"


def test_workflow_create_list_get_and_validation(client) -> None:
    job = client.post("/api/v1/jobs", json={"name": "step one"}).json()
    created = client.post("/api/v1/workflows", json={"name": "pipeline", "job_ids": [job["id"]]})
    assert created.status_code == 201
    workflow = created.json()
    assert workflow["status"] == "Pending"
    assert workflow["job_ids"] == [job["id"]]
    assert client.get("/api/v1/workflows").json() == [workflow]
    assert client.get(f"/api/v1/workflows/{workflow['id']}").json() == workflow

    missing = client.post("/api/v1/workflows", json={"name": "bad ref", "job_ids": [str(uuid4())]})
    assert missing.status_code == 404
    assert missing.json()["error"]["code"] == "not_found"


def test_workflow_duplicate_ids_conflict_and_unknown_fields_rejected(client) -> None:
    job = client.post("/api/v1/jobs", json={"name": "step"}).json()
    duplicate = client.post("/api/v1/workflows", json={"name": "bad", "job_ids": [job["id"], job["id"]]})
    assert duplicate.status_code == 409
    assert duplicate.json()["error"]["code"] == "invalid_operation"
    unknown = client.post("/api/v1/workflows", json={"name": "bad", "unexpected": 1})
    assert unknown.status_code == 422
    assert unknown.json()["error"]["code"] == "validation_error"


def test_workflow_missing_and_malformed_ids(client) -> None:
    assert client.get(f"/api/v1/workflows/{uuid4()}").status_code == 404
    malformed = client.get("/api/v1/workflows/nope")
    assert malformed.status_code == 422
    assert malformed.json()["error"]["code"] == "validation_error"
