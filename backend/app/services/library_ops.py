"""Library import and migration helpers."""

from __future__ import annotations

import asyncio
import shutil
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Awaitable, Callable, Literal, Sequence

from sqlalchemy import func, select, update
from sqlmodel.ext.asyncio.session import AsyncSession

from app.models import Library, LibraryPath, MediaItem, MediaPreference
from app.services.scanner import (
    DiscoveredFile,
    ScanPath,
    collect_media_paths,
    ingest_discovered_files,
)
from app.services.storage import media_physical_path

TransferConflict = Literal["rename", "overwrite", "skip"]
TransferMode = Literal["move", "copy"]
ConflictAction = Literal["keep_source", "keep_destination", "keep_both"]


@dataclass(slots=True)
class ImportSummary:
    library_id: int
    source_path: str
    destination_root: str
    total: int
    moved: int
    copied: int
    skipped: int
    failed: int
    created: int
    updated: int
    db_skipped: int
    tagged: int


@dataclass(slots=True)
class MigrationSummary:
    library_id: int
    destination_root: str
    total: int
    moved: int
    renamed: int
    kept_destination: int
    skipped: int
    missing: int
    failed: int
    created: int
    updated: int
    tagged: int
    merged_created: int
    merged_updated: int
    merged_skipped: int
    merged_tagged: int


@dataclass(slots=True)
class ConflictEntry:
    conflict_id: str
    source_path: str
    destination_path: str
    source_size: int | None
    destination_size: int | None
    source_modified: datetime | None
    destination_modified: datetime | None


@dataclass(slots=True)
class ConflictResolution:
    conflict_id: str
    action: ConflictAction
    rename_to: str | None = None


def _resolve_destination(dest: Path, conflict: TransferConflict) -> Path | None:
    if not dest.exists():
        return dest
    if conflict == "skip":
        return None
    if conflict == "overwrite":
        if dest.is_dir():
            raise IsADirectoryError(f"Destination is a directory: {dest}")
        dest.unlink()
        return dest

    stem = dest.stem
    suffix = dest.suffix
    index = 1
    candidate = dest.with_name(f"{stem}_{index}{suffix}")
    while candidate.exists():
        index += 1
        candidate = dest.with_name(f"{stem}_{index}{suffix}")
    return candidate


def _relative_dir_for_root(dest_path: Path, root: Path) -> str | None:
    try:
        relative = dest_path.parent.relative_to(root)
        relative_str = relative.as_posix()
        return relative_str if relative_str else "."
    except ValueError:
        return dest_path.parent.as_posix()


def _transfer_file_sync(source: Path, dest: Path, mode: TransferMode) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    if mode == "move":
        shutil.move(str(source), str(dest))
    else:
        shutil.copy2(str(source), str(dest))


def _normalise_conflict_id(value: str) -> str:
    return value.replace("\\", "/").lower()


def _normalise_path_for_compare(path: Path | str) -> str:
    return str(path).replace("\\", "/").lower().rstrip("/")


async def _replace_library_paths(
    session: AsyncSession,
    *,
    library_id: int,
    destination_root: Path,
) -> None:
    stmt_paths = select(LibraryPath).where(LibraryPath.library_id == library_id)
    result_paths = await session.exec(stmt_paths)
    for path_entry in result_paths.scalars().all():
        await session.delete(path_entry)
    session.add(LibraryPath(library_id=library_id, path=str(destination_root), recursive=True))


async def _clear_library_paths(session: AsyncSession, *, library_id: int) -> None:
    stmt_paths = select(LibraryPath).where(LibraryPath.library_id == library_id)
    result_paths = await session.exec(stmt_paths)
    for path_entry in result_paths.scalars().all():
        await session.delete(path_entry)


async def _ensure_library_path(
    session: AsyncSession,
    *,
    library_id: int,
    destination_root: Path,
) -> None:
    dest_key = _normalise_path_for_compare(destination_root)
    stmt_paths = select(LibraryPath).where(LibraryPath.library_id == library_id)
    result_paths = await session.exec(stmt_paths)
    for path_entry in result_paths.scalars().all():
        if _normalise_path_for_compare(path_entry.path) == dest_key:
            path_entry.path = str(destination_root)
            path_entry.recursive = True
            return
    session.add(LibraryPath(library_id=library_id, path=str(destination_root), recursive=True))


def _safe_filename(value: str) -> str | None:
    candidate = Path(value).name.strip()
    if not candidate or candidate in (".", ".."):
        return None
    return candidate


def _resolve_keep_both(dest_path: Path, rename_to: str | None) -> Path:
    if rename_to:
        safe_name = _safe_filename(rename_to)
        if safe_name:
            candidate = dest_path.with_name(safe_name)
            if candidate.exists():
                return _resolve_destination(candidate, "rename") or candidate
            return candidate
    return _resolve_destination(dest_path, "rename") or dest_path


def _build_resolution_map(
    resolutions: Sequence[ConflictResolution] | None,
) -> dict[str, ConflictResolution]:
    if not resolutions:
        return {}
    return {_normalise_conflict_id(entry.conflict_id): entry for entry in resolutions}


async def preview_import_conflicts(
    *,
    library: Library,
    source_path: Path,
    preserve_structure: bool,
    limit: int,
) -> tuple[int, list[ConflictEntry]]:
    if not library.root_path:
        raise ValueError("Library root_path is required for imports")

    dest_root = Path(library.root_path).expanduser()
    source_root = source_path.expanduser()
    if not source_root.exists():
        raise ValueError(f"Source path not found: {source_root}")

    include_patterns = [
        pattern.strip()
        for pattern in (library.include_patterns or "").split(";")
        if pattern.strip()
    ]
    exclude_patterns = [
        pattern.strip()
        for pattern in (library.exclude_patterns or "").split(";")
        if pattern.strip()
    ]

    scan_paths = [ScanPath(path=source_root, recursive=True)]
    discovered_files = await asyncio.to_thread(
        collect_media_paths,
        scan_paths,
        include_patterns,
        exclude_patterns,
    )

    total_conflicts = 0
    conflicts: list[ConflictEntry] = []

    for file in discovered_files:
        try:
            if preserve_structure:
                try:
                    relative_path = file.absolute_path.relative_to(file.source_root)
                except ValueError:
                    relative_path = Path(file.absolute_path.name)
            else:
                relative_path = Path(file.absolute_path.name)

            dest_path = dest_root / relative_path
            if not dest_path.exists():
                continue
            try:
                if not dest_path.is_file():
                    continue
            except OSError:
                continue

            total_conflicts += 1
            if limit > 0 and len(conflicts) >= limit:
                continue

            try:
                dest_stat = dest_path.stat()
                dest_size = dest_stat.st_size
                dest_modified = datetime.fromtimestamp(dest_stat.st_mtime)
            except OSError:
                dest_size = None
                dest_modified = None

            conflicts.append(
                ConflictEntry(
                    conflict_id=str(file.absolute_path),
                    source_path=str(file.absolute_path),
                    destination_path=str(dest_path),
                    source_size=file.size_bytes,
                    destination_size=dest_size,
                    source_modified=file.modified_at,
                    destination_modified=dest_modified,
                )
            )
        except OSError:
            continue

    return total_conflicts, conflicts


async def preview_migrate_conflicts(
    session: AsyncSession,
    *,
    library: Library,
    destination_root: Path,
    limit: int,
    allow_existing_root: bool = False,
) -> tuple[int, list[ConflictEntry]]:
    dest_root = destination_root.expanduser()
    if library.root_path:
        try:
            if dest_root.resolve().as_posix().lower() == Path(library.root_path).resolve().as_posix().lower():
                raise ValueError("Destination matches existing library root")
        except OSError:
            pass
    if not allow_existing_root:
        existing_stmt = select(Library).where(
            func.lower(Library.root_path) == str(dest_root).lower(),
            Library.id != library.id,
        )
        existing_result = await session.exec(existing_stmt)
        if existing_result.first() is not None:
            raise ValueError("Destination path already belongs to another library")

    stmt = select(MediaItem).where(MediaItem.library_id == library.id)
    result = await session.exec(stmt)
    items = result.scalars().all()

    total_conflicts = 0
    conflicts: list[ConflictEntry] = []

    for item in items:
        source_path = media_physical_path(item)
        relative_dir = item.relative_dir or "."
        if relative_dir in ("", "."):
            relative_path = Path(item.filename)
        else:
            relative_path = Path(relative_dir) / item.filename
        dest_path = dest_root / relative_path
        if not dest_path.exists():
            continue
        try:
            if not dest_path.is_file():
                continue
        except OSError:
            continue

        total_conflicts += 1
        if limit > 0 and len(conflicts) >= limit:
            continue

        try:
            dest_stat = dest_path.stat()
            dest_size = dest_stat.st_size
            dest_modified = datetime.fromtimestamp(dest_stat.st_mtime)
        except OSError:
            dest_size = None
            dest_modified = None

        source_size = item.size_bytes
        source_modified = item.modified_at
        conflicts.append(
            ConflictEntry(
                conflict_id=str(item.id),
                source_path=str(source_path),
                destination_path=str(dest_path),
                source_size=source_size,
                destination_size=dest_size,
                source_modified=source_modified,
                destination_modified=dest_modified,
            )
        )

    return total_conflicts, conflicts


async def import_folder_to_library(
    session: AsyncSession,
    *,
    library: Library,
    source_path: Path,
    move: bool,
    conflict: TransferConflict,
    preserve_structure: bool,
    tags: Sequence[str] | None,
    preference: MediaPreference,
    conflict_resolutions: Sequence[ConflictResolution] | None = None,
    report_progress: Callable[[int, int], Awaitable[None]] | None = None,
    batch_size: int = 200,
) -> ImportSummary:
    if not library.root_path:
        raise ValueError("Library root_path is required for imports")

    dest_root = Path(library.root_path).expanduser()
    dest_root.mkdir(parents=True, exist_ok=True)

    source_root = source_path.expanduser()
    if not source_root.exists():
        raise ValueError(f"Source path not found: {source_root}")
    try:
        if source_root.resolve().as_posix().lower() == dest_root.resolve().as_posix().lower():
            raise ValueError("Source path matches library root")
    except OSError:
        pass

    include_patterns = [
        pattern.strip()
        for pattern in (library.include_patterns or "").split(";")
        if pattern.strip()
    ]
    exclude_patterns = [
        pattern.strip()
        for pattern in (library.exclude_patterns or "").split(";")
        if pattern.strip()
    ]

    scan_paths = [ScanPath(path=source_root, recursive=True)]
    discovered_files = await asyncio.to_thread(
        collect_media_paths,
        scan_paths,
        include_patterns,
        exclude_patterns,
    )

    total = len(discovered_files)
    if report_progress:
        await report_progress(0, total)

    moved = 0
    copied = 0
    skipped = 0
    failed = 0
    created = 0
    updated = 0
    db_skipped = 0
    tagged = 0

    pending_files: list[DiscoveredFile] = []
    mode: TransferMode = "move" if move else "copy"
    resolution_map = _build_resolution_map(conflict_resolutions)

    async def _ingest_batch() -> None:
        nonlocal created, updated, db_skipped, tagged, pending_files
        if not pending_files:
            return
        summary = await ingest_discovered_files(
            session,
            library=library,
            discovered_files=pending_files,
            tags=tags or [],
            preference=preference,
            apply_preference_to_existing=False,
        )
        created += summary.created
        updated += summary.updated
        db_skipped += summary.skipped
        tagged += summary.tagged
        pending_files = []

    for index, file in enumerate(discovered_files, start=1):
        try:
            if preserve_structure:
                try:
                    relative_path = file.absolute_path.relative_to(file.source_root)
                except ValueError:
                    relative_path = Path(file.absolute_path.name)
            else:
                relative_path = Path(file.absolute_path.name)

            dest_path = dest_root / relative_path
            if dest_path == file.absolute_path:
                skipped += 1
                continue

            resolved_dest = dest_path
            if dest_path.exists():
                conflict_id = _normalise_conflict_id(str(file.absolute_path))
                resolution = resolution_map.get(conflict_id)
                if resolution:
                    if resolution.action == "keep_destination":
                        try:
                            if not dest_path.is_file():
                                failed += 1
                                continue
                        except OSError:
                            failed += 1
                            continue
                        skipped += 1
                        continue
                    if resolution.action == "keep_both":
                        resolved_dest = _resolve_keep_both(dest_path, resolution.rename_to)
                    else:
                        resolved_dest = _resolve_destination(dest_path, "overwrite") or dest_path
                else:
                    resolved_dest = _resolve_destination(dest_path, conflict)
                    if resolved_dest is None:
                        skipped += 1
                        continue
            else:
                resolved_dest = dest_path

            await asyncio.to_thread(_transfer_file_sync, file.absolute_path, resolved_dest, mode)

            if mode == "move":
                moved += 1
            else:
                copied += 1

            try:
                stat = resolved_dest.stat()
                size_bytes = stat.st_size
                modified_at = datetime.fromtimestamp(stat.st_mtime)
            except OSError:
                size_bytes = file.size_bytes
                modified_at = file.modified_at

            pending_files.append(
                DiscoveredFile(
                    absolute_path=resolved_dest,
                    extension=file.extension,
                    kind=file.kind,
                    size_bytes=size_bytes,
                    modified_at=modified_at,
                    source_root=dest_root,
                )
            )

            if len(pending_files) >= batch_size:
                await _ingest_batch()
        except (FileNotFoundError, PermissionError, OSError):
            failed += 1
        finally:
            if report_progress:
                await report_progress(index, total)

    await _ingest_batch()

    return ImportSummary(
        library_id=library.id,
        source_path=str(source_root),
        destination_root=str(dest_root),
        total=total,
        moved=moved,
        copied=copied,
        skipped=skipped,
        failed=failed,
        created=created,
        updated=updated,
        db_skipped=db_skipped,
        tagged=tagged,
    )


async def migrate_library_to_root(
    session: AsyncSession,
    *,
    library: Library,
    destination_root: Path,
    conflict: TransferConflict,
    update_library_paths: bool,
    merge_destination: bool,
    preference: MediaPreference,
    conflict_resolutions: Sequence[ConflictResolution] | None = None,
    merge_into_existing: bool = False,
    report_progress: Callable[[int, int], Awaitable[None]] | None = None,
) -> MigrationSummary:
    dest_root = destination_root.expanduser()
    dest_root.mkdir(parents=True, exist_ok=True)
    if library.root_path:
        try:
            if dest_root.resolve().as_posix().lower() == Path(library.root_path).resolve().as_posix().lower():
                raise ValueError("Destination matches existing library root")
        except OSError:
            pass
    merge_target_library_id: int | None = None
    merge_target_library: Library | None = None
    if update_library_paths:
        existing_stmt = select(Library).where(
            func.lower(Library.root_path) == str(dest_root).lower(),
            Library.id != library.id,
        )
        existing_result = await session.exec(existing_stmt)
        existing_library = existing_result.scalars().first()
        if existing_library is not None:
            if not merge_into_existing:
                raise ValueError("Destination path already belongs to another library")
            merge_target_library_id = existing_library.id
            merge_target_library = existing_library
            update_library_paths = False

    stmt = select(MediaItem).where(MediaItem.library_id == library.id)
    result = await session.exec(stmt)
    items = result.scalars().all()

    total = len(items)
    if report_progress:
        await report_progress(0, total)

    moved = 0
    renamed = 0
    kept_destination = 0
    skipped = 0
    missing = 0
    failed = 0
    resolution_map = _build_resolution_map(conflict_resolutions)

    for index, item in enumerate(items, start=1):
        source_path = media_physical_path(item)
        if not source_path.exists():
            if not item.is_missing:
                item.is_missing = True
                try:
                    await session.commit()
                except Exception:
                    await session.rollback()
                    failed += 1
            missing += 1
            if report_progress:
                await report_progress(index, total)
            continue

        relative_dir = item.relative_dir or "."
        if relative_dir in ("", "."):
            relative_path = Path(item.filename)
        else:
            relative_path = Path(relative_dir) / item.filename

        target_path = dest_root / relative_path
        try:
            resolved_dest = target_path
            if target_path.exists():
                conflict_id = _normalise_conflict_id(str(item.id))
                resolution = resolution_map.get(conflict_id)
                if resolution:
                    if resolution.action == "keep_destination":
                        try:
                            if not target_path.is_file():
                                failed += 1
                                if report_progress:
                                    await report_progress(index, total)
                                continue
                        except OSError:
                            failed += 1
                            if report_progress:
                                await report_progress(index, total)
                            continue
                        try:
                            stat = target_path.stat()
                            item.size_bytes = stat.st_size
                            item.modified_at = datetime.fromtimestamp(stat.st_mtime)
                        except OSError:
                            pass
                        item.path = str(target_path)
                        item.physical_path = str(target_path)
                        item.filename = target_path.name
                        item.relative_dir = _relative_dir_for_root(target_path, dest_root)
                        item.is_missing = False
                        if merge_target_library_id is not None:
                            item.library_id = merge_target_library_id
                        kept_destination += 1
                        skipped += 1
                        try:
                            await session.commit()
                        except Exception:
                            await session.rollback()
                            failed += 1
                        if report_progress:
                            await report_progress(index, total)
                        continue
                    if resolution.action == "keep_both":
                        resolved_dest = _resolve_keep_both(target_path, resolution.rename_to)
                    else:
                        resolved_dest = _resolve_destination(target_path, "overwrite") or target_path
                else:
                    resolved_dest = _resolve_destination(target_path, conflict)
                    if resolved_dest is None:
                        skipped += 1
                        continue
            else:
                resolved_dest = target_path

            if resolved_dest != target_path:
                renamed += 1
            await asyncio.to_thread(_transfer_file_sync, source_path, resolved_dest, "move")
            try:
                stat = resolved_dest.stat()
                item.size_bytes = stat.st_size
                item.modified_at = datetime.fromtimestamp(stat.st_mtime)
            except OSError:
                pass
            item.path = str(resolved_dest)
            item.physical_path = str(resolved_dest)
            item.filename = resolved_dest.name
            item.relative_dir = _relative_dir_for_root(resolved_dest, dest_root)
            item.is_missing = False
            if merge_target_library_id is not None:
                item.library_id = merge_target_library_id
            moved += 1
            try:
                await session.commit()
            except Exception:
                await session.rollback()
                failed += 1
        except (FileNotFoundError, PermissionError, OSError):
            failed += 1
        finally:
            if report_progress:
                await report_progress(index, total)

    if update_library_paths:
        library.root_path = str(dest_root)
        library.updated_at = datetime.utcnow()
        if skipped or missing or failed:
            await _ensure_library_path(session, library_id=library.id, destination_root=dest_root)
        else:
            await _replace_library_paths(session, library_id=library.id, destination_root=dest_root)
        await session.commit()

    merged_created = 0
    merged_updated = 0
    merged_skipped = 0
    merged_tagged = 0

    if merge_destination:
        if merge_target_library_id is not None and merge_target_library is None:
            merge_target_library = await session.get(Library, merge_target_library_id)
            if merge_target_library is None:
                raise ValueError("Target library not found for merge")

        merge_library = merge_target_library or library
        include_patterns = [
            pattern.strip()
            for pattern in (merge_library.include_patterns or "").split(";")
            if pattern.strip()
        ]
        exclude_patterns = [
            pattern.strip()
            for pattern in (merge_library.exclude_patterns or "").split(";")
            if pattern.strip()
        ]
        scan_paths = [ScanPath(path=dest_root, recursive=True)]
        discovered_files = await asyncio.to_thread(
            collect_media_paths,
            scan_paths,
            include_patterns,
            exclude_patterns,
        )
        merge_summary = await ingest_discovered_files(
            session,
            library=merge_library,
            discovered_files=discovered_files,
            tags=[],
            preference=preference,
            apply_preference_to_existing=False,
        )
        merged_created = merge_summary.created
        merged_updated = merge_summary.updated
        merged_skipped = merge_summary.skipped
        merged_tagged = merge_summary.tagged

    if merge_target_library_id is not None:
        await session.exec(
            update(MediaItem)
            .where(MediaItem.library_id == library.id)
            .values(library_id=merge_target_library_id)
        )
        await _ensure_library_path(
            session,
            library_id=merge_target_library_id,
            destination_root=dest_root,
        )
        await _clear_library_paths(session, library_id=library.id)
        library.root_path = None
        library.updated_at = datetime.utcnow()
        await session.commit()

    return MigrationSummary(
        library_id=library.id,
        destination_root=str(dest_root),
        total=total,
        moved=moved,
        renamed=renamed,
        kept_destination=kept_destination,
        skipped=skipped,
        missing=missing,
        failed=failed,
        created=merged_created,
        updated=merged_updated,
        tagged=merged_tagged,
        merged_created=merged_created,
        merged_updated=merged_updated,
        merged_skipped=merged_skipped,
        merged_tagged=merged_tagged,
    )
