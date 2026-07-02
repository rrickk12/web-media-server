# FastAPI + Async Backend Patterns

Patterns for async Python backends: FastAPI + SQLModel/SQLAlchemy + SQLite, background workers, and DB-backed job queues. Extracted from the Web Media Server project; reusable in any Tier C project with a Python backend.

Companion to [03_conventions.md](03_conventions.md) (language rules) and [04_architecture.md](04_architecture.md) (structural patterns).

---

## Application skeleton

### App factory + lifespan

One `create_app()` factory. Startup/shutdown logic lives in a `lifespan` context manager — never in module-level side effects.

```python
@asynccontextmanager
async def lifespan(_: FastAPI):
    settings = get_settings()
    if settings.debug and settings.database_url.startswith("sqlite"):
        await init_db()                       # dev convenience only — prod uses Alembic
    stop_event = asyncio.Event()
    workers = [asyncio.create_task(run_probe_worker(stop_event))]
    try:
        yield
    finally:
        stop_event.set()                      # cooperative stop
        for t in workers:
            t.cancel()
        for t in workers:
            try:
                await t
            except asyncio.CancelledError:
                pass

def create_app() -> FastAPI:
    app = FastAPI(title=settings.app_name, lifespan=lifespan)
    app.include_router(router, prefix=settings.api_prefix)
    return app

app = create_app()   # uvicorn app.main:create_app --factory also works
```

Key points:

- **Background tasks get both a stop event and a cancel** — the event for graceful loops, the cancel as backstop.
- **Log startup timings** (`time.perf_counter()` around each phase). When startup gets slow, you'll know which phase.
- **Global exception handlers at the app level** map infrastructure failures to clean responses (e.g. `OperationalError` → 503 "retry", `SQLAlchemyError` → 500). Endpoints never catch DB errors themselves.

### Settings — pydantic-settings, one cached instance

```python
class Settings(BaseSettings):
    debug: bool = False
    database_url: str = "sqlite+aiosqlite:///./var/media.db"
    probe_worker_enabled: bool = True
    probe_worker_concurrency: int = 2
    model_config = SettingsConfigDict(env_file=".env", env_prefix="WMS_", extra="ignore")

@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
```

Rules:

- **Every tunable is a Settings field** with a sane default — worker concurrency, poll intervals, throttles, timeouts, folder names. No magic numbers in service code.
- **`env_prefix`** namespaces your vars (`WMS_DEBUG`) so they can't collide with other tools.
- **`env_file` resolves relative to the process CWD.** Document which directory the server starts from, or the `.env` silently won't load.
- `get_settings()` is cached — tests can override via dependency injection or by clearing the cache.

---

## Database layer (async SQLite)

### Engine + session factory, cached

```python
@lru_cache(maxsize=1)
def get_engine() -> AsyncEngine: ...

@lru_cache(maxsize=1)
def get_session_factory() -> async_sessionmaker[AsyncSession]: ...

async def get_session() -> AsyncGenerator[AsyncSession, None]:   # FastAPI dependency
    async with get_session_factory()() as session:
        yield session
```

Endpoints take `session: AsyncSession = Depends(get_session)`. Background code (workers, jobs) calls `get_session_factory()` and opens its own sessions — **never share a session across tasks**.

### SQLite pragmas on every connection

```python
@event.listens_for(engine.sync_engine, "connect")
def _set_pragma(dbapi_connection, _):
    cursor = dbapi_connection.cursor()
    cursor.execute("PRAGMA journal_mode=WAL;")     # concurrent reads during writes
    cursor.execute("PRAGMA synchronous=NORMAL;")   # fast + safe-enough with WAL
    cursor.execute("PRAGMA foreign_keys=ON;")      # OFF by default in SQLite!
    cursor.close()
```

Also pass `connect_args={"check_same_thread": False, "timeout": 30}` for async use.

### Commit with retry — locks happen anyway

Even with WAL, concurrent writers can hit `database is locked`. Retry with backoff at the commit site:

```python
async def commit_with_retry(session, *, attempts=5, base_delay=0.1) -> None:
    for attempt in range(attempts):
        try:
            await session.commit()
            return
        except OperationalError as exc:
            await session.rollback()
            if "database is locked" not in str(exc).lower() or attempt >= attempts - 1:
                raise
            await asyncio.sleep(base_delay * (attempt + 1))
```

Use it for any write that can race a background worker.

### Table models vs response models

Keep them separate, even when the fields overlap 90%:

- **Table models** (`table=True`) live in `models/` — they define storage.
- **Request/response models** (plain SQLModel/Pydantic) live next to the endpoints that use them (`MediaRead`, `LibraryCreate`, `MediaPage`). They define the API contract and can add computed fields (`preview_url`, `tags`) that no table has.

Never return a table model directly from an endpoint — the day you add a private column, it leaks.

### Enum columns

```python
class MediaKind(str, Enum):
    IMAGE = "image"
    VIDEO = "video"
```

`str, Enum` gives free JSON serialization. For explicit control over stored values use `sa.Enum(..., values_callable=lambda e: [i.value for i in e], native_enum=False)` — stores plain strings, portable across DBs.

### Datetime discipline

Pick naive-UTC (`datetime.utcnow`) or aware-UTC for the whole project and never mix — comparisons between naive and aware raise at runtime, usually inside a worker at 3am.

---

## DB-backed job queue (for user-triggered long operations)

Any operation that takes more than ~2 seconds (scan, import, migration, bulk cleanup) becomes a **job**: a DB row + an asyncio task + client polling.

### The Job table

```python
class Job(SQLModel, table=True):
    id: Optional[int] = Field(default=None, primary_key=True)
    type: str = Field(index=True)                 # "scan", "import", "migrate"…
    status: JobStatus = Field(default=JobStatus.QUEUED, index=True)   # queued/running/completed/failed
    progress: int = 0
    total: int = 0
    payload_json: str | None = None               # request params, for display/debug
    result_json: str | None = None                # summary written on completion
    error: str | None = None
    created_at / started_at / finished_at
```

### The flow

1. Endpoint validates the request, inserts a `Job(status=QUEUED)`, commits, then `asyncio.create_task(run_scan_job(job_id=..., ...))` and **returns the job immediately** (202-style).
2. The runner opens its own sessions, flips the job to `RUNNING`, does the work, updates `progress`/`total` as it goes, and finishes with `COMPLETED` + `result_json` or `FAILED` + `error`.
3. The client polls `GET /jobs/{id}` until terminal status and renders `progress/total`.

### Throttle progress commits

Committing on every item hammers the DB. Commit on milestones:

```python
should_commit = (
    current == 0                                   # first tick — show "started"
    or (total > 0 and current >= total)            # last tick — always land the final state
    or (current - last_commit_progress) >= 50      # every N items
    or (now - last_commit_at) >= 1.0               # or at least once a second
)
```

### Job runner hygiene

- Wrap the whole body in `try/except`; a failed job must end as `FAILED` with the error message stored, never as a zombie `RUNNING` row.
- Use a **separate session for the job row** and for the work itself — progress commits must not flush half-done work.
- Swallow-and-rollback on progress-commit failures (`_safe_commit`) — a lock during a progress update must not kill the job.

---

## Background worker queues (for continuous deferred work)

For work that trickles in continuously (metadata probing, thumbnail generation), don't spawn a task per item — run a **polling worker** over status columns.

### Status columns as the queue

The work item carries its own queue state — no extra queue table, no broker:

```python
class MediaItem(SQLModel, table=True):
    ...
    probe_status: MediaProbeStatus      # pending / in_progress / done / failed
    probe_priority: int = 0             # higher first; bump on user request
    probe_requested_at: datetime | None # FIFO tiebreaker + staleness detection
    probe_started_at: datetime | None
    probe_error: str | None
```

### The worker loop

```python
async def run_probe_worker(stop_event: asyncio.Event) -> None:
    settings = get_settings()
    while not stop_event.is_set():
        batch = await claim_pending_batch(          # SELECT … WHERE status=PENDING
            limit=settings.probe_worker_batch_size, #   ORDER BY priority DESC, requested_at ASC
        )                                           #   then UPDATE to IN_PROGRESS + started_at
        if not batch:
            await asyncio.sleep(settings.probe_worker_poll_seconds)
            continue
        sem = asyncio.Semaphore(settings.probe_worker_concurrency)
        await asyncio.gather(*(process_one(item, sem) for item in batch))
```

Design rules:

- **Claim = status flip.** Set `IN_PROGRESS` + `started_at` in one transaction before working, so two workers never grab the same row.
- **Priority + requested_at ordering** — background backfill runs at priority 0; when a user opens an item, bump its priority so it jumps the queue.
- **Throttle re-requests.** If the UI can request a probe per view, ignore requests newer than N seconds since the last (`probe_request_throttle_seconds`) or every scroll spams the queue.
- **Failures are terminal and visible**: `FAILED` + truncated error message in the row. An admin endpoint reports counts + oldest-pending age (see below).
- **On startup, log a queue summary** (pending/in-progress/failed counts, oldest ages). In-progress rows older than a restart are orphans from a crash — reset them to pending.

### Two-phase ingestion (fast scan, deferred enrichment)

Scanning 100k files must not run ffprobe 100k times inline. Split ingestion:

1. **Phase 1 — cheap and synchronous:** walk the filesystem, record what `stat()` gives you (path, size, mtime, extension → kind). Insert rows with `probe_status=PENDING`, `preview_status=PENDING`. This keeps scans fast and restart-safe.
2. **Phase 2 — expensive and deferred:** the probe/preview workers fill in dimensions, duration, codec, thumbnails at their own pace, prioritizing what the user is actually looking at.

The UI renders immediately with partial metadata and refines as workers catch up.

### Admin observability endpoint

Expose worker health as JSON — you will need it the first week:

```
GET /admin/queue-status →
{ probe:   { pending, in_progress, failed, oldest_pending: {...}, failed_samples: [...] },
  preview: { ... } }
```

---

## API patterns

### Paged envelope + facets

List endpoints return one consistent envelope, and a separate facets endpoint powers filter UIs:

```jsonc
// GET /media?page=2&page_size=60&kind=video&tag=holiday
{ "items": [...], "total": 9421, "page": 2, "page_size": 60,
  "has_next": true, "has_previous": true }

// GET /media/facets — value/count pairs per filterable dimension
{ "kinds": [{"value": "image", "count": 8000}, ...],
  "tags":  [{"value": "holiday", "count": 240}, ...] }
```

- **Cap `page_size` server-side** (`MAX_PAGE_SIZE`) — never trust the client with an unbounded LIMIT.
- Facet counts respect the *other* active filters so the UI shows reachable options.

### Stable shuffle

"Random order" that survives pagination: store a `shuffle_key` integer per row (recomputed on demand from a seed), `ORDER BY shuffle_key`, and return the seed in the page envelope so page 2 continues the same shuffle instead of re-rolling.

### Serving media files

- Stream file responses (`FileResponse`) — never read whole videos into memory.
- Support range requests for video seeking.
- Separate `file_url` (original bytes) from `preview_url` (worker-generated thumbnail); the gallery grid only ever loads previews.

### Logical vs physical paths

If files can be moved on disk for storage reasons (segmenting a 50k-file directory into buckets), keep two columns: `path` (logical, user-facing, stable) and `physical_path` (where the bytes actually are, nullable = same as logical). All disk IO goes through one helper:

```python
def media_physical_path(media: MediaItem) -> Path:
    return Path(media.physical_path or media.path)
```

Grep-able, single point of truth, and the UI never learns about the segmentation scheme.

---

## Async correctness rules

- **Never block the event loop.** CPU-heavy or blocking-IO work (Pillow, hashing, `shutil.move`) goes through `asyncio.to_thread(...)`; subprocesses (ffprobe/ffmpeg) through `asyncio.create_subprocess_exec` **with a timeout**.
- **Every external process gets a timeout.** A hung ffprobe with no timeout is a stuck worker forever.
- **One session per task.** Sessions are not task-safe; each coroutine that needs the DB opens its own from the factory.
- **`asyncio.gather` + semaphore** for bounded concurrency — never unbounded gather over user-sized lists.
- **Yield inside long loops.** A scan loop that never awaits starves every request; `await asyncio.sleep(0)` periodically, or do the walk in a thread.
- **Cooperative shutdown**: loops check `stop_event.is_set()`; `finally` blocks release claims (reset `IN_PROGRESS` rows) when possible.

---

## Migrations

- **Alembic owns the schema.** `SQLModel.metadata.create_all` is a dev-only convenience behind `if settings.debug` — it creates tables but never alters them.
- One migration per schema change, reviewed like code. Name with date + sequence: `20240927_0003_add_jobs_table.py`.
- Migrations must run on a copy of a real database before merging — empty-DB success proves nothing about `ALTER TABLE` on real data.
- Adding a non-null column? Provide a `server_default` or a backfill step, or SQLite will refuse.
