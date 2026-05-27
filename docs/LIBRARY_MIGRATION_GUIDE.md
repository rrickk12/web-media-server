# Library Migration Guide

This document is an agent-facing reference for the library migration pipeline. Use it when changing, debugging, or validating the flow that moves a library to a new root while keeping media metadata intact.

## Goal

Migration should move existing files to a new destination root and update the existing `media_items` rows in place.

The important invariant is:

- Keep the same `media_items.id`.
- Update only location-derived fields such as `path`, `filename`, `relative_dir`, `size_bytes`, `modified_at`, `is_missing`, and optionally `library_id` when merging into another library.
- Preserve user metadata such as `preference`, `classification`, `created_at`, `shuffle_key`, tags, probe/preview state, retry flags, and any other non-location fields unless a change explicitly requires otherwise.
- Keep `libraries.root_path` and `library_paths` consistent with where the migrated files now live.

## Main Files

- `backend/app/services/library_ops.py`
  - `preview_migrate_conflicts`
  - `migrate_library_to_root`
  - library path helpers: `_replace_library_paths`, `_ensure_library_path`, `_clear_library_paths`
- `backend/app/api/endpoints/libraries.py`
  - `POST /api/libraries/{library_id}/migrate-preview`
  - `POST /api/libraries/{library_id}/migrate`
- `backend/app/services/jobs.py`
  - `run_migration_job`
- `client/src/App.tsx`
  - library card migration UI
- `client/src/lib/api.ts`
  - migration payload and preview types
- `backend/tests/test_libraries_api.py`
  - regression coverage for metadata preservation and library path updates

## API Pipeline

1. The UI calls `POST /api/libraries/{library_id}/migrate-preview` for a dry-run conflict check.
2. The preview endpoint calls `preview_migrate_conflicts`.
3. The operator chooses conflict behavior:
   - `rename`
   - `overwrite`
   - `skip`
   - optional manual conflict resolutions: `keep_source`, `keep_destination`, `keep_both`
4. The UI calls `POST /api/libraries/{library_id}/migrate`.
5. The API creates a queued `Job` of type `migrate`.
6. The API starts `run_migration_job` as a background task.
7. `run_migration_job` loads the library and calls `migrate_library_to_root`.
8. `migrate_library_to_root` moves files, updates DB rows, updates library path records, optionally scans/merges destination files, and returns `MigrationSummary`.
9. The job stores the summary in `jobs.result_json`.

## Migration Flow

Inside `migrate_library_to_root`:

1. Expand and create `destination_root`.
2. Reject destinations that match the current library root.
3. If `update_library_paths` is true, check whether another library already owns the destination root.
4. If the destination is owned by another library:
   - fail unless `merge_into_existing` is true
   - when merging, move media rows into the target library by changing `media_items.library_id`
5. Load all `MediaItem` rows for the source library.
6. For each item:
   - if the source file is missing, mark `is_missing=True` and keep the row
   - calculate the destination path from `relative_dir` and `filename`
   - apply conflict strategy or manual conflict resolution
   - move the file
   - update the existing row with the new path fields
   - commit progress incrementally
7. Update library path records:
   - full success: replace old `library_paths` with only the destination root
   - partial migration: keep old paths and add the destination root
   - merge into existing library: add destination root to the target library and clear paths from the emptied source library
8. If `merge_destination` is true, scan destination files and ingest new destination-only files into the owning library.

## Path Rules

For each media item, the target relative path is derived from `relative_dir` and `filename`.

- `relative_dir` of `None`, empty string, or `"."` means the file lives directly under the destination root.
- Any other `relative_dir` is appended under the destination root.
- After moving, `item.path`, `item.filename`, and `item.relative_dir` are recalculated from the resolved destination path.

Example:

```text
source root:      D:/Media/Old
destination root: D:/Media/New
relative_dir:     albums/2026
filename:         photo.jpg
new path:         D:/Media/New/albums/2026/photo.jpg
```

## Conflict Behavior

Default conflict strategies:

- `rename`: keep the destination file and move the source item with a generated suffix.
- `overwrite`: delete the destination file, then move the source item to that path.
- `skip`: leave the source file and DB row unchanged.

Manual conflict resolutions:

- `keep_source`: same as overwrite for that conflict.
- `keep_destination`: keep the destination file and update the source media row to point at it.
- `keep_both`: keep destination file and move source file to a renamed destination.

Important: `keep_destination` still preserves the original media row and user metadata. It only updates location and stat fields.

## Safeguards

Migration currently has these safeguards:

- Rejects a destination equal to the current library root.
- Prevents silently taking over another library's root unless `merge_into_existing` is true.
- Uses a preview endpoint to show conflicts before starting a job.
- Moves and updates one item at a time, committing progress as it goes.
- Marks missing source files as `is_missing=True` rather than deleting metadata.
- Keeps old library paths during partial migrations so skipped or failed rows still belong to a configured path.
- Updates media rows in place to retain classifications, preferences, dates, tags, and other user metadata.
- Adds the destination path to the target library when merging into an existing library.

## Known Limits

- Migration is not fully transactional across filesystem and DB. A file move can succeed while a later DB commit fails.
- There is no persisted retry queue for failed or skipped migration items yet.
- A partial migration can intentionally leave one library with multiple paths.
- Conflict preview is advisory. Files can change between preview and execution.
- The job summary is aggregate-only; it does not persist a detailed per-file report.

## Agent Checklist Before Editing

Before changing migration behavior:

- Read `migrate_library_to_root` in `backend/app/services/library_ops.py`.
- Check `run_migration_job` in `backend/app/services/jobs.py`.
- Check payload types in `backend/app/api/endpoints/libraries.py` and `client/src/lib/api.ts`.
- Preserve existing dirty worktree changes. Do not revert unrelated files.
- Identify whether the change affects:
  - path calculation
  - conflict behavior
  - library path synchronization
  - metadata preservation
  - merge-into-existing behavior
  - job summary shape

## Verification Checklist

Use this checklist after any migration change:

- Clean migration:
  - file exists at destination
  - source file no longer exists
  - `media_items.path` points to destination
  - `relative_dir` is correct
  - `libraries.root_path` equals destination
  - `library_paths` contains destination
  - `preference`, `classification`, `created_at`, `shuffle_key`, and tags are unchanged
- Partial migration:
  - skipped files keep their old DB path
  - destination path is added to `library_paths`
  - old path remains in `library_paths`
- Conflict migration:
  - `rename` creates a unique filename and updates `filename`
  - `overwrite` points at the overwritten destination path
  - `skip` leaves the DB row unchanged
  - `keep_destination` updates only location/stat fields
  - `keep_both` preserves both files
- Missing files:
  - missing rows are marked `is_missing=True`
  - metadata is not deleted
- Merge into existing:
  - moved rows now have the target `library_id`
  - target library has the destination path
  - source library paths are cleared if it no longer owns files

## Tests

Run focused backend tests from the `backend` directory:

```powershell
$env:PYTEST_DISABLE_PLUGIN_AUTOLOAD='1'
python -m pytest tests\test_libraries_api.py
```

The plugin autoload variable avoids unrelated globally installed pytest plugins interfering with this repo's test run.

Current migration regression tests:

- `test_migrate_library_updates_item_paths_and_preserves_metadata`
- `test_partial_migration_adds_destination_path_without_dropping_old_paths`

Add a regression test when changing any behavior listed in the verification checklist.

## Manual Smoke Test

1. Create a test library with one or more nested files.
2. Set non-default metadata on at least one item:
   - `preference=liked` or `favorite`
   - non-default `classification`
   - at least one tag
3. Run migration preview to the destination root.
4. Run migration with `merge_destination=false` first.
5. Confirm the job completes.
6. Query or view the item and verify the path changed while metadata stayed the same.
7. Scan the library after migration and verify it does not create duplicates for migrated files.

## Safe Future Improvements

Useful next improvements:

- Persist per-file migration results for retry and audit.
- Add an endpoint to retry only failed migration items.
- Add a strict preflight mode that verifies all source files are readable and destination writes are possible before moving anything.
- Add checksum or size comparison in conflict preview.
- Add an optional transaction log that can recover from filesystem/DB mismatch after a crash.
