# QueueForge

QueueForge is a job orchestration platform in early development. Phase 2 provides an HTTP API for creating and tracking jobs and workflows. It does not execute jobs or provide distributed execution.

## Architecture

```text
queueforge/
  api/            FastAPI routes and error handlers
  models/         Domain entities and execution status
  schemas/        Validated API request and response models
  services/       Job and workflow use cases and scheduling
  repositories/   Repository contracts and in-memory and SQL adapters
  config.py       Environment-based settings
  main.py         FastAPI application factory
tests/
  api/            HTTP integration tests
  unit/           Repository and service tests
```

Routes depend on the original repository protocols. Without `QUEUEFORGE_DATABASE_URL`, each application uses its own thread-safe in-memory repositories and loses data at restart. With a PostgreSQL URL, both SQLAlchemy 2 Core repositories share one connection and transaction per request. Successful requests commit before the response is sent. Exceptions roll back all writes. Direct repository callers use `with engine.begin() as connection`.

Alembic manages four tables. Jobs store JSON payloads and workflows store their metadata. Ordered `workflow_jobs` rows allow reuse of jobs across workflows. Both endpoints of each `job_dependencies` edge reference membership in the same workflow through composite foreign keys. Unique positions preserve input order. Checks reject invalid priorities, statuses, blank names and self-edges. The service checks longer cycles before writing. Job status is shared across workflows.

## Local setup (Windows PowerShell)

Run from the repository root with Python 3.11 or newer. The commands use the virtual environment directly.

```powershell
if (!(Test-Path .venv)) { py -3 -m venv .venv }
$python = '.\.venv\Scripts\python.exe'
& $python -m pip install -r requirements-dev.txt
if (!(Test-Path .env)) { Copy-Item .env.example .env }
& $python -m pytest -m 'not postgres'
```

For persistence, install and start PostgreSQL with its command-line tools on PATH. On a fresh local server, run these once using the postgres administrator. Choose a password for the new role when prompted. Skip creation for existing resources.

```powershell
createuser -h localhost -U postgres -P queueforge
createdb -h localhost -U postgres -O queueforge queueforge
createdb -h localhost -U postgres -O queueforge queueforge_test
```

Set connection URLs in this PowerShell session. Enter the queueforge role password. The test suite reads its URL only from the process environment.

```powershell
$cred = Get-Credential -UserName queueforge -Message 'Local PostgreSQL password'
$pw = [uri]::EscapeDataString($cred.GetNetworkCredential().Password)
$env:QUEUEFORGE_DATABASE_URL = "postgresql+psycopg://queueforge:$pw@localhost:5432/queueforge"
$env:QUEUEFORGE_TEST_DATABASE_URL = "postgresql+psycopg://queueforge:$pw@localhost:5432/queueforge_test"
& $python -m alembic upgrade head
& $python -m alembic current
& $python -m pytest
& $python -m uvicorn queueforge.main:app --reload
```

Run only the four PostgreSQL cases with `& $python -m pytest -m postgres -v`. They cover round trips, invalid priority rollback, nonmember dependency rollback and cancellation across restarts. Each uses a temporary schema in the dedicated database and requires CREATE permission. They skip without the test URL. The same tests also run against temporary SQLite files for local coverage. To undo the initial migration on a disposable database, `& $python -m alembic downgrade base` drops all QueueForge tables and their data.

For in-memory mode skip database setup and run the same uvicorn command with the database URL unset in both the shell and .env. Swagger is at http://127.0.0.1:8000/docs and ReDoc at /redoc. Application settings also include `QUEUEFORGE_APP_NAME`, `QUEUEFORGE_API_PREFIX` and `QUEUEFORGE_LOG_LEVEL`.

## API

All API routes use the `/api/v1` prefix. Job priorities are integers from 1 through 10 (default 5). Jobs and workflows start in `Pending`; supported status values are `Pending`, `Running`, `Completed`, `Failed`, and `Cancelled`. The API only creates pending jobs and changes a pending job to cancelled when it is deleted. Cancelling a non-pending job returns `409`.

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

## Workflow scheduling

Run this after creating a pending job as above. Each optional dependency means that job_id waits for depends_on. Both must occur in job_ids.

```powershell
$api = 'http://127.0.0.1:8000/api/v1'
$first = Invoke-RestMethod -Method Post -Uri "$api/jobs" -ContentType 'application/json' -Body '{"name":"prepare"}'
$body = @{
  name = 'report'
  job_ids = @($first.id, $job.id)
  dependencies = @(@{job_id = $job.id; depends_on = $first.id})
} | ConvertTo-Json -Depth 5
$flow = Invoke-RestMethod -Method Post -Uri "$api/workflows" -ContentType 'application/json' -Body $body
Invoke-RestMethod "$api/workflows/$($flow.id)/execution-order"
Invoke-RestMethod "$api/workflows/$($flow.id)/runnable-jobs"
```

Execution order returns all job UUIDs regardless of status. Kahn's algorithm queues zero-indegree jobs, removes one at a time and queues each successor when its last incoming edge is removed. Unprocessed vertices indicate a cycle. A heapq min-heap uses negative priority (10 first) and increasing enqueue sequence for FIFO ties. Initial ties follow job_ids, and simultaneous releases follow dependency input order.

Runnable jobs returns pending job objects whose direct prerequisites are all Completed, ordered by priority then job_ids. Failed, cancelled, running and pending prerequisites block their dependents. These reads never change state. No worker or completion endpoint is included. Empty workflows yield empty arrays. Unknown member IDs return 404. Duplicate members or edges, out-of-workflow endpoints and cycles return 409. Malformed input returns 422.

For V jobs and E edges, graph construction and dependency checks take O(V + E). Each heap insertion or removal costs O(log V) worst case. The complete schedule takes O(E + V log V) time and O(V + E) space excluding payloads and database I/O. The SQL implementation currently reads each member job separately.
