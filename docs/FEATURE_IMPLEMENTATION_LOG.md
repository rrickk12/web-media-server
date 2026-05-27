# Feature Implementation Log

This document tracks the implementation approach, major code changes, and critical alerts for the recent `TODO -> Next` feature pass.

## Re-download Workflow

### Approach

- Treat `re-download` as a first-class retry queue inside the app.
- Add persistent media flags and reasons so broken items can be marked from the modal or automatically by backend failures.
- Provide a batch retry job that re-queues probe and preview work for flagged items and clears the flag when the source file still exists.

### Major Changes

- Added `redownload_requested`, `redownload_reason`, and `redownload_requested_at` to `MediaItem`.
- Added API endpoints to:
  - flag a media item for re-download
  - clear the flag
  - retry all flagged media through a background job
- Extended media payloads so the gallery and modal can display retry state and reason.
- Added modal controls to flag and clear re-download state.
- Added admin queue visibility for flagged media.
- Added automatic flagging in backend failure paths:
  - missing source file on media access
  - probe failure
  - preview generation failure

### Critical Alerts

- The app still does not have a true downloader subsystem or external source URL model.
- The current retry job is a recovery/revalidation queue, not a literal network re-download.
- If a file is still missing on disk, the retry job keeps it flagged and records it as still missing.

## Tag Management

### Approach

- Keep tags as reusable shared records managed from a dedicated configuration area.
- Allow fast media-level tag toggling from the modal using the same backend model and payload shape returned by the media API.
- Keep the gallery filter state synchronized by updating media payloads and invalidating tag/facet caches.

### Major Changes

- Added `/tags` CRUD endpoints:
  - list tags with usage counts
  - create tags
  - rename tags
  - delete tags
- Added a media endpoint to toggle a tag on the current item by tag name.
- Extended media responses to include `tags`.
- Added a tag management UI in the new `Configuration` section.
- Added modal tag chips, available-tag toggles, and quick typed tag toggling.
- Added tag usage synchronization through query invalidation and facet updates.
- Added gallery-side pruning so deleted tags do not remain stuck in selected filters.

### Critical Alerts

- Tag uniqueness is enforced case-insensitively at the API layer for create/rename.
- Deleting a tag removes its media associations; this is intentional and should be treated as destructive.

## Tag Shortcuts

### Approach

- Store shortcut mappings client-side because they are UI/operator preferences rather than media data.
- Restrict the first version to single-key bindings to keep modal handling deterministic and simple.
- Execute shortcuts only while the modal is open, and suppress them while the user is typing in inputs.

### Major Changes

- Added a dedicated shortcut configuration panel in the `Configuration` section.
- Added persistent shortcut storage in `localStorage`.
- Added modal keyboard handling that toggles mapped tags on the current media item.
- Added modal helper text showing the active shortcut-to-tag mappings.

### Critical Alerts

- Shortcut persistence is currently browser-local, not server-side.
- Current bindings are single-key only.
- Shortcuts intentionally do not fire while focus is inside `input`, `textarea`, or `select` elements.

## Gallery Sorting

### Approach

- Add explicit backend sort parameters so the gallery ordering is stable and query-driven.
- Keep shuffle behavior separate; explicit sorting applies only when shuffle is off.

### Major Changes

- Added backend media sorting by:
  - created date
  - modified date
  - filename
  - size
- Added frontend sort controls in the gallery toolbar.
- Reset pagination when sort changes.

### Critical Alerts

- Shuffle still overrides explicit sort order by design.
- Size sorting pushes `null` sizes behind real values.

## Admin / Debug Queue Status

### Approach

- Expose probe, preview, and re-download queue state from the backend so operators can inspect worker health without reading logs.
- Surface enough sample data to spot stale or failing items quickly.

### Major Changes

- Added `/admin/queue-status`.
- Added queue UI in the `Configuration` section showing:
  - probe counts
  - preview counts
  - failure samples
  - flagged re-download count
- Added a queue action to trigger the retry job for flagged media.

### Critical Alerts

- A cross-event-loop preview queue issue showed up during test execution.
- The preview worker state initialization was hardened to recreate queue state when the active event loop changes.
- This is mostly a test/restart resilience issue, but it was important enough to fix immediately.

## Import / Migration UX

### Approach

- Keep the existing conflict preview endpoints as the dry-run foundation.
- Make the UI wording explicit so operators know previewing conflicts is a safe dry run before any move/migration job starts.

### Major Changes

- Renamed preview actions in the UI to `Dry run import` and `Dry run migration`.
- Added explanatory helper text in the library import/migration panels.
- Extended job summary rendering so retry-related job counters are visible when present.

### Critical Alerts

- Import and migration retry semantics are still job-based and manual.
- There is no dedicated persisted retry queue for skipped or conflict-resolved import/migration items yet.

## Verification

- Backend: `PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 python -m pytest tests/test_media_api.py`
- Frontend: `pnpm build`
