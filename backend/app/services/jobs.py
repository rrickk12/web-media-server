"""Job execution helpers."""

from __future__ import annotations

import asyncio
import json
import time
from dataclasses import asdict
from datetime import datetime
from pathlib import Path
from typing import Sequence

from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError

from app.db.session import get_session_factory
from app.models import Job, JobStatus, Library, LibraryPath, MediaItem, MediaKind, MediaPreference
from app.services.library_ops import ConflictResolution, import_folder_to_library, migrate_library_to_root
from app.services.scanner import ScanPath, clean_missing_items, scan_library
from app.services.preview_worker import request_media_preview
from app.services.probe_worker import request_media_probe
from app.services.storage import media_physical_path


async def _safe_commit(session) -> None:
    try:
        await session.commit()
    except SQLAlchemyError:
        await session.rollback()


def _build_report(job_session, job: Job, progress_state: dict[str, int]):
    last_commit_at = time.monotonic()
    last_commit_progress = -1

    async def report(current: int, total: int) -> None:
        nonlocal last_commit_at, last_commit_progress
        progress_state["current"] = current
        progress_state["total"] = total
        job.progress = current
        job.total = total

        now = time.monotonic()
        should_commit = (
            current == 0
            or (total > 0 and current >= total)
            or (current - last_commit_progress) >= 50
            or (now - last_commit_at) >= 1.0
        )
        if not should_commit:
            return
        await _safe_commit(job_session)
        last_commit_at = now
        last_commit_progress = current

    return report


async def run_scan_job(
    *,
    job_id: int,
    library_id: int,
    requested_paths: Sequence[ScanPath],
    tags: Sequence[str] | None,
    preference: MediaPreference,
    apply_preference_to_existing: bool = False,
    mark_missing: bool = True,
    defer_probe: bool | None = None,
    ) -> None:
    """Execute a scan job asynchronously and update progress."""

    session_factory = get_session_factory()

    async with session_factory() as job_session:
        job = await job_session.get(Job, job_id)
        if job is None:
            return
        job.status = JobStatus.RUNNING
        job.started_at = datetime.utcnow()
        job.progress = 0
        job.total = 0
        await _safe_commit(job_session)

        try:
            async with session_factory() as scan_session:
                library = await scan_session.get(Library, library_id)
                if library is None:
                    raise ValueError("Library not found for scanning")

                result = await scan_session.exec(
                    select(LibraryPath.path, LibraryPath.recursive).where(LibraryPath.library_id == library_id)
                )
                stored_paths = [
                    ScanPath(path=Path(row[0]), recursive=row[1])
                    for row in result.all()
                ]

                source_paths = list(requested_paths) or stored_paths
                if not source_paths and library.root_path:
                    source_paths = [
                        ScanPath(path=Path(library.root_path), recursive=library.recursive)
                    ]

                if not source_paths:
                    raise ValueError("No paths configured for scan")

                progress_state = {"current": 0, "total": 0}
                report = _build_report(job_session, job, progress_state)

                summary = await scan_library(
                    scan_session,
                    library=library,
                    source_paths=source_paths,
                    tags=tags or [],
                    preference=preference,
                    apply_preference_to_existing=apply_preference_to_existing,
                    mark_missing=mark_missing,
                    defer_probe=defer_probe,
                    report_progress=report,
                )

            job.status = JobStatus.COMPLETED
            job.finished_at = datetime.utcnow()
            job.progress = progress_state["current"]
            job.total = progress_state["total"]
            job.result_json = json.dumps({"summary": asdict(summary)}, default=str)
            await _safe_commit(job_session)
        except Exception as exc:
            job.status = JobStatus.FAILED
            job.error = str(exc)
            job.finished_at = datetime.utcnow()
            await _safe_commit(job_session)
            raise


async def run_clean_missing_job(
    *,
    job_id: int,
    library_id: int,
    check_all: bool = False,
) -> None:
    """Remove missing media records from the database."""

    session_factory = get_session_factory()

    async with session_factory() as job_session:
        job = await job_session.get(Job, job_id)
        if job is None:
            return
        job.status = JobStatus.RUNNING
        job.started_at = datetime.utcnow()
        job.progress = 0
        job.total = 0
        await _safe_commit(job_session)

        try:
            async with session_factory() as scan_session:
                library = await scan_session.get(Library, library_id)
                if library is None:
                    raise ValueError("Library not found for clean missing")

                summary = await clean_missing_items(
                    scan_session,
                    library=library,
                    check_all=check_all,
                )

            job.status = JobStatus.COMPLETED
            job.finished_at = datetime.utcnow()
            job.result_json = json.dumps({"summary": asdict(summary)}, default=str)
            await _safe_commit(job_session)
        except Exception as exc:
            job.status = JobStatus.FAILED
            job.error = str(exc)
            job.finished_at = datetime.utcnow()
            await _safe_commit(job_session)
            raise


async def run_import_job(
    *,
    job_id: int,
    library_id: int,
    source_path: Path,
    move: bool,
    conflict: str,
    preserve_structure: bool,
    tags: Sequence[str] | None,
    preference: MediaPreference,
    conflict_resolutions: Sequence[ConflictResolution] | None = None,
) -> None:
    """Import a folder into a library and track job progress."""

    session_factory = get_session_factory()

    async with session_factory() as job_session:
        job = await job_session.get(Job, job_id)
        if job is None:
            return
        job.status = JobStatus.RUNNING
        job.started_at = datetime.utcnow()
        job.progress = 0
        job.total = 0
        await _safe_commit(job_session)

        try:
            async with session_factory() as scan_session:
                library = await scan_session.get(Library, library_id)
                if library is None:
                    raise ValueError("Library not found for import")

                progress_state = {"current": 0, "total": 0}
                report = _build_report(job_session, job, progress_state)

                summary = await import_folder_to_library(
                    scan_session,
                    library=library,
                    source_path=source_path,
                    move=move,
                    conflict=conflict,  # type: ignore[arg-type]
                    preserve_structure=preserve_structure,
                    tags=tags or [],
                    preference=preference,
                    conflict_resolutions=conflict_resolutions,
                    report_progress=report,
                )

            job.status = JobStatus.COMPLETED
            job.finished_at = datetime.utcnow()
            job.progress = progress_state["current"]
            job.total = progress_state["total"]
            job.result_json = json.dumps({"summary": asdict(summary)}, default=str)
            await _safe_commit(job_session)
        except Exception as exc:
            job.status = JobStatus.FAILED
            job.error = str(exc)
            job.finished_at = datetime.utcnow()
            await _safe_commit(job_session)
            raise


async def run_migration_job(
    *,
    job_id: int,
    library_id: int,
    destination_root: Path,
    conflict: str,
    update_library_paths: bool,
    merge_destination: bool,
    preference: MediaPreference,
    conflict_resolutions: Sequence[ConflictResolution] | None = None,
    merge_into_existing: bool = False,
) -> None:
    """Migrate a library to a new root and track job progress."""

    session_factory = get_session_factory()

    async with session_factory() as job_session:
        job = await job_session.get(Job, job_id)
        if job is None:
            return
        job.status = JobStatus.RUNNING
        job.started_at = datetime.utcnow()
        job.progress = 0
        job.total = 0
        await _safe_commit(job_session)

        try:
            async with session_factory() as scan_session:
                library = await scan_session.get(Library, library_id)
                if library is None:
                    raise ValueError("Library not found for migration")

                progress_state = {"current": 0, "total": 0}
                report = _build_report(job_session, job, progress_state)

                summary = await migrate_library_to_root(
                    scan_session,
                    library=library,
                    destination_root=destination_root,
                    conflict=conflict,  # type: ignore[arg-type]
                    update_library_paths=update_library_paths,
                    merge_destination=merge_destination,
                    preference=preference,
                    conflict_resolutions=conflict_resolutions,
                    merge_into_existing=merge_into_existing,
                    report_progress=report,
                )

            job.status = JobStatus.COMPLETED
            job.finished_at = datetime.utcnow()
            job.progress = progress_state["current"]
            job.total = progress_state["total"]
            job.result_json = json.dumps({"summary": asdict(summary)}, default=str)
            await _safe_commit(job_session)
        except Exception as exc:
            job.status = JobStatus.FAILED
            job.error = str(exc)
            job.finished_at = datetime.utcnow()
            await _safe_commit(job_session)
            raise


async def run_redownload_retry_job(
    *,
    job_id: int,
    library_id: int | None = None,
) -> None:
    """Retry flagged media by re-queueing probe/preview work and clearing recoverable flags."""

    session_factory = get_session_factory()

    async with session_factory() as job_session:
        job = await job_session.get(Job, job_id)
        if job is None:
            return
        job.status = JobStatus.RUNNING
        job.started_at = datetime.utcnow()
        job.progress = 0
        job.total = 0
        await _safe_commit(job_session)

        try:
            async with session_factory() as session:
                statement = select(MediaItem).where(MediaItem.redownload_requested.is_(True))
                if library_id is not None:
                    statement = statement.where(MediaItem.library_id == library_id)
                statement = statement.order_by(MediaItem.redownload_requested_at.asc(), MediaItem.id.asc())
                result = await session.exec(statement)
                items = result.scalars().all()

                total = len(items)
                progress_state = {"current": 0, "total": total}
                report = _build_report(job_session, job, progress_state)

                queued_probe = 0
                queued_preview = 0
                cleared = 0
                still_missing = 0

                for index, media in enumerate(items, start=1):
                    if media_physical_path(media).exists():
                        await request_media_probe(media.id, priority=0, force=True)
                        queued_probe += 1
                        if media.kind == MediaKind.VIDEO:
                            queued_preview += await request_media_preview(media.id, priority=0, bypass_throttle=True)
                        media.redownload_requested = False
                        media.redownload_reason = None
                        media.redownload_requested_at = None
                        session.add(media)
                        cleared += 1
                    else:
                        media.is_missing = True
                        if not media.redownload_reason:
                            media.redownload_reason = "file still missing"
                        session.add(media)
                        still_missing += 1

                    await session.commit()
                    await report(index, total)

            job.status = JobStatus.COMPLETED
            job.finished_at = datetime.utcnow()
            job.progress = progress_state["current"]
            job.total = progress_state["total"]
            job.result_json = json.dumps(
                {
                    "summary": {
                        "library_id": library_id,
                        "queued_probe": queued_probe,
                        "queued_preview": queued_preview,
                        "cleared_redownload": cleared,
                        "still_missing": still_missing,
                        "total_flagged": total,
                    }
                },
                default=str,
            )
            await _safe_commit(job_session)
        except Exception as exc:
            job.status = JobStatus.FAILED
            job.error = str(exc)
            job.finished_at = datetime.utcnow()
            await _safe_commit(job_session)
            raise
