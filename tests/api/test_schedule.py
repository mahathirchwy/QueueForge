def test_workflow_schedule(client):
    base = "/api/v1/workflows"
    a, b, c = [
        client.post("/api/v1/jobs", json={"name": "task", "priority": p}).json()["id"]
        for p in (6, 10, 4)
    ]
    body = {"name": "flow", "job_ids": [b, c, a], "dependencies": [{"job_id": b, "depends_on": a}]}
    response = client.post(base, json=body)
    assert response.status_code == 201
    url = base + "/" + response.json()["id"]
    assert client.get(url + "/execution-order").json() == [a, b, c]
    assert [j["id"] for j in client.get(url + "/runnable-jobs").json()] == [a, c]
    client.delete("/api/v1/jobs/" + a)
    assert [j["id"] for j in client.get(url + "/runnable-jobs").json()] == [c]
    body["dependencies"].append({"job_id": a, "depends_on": b})
    assert client.post(base, json=body).json()["error"]["code"] == "invalid_operation"
    assert len(client.get(base).json()) == 1
    body["dependencies"] = [{}]
    assert client.post(base, json=body).status_code == 422
