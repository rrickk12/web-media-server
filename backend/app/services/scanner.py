"""Filesystem scanner service for media libraries."""

from __future__ import annotations

import asyncio
import logging
import os
import time
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Awaitable, Callable, Iterable, Sequence, TypeVar

from sqlalchemy import delete, func, select, update
from sqlmodel.ext.asyncio.session import AsyncSession

from app.core.config import get_settings
from app.core.shuffle import compute_shuffle_key
from app.media.probe import MediaMetadata, probe_media
from app.models import (
    Library,
    MediaItem,
    MediaKind,
    MediaPreference,
    MediaPreviewStatus,
    MediaProbeStatus,
    MediaTag,
    Tag,
)
from app.services.storage import (
    is_segment_storage_path,
    move_file_to_segment,
    normalise_relative_dir,
)

SUPPORTED_IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".gif", ".webp", ".bmp", ".tiff"}
SUPPORTED_VIDEO_EXTS = {".mp4", ".mov", ".mkv", ".avi", ".wmv", ".flv", ".webm", ".m4v"}
SUPPORTED_AUDIO_EXTS = {".mp3", ".wav", ".flac", ".aac", ".ogg", ".m4a"}
SCAN_HEARTBEAT_SECONDS = 10
SCAN_COLLECTION_PROGRESS_SECONDS = 1.0
PREVIEW_PRIORITY_BACKGROUND = 10

logger = logging.getLogger(__name__)

@dataclass(slots=True)
class ScanPath:
    path: Path
    recursive: bool


@dataclass(slots=True)
class DiscoveredFile:
    absolute_path: Path
    extension: str
    kind: MediaKind
    size_bytes: int
    modified_at: datetime
    source_root: Path
    logical_path: Path | None = None
    storage_segment: str | None = None


@dataclass(slots=True)
class ScanSummary:
    library_id: int
    discovered: int
    created: int
    updated: int
    skipped: int
    tagged: int


@dataclass(slots=True)
class CleanMissingSummary:
    library_id: int
    total_missing: int
    removed: int
    restored: int
    failed: int
    checked: int


@dataclass(slots=True)
class CollectionProgress:
    scanned_dirs: int = 0
    scanned_files: int = 0
    matched_files: int = 0
    current_path: str | None = None
    completed: bool = False


def _cheap_shuffle_seed(path: Path, size_bytes: int, modified_at: datetime) -> str:
    return f"{path}|{size_bytes}|{int(modified_at.timestamp())}"


def _classify_extension(ext: str) -> MediaKind | None:
    ext_lower = ext.lower()
    if ext_lower in SUPPORTED_IMAGE_EXTS:
        return MediaKind.IMAGE
    if ext_lower in SUPPORTED_VIDEO_EXTS:
        return MediaKind.VIDEO
    if ext_lower in SUPPORTED_AUDIO_EXTS:
        return MediaKind.AUDIO
    if ext_lower == ".gif":
        return MediaKind.GIF
    return None


def _match_patterns(name: str, patterns: Sequence[str]) -> bool:
    if not patterns:
        return True
    lowered_name = name.lower()
    return any(Path(lowered_name).match(pattern.lower()) for pattern in patterns)


def _derive_relative_dir(path: Path, root: Path) -> str | None:
    """Return directory relative to the scan root using POSIX separators."""

    try:
        relative = path.parent.relative_to(root)
        relative_str = relative.as_posix()
        return relative_str if relative_str else "."
    except ValueError:
        return path.parent.as_posix()


def _relative_parts(candidate: Path, root: Path) -> tuple[str, ...]:
    try:
        return candidate.relative_to(root).parts
    except ValueError:
        return ()
    except OSError:
        return ()


def _is_preview_cache_path(candidate: Path, root: Path) -> bool:
    preview_folder = get_settings().preview_folder_name.strip().lower()
    if not preview_folder:
        return False
    relative_parts = _relative_parts(candidate, root)
    return len(relative_parts) > 0 and relative_parts[0].lower() == preview_folder


def _is_internal_storage_path(candidate: Path, root: Path) -> bool:
    return _is_preview_cache_path(candidate, root) or is_segment_storage_path(candidate, root)


def _collect_paths(
    scan_paths: Sequence[ScanPath],
    include: Sequence[str],
    exclude: Sequence[str],
    progress: CollectionProgress | None = None,
) -> list[DiscoveredFile]:
    files: list[DiscoveredFile] = []
    last_log_at = time.monotonic()
    scanned_dirs = 0
    scanned_files = 0
    matched_files = 0

    include_patterns = [pattern for pattern in include if pattern]
    exclude_patterns = [pattern for pattern in exclude if pattern]

    for scan_path in scan_paths:
        root = scan_path.path.absolute()
        try:
            if not root.exists():
                continue
        except OSError:
            continue

        def _update_progress(*, current_path: Path | None = None) -> None:
            if progress is None:
                return
            progress.scanned_dirs = scanned_dirs
            progress.scanned_files = scanned_files
            progress.matched_files = matched_files
            if current_path is not None:
                progress.current_path = str(current_path)

        def _maybe_log_heartbeat(current_path: Path) -> None:
            nonlocal last_log_at
            now = time.monotonic()
            if now - last_log_at < SCAN_HEARTBEAT_SECONDS:
                return
            logger.info(
                "scan collect heartbeat: dirs=%s files=%s matched=%s current=%s",
                scanned_dirs,
                scanned_files,
                matched_files,
                current_path,
            )
            last_log_at = now

        def _maybe_add_file(candidate: Path, *, stat_result: os.stat_result | None = None) -> None:
            nonlocal scanned_files, matched_files
            scanned_files += 1
            _update_progress(current_path=candidate)
            if _is_internal_storage_path(candidate, root):
                return
            ext = candidate.suffix
            kind = _classify_extension(ext)
            if kind is None:
                return

            name = candidate.name
            if include_patterns and not _match_patterns(name, include_patterns):
                return
            if exclude_patterns and _match_patterns(name, exclude_patterns):
                return

            try:
                stat = stat_result if stat_result is not None else candidate.stat()
            except OSError:
                return

            absolute_path = Path(os.path.abspath(candidate))

            files.append(
                DiscoveredFile(
                    absolute_path=absolute_path,
                    extension=ext.lower(),
                    kind=kind,
                    size_bytes=stat.st_size,
                    modified_at=datetime.fromtimestamp(stat.st_mtime),
                    source_root=root,
                )
            )
            matched_files += 1

        try:
            if root.is_file():
                _maybe_add_file(root)
                continue
        except OSError:
            continue

        stack: list[Path] = [root]
        while stack:
            current = stack.pop()
            scanned_dirs += 1
            _update_progress(current_path=current)
            try:
                with os.scandir(current) as entries:
                    for entry in entries:
                        candidate = Path(entry.path)
                        if _is_internal_storage_path(candidate, root):
                            _maybe_log_heartbeat(candidate)
                            continue

                        relative_parts = _relative_parts(candidate, root)
                        if relative_parts:
                            candidate_parts = relative_parts
                        else:
                            candidate_parts = candidate.parts

                        if any(part.lower() == "trash" for part in candidate_parts):
                            _maybe_log_heartbeat(candidate)
                            continue

                        try:
                            is_symlink = entry.is_symlink()
                        except OSError:
                            _maybe_log_heartbeat(candidate)
                            continue

                        try:
                            if entry.is_dir(follow_symlinks=False):
                                if not is_symlink and scan_path.recursive:
                                    stack.append(candidate)
                                _maybe_log_heartbeat(candidate)
                                continue
                        except OSError:
                            _maybe_log_heartbeat(candidate)
                            continue

                        try:
                            if not entry.is_file(follow_symlinks=False):
                                _maybe_log_heartbeat(candidate)
                                continue
                        except OSError:
                            _maybe_log_heartbeat(candidate)
                            continue

                        try:
                            stat_result = entry.stat(follow_symlinks=False)
                        except OSError:
                            _maybe_log_heartbeat(candidate)
                            continue

                        _maybe_add_file(candidate, stat_result=stat_result)
                        _maybe_log_heartbeat(candidate)
            except OSError:
                continue
    logger.info(
        "scan collect done: dirs=%s files=%s matched=%s total=%s",
        scanned_dirs,
        scanned_files,
        matched_files,
        len(files),
    )
    if progress is not None:
        progress.scanned_dirs = scanned_dirs
        progress.scanned_files = scanned_files
        progress.matched_files = matched_files
        progress.completed = True
    return files


def collect_media_paths(
    scan_paths: Sequence[ScanPath],
    include: Sequence[str],
    exclude: Sequence[str],
) -> list[DiscoveredFile]:
    return _collect_paths(scan_paths, include, exclude)


T = TypeVar("T")


def _chunked(sequence: Sequence[T], size: int) -> Iterable[list[T]]:
    if size <= 0:
        yield list(sequence)
        return
    for index in range(0, len(sequence), size):
        yield list(sequence[index:index + size])


async def _fetch_existing_by_paths(
    session: AsyncSession,
    *,
    library_id: int,
    paths: Sequence[str],
) -> dict[str, MediaItem]:
    if not paths:
        return {}
    unique_paths = list(dict.fromkeys(paths))
    existing: dict[str, MediaItem] = {}
    for chunk in _chunked(unique_paths, 750):
        stmt = select(MediaItem).where(
            MediaItem.library_id == library_id,
            MediaItem.path.in_(chunk),
        )
        result = await session.exec(stmt)
        for item in result.scalars().all():
            existing[item.path] = item
    return existing


async def _fetch_existing_by_physical_paths(
    session: AsyncSession,
    *,
    library_id: int,
    paths: Sequence[str],
) -> dict[str, MediaItem]:
    if not paths:
        return {}
    unique_paths = list(dict.fromkeys(paths))
    existing: dict[str, MediaItem] = {}
    for chunk in _chunked(unique_paths, 750):
        stmt = select(MediaItem).where(
            MediaItem.library_id == library_id,
            MediaItem.physical_path.in_(chunk),
        )
        result = await session.exec(stmt)
        for item in result.scalars().all():
            if item.physical_path:
                existing[item.physical_path] = item
    return existing


def _logical_path(file: DiscoveredFile) -> Path:
    return file.logical_path or file.absolute_path


async def _count_existing_by_relative_dir(
    session: AsyncSession,
    *,
    library_id: int,
) -> dict[str, int]:
    result = await session.exec(
        select(MediaItem.relative_dir, func.count())
        .where(MediaItem.library_id == library_id)
        .group_by(MediaItem.relative_dir)
    )
    return {
        normalise_relative_dir(relative_dir): int(count)
        for relative_dir, count in result.all()
    }


async def _load_segmented_relative_dirs(
    session: AsyncSession,
    *,
    library_id: int,
) -> set[str]:
    result = await session.exec(
        select(MediaItem.relative_dir)
        .where(MediaItem.library_id == library_id, MediaItem.storage_segment.is_not(None))
        .distinct()
    )
    return {normalise_relative_dir(relative_dir) for relative_dir in result.scalars().all()}


async def _count_segmented_existing_by_relative_dir(
    session: AsyncSession,
    *,
    library_id: int,
) -> dict[str, int]:
    result = await session.exec(
        select(MediaItem.relative_dir, func.count())
        .where(MediaItem.library_id == library_id, MediaItem.storage_segment.is_not(None))
        .group_by(MediaItem.relative_dir)
    )
    return {
        normalise_relative_dir(relative_dir): int(count)
        for relative_dir, count in result.all()
    }


async def _apply_scan_segmentation(
    session: AsyncSession,
    *,
    library: Library,
    discovered_files: Sequence[DiscoveredFile],
) -> list[DiscoveredFile]:
    settings = get_settings()
    if (
        not settings.storage_segmentation_enabled
        or settings.storage_segment_threshold <= 0
        or settings.storage_segment_size <= 0
        or library.id is None
    ):
        return list(discovered_files)

    grouped: dict[tuple[str, str], list[DiscoveredFile]] = {}
    for file in discovered_files:
        relative_dir = normalise_relative_dir(_derive_relative_dir(_logical_path(file), file.source_root))
        grouped.setdefault((str(file.source_root), relative_dir), []).append(file)

    existing_counts = await _count_existing_by_relative_dir(session, library_id=library.id)
    segmented_counts = await _count_segmented_existing_by_relative_dir(session, library_id=library.id)
    segmented_dirs = await _load_segmented_relative_dirs(session, library_id=library.id)

    output: list[DiscoveredFile] = []
    for (root_str, relative_dir), files in grouped.items():
        existing_count = existing_counts.get(relative_dir, 0)
        should_segment = (
            relative_dir in segmented_dirs
            or existing_count + len(files) > settings.storage_segment_threshold
        )
        if not should_segment:
            output.extend(files)
            continue

        source_root = Path(root_str)
        existing_segmented_count = segmented_counts.get(relative_dir, 0)
        for offset, file in enumerate(files):
            logical_path = _logical_path(file)
            absolute_path = file.absolute_path
            storage_segment = file.storage_segment

            if not is_segment_storage_path(absolute_path, source_root):
                bucket_index = (existing_segmented_count + offset) // settings.storage_segment_size
                try:
                    absolute_path, storage_segment = await asyncio.to_thread(
                        move_file_to_segment,
                        absolute_path,
                        source_root,
                        relative_dir,
                        bucket_index,
                    )
                    logger.info(
                        "segmented media file: logical=%s physical=%s segment=%s",
                        logical_path,
                        absolute_path,
                        storage_segment,
                    )
                except OSError:
                    logger.warning("failed to segment media file: %s", absolute_path)

            try:
                stat = absolute_path.stat()
                size_bytes = stat.st_size
                modified_at = datetime.fromtimestamp(stat.st_mtime)
            except OSError:
                size_bytes = file.size_bytes
                modified_at = file.modified_at

            output.append(
                DiscoveredFile(
                    absolute_path=absolute_path,
                    extension=file.extension,
                    kind=file.kind,
                    size_bytes=size_bytes,
                    modified_at=modified_at,
                    source_root=file.source_root,
                    logical_path=logical_path,
                    storage_segment=storage_segment,
                )
            )
    return output


async def _ensure_tags(
    session: AsyncSession,
    tag_names: Sequence[str],
) -> list[Tag]:
    normalised = [tag.strip() for tag in tag_names if tag.strip()]
    if not normalised:
        return []

    existing_stmt = select(Tag).where(Tag.name.in_(normalised))
    result = await session.exec(existing_stmt)
    existing = {tag.name: tag for tag in result.all()}

    created: list[Tag] = []
    for tag_name in normalised:
        if tag_name not in existing:
            tag = Tag(name=tag_name)
            session.add(tag)
            created.append(tag)
            existing[tag_name] = tag
    if created:
        await session.flush()
    return list(existing.values())


async def _apply_metadata(media: MediaItem, metadata: MediaMetadata) -> None:
    media.duration_ms = metadata.duration_ms
    media.width = metadata.width
    media.height = metadata.height
    media.codec = metadata.codec
    media.bitrate = metadata.bitrate
    media.fps = metadata.fps


async def ingest_discovered_files(
    session: AsyncSession,
    *,
    library: Library,
    discovered_files: Sequence[DiscoveredFile],
    tags: Sequence[str] | None = None,
    preference: MediaPreference = MediaPreference.NEUTRAL,
    apply_preference_to_existing: bool = False,
    defer_probe: bool | None = None,
    report_progress: Callable[[int, int], Awaitable[None]] | None = None,
    batch_size: int = 200,
) -> ScanSummary:
    total = len(discovered_files)
    if report_progress:
        await report_progress(0, total)

    discovered = total
    created = 0
    updated = 0
    skipped = 0
    tagged_count = 0

    settings = get_settings()
    defer_probe = settings.scan_defer_probe if defer_probe is None else defer_probe
    probe_timeout: int | None = None
    if settings.scan_probe_timeout_seconds is not None and settings.scan_probe_timeout_seconds > 0:
        probe_timeout = settings.scan_probe_timeout_seconds
    probe_max_bytes = None
    if settings.scan_probe_max_mb is not None and settings.scan_probe_max_mb > 0:
        probe_max_bytes = settings.scan_probe_max_mb * 1024 * 1024
    probesize_bytes = None
    if settings.scan_ffprobe_probesize_mb is not None and settings.scan_ffprobe_probesize_mb > 0:
        probesize_bytes = settings.scan_ffprobe_probesize_mb * 1024 * 1024
    analyzeduration_us = None
    if settings.scan_ffprobe_analyzeduration_ms is not None and settings.scan_ffprobe_analyzeduration_ms > 0:
        analyzeduration_us = settings.scan_ffprobe_analyzeduration_ms * 1000

    tag_records = await _ensure_tags(session, tags or [])
    existing_by_path = await _fetch_existing_by_paths(
        session,
        library_id=library.id,
        paths=[str(_logical_path(file)) for file in discovered_files],
    )
    existing_by_physical_path = await _fetch_existing_by_physical_paths(
        session,
        library_id=library.id,
        paths=[str(file.absolute_path) for file in discovered_files],
    )

    pending = 0
    last_commit_at = time.monotonic()
    current_index = 0
    current_path: str | None = None
    heartbeat_running = True

    async def _heartbeat() -> None:
        while heartbeat_running:
            await asyncio.sleep(SCAN_HEARTBEAT_SECONDS)
            if total <= 0:
                continue
            if current_index <= 0:
                continue
            logger.info(
                "scan heartbeat: %s/%s path=%s",
                current_index,
                total,
                current_path or "-",
            )

    heartbeat_task = asyncio.create_task(_heartbeat())

    try:
        for index, file in enumerate(discovered_files, start=1):
            current_index = index
            current_path = str(file.absolute_path)
            started_at = time.monotonic()
            progress_can_flush = pending == 0
            try:
                logical_path = _logical_path(file)
                existing = existing_by_path.get(str(logical_path)) or existing_by_physical_path.get(str(file.absolute_path))
                relative_dir = normalise_relative_dir(_derive_relative_dir(logical_path, file.source_root))
                physical_changed = (
                    existing is not None
                    and (existing.physical_path or existing.path) != str(file.absolute_path)
                )
                storage_segment_changed = existing is not None and existing.storage_segment != file.storage_segment

                size_changed = existing is not None and existing.size_bytes != file.size_bytes
                modified_changed = existing is not None and existing.modified_at != file.modified_at
                relative_changed = existing is not None and existing.relative_dir != relative_dir
                preference_changed = (
                    existing is not None
                    and apply_preference_to_existing
                    and preference != existing.preference
                )
                missing_cleared = existing is not None and existing.is_missing

                needs_probe = existing is None or size_changed or modified_changed
                needs_shuffle_seed = existing is None or size_changed or modified_changed

                metadata = None
                if needs_probe:
                    skip_probe = settings.scan_disable_probe or defer_probe
                    if (
                        not skip_probe
                        and probe_max_bytes is not None
                        and file.kind in (MediaKind.VIDEO, MediaKind.AUDIO)
                        and file.size_bytes > probe_max_bytes
                    ):
                        skip_probe = True
                        logger.info(
                            "scan skip probe due to size: %s bytes=%s",
                            current_path,
                            file.size_bytes,
                        )
                    if not skip_probe:
                        metadata = await probe_media(
                            file.absolute_path,
                            file.kind,
                            timeout_seconds=probe_timeout,
                            probesize_bytes=probesize_bytes,
                            analyzeduration_us=analyzeduration_us,
                        )

                shuffle_seed = ""
                if needs_shuffle_seed:
                    shuffle_seed = _cheap_shuffle_seed(
                        logical_path,
                        file.size_bytes,
                        file.modified_at,
                    )

                if existing is None:
                    shuffle_key = compute_shuffle_key(shuffle_seed or str(logical_path))
                    probe_status = (
                        MediaProbeStatus.PENDING
                        if needs_probe and (settings.scan_disable_probe or defer_probe)
                        else MediaProbeStatus.DONE
                    )
                    preview_status = MediaPreviewStatus.DONE
                    preview_priority = 0
                    preview_requested_at = None
                    if file.kind == MediaKind.VIDEO and settings.preview_worker_enabled:
                        preview_status = MediaPreviewStatus.PENDING
                        preview_priority = PREVIEW_PRIORITY_BACKGROUND
                        preview_requested_at = datetime.utcnow()
                    media = MediaItem(
                        library_id=library.id,
                        path=str(logical_path),
                        physical_path=str(file.absolute_path),
                        filename=logical_path.name,
                        extension=file.extension,
                        kind=file.kind,
                        preference=preference,
                        size_bytes=file.size_bytes,
                        modified_at=file.modified_at,
                        sha1=None,
                        relative_dir=relative_dir,
                        storage_segment=file.storage_segment,
                        shuffle_key=shuffle_key,
                        is_missing=False,
                        probe_status=probe_status,
                        probe_priority=0,
                        probe_requested_at=datetime.utcnow() if probe_status == MediaProbeStatus.PENDING else None,
                        preview_status=preview_status,
                        preview_priority=preview_priority,
                        preview_requested_at=preview_requested_at,
                    )
                    if metadata is not None:
                        await _apply_metadata(media, metadata)
                    session.add(media)
                    await session.flush()
                    created += 1

                    for tag in tag_records:
                        session.add(MediaTag(media_id=media.id, tag_id=tag.id))
                        tagged_count += 1
                else:
                    needs_update = False
                    if size_changed:
                        existing.size_bytes = file.size_bytes
                        needs_update = True
                    if modified_changed:
                        existing.modified_at = file.modified_at
                        needs_update = True
                    if relative_changed:
                        existing.relative_dir = relative_dir
                        needs_update = True
                    if physical_changed:
                        existing.physical_path = str(file.absolute_path)
                        needs_update = True
                    if storage_segment_changed:
                        existing.storage_segment = file.storage_segment
                        needs_update = True
                    if preference_changed:
                        existing.preference = preference
                        needs_update = True
                    if missing_cleared:
                        existing.is_missing = False
                        needs_update = True
                    if metadata is not None:
                        await _apply_metadata(existing, metadata)
                        needs_update = True

                    if needs_shuffle_seed:
                        existing.shuffle_key = compute_shuffle_key(
                            shuffle_seed or str(logical_path)
                        )
                        needs_update = True

                    if needs_probe and (settings.scan_disable_probe or defer_probe):
                        if existing.probe_status != MediaProbeStatus.IN_PROGRESS:
                            existing.probe_status = MediaProbeStatus.PENDING
                            existing.probe_priority = max(existing.probe_priority or 0, 0)
                            existing.probe_requested_at = datetime.utcnow()
                            existing.probe_error = None
                            needs_update = True
                    elif needs_probe:
                        existing.probe_status = MediaProbeStatus.DONE
                        existing.probe_priority = 0
                        existing.probe_requested_at = None
                        existing.probe_error = None
                        needs_update = True

                    if file.kind == MediaKind.VIDEO and needs_probe:
                        if settings.preview_worker_enabled:
                            if existing.preview_status != MediaPreviewStatus.IN_PROGRESS:
                                existing.preview_status = MediaPreviewStatus.PENDING
                                existing.preview_priority = max(
                                    existing.preview_priority or 0,
                                    PREVIEW_PRIORITY_BACKGROUND,
                                )
                                existing.preview_requested_at = datetime.utcnow()
                                existing.preview_started_at = None
                                existing.preview_error = None
                                needs_update = True
                        elif (
                            existing.preview_status != MediaPreviewStatus.DONE
                            or existing.preview_priority != 0
                            or existing.preview_requested_at is not None
                            or existing.preview_started_at is not None
                            or existing.preview_error is not None
                        ):
                            existing.preview_status = MediaPreviewStatus.DONE
                            existing.preview_priority = 0
                            existing.preview_requested_at = None
                            existing.preview_started_at = None
                            existing.preview_error = None
                            needs_update = True

                    if needs_update:
                        updated += 1
                    else:
                        skipped += 1

                    if tag_records:
                        stmt_tags = select(MediaTag).where(MediaTag.media_id == existing.id)
                        link_result = await session.exec(stmt_tags)
                        existing_links = {link.tag_id for link in link_result.all()}
                        for tag in tag_records:
                            if tag.id not in existing_links:
                                session.add(MediaTag(media_id=existing.id, tag_id=tag.id))
                                tagged_count += 1

                pending += 1
                now = time.monotonic()
                should_commit = pending >= batch_size
                if settings.scan_db_commit_interval_seconds > 0:
                    should_commit = should_commit or (
                        now - last_commit_at >= settings.scan_db_commit_interval_seconds
                    )

                if should_commit:
                    await session.commit()
                    pending = 0
                    last_commit_at = now
                    progress_can_flush = True
            except (FileNotFoundError, OSError, PermissionError):
                skipped += 1
                logger.warning("scan skipped file due to I/O error: %s", current_path)
                progress_can_flush = pending == 0
            finally:
                elapsed = time.monotonic() - started_at
                if elapsed >= 5:
                    logger.warning(
                        "scan slow file: %s (%.2fs)",
                        current_path,
                        elapsed,
                    )
                if report_progress and progress_can_flush:
                    await report_progress(index, total)

        if pending:
            await session.commit()
        if report_progress and total > 0:
            await report_progress(total, total)
    finally:
        heartbeat_running = False
        heartbeat_task.cancel()
        try:
            await heartbeat_task
        except asyncio.CancelledError:
            pass

    return ScanSummary(
        library_id=library.id,
        discovered=discovered,
        created=created,
        updated=updated,
        skipped=skipped,
        tagged=tagged_count,
    )


async def scan_library(
    session: AsyncSession,
    *,
    library: Library,
    source_paths: Sequence[ScanPath],
    tags: Sequence[str] | None = None,
    preference: MediaPreference = MediaPreference.NEUTRAL,
    apply_preference_to_existing: bool = False,
    mark_missing: bool = False,
    defer_probe: bool | None = None,
    report_progress: Callable[[int, int], Awaitable[None]] | None = None,
) -> ScanSummary:
    """Scan configured paths, ingest metadata, and return a summary."""

    if not source_paths and library.root_path:
        source_paths = [
            ScanPath(path=Path(library.root_path), recursive=library.recursive)
        ]

    include_patterns = [pattern.strip() for pattern in (library.include_patterns or "").split(";") if pattern.strip()]
    exclude_patterns = [pattern.strip() for pattern in (library.exclude_patterns or "").split(";") if pattern.strip()]

    collection_progress = CollectionProgress()
    collection_report_task: asyncio.Task[None] | None = None

    if report_progress is not None:
        async def _report_collection_progress() -> None:
            last_reported = -1
            try:
                while not collection_progress.completed:
                    await asyncio.sleep(SCAN_COLLECTION_PROGRESS_SECONDS)
                    current = collection_progress.scanned_files
                    if current <= last_reported:
                        continue
                    await report_progress(current, 0)
                    last_reported = current
            finally:
                current = collection_progress.scanned_files
                if current > last_reported:
                    await report_progress(current, 0)

        collection_report_task = asyncio.create_task(_report_collection_progress())

    try:
        discovered_files = await asyncio.to_thread(
            _collect_paths,
            source_paths,
            include_patterns,
            exclude_patterns,
            collection_progress,
        )
    finally:
        collection_progress.completed = True
        if collection_report_task is not None:
            await collection_report_task

    discovered_files = await _apply_scan_segmentation(
        session,
        library=library,
        discovered_files=discovered_files,
    )

    summary = await ingest_discovered_files(
        session,
        library=library,
        discovered_files=discovered_files,
        tags=tags or [],
        preference=preference,
        apply_preference_to_existing=apply_preference_to_existing,
        defer_probe=defer_probe,
        report_progress=report_progress,
    )

    if mark_missing:
        await _mark_missing_items(
            session,
            library=library,
            source_paths=source_paths,
            discovered_files=discovered_files,
        )

    return summary


def _normalise_path_for_compare(path: str) -> str:
    return path.replace("\\", "/").lower().rstrip("/")


def _is_under_roots(path: str, roots: Sequence[Path]) -> bool:
    if not roots:
        return True
    path_norm = _normalise_path_for_compare(path)
    for root in roots:
        root_norm = _normalise_path_for_compare(str(root))
        if not root_norm:
            continue
        if path_norm == root_norm:
            return True
        if path_norm.startswith(root_norm + "/"):
            return True
    return False


async def _mark_missing_items(
    session: AsyncSession,
    *,
    library: Library,
    source_paths: Sequence[ScanPath],
    discovered_files: Sequence[DiscoveredFile],
) -> None:
    discovered_set = {
        _normalise_path_for_compare(str(_logical_path(file)))
        for file in discovered_files
    }

    roots: list[Path] = []
    for scan_path in source_paths:
        candidate = scan_path.path
        try:
            if candidate.is_file():
                roots.append(candidate.parent)
            else:
                roots.append(candidate)
        except OSError:
            roots.append(candidate)

    stmt = select(MediaItem.id, MediaItem.path, MediaItem.physical_path, MediaItem.is_missing).where(
        MediaItem.library_id == library.id
    )
    result = await session.exec(stmt)
    rows = result.all()
    if not rows:
        return

    missing_ids: list[int] = []
    present_ids: list[int] = []
    for media_id, media_path, physical_path, is_missing in rows:
        if not _is_under_roots(str(media_path), roots):
            continue
        normalised = _normalise_path_for_compare(str(media_path))
        physical_exists = False
        try:
            physical_exists = Path(physical_path or media_path).exists()
        except OSError:
            physical_exists = False
        if normalised in discovered_set or physical_exists:
            if is_missing:
                present_ids.append(media_id)
        else:
            if not is_missing:
                missing_ids.append(media_id)

    if missing_ids:
        for chunk in _chunked(missing_ids, 900):
            await session.exec(
                update(MediaItem)
                .where(MediaItem.id.in_(chunk))
                .values(is_missing=True)
            )

    if present_ids:
        for chunk in _chunked(present_ids, 900):
            await session.exec(
                update(MediaItem)
                .where(MediaItem.id.in_(chunk))
                .values(is_missing=False)
            )

    if missing_ids or present_ids:
        await session.commit()


async def clean_missing_items(
    session: AsyncSession,
    *,
    library: Library,
    check_all: bool = False,
    batch_size: int = 500,
) -> CleanMissingSummary:
    stmt = select(MediaItem.id, MediaItem.path, MediaItem.physical_path, MediaItem.is_missing).where(
        MediaItem.library_id == library.id
    )
    if not check_all:
        stmt = stmt.where(MediaItem.is_missing.is_(True))
    result = await session.exec(stmt)
    rows = result.all()

    checked = len(rows)
    removed_ids: list[int] = []
    restored_ids: list[int] = []
    failed = 0

    for media_id, media_path, physical_path, is_missing in rows:
        try:
            if Path(physical_path or media_path).exists():
                if is_missing:
                    restored_ids.append(media_id)
            else:
                removed_ids.append(media_id)
        except OSError:
            failed += 1

    if restored_ids:
        for chunk in _chunked(restored_ids, batch_size):
            await session.exec(
                update(MediaItem)
                .where(MediaItem.id.in_(chunk))
                .values(is_missing=False)
            )

    if removed_ids:
        for chunk in _chunked(removed_ids, batch_size):
            await session.exec(delete(MediaTag).where(MediaTag.media_id.in_(chunk)))
            await session.exec(delete(MediaItem).where(MediaItem.id.in_(chunk)))

    if restored_ids or removed_ids:
        await session.commit()

    return CleanMissingSummary(
        library_id=library.id,
        total_missing=len(removed_ids),
        removed=len(removed_ids),
        restored=len(restored_ids),
        failed=failed,
        checked=checked,
    )
