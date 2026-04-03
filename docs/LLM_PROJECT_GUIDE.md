# Web Media Server LLM Guide

This document is a compact, LLM-friendly guide to the project. It explains the
core techniques, capabilities, coding and UI style, and suggests improvements.
Use it as context when generating new features, docs, or UI changes.

## Project summary
- Local-first web app to browse, tag, and curate personal media libraries.
- Backend indexes local files, stores metadata in SQLite, and streams files.
- Frontend is a dark, data-dense dashboard for library management and galleries.

## Core techniques
- Library scanning: walk configured paths (recursive or shallow), skip "trash",
  match include/exclude patterns, and classify by file extension.
- Metadata probing: images via Pillow; audio/video via ffprobe.
- Content identity: SHA1 hashes and deterministic shuffle keys.
- Background jobs: scans run async, with progress + summary saved to jobs.
- Streaming: media served with ETag + Range support for video/audio playback.

## Capabilities
- Create/edit/delete libraries and their scan paths.
- Trigger scans with optional tag + preference payloads.
- Browse media with filters (folders, kinds, tags, preferences, classifications).
- Shuffle ordering with re-rollable deterministic keys.
- Update preference/classification inline and bulk trash disliked items.
- Monitor background jobs in real time.

## Architecture snapshot
### Backend (Python)
- FastAPI app factory, async SQLModel, SQLite by default.
- Endpoint groups: `/libraries`, `/media`, `/jobs`, `/admin`, `/health`.
- Services: scanner for filesystem ingest, probe for metadata, jobs runner.
- Config via env (`WMS_` prefix) with safe defaults in `backend/app/core/config.py`.

### Frontend (React)
- Vite + TypeScript, Tailwind CSS, React Query for API state.
- API client wraps Axios with retry logic and typed models.
- UI emphasizes dense controls, fast scanning feedback, and gallery browsing.

## Data model overview
- Library: name, root path, include/exclude patterns, paths[].
- LibraryPath: path + recursive flag (per library).
- MediaItem: path, kind, metadata, preference, classification, tags, shuffle key.
- Tag + MediaTag: many-to-many tags applied at scan or later.
- Job: scan progress + summary payload for UI polling.

## API surface (high level)
- `GET /api/libraries/` list libraries
- `POST /api/libraries/` create library
- `PATCH /api/libraries/{id}` update library
- `DELETE /api/libraries/{id}` delete library
- `POST /api/libraries/{id}/scan` start scan job
- `POST /api/libraries/{id}/trash-disliked` move disliked media to trash
- `GET /api/media/` list media with filters + pagination
- `PATCH /api/media/{id}` update preference/classification
- `GET /api/media/{id}/file` stream media (range + caching)
- `GET /api/media/facets` filter facets
- `POST /api/media/shuffle/reroll` regenerate shuffle keys
- `GET /api/jobs/` list jobs
- `GET /api/jobs/{id}` job status
- `POST /api/admin/reset-db` reset SQLite database

## UI and presentation style
### Layout
- Single-page admin console with stacked sections.
- Card-based containers, rounded borders, subtle shadows.
- Dense but readable spacing; most controls live above the content they affect.

### Color + tone
- Dark neutral background (`bg-neutral-950`) with soft surfaces.
- Accent colors: emerald for success/active, blue for actions, red for danger.
- Text hierarchy uses neutral shades with small uppercase labels for metadata.

### Typography
- Tailwind defaults (no custom font set).
- Emphasis through weight, size, and tracking rather than font changes.

### HTML/CSS patterns
- Tailwind utilities dominate; minimal custom CSS.
- Common tokens:
  - Surfaces: `bg-neutral-950/60`, `border-neutral-800`, `rounded-lg`.
  - Labels: `text-xs`, `uppercase`, `tracking-wide`.
  - Controls: `border`, `px-3 py-1`, `transition`, `hover:*`.

## Coding conventions (what to mimic)
### Backend
- Async FastAPI handlers with SQLModel session dependency.
- Pydantic/SQLModel schemas defined alongside endpoints for clarity.
- Dataclasses and small helpers in services for scanning/probing.
- Logging at key steps, with safe fallbacks on I/O errors.

### Frontend
- Function components + hooks; local state for UI, React Query for data.
- Strong typing in `client/src/lib/api.ts`.
- Helper utilities (e.g., `cn`) to conditionally build class strings.
- Prefer small subcomponents (e.g., TogglePill, SectionGroup) in long pages.

## How to generate new code in this repo
- Backend: add model in `backend/app/models`, include migrations if needed,
  then add endpoint in `backend/app/api/endpoints`, and wire via `router.py`.
- Frontend: update `client/src/lib/api.ts` for new endpoints, then create
  UI components in `client/src/components` with Tailwind classes.
- Keep dark UI palette and spacing consistent with existing cards and inputs.
- Prefer async patterns and typed payloads; avoid introducing new state libs.

## Improvement ideas (optional backlog)
- Add auth or local-only access controls for safer LAN use.
- Add media virtualization (windowing) for very large galleries.
- Add background queue for scans (worker process) + cancellation.
- Add thumbnail caching and progressive preview generation.
- Expand test coverage for scanner edge cases and API filters.
- Add keyboard navigation for gallery + modal media actions.

## Suggested LLM response style
- Explain changes in terms of the local-first, media-curation goal.
- Emphasize the dark, data-dense admin aesthetic and subtle accents.
- Keep code consistent with existing patterns and file locations.
