# CLAUDE.md — Web Media Server

## What this is

Local-first, self-hosted media library server for browsing, tagging, and curating personal media collections (images, GIFs, videos, audio). A **FastAPI backend** (`backend/`) scans configured library folders into an async SQLite database (`backend/var/media.db` via SQLModel + aiosqlite) and serves a JSON API plus the media bytes and generated thumbnails. A **React 18 + Vite + TypeScript + Tailwind SPA** (`client/`) provides library management and a filterable, shuffle-capable gallery. Long operations (scans, imports, migrations) run as DB-backed background jobs polled by the client; metadata probing (ffprobe) and preview generation run in continuous background workers. Runs on **Windows**, LAN-accessible by default. `ffmpeg`/`ffprobe` must be on PATH for video metadata and previews.

Workspace-wide playbooks live in [claude_tips/](claude_tips/README.md) — read [claude_tips/DESIGN.md](claude_tips/DESIGN.md) before UI work and [claude_tips/05_fastapi_async_patterns.md](claude_tips/05_fastapi_async_patterns.md) for the backend patterns this project follows.

---

## Commands

```sh
# Backend dev server (port 8000, hot reload) — run from repo root
./backend.bat
# equivalent: cd backend && poetry run python -m uvicorn app.main:create_app --factory --reload --host 0.0.0.0 --port 8000

# Frontend dev server (port 5173, hot reload)
./client.bat
# equivalent: cd client && pnpm dev --port 5173 --host 0.0.0.0

# Backend tests (must run from backend/)
cd backend && poetry run pytest

# Backend lint / format
cd backend && poetry run ruff check app && poetry run black app

# Migrations (Alembic, from backend/)
cd backend && poetry run alembic upgrade head
cd backend && poetry run alembic revision -m "description"

# Frontend build / lint / test
cd client && pnpm build
cd client && pnpm lint
cd client && pnpm test
```

- API base: `http://127.0.0.1:8000/api` · interactive docs: `http://127.0.0.1:8000/docs`
- In dev the client auto-resolves the API to port 8000 regardless of which port the UI is served from (`client/src/lib/api.ts → resolveApiBaseUrl`). `VITE_API_BASE_URL` overrides it.

---

## Environment gotchas

- **Windows 11, PowerShell** — `&&` doesn't chain in PowerShell 5.1; use `;`. The `.bat` launchers handle cwd for you.
- **`.env` loads from the process CWD.** `backend.bat` cds into `backend/`, so backend overrides belong in `backend/.env` (env prefix `WMS_`). Vite reads `client/.env`. The root `.env` / `.env.example` are reference templates — the backend does **not** read the root one when started via the bat file.
- **ffmpeg/ffprobe on PATH** or video probing/previews fail (recorded as `probe_status=failed` per item, not a crash).
- stdio is force-reconfigured to UTF-8 at settings load (`force_io_encoding`) — needed for non-ASCII filenames on Windows.

---

## Architecture

```
backend/
  app/
    main.py                 App factory create_app(); lifespan starts/stops workers, dev init_db,
                            logs startup queue summary; global DB-error → 503/500 handlers
    core/
      config.py             Settings (pydantic-settings, WMS_ prefix, cached get_settings()).
                            EVERY tunable lives here — worker concurrency, throttles, timeouts,
                            segmentation thresholds, CORS (LAN-friendly regex default)
      shuffle.py            Stable shuffle-key computation (seeded, survives pagination)
    db/
      session.py            Cached async engine + session factory; SQLite pragmas (WAL,
                            foreign_keys ON); commit_with_retry() for "database is locked"
    models/                 SQLModel tables ONLY (no API shapes here)
      library.py            Library, LibraryPath (multiple folder roots per library)
      media_item.py         MediaItem — the core row; enums MediaKind/Preference/Classification,
                            probe_* and preview_* queue-state columns, shuffle_key,
                            path vs physical_path, redownload flags
      tag.py                Tag, MediaTag (m2m)
      job.py                Job — DB-backed background job row (status/progress/result_json)
    api/
      router.py             Aggregates endpoint routers under /api; GET /health
      endpoints/
        libraries.py        Library CRUD, scan/import/migrate triggers (create Job + asyncio task),
                            conflict previews, clean-missing, trash handling
        media.py            Paged gallery listing + facets, filters, shuffle reroll, item PATCH
                            (preference/classification), file & preview serving, probe/preview
                            requests, redownload flagging. Response models (MediaRead, MediaPage,
                            MediaFacets) live here, not in models/
        tags.py             Tag CRUD
        jobs.py             Job polling (JobRead)
        admin.py            Queue status (probe/preview/redownload health), SQLite-only DB reset
    media/
      probe.py              ffprobe/Pillow metadata extraction
    services/
      scanner.py            Filesystem walk → MediaItem upserts; extension → MediaKind maps;
                            two-phase ingest (defer_probe); storage segmentation on huge dirs
      jobs.py               Job runners (run_scan_job, import, migrate, clean-missing) with
                            throttled progress commits
      probe_worker.py       Polling worker: claims probe_status=pending, runs ffprobe, fills metadata
      preview_worker.py     Polling worker: generates thumbnails (preview folder, width 640)
      media_preview.py      Preview freshness checks
      library_ops.py        Import/migrate implementations + conflict resolution
      storage.py            Logical vs physical path helpers; .wms_segments bucket layout —
                            ALL segment-aware disk IO goes through here
  migrations/               Alembic (dated revisions: 20240926_0001_… etc.)
  tests/                    pytest + httpx; per-test SQLite DBs
client/
  src/
    App.tsx                 ⚠ 1646-line legacy monolith: library manager, scan/import/migrate
                            modals, job progress, tag manager, shortcut settings
    components/gallery/
      GallerySection.tsx    ⚠ 2662-line legacy monolith: gallery grid, filters, lightbox
    lib/
      api.ts                ALL fetch wrappers + API TypeScript types (axios instance,
                            retry-on-502/503/504, error normalisation, API base resolution)
      shortcuts.ts          Keyboard-shortcut bindings (localStorage-persisted)
    index.css               Tailwind entry; dark color-scheme
app.py                      ⚠ EMPTY legacy stub at root — the real entry is backend/app/main.py
backend.bat / client.bat    Dev launchers (set the correct CWD)
claude_tips/                Reusable playbooks: workflow, conventions, architecture, design system
docs/roadmap/               Sprint docs
var/ · logs/ · .var/        Runtime artifacts — gitignored, never commit
```

---

## Key data flows

### Scan (ingest)
1. Client `POST /api/libraries` creates a `Library` (+ `LibraryPath` folder roots).
2. Client `POST /api/libraries/{id}/scan` (optional ad-hoc paths, tags, preference) → endpoint inserts `Job(status=queued)`, spawns `asyncio.create_task(run_scan_job(...))`, returns the job immediately.
3. `scanner.py` walks the folders, classifies files by extension (`SUPPORTED_*_EXTS`), upserts `MediaItem` rows. With `scan_defer_probe=True` (default) expensive metadata is skipped and rows are marked `probe_status=pending`, `preview_status=pending` (two-phase ingestion).
4. If a directory exceeds `storage_segment_threshold` (10k files) and segmentation is enabled, files are physically moved into `.wms_segments/<dir>/<bucket>/` buckets; `physical_path` diverges from the logical `path`.
5. Client polls `GET /api/jobs/{id}` and renders `progress/total`; the job finishes with a summary in `result_json`.

### Background enrichment
6. The **probe worker** (started in lifespan) polls `probe_status=pending` ordered by `probe_priority DESC, probe_requested_at ASC`, claims batches by flipping to `in_progress`, runs ffprobe/Pillow, fills width/height/duration/codec/bitrate/fps or records `failed` + error.
7. The **preview worker** does the same for thumbnails (640px wide, into the `preview` folder). User-visible items get priority bumps via request endpoints, throttled (`probe_request_throttle_seconds` / `preview_request_throttle_seconds`).

### Gallery (read)
8. Client `GET /api/media?page=…&page_size=…` with filters (library, folder, kind, preference, classification, tags, search) → `MediaPage` envelope (`items/total/page/has_next/has_previous/shuffle_seed`); facet counts come from the facets endpoint (`MediaFacets`).
9. Grid images load `preview_url`; the lightbox/full view loads `file_url`. Shuffle order is stable across pages via per-row `shuffle_key` + seed; reroll re-randomises.
10. `PATCH /api/media/{id}` updates preference (neutral/liked/favorite/disliked) or classification (unclassified/general/personal/sensitive/archive).

### Maintenance
11. Clean-missing job verifies `is_missing` rows on disk and removes/restores them; redownload flagging marks broken items and a retry job re-fetches; `GET /api/admin/queue-status` reports worker health; admin DB reset is SQLite-only (guarded).

---

## Data model (summary)

| Table | Purpose / key columns |
|---|---|
| `libraries` | Named library; optional `root_path`, include/exclude glob patterns, `recursive` |
| `library_paths` | Extra folder roots per library (`library_id`, `path`, `recursive`) |
| `media_items` | One file: `path` (logical) vs `physical_path` (segmented storage), `kind`, `preference`, `classification`, probe metadata (size/duration/width/height/codec/bitrate/fps/sha1/phash), `shuffle_key`, `is_missing`, `probe_*` + `preview_*` queue-state columns (`status/priority/requested_at/started_at/error`), `redownload_*` flags. Composite index `(library_id, created_at DESC, id DESC)` backs the gallery sort |
| `tags` / `media_tags` | Tag catalog + m2m to media |
| `jobs` | Background job: `type`, `status` (queued/running/completed/failed), `progress/total`, `payload_json`, `result_json`, `error`, timestamps |

Enums are `str, Enum`, stored as plain strings (`native_enum=False`). All timestamps are **naive UTC** (`datetime.utcnow`) — never introduce tz-aware datetimes into comparisons.

Schema changes go through **Alembic** (`backend/migrations/`). `init_db()`/`create_all` runs only when `debug=true` + SQLite and only *creates* tables — it never alters existing ones.

---

## Conventions

### Backend
- **Async everywhere.** Never block the event loop: CPU/blocking-IO via `asyncio.to_thread`, subprocesses via async subprocess **with a timeout**. Long loops must yield.
- **All tunables are `Settings` fields** in `core/config.py` (WMS_ env prefix) — no `os.getenv` or magic numbers elsewhere.
- **Tables in `models/`, API shapes in `endpoints/`.** Never return a table model from an endpoint.
- **One session per task.** Endpoints use `Depends(get_session)`; workers/jobs open their own from `get_session_factory()`. Never share sessions across coroutines.
- **`commit_with_retry`** for writes that can race workers; keep WAL + `foreign_keys=ON` pragmas.
- **All disk IO on media files goes through `services/storage.py`** — specifically `media_physical_path(item)`, because `path` may be a logical path whose bytes live in a `.wms_segments` bucket.
- Long operations (>~2s) are **jobs** (Job row + asyncio task + client polling), continuous deferred work goes to the **status-column worker queues** — follow the existing patterns in `services/jobs.py` and `*_worker.py`.
- Endpoints don't catch DB errors — the app-level handlers map them to 503/500.
- Module-level `logging.getLogger(__name__)`, `key=value` log messages, `logger.exception` in excepts, no `print` in server code.
- `MAX_PAGE_SIZE = 480` caps listing requests — keep server-side caps on anything client-controlled.

### Frontend
- **Named exports only**; no `any` without a justifying comment; TypeScript strict.
- **Server state via TanStack Query**, never mirrored into `useState`.
- **All HTTP goes through `lib/api.ts`** — one typed wrapper per endpoint on the shared axios instance (it owns retries and error normalisation). No raw `fetch`/axios in components.
- Tailwind utility classes; dark scheme (`color-scheme: dark`).
- **`App.tsx` and `GallerySection.tsx` are legacy monoliths — extract, don't extend.** New UI goes into new files under `components/`; new stateful logic into hooks. Do not push these files further past the ~300-line guideline they already violate.
- Interactive elements need default/hover/active/focus-visible states; animate only `transform`/`opacity`; respect `prefers-reduced-motion` (see [claude_tips/DESIGN.md](claude_tips/DESIGN.md)).

---

## Known issues / do not regress

- **Root `app.py` is an empty legacy stub** — the entry point is `backend/app/main.py` (`create_app` factory). Don't add code to the root file.
- `test.jpg` (root) and `backend/tmp_media_test/` are scratch fixtures — don't build features on them.
- SQLite "database is locked" is mitigated by WAL + `commit_with_retry` + throttled job-progress commits — removing any of the three brings the lock errors back.
- Probe/preview status machines (`pending → in_progress → done/failed`) are the worker queues. Don't set these columns ad hoc; use the request helpers (`request_media_probe`, `request_media_preview`) which handle priority + throttling.
- The scanner commits in throttled batches (`scan_db_commit_interval_seconds`) — per-file commits made large scans crawl.
- CORS defaults allow private-LAN origins via regex (`core/config.py`) — needed so phones/other devices on the LAN can use the UI. Don't tighten to localhost-only without a setting.
- Client API base resolution maps `0.0.0.0`/`::` to `127.0.0.1` and forces port 8000 in dev — required for LAN access; don't simplify to a hardcoded localhost URL.
- Non-ASCII filenames on Windows require the UTF-8 stdio forcing in `config.py` — don't remove it.
- Dev-only conveniences are guarded: `init_db` behind `debug` + SQLite; admin DB reset behind `ensure_sqlite`. Keep the guards.

---

## Stop and ask before proceeding if

- A new Python or npm dependency is needed.
- A change modifies the database schema (and always write an Alembic migration — never rely on `create_all`).
- A change alters a public API route's URL or response shape (the client types in `lib/api.ts` must move in lockstep).
- Anything would **move, rename, or delete files inside user media libraries** outside the existing `storage.py` / `library_ops.py` code paths — this is the user's personal data.
- The estimated diff exceeds ~400 LOC or 8 files.
- A destructive git operation seems required.

---

## What NOT to do

- Don't write raw SQL strings — use SQLModel/SQLAlchemy expressions (the codebase has zero raw SQL outside pragmas).
- Don't scatter `os.getenv` / hardcode paths, ports, or limits — add a `Settings` field.
- Don't run blocking work (ffprobe, Pillow, file moves) directly in an endpoint or the event loop.
- Don't grow `App.tsx` / `GallerySection.tsx` — extract.
- Don't commit `.env`, `var/`, `.var/`, `logs/`, `media/`, `node_modules/`, or `__pycache__/` (see `.gitignore`).
- Don't touch `.wms_segments` layout or `physical_path` semantics without reading `services/storage.py` end-to-end first.
