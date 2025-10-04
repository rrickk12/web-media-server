# Web Media Server

Local-first web application to browse, tag, and project personal media libraries with a curated exhibition mode.

## Sprint 0 Goals
- Lock in baseline architecture and tooling decisions.
- Scaffold backend and frontend workspaces.
- Provide reproducible setup instructions and sample configs.

## Opinionated Stack
- Backend: Python 3.11, FastAPI, SQLModel (SQLite), Uvicorn, Watchdog, ffmpeg/ffprobe, Pillow.
- Frontend: React + Vite + TypeScript, Tailwind CSS, shadcn/ui primitives.
- Tooling: Poetry for backend deps, pnpm for frontend deps, pre-commit hooks, Ruff + Black, pytest, Vitest.
- Runtime: Docker compose optional; local dev via uvicorn and Vite dev server.

## Planned Repository Layout
```
backend/
  app/
    main.py
    core/
    models/
    api/
    media/
    services/
  tests/
client/
  src/
  public/
docs/
  roadmap/

.var/
.env.example
README.md
```

## Next Steps
1. Create backend and frontend scaffolding with dependency manifests.
2. Add configuration samples (.env.example) and docs skeletons.
3. Document developer setup and workflow checklists.
## Backend Progress
- Libraries now manage multiple folder roots via `library_paths`.
- `/api/libraries/{id}/scan` walks configured folders (or ad-hoc list), ingests media, applies tags, and sets a `preference` flag (`neutral/liked/disliked`).

## Frontend Progress
- Vite UI now lists libraries, lets you edit path lists, and start scans via background jobs.
- Scan progress is polled from `/jobs/{id}` and recent job summaries are displayed client-side.
