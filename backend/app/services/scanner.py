"""Filesystem scanner service for media libraries."""

from __future__ import annotations

import asyncio
import hashlib
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Awaitable, Callable, Iterable, Sequence

from sqlalchemy import select
from sqlmodel.ext.asyncio.session import AsyncSession

from app.media.probe import MediaMetadata, probe_media
from app.models import Library, MediaItem, MediaKind, MediaPreference, MediaTag, Tag

SUPPORTED_IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".gif", ".webp", ".bmp", ".tiff"}
SUPPORTED_VIDEO_EXTS = {".mp4", ".mov", ".mkv", ".avi", ".wmv", ".flv", ".webm", ".m4v"}
SUPPORTED_AUDIO_EXTS = {".mp3", ".wav", ".flac", ".aac", ".ogg", ".m4a"}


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


@dataclass(slots=True)
class ScanSummary:
    library_id: int
    discovered: int
    created: int
    updated: int
    skipped: int
    tagged: int


async def _hash_file(path: Path) -> str:
    def _compute() -> str:
        digest = hashlib.sha1()
        with path.open("rb") as handle:
            for chunk in iter(lambda: handle.read(1024 * 1024), b""):
                digest.update(chunk)
        return digest.hexdigest()

    return await asyncio.to_thread(_compute)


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


_SHUFFLE_MASK = (1 << 63) - 1


def _compute_shuffle_key(seed_value: str) -> int:
    """Generate a deterministic 63-bit key from an identifying string."""

    digest = hashlib.sha1(seed_value.encode("utf-8", "ignore")).hexdigest()
    raw = int(digest[:16], 16)
    masked = raw & _SHUFFLE_MASK
    if masked == 0:
        masked = (raw >> 1) & _SHUFFLE_MASK or 1
    return masked


def _collect_paths(
    scan_paths: Sequence[ScanPath],
    include: Sequence[str],
    exclude: Sequence[str],
) -> list[DiscoveredFile]:
    files: list[DiscoveredFile] = []

    include_patterns = [pattern for pattern in include if pattern]
    exclude_patterns = [pattern for pattern in exclude if pattern]

    for scan_path in scan_paths:
        root = scan_path.path
        if not root.exists():
            continue

        iterator: Iterable[Path]
        if scan_path.recursive:
            iterator = root.rglob("*")
        else:
            iterator = root.glob("*")

        for candidate in iterator:
            try:
                relative_parts = candidate.relative_to(root).parts
            except ValueError:
                relative_parts = candidate.parts
            if any(part.lower() == "trash" for part in relative_parts):
                continue

            if not candidate.is_file():
                continue

            ext = candidate.suffix
            kind = _classify_extension(ext)
            if kind is None:
                continue

            name = candidate.name
            if include_patterns and not _match_patterns(name, include_patterns):
                continue
            if exclude_patterns and _match_patterns(name, exclude_patterns):
                continue

            stat = candidate.stat()
            files.append(
                DiscoveredFile(
                    absolute_path=candidate.resolve(),
                    extension=ext.lower(),
                    kind=kind,
                    size_bytes=stat.st_size,
                    modified_at=datetime.fromtimestamp(stat.st_mtime),
                    source_root=root,
                )
            )
    return files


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


async def scan_library(
    session: AsyncSession,
    *,
    library: Library,
    source_paths: Sequence[ScanPath],
    tags: Sequence[str] | None = None,
    preference: MediaPreference = MediaPreference.NEUTRAL,
    report_progress: Callable[[int, int], Awaitable[None]] | None = None,
) -> ScanSummary:
    """Scan configured paths, ingest metadata, and return a summary."""

    if not source_paths and library.root_path:
        source_paths = [
            ScanPath(path=Path(library.root_path), recursive=library.recursive)
        ]

    include_patterns = [pattern.strip() for pattern in (library.include_patterns or "").split(";") if pattern.strip()]
    exclude_patterns = [pattern.strip() for pattern in (library.exclude_patterns or "").split(";") if pattern.strip()]

    discovered_files = await asyncio.to_thread(_collect_paths, source_paths, include_patterns, exclude_patterns)

    total = len(discovered_files)
    if report_progress:
        await report_progress(0, total)

    discovered = total
    created = 0
    updated = 0
    skipped = 0
    tagged_count = 0

    tag_records = await _ensure_tags(session, tags or [])
    for index, file in enumerate(discovered_files, start=1):
        metadata = await probe_media(file.absolute_path, file.kind)
        sha1_hash = await _hash_file(file.absolute_path)
        relative_dir = _derive_relative_dir(file.absolute_path, file.source_root)
        shuffle_key = _compute_shuffle_key(sha1_hash or str(file.absolute_path))

        media_stmt = select(MediaItem).where(
            MediaItem.library_id == library.id,
            MediaItem.path == str(file.absolute_path),
        )
        media_result = await session.exec(media_stmt)
        existing = media_result.one_or_none()
        if existing is not None and not isinstance(existing, MediaItem):
            # SQLAlchemy may return Row when SQLite reflection differs; extract model
            existing = existing[0]

        if existing is None:
            media = MediaItem(
                library_id=library.id,
                path=str(file.absolute_path),
                filename=file.absolute_path.name,
                extension=file.extension,
                kind=file.kind,
                preference=preference,
                size_bytes=file.size_bytes,
                modified_at=file.modified_at,
                sha1=sha1_hash,
                relative_dir=relative_dir,
                shuffle_key=shuffle_key,
            )
            await _apply_metadata(media, metadata)
            session.add(media)
            await session.flush()
            created += 1

            for tag in tag_records:
                session.add(MediaTag(media_id=media.id, tag_id=tag.id))
                tagged_count += 1
        else:
            needs_update = False
            if existing.size_bytes != file.size_bytes:
                existing.size_bytes = file.size_bytes
                needs_update = True
            if existing.modified_at != file.modified_at:
                existing.modified_at = file.modified_at
                needs_update = True
            if existing.relative_dir != relative_dir:
                existing.relative_dir = relative_dir
                needs_update = True
            if preference != existing.preference:
                existing.preference = preference
                needs_update = True
            if existing.sha1 != sha1_hash:
                existing.sha1 = sha1_hash
                needs_update = True

            await _apply_metadata(existing, metadata)
            existing.shuffle_key = shuffle_key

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
        await session.commit()

        if report_progress:
            await report_progress(index, total)

    return ScanSummary(
        library_id=library.id,
        discovered=discovered,
        created=created,
        updated=updated,
        skipped=skipped,
        tagged=tagged_count,
    )
