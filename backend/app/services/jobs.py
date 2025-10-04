"""Job execution helpers."""

from __future__ import annotations

import asyncio
import json
from dataclasses import asdict
from datetime import datetime
from pathlib import Path
from typing import Sequence

from sqlalchemy import select

from app.db.session import get_session_factory
from app.models import Job, JobStatus, Library, LibraryPath, MediaPreference
from app.services.scanner import ScanPath, scan_library


async def run_scan_job(
    *,
    job_id: int,
    library_id: int,
    requested_paths: Sequence[ScanPath],
    tags: Sequence[str] | None,
    preference: MediaPreference,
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
        await job_session.commit()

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

                async def report(current: int, total: int) -> None:
                    progress_state["current"] = current
                    progress_state["total"] = total
                    job.progress = current
                    job.total = total
                    await job_session.commit()

                summary = await scan_library(
                    scan_session,
                    library=library,
                    source_paths=source_paths,
                    tags=tags or [],
                    preference=preference,
                    report_progress=report,
                )

            job.status = JobStatus.COMPLETED
            job.finished_at = datetime.utcnow()
            job.progress = progress_state["current"]
            job.total = progress_state["total"]
            job.result_json = json.dumps({"summary": asdict(summary)}, default=str)
            await job_session.commit()
        except Exception as exc:
            job.status = JobStatus.FAILED
            job.error = str(exc)
            job.finished_at = datetime.utcnow()
            await job_session.commit()
            raise
