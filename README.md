# QueueForge

QueueForge is a job orchestration platform in early development. Phase 1 provides an HTTP API for creating and tracking jobs and workflows. It does not execute jobs or provide distributed execution.

## Phase 1 architecture

```text
queueforge/
  api/            FastAPI routes and error handlers
  models/         Domain entities and execution status
  schemas/        Validated API request and response models
  services/       Job and workflow use cases
  repositories/   Repository contracts and in-memory adapters
  config.py       Environment-based settings
  main.py         FastAPI application factory
tests/
  api/            HTTP integration tests
  unit/           Repository and service tests
```

Routes depend on repository protocols. The current thread-safe in-memory repositories are created when the application starts, so data is lost at process restart. A workflow contains references to existing jobs; this phase does not schedule or run them.

## Local setup (Windows PowerShell)

From the repository root:

```powershell
py -3 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
pip install -r requirements-dev.txt
Copy-Item .env.example .env
uvicorn queueforge.main:app --reload
```

The API listens at `http://127.0.0.1:8000`. Interactive Swagger documentation is at `http://127.0.0.1:8000/docs`; ReDoc is at `/redoc`. Run the test suite with:

```powershell
pytest
```

Configuration is read from environment variables and an optional local `.env` file. Available settings are `QUEUEFORGE_APP_NAME`, `QUEUEFORGE_API_PREFIX`, and `QUEUEFORGE_LOG_LEVEL`.

## API

All API routes use the `/api/v1` prefix. Job priorities are integers from 1 through 10 (default 5). Jobs and workflows start in `Pending`; supported status values are `Pending`, `Running`, `Completed`, `Failed`, and `Cancelled`. Phase 1 only creates pending jobs and changes a pending job to cancelled when it is deleted. Cancelling a non-pending job returns `409`.

Create a job:

```powershell
$job = Invoke-RestMethod -Method Post -Uri http://127.0.0.1:8000/api/v1/jobs `
  -ContentType 'application/json' `
  -Body '{"name":"send report","payload":{"destination":"ops"},"priority":5}'
$job
```

List or fetch jobs:

```powershell
Invoke-RestMethod http://127.0.0.1:8000/api/v1/jobs
Invoke-RestMethod "http://127.0.0.1:8000/api/v1/jobs/$($job.id)"
```

Create a workflow from existing job IDs:

```powershell
$body = @{ name = 'daily report'; job_ids = @($job.id); priority = 5 } | ConvertTo-Json
$workflow = Invoke-RestMethod -Method Post -Uri http://127.0.0.1:8000/api/v1/workflows `
  -ContentType 'application/json' -Body $body
Invoke-RestMethod http://127.0.0.1:8000/api/v1/workflows
Invoke-RestMethod "http://127.0.0.1:8000/api/v1/workflows/$($workflow.id)"
```

Delete a pending job to cancel it (the record remains available with `Cancelled` status):

```powershell
Invoke-RestMethod -Method Delete "http://127.0.0.1:8000/api/v1/jobs/$($job.id)"
```

`GET /health` returns `{"status":"ok"}`. Errors have a consistent shape, for example:

```json
{"error":{"code":"not_found","message":"Job '…' was not found"}}
```

Validation errors use HTTP 422 and include a `details` array. The API also serves its OpenAPI schema at `/openapi.json`.
