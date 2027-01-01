# QueueForge

QueueForge Phase 3 runs allowlisted jobs with FastAPI, PostgreSQL and Redis. Creating a job saves a draft. Dispatch it explicitly once its dependencies are defined.

## Architecture

```text
queueforge/
  api/            FastAPI routes and error handlers
  models/         Domain entities and execution status
  schemas/        Validated API request and response models
  services/       Job and workflow use cases and scheduling
  repositories/   Repository contracts and in-memory and SQL adapters
  config.py       Environment-based settings
  execution.py    Dispatch, dependency checks, SQL leases and retries
  queue.py        Queue protocol and redis-py adapter
  worker.py       Worker process and handler supervision
  tasks.py        Trusted task registry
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
$env:QUEUEFORGE_DATABASE_URL = "postgresql+psycopg://queueforge:${pw}@localhost:5432/queueforge"
$env:QUEUEFORGE_TEST_DATABASE_URL = "postgresql+psycopg://queueforge:${pw}@localhost:5432/queueforge_test"
& $python -m alembic upgrade head
& $python -m alembic current
& $python -m pytest
& $python -m uvicorn queueforge.main:app --reload
```

Run the PostgreSQL cases with `& $python -m pytest -m postgres -v`. They cover round trips, invalid priority rollback, nonmember dependency rollback and cancellation across restarts. Each uses a temporary schema in the dedicated database and requires CREATE permission. They skip without the test URL. The same tests also run against temporary SQLite files for local coverage. To undo the initial migration on a disposable database, `& $python -m alembic downgrade base` drops all QueueForge tables and their data.

For in-memory mode skip database setup and run the same uvicorn command with the database URL unset in both the shell and .env. Swagger is at http://127.0.0.1:8000/docs and ReDoc at /redoc. Application settings also include `QUEUEFORGE_APP_NAME`, `QUEUEFORGE_API_PREFIX` and `QUEUEFORGE_LOG_LEVEL`.

## Redis and workers on Windows

Use a standalone Redis 6+ server on loopback. For example, with Ubuntu already installed in WSL, run these commands in PowerShell.

```powershell
wsl -d Ubuntu -- sudo apt-get update
wsl -d Ubuntu -- sudo apt-get install -y redis-server
wsl -d Ubuntu -- sudo service redis-server start
wsl -d Ubuntu -- redis-cli ping
Test-NetConnection localhost -Port 6379
```

Expect PONG and a successful TCP test. The default is redis://localhost:6379/0. Configure QUEUEFORGE_REDIS_URL and QUEUEFORGE_REDIS_PREFIX in the ignored .env file if needed. Give each deployment a distinct prefix. Use a dedicated Redis instance with no key eviction. Keep both services private. Never check credentials into source control.

All processes need the same settings. Put QUEUEFORGE_DATABASE_URL in your local .env or repeat the credential prompt and database assignment above in each shell. After installing requirements and upgrading to migration 0002, start each line in a separate PowerShell terminal at the repository root.

```powershell
.\.venv\Scripts\python.exe -m uvicorn queueforge.main:app --reload
.\.venv\Scripts\python.exe -m queueforge.worker
.\.venv\Scripts\python.exe -m queueforge.worker
```

Each worker has a unique ID and supervises one spawned handler at a time. Ctrl+C stops polling after the current attempt. In-memory mode still supports the original endpoints. Execution requires SQL, and Redis inspection requires redis-py and a reachable server.

## API

All API routes use the `/api/v1` prefix. Job priorities are integers from 1 through 10 (default 5). Jobs and workflows start in `Pending`; supported status values are `Pending`, `Running`, `Completed`, `Failed`, and `Cancelled`. Deleting a pending job cancels it, including while queued or waiting for a retry. Cancelling a non-pending job returns `409`.

Create a job:

```powershell
$job = Invoke-RestMethod -Method Post -Uri http://127.0.0.1:8000/api/v1/jobs `
  -ContentType 'application/json' `
  -Body '{"name":"echo","payload":{"destination":"ops"},"priority":5}'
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
$first = Invoke-RestMethod -Method Post -Uri "$api/jobs" -ContentType 'application/json' -Body '{"name":"echo"}'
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

Runnable jobs returns pending job objects whose direct prerequisites are all Completed, ordered by priority then job_ids. Failed, cancelled, running and pending prerequisites block their dependents. These reads never change state. Empty workflows yield empty arrays. Unknown member IDs return 404. Duplicate members or edges, out-of-workflow endpoints and cycles return 409. Malformed input returns 422.

For V jobs and E edges, graph construction and dependency checks take O(V + E). Each heap insertion or removal costs O(log V) worst case. The complete schedule takes O(E + V log V) time and O(V + E) space excluding payloads and database I/O. The SQL implementation currently reads each member job separately.

## Running jobs

Use a fresh job for each run. The job name selects a function in queueforge/tasks.py. The add handler accepts integer a and b, and echo returns the payload unchanged. Unknown names fail. Payloads never select imports, commands or expressions.

```powershell
$api = 'http://127.0.0.1:8000/api/v1'
$addition = Invoke-RestMethod -Method Post -Uri "$api/jobs" -ContentType 'application/json' -Body '{"name":"add","priority":9,"payload":{"a":19,"b":23}}'
Invoke-RestMethod -Method Post -Uri "$api/jobs/$($addition.id)/dispatch"
Invoke-RestMethod "$api/jobs/$($addition.id)/result"
Invoke-RestMethod "$api/queue/stats"
Invoke-RestMethod "$api/workers"
```

Poll result for Completed and 42. It includes the attempt count, latest start, terminal finish, worker ID, retry time and latest error. Successful retries clear the error. For the workflow example above, skip deletion and dispatch the entire graph with the following commands.

```powershell
Invoke-RestMethod -Method Post -Uri "$api/workflows/$($flow.id)/dispatch"
Invoke-RestMethod "$api/jobs/$($first.id)/result"
Invoke-RestMethod "$api/jobs/$($job.id)/result"
```

Dispatch returns HTTP 202 with the count of newly requested jobs. Only pending jobs are eligible. Repeating a request cannot reset an attempt or rerun a completed job. Workflow dispatch records all pending members, including blocked children. Single-job dispatch does not submit ancestors. A shared job waits for every prerequisite across workflows. Define all edges before dispatching their child. Avoid cycles across separate workflows, as cycle validation is local to each workflow. Failed or cancelled parents leave children blocked. Workflow status remains metadata. Inspect member results for progress.

### Delivery and recovery

* PostgreSQL holds dispatch intent, payloads and execution state. Each worker scans for expired attempts and republishes due, unblocked IDs before polling. This repairs a lost Redis queue or a crash after pop. Large queues incur repeated scans and publication costs.
* Redis Lua scripts deduplicate ready IDs and atomically pop the highest priority FIFO list. Equal-priority jobs follow publication order, with workflow input order for simultaneous initial ties. Concurrent workers may finish out of order. A conditional SQL update rechecks readiness and grants one Running attempt. Stale cancelled entries are discarded on pop.
* Queue stats distinguish queued IDs, eligible jobs awaiting publication, other pending jobs (drafts, blocked jobs and delayed retries), running and terminal counts. Redis and SQL snapshots can briefly disagree. GET /workers reports live IDs with idle or the active job ID. Heartbeats and SQL leases expire after three heartbeat intervals.
* Defaults in .env.example allow two retries after the first attempt. Delay starts at one second and doubles up to an hour. The 60-second per-attempt timeout includes process startup. Workers renew leases every five seconds and poll every 0.5 seconds when idle. Expired attempts consume the same retry budget. Recovery needs a polling worker.
* Delivery is **at least once**. Each SQL transition checks state and attempt token. An expired worker cannot publish a result, but external side effects may already have happened or may overlap a retry. Make handlers idempotent and use durable deduplication for external writes. A spawned process is not a security sandbox. Register only trusted code.

### Test selection

```powershell
.\.venv\Scripts\python.exe -m pytest -m 'not postgres and not redis'
.\.venv\Scripts\python.exe -m pytest -m postgres
$env:QUEUEFORGE_TEST_REDIS_URL = 'redis://localhost:6379/15'
.\.venv\Scripts\python.exe -m pytest -m redis
.\.venv\Scripts\python.exe -m pytest
```

Set both test URLs in the process environment for full coverage. Redis tests use a unique key prefix on a dedicated test server. Without those variables the corresponding integration tests skip.
