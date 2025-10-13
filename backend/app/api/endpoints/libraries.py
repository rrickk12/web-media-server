"""Library CRUD endpoints."""

from __future__ import annotations

import asyncio
import json
from datetime import datetime
from pathlib import Path
from typing import Dict, List

from fastapi import APIRouter, Depends, HTTPException, Response, status
from sqlalchemy import delete
from sqlmodel import SQLModel, select
from sqlmodel.ext.asyncio.session import AsyncSession

from app.api.endpoints.jobs import JobRead
from app.db.session import get_session
from app.models import Job, JobStatus, Library, LibraryPath, MediaItem, MediaPreference, MediaTag
from app.services.jobs import run_scan_job
from app.services.scanner import ScanPath

router = APIRouter(prefix="/libraries", tags=["libraries"])


class LibraryPathBase(SQLModel):
    path: str
    recursive: bool = True


class LibraryPathCreate(LibraryPathBase):
    pass


class LibraryPathRead(LibraryPathBase):
    id: int

    model_config = {"from_attributes": True}


class LibraryBase(SQLModel):
    """Shared fields between payload models."""

    name: str
    root_path: str | None = None
    include_patterns: str | None = None
    exclude_patterns: str | None = None
    recursive: bool = True
    paths: List[LibraryPathCreate] | None = None


class LibraryCreate(LibraryBase):
    """Payload for library creation."""


class LibraryRead(LibraryBase):
    """Response model for reading libraries."""

    id: int
    created_at: datetime
    updated_at: datetime
    paths: List[LibraryPathRead] = []

    model_config = {"from_attributes": True}


class LibraryUpdate(SQLModel):
    """Partial update payload."""

    name: str | None = None
    root_path: str | None = None
    include_patterns: str | None = None
    exclude_patterns: str | None = None
    recursive: bool | None = None
    paths: List[LibraryPathCreate] | None = None


class LibraryScanPath(SQLModel):
    path: str
    recursive: bool = True


class LibraryScanRequest(SQLModel):
    paths: List[LibraryScanPath] | None = None
    tags: List[str] | None = None
    preference: MediaPreference = MediaPreference.NEUTRAL
    persist_paths: bool = False


class TrashDislikedSummary(SQLModel):
    """Result payload for bulk trash operation."""

    library_id: int
    moved: int
    skipped_missing: int
    skipped_outside_library: int
    skipped_already_trashed: int
    failed: int
    trash_directories: List[str] = []


async def _load_library(session: AsyncSession, library_id: int) -> Library | None:
    statement = select(Library).where(Library.id == library_id)
    result = await session.exec(statement)
    return result.one_or_none()


async def _fetch_paths_map(session: AsyncSession, library_ids: List[int]) -> Dict[int, List[LibraryPath]]:
    if not library_ids:
        return {}
    statement = select(LibraryPath).where(LibraryPath.library_id.in_(library_ids))
    result = await session.exec(statement)
    paths_map: Dict[int, List[LibraryPath]] = {library_id: [] for library_id in library_ids}
    for path in result.all():
        paths_map.setdefault(path.library_id, []).append(path)
    return paths_map


def _build_library_read(library: Library, paths: List[LibraryPath]) -> LibraryRead:
    data = library.model_dump()
    return LibraryRead(
        **data,
        paths=[LibraryPathRead(id=p.id, path=p.path, recursive=p.recursive) for p in paths],
    )


async def _sync_library_paths(
    session: AsyncSession,
    library_id: int,
    paths: List[LibraryPathCreate] | None,
    fallback_root: str | None,
) -> None:
    statement = select(LibraryPath).where(LibraryPath.library_id == library_id)
    result = await session.exec(statement)
    existing_paths = {record.path: record for record in result.all()}

    if not paths or len(paths) == 0:
        if fallback_root and fallback_root not in existing_paths:
            session.add(LibraryPath(library_id=library_id, path=fallback_root, recursive=True))
        return

    incoming = {item.path: item.recursive for item in paths}

    for path_str, record in list(existing_paths.items()):
        if path_str not in incoming:
            await session.delete(record)

    for path_str, recursive in incoming.items():
        if path_str in existing_paths:
            existing_paths[path_str].recursive = recursive
        else:
            session.add(LibraryPath(library_id=library_id, path=path_str, recursive=recursive))


@router.get("/", response_model=List[LibraryRead])
async def list_libraries(
    session: AsyncSession = Depends(get_session),
) -> List[LibraryRead]:
    result = await session.exec(select(Library).order_by(Library.name))
    libraries = result.all()
    paths_map = await _fetch_paths_map(session, [library.id for library in libraries if library.id is not None])
    return [_build_library_read(library, paths_map.get(library.id, [])) for library in libraries]


@router.get("/{library_id}", response_model=LibraryRead)
async def get_library(
    library_id: int,
    session: AsyncSession = Depends(get_session),
) -> LibraryRead:
    library = await _load_library(session, library_id)
    if library is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Library not found")
    paths_map = await _fetch_paths_map(session, [library.id])
    return _build_library_read(library, paths_map.get(library.id, []))


@router.post("/", response_model=LibraryRead, status_code=status.HTTP_201_CREATED)
async def create_library(
    payload: LibraryCreate,
    session: AsyncSession = Depends(get_session),
) -> LibraryRead:
    data = payload.model_dump(exclude_unset=True, exclude={"paths"})
    library = Library(**data)
    session.add(library)
    await session.commit()
    await session.refresh(library)

    await _sync_library_paths(session, library.id, payload.paths, payload.root_path or library.root_path)
    await session.commit()

    paths_map = await _fetch_paths_map(session, [library.id])
    return _build_library_read(library, paths_map.get(library.id, []))


@router.patch("/{library_id}", response_model=LibraryRead)
async def update_library(
    library_id: int,
    payload: LibraryUpdate,
    session: AsyncSession = Depends(get_session),
) -> LibraryRead:
    library = await _load_library(session, library_id)
    if library is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Library not found")

    update_data = payload.model_dump(exclude_unset=True, exclude={"paths"})
    for field, value in update_data.items():
        setattr(library, field, value)

    library.updated_at = datetime.utcnow()
    await session.commit()

    await _sync_library_paths(session, library_id, payload.paths, payload.root_path or library.root_path)
    await session.commit()

    paths_map = await _fetch_paths_map(session, [library.id])
    return _build_library_read(library, paths_map.get(library.id, []))


@router.delete("/{library_id}", status_code=status.HTTP_204_NO_CONTENT, response_class=Response)
async def delete_library(
    library_id: int,
    session: AsyncSession = Depends(get_session),
) -> Response:
    library = await session.get(Library, library_id)
    if library is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Library not found")

    await session.delete(library)
    await session.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/{library_id}/trash-disliked", response_model=TrashDislikedSummary)
async def trash_disliked_media(
    library_id: int,
    session: AsyncSession = Depends(get_session),
) -> TrashDislikedSummary:
    library = await _load_library(session, library_id)
    if library is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Library not found")

    paths_map = await _fetch_paths_map(session, [library.id])

    configured_roots: list[Path] = []
    if library.root_path:
        configured_roots.append(Path(library.root_path))
    configured_roots.extend(Path(entry.path) for entry in paths_map.get(library.id, []))

    unique_roots: list[Path] = []
    seen_roots: set[str] = set()
    for raw_root in configured_roots:
        candidate = Path(raw_root).expanduser()
        try:
            resolved = candidate.resolve(strict=False)
        except Exception:
            resolved = candidate
        key = resolved.as_posix().lower()
        if key not in seen_roots:
            unique_roots.append(resolved)
            seen_roots.add(key)

    stmt = select(MediaItem).where(
        MediaItem.library_id == library_id,
        MediaItem.preference == MediaPreference.DISLIKED,
    )
    result = await session.exec(stmt)
    disliked_items = result.all()

    if not disliked_items:
        return TrashDislikedSummary(
            library_id=library_id,
            moved=0,
            skipped_missing=0,
            skipped_outside_library=0,
            skipped_already_trashed=0,
            failed=0,
            trash_directories=[],
        )

    moved_ids: list[int] = []
    moved_count = 0
    skipped_missing = 0
    skipped_outside = 0
    skipped_already_trashed = 0
    failed = 0
    trash_dirs: set[str] = set()

    def _determine_root(file_path: Path, relative_dir: str | None) -> Path | None:
        matches: list[Path] = []
        for root in unique_roots:
            try:
                file_path.relative_to(root)
            except ValueError:
                continue
            matches.append(root)
        if matches:
            matches.sort(key=lambda item: len(item.parts), reverse=True)
            return matches[0]
        if relative_dir:
            parts = [part for part in Path(relative_dir).parts if part not in ("", ".")]
            depth = len(parts)
            try:
                if depth == 0:
                    return file_path.parent
                return file_path.parents[depth]
            except IndexError:
                return file_path.parent
        return file_path.parent

    def _move_file(src: Path, dest: Path) -> Path:
        dest.parent.mkdir(parents=True, exist_ok=True)
        target = dest
        if target.exists():
            stem = dest.stem
            suffix = dest.suffix
            index = 1
            while target.exists():
                target = dest.with_name(f"{stem}_{index}{suffix}")
                index += 1
        src.rename(target)
        return target

    for item in disliked_items:
        if item.id is None:
            continue
        item_path = Path(item.path)
        if not item_path.exists():
            skipped_missing += 1
            continue
        root = _determine_root(item_path, item.relative_dir)
        if root is None:
            skipped_outside += 1
            continue
        try:
            relative_path = item_path.relative_to(root)
        except ValueError:
            skipped_outside += 1
            continue
        if any(part.lower() == "trash" for part in relative_path.parts):
            skipped_already_trashed += 1
            continue
        trash_root = root / "trash"
        destination = trash_root / relative_path
        try:
            await asyncio.to_thread(_move_file, item_path, destination)
        except FileNotFoundError:
            skipped_missing += 1
            continue
        except Exception:
            failed += 1
            continue
        trash_dirs.add(trash_root.as_posix())
        moved_ids.append(item.id)
        moved_count += 1

    if moved_ids:
        await session.exec(delete(MediaTag).where(MediaTag.media_id.in_(moved_ids)))
        await session.exec(delete(MediaItem).where(MediaItem.id.in_(moved_ids)))
    await session.commit()

    return TrashDislikedSummary(
        library_id=library_id,
        moved=moved_count,
        skipped_missing=skipped_missing,
        skipped_outside_library=skipped_outside,
        skipped_already_trashed=skipped_already_trashed,
        failed=failed,
        trash_directories=sorted(trash_dirs),
    )


@router.post("/{library_id}/scan", response_model=JobRead, status_code=status.HTTP_202_ACCEPTED)
async def trigger_scan(
    library_id: int,
    payload: LibraryScanRequest,
    session: AsyncSession = Depends(get_session),
) -> JobRead:
    library = await _load_library(session, library_id)
    if library is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Library not found")

    if payload.persist_paths and payload.paths:
        mapped_paths = [LibraryPathCreate(path=spec.path, recursive=spec.recursive) for spec in payload.paths]
        await _sync_library_paths(session, library_id, mapped_paths, library.root_path)
        await session.commit()

    paths_map = await _fetch_paths_map(session, [library.id])
    stored_paths = paths_map.get(library.id, [])

    requested_paths = [
        ScanPath(path=Path(spec.path), recursive=spec.recursive)
        for spec in (payload.paths or [])
    ]

    job = Job(
        type="scan",
        status=JobStatus.QUEUED,
        progress=0,
        total=0,
        payload_json=json.dumps(
            {
                "library_id": library_id,
                "paths": [spec.model_dump() for spec in (payload.paths or [])],
                "tags": payload.tags or [],
                "preference": payload.preference.value,
                "persist_paths": payload.persist_paths,
            },
            default=str,
        ),
    )
    session.add(job)
    await session.commit()
    await session.refresh(job)

    asyncio.create_task(
        run_scan_job(
            job_id=job.id,
            library_id=library.id,
            requested_paths=requested_paths,
            tags=payload.tags or [],
            preference=payload.preference,
        )
    )

    return JobRead.model_validate(job)
