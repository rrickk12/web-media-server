# Segmented Storage Guide

## Goal

Some media folders can grow past 100,000 direct entries, which is slow and awkward for
filesystems, file explorers, scans, and maintenance jobs. Segmented storage keeps the
user-facing library structure stable while moving physical files into hidden bucket
folders when a logical folder grows too large.

The feature must be invisible to the gallery user:

- Folder filters show logical folders, not segment buckets.
- Media rows keep their existing database identity.
- File serving, preview generation, probing, trashing, and missing checks resolve the
  physical file path internally.
- Rescans place new files into the correct segment when a folder is already segmented.

## Terminology

- Logical path: the path shown to users and stored as the media identity. Existing
  `MediaItem.path` remains this value.
- Physical path: the actual file path used for disk IO. New `MediaItem.physical_path`
  stores this value. If it is empty, callers fall back to `MediaItem.path`.
- Logical folder: the user-visible folder represented by `MediaItem.relative_dir`.
- Segment root: hidden folder under a library root, default `.wms_segments`.
- Segment bucket: one numbered subfolder that stores up to the configured segment size.

## Storage Layout

For a logical library root:

```text
D:/Media
```

and a logical folder:

```text
D:/Media/Photos
```

segmented files are stored as:

```text
D:/Media/.wms_segments/Photos/000000/file-a.jpg
D:/Media/.wms_segments/Photos/000001/file-b.jpg
```

The gallery still shows the logical folder as:

```text
Photos
```

Root-level media use the reserved logical folder marker:

```text
D:/Media/.wms_segments/__root__/000000/root-file.jpg
```

## Configuration

Settings are environment-backed using the existing `WMS_` prefix:

- `WMS_STORAGE_SEGMENTATION_ENABLED=true`
- `WMS_STORAGE_SEGMENT_THRESHOLD=10000`
- `WMS_STORAGE_SEGMENT_SIZE=10000`
- `WMS_STORAGE_SEGMENT_FOLDER_NAME=.wms_segments`

The threshold decides when a logical folder becomes segmented. The size decides how
many files are placed in each bucket before the next bucket is used.

## Database Contract

`media_items` stores:

- `path`: logical path, used for display, search, and stable media identity.
- `physical_path`: actual path on disk, used for filesystem operations.
- `relative_dir`: logical folder, never a segment folder.
- `storage_segment`: optional bucket path such as `Photos/000001`.

Existing rows are migrated with `physical_path = path` and `storage_segment = NULL`.

## Scanner Contract

Scanner behavior:

- Skip `.wms_segments` during normal collection.
- Collect normal logical files from configured library paths.
- Load existing rows by logical path and physical path.
- If a logical folder already has segmented rows, new files discovered in that logical
  folder are moved into a segment during ingestion.
- If a logical folder exceeds the threshold during scan/rescan, unsegmented files in
  that folder are moved into segment buckets and the existing DB rows are updated.
- Mark-missing checks use physical paths for existence and logical paths for scope.

## Resolver Contract

All disk IO goes through helper functions:

- `media_physical_path(media)`
- `media_logical_path(media)`
- `media_display_path(media)`

No new code should call `Path(media.path)` for file IO. `media.path` is logical.

## Frontend Contract

The API keeps returning `path` and `relative_dir` as logical display values. The
frontend should not need to know about segment buckets for normal gallery use.

If the API exposes `physical_path`, the UI should only show it in debugging or admin
details.

## Risk Areas

- Moving files is a side effect of scan/rescan. This must be configurable and logged.
- External apps watching folders may see files disappear from logical folders.
- Segment conflict handling must avoid overwriting files.
- Preview cache should remain logical-folder based, not segment-folder based.
- Any missed `Path(media.path)` call can cause false missing files after migration.

## Implementation Checklist

1. Add settings and model fields.
2. Add migration for `physical_path` and `storage_segment`.
3. Add storage helper service.
4. Update probe, preview, file serving, clean-missing, redownload, trash, import, and
   migration paths to use physical-path helpers.
5. Update scanner collection/ingestion to skip segment roots, preserve logical paths,
   and move files into segments when required.
6. Keep facets/search/filtering on logical `relative_dir` and logical `path`.
7. Add tests for migration, scan segmentation, rescan placement, serving path
   resolution, and folder facets.
