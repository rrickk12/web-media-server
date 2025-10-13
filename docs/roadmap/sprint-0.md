# Sprint 0 � Foundations

Establish tooling, project layout, and shared understanding before building gallery and exhibition features.

## Objectives
- Create backend and frontend workspaces with baseline dependencies.
- Provide configuration templates and runtime folders.
- Document repeatable developer setup and workflow expectations.

## Developer Setup

### Prerequisites
- Python 3.11+
- Node.js 20+ with pnpm 9 (`corepack enable`)
- ffmpeg/ffprobe available on PATH (for later media probing)

### Backend (FastAPI + SQLModel)
```
cd backend
poetry install
poetry run uvicorn app.main:app --reload --port 8000
```

### Frontend (React + Vite + Tailwind)
```
cd client
pnpm install
pnpm dev -- --port 5173
```

### Tests & Linters
```
cd backend
poetry run pytest
poetry run ruff check .
poetry run black --check .

cd ../client
pnpm lint
pnpm test
```

## Runtime Layout
- `.var/` holds the SQLite database (`media.db`) and any runtime scratch data.
- `media/` (ignored) will store raw media libraries during development.
- `.env` (copy from `.env.example`) configures API prefix, database, and media folders.
- `WMS_CORS_ORIGINS` (comma-separated) lists allowed browser origins for the API; defaults cover http://localhost:5173 and http://127.0.0.1:5173.

## Ready for Sprint 1
1. Implement database engine wiring (SQLModel session helpers, Alembic strategy).
2. Define initial models (Library, MediaItem, Tag) with migrations.
3. Build folder scanning service (ffprobe + Pillow metadata + hashing stubs).
4. Expose `/libraries` CRUD and `/media` listing endpoints.
5. Connect frontend gallery page to `/media` API with mock cards.

Track these tasks in `docs/roadmap/` as they progress.
## Database & Migrations
- Install deps: `cd backend && python -m poetry install` (runs Alembic + aiosqlite)
- Apply latest schema: `python -m poetry run alembic upgrade head`
- Create new revisions when models change: `python -m poetry run alembic revision --autogenerate -m "describe change"`
- Dev server auto-creates tables in debug sqlite mode; prefer Alembic for shared environments.
- Tests isolate their database under `.var/test_backend.db`; clear caches with `get_settings.cache_clear()` and dispose the async engine when writing new integration suites.
### Library Scanner
- Kick off scans via `POST /api/libraries/{id}/scan` with optional body `{ "paths": [{"path": "D:/Media", "recursive": true }], "tags": ["liked"], "preference": "liked", "persist_paths": true }`.
- Scanner ingests matching files (respecting `include_patterns`/`exclude_patterns`), records file size/timestamps, assigns `preference` (`neutral|liked|disliked`) and applies any tags.
- Multiple folders per library are managed via `LibraryPath` rows; persist them through `paths` on library create/update or by setting `persist_paths` on scan.
- Tags are auto-created if they do not exist; liked/disliked workflows can rely on tags + the `preference` field for filters.
### Frontend Wiring
- Vite client fetches `/libraries`, allows editing path lists, triggers scans (persisting changes through `/libraries/{id}`), and now surfaces a gallery grid of recent media through live previews.
- Active scan jobs are polled via `/jobs/{id}` to show progress and summary counts.
- Start the UI with `pnpm dev` and open the dashboard to manage libraries and runs.

### Media Gallery
- `GET /api/media/` returns `preview_url` and `file_url` for each item so the client can display and play media directly.
- `GET /api/media/{id}/file` streams the original media asset; the UI uses this for both previews and playback.
- Manual smoke test: start both dev servers, add a library with a couple of media files, trigger a scan, then confirm the dashboard gallery renders inline previews (videos can play immediately, images load directly).
