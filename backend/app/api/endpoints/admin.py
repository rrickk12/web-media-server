"""Administrative API endpoints."""

from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Response, status
from sqlalchemy import func
from sqlmodel import Field, SQLModel, select
from sqlmodel.ext.asyncio.session import AsyncSession

from app.core.config import Settings, get_settings
from app.db.session import get_engine, get_session
from app.models import MediaItem, MediaPreviewStatus, MediaProbeStatus


router = APIRouter(prefix="/admin", tags=["admin"])


class QueueMediaSample(SQLModel):
    media_id: int
    filename: str
    path: str
    requested_at: datetime | None = None
    started_at: datetime | None = None
    error: str | None = None


class WorkerQueueStatus(SQLModel):
    pending: int
    in_progress: int
    failed: int
    oldest_pending: QueueMediaSample | None = None
    oldest_in_progress: QueueMediaSample | None = None
    failed_samples: list[QueueMediaSample] = Field(default_factory=list)


class RedownloadQueueStatus(SQLModel):
    flagged: int
    recent_samples: list[QueueMediaSample] = Field(default_factory=list)


class AdminQueueStatus(SQLModel):
    probe_worker_enabled: bool
    preview_worker_enabled: bool
    probe: WorkerQueueStatus
    preview: WorkerQueueStatus
    redownload: RedownloadQueueStatus


def ensure_sqlite(settings: Settings = Depends(get_settings)) -> Settings:
    """Guard that only allows destructive actions on SQLite databases."""

    if not settings.database_url.startswith("sqlite"):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Database reset is only available for SQLite backends.",
        )
    return settings


@router.post(
    "/reset-db",
    status_code=status.HTTP_204_NO_CONTENT,
    response_class=Response,
)
async def reset_database(_: Settings = Depends(ensure_sqlite)) -> Response:
    """Drop and recreate all tables for quick local test resets."""

    engine = get_engine()
    async with engine.begin() as connection:
        await connection.run_sync(SQLModel.metadata.drop_all)
        await connection.run_sync(SQLModel.metadata.create_all)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


def _build_sample(media: MediaItem, *, requested_at: datetime | None, started_at: datetime | None, error: str | None) -> QueueMediaSample:
    return QueueMediaSample(
        media_id=media.id or 0,
        filename=media.filename,
        path=media.path,
        requested_at=requested_at,
        started_at=started_at,
        error=error,
    )


async def _count_media(session: AsyncSession, *conditions) -> int:
    result = await session.exec(
        select(func.count()).select_from(MediaItem).where(*conditions)
    )
    return int(result.one() or 0)


@router.get("/queue-status", response_model=AdminQueueStatus)
async def get_queue_status(
    session: AsyncSession = Depends(get_session),
    settings: Settings = Depends(get_settings),
) -> AdminQueueStatus:
    probe_pending = await _count_media(session, MediaItem.probe_status == MediaProbeStatus.PENDING)
    probe_in_progress = await _count_media(session, MediaItem.probe_status == MediaProbeStatus.IN_PROGRESS)
    probe_failed = await _count_media(session, MediaItem.probe_status == MediaProbeStatus.FAILED)
    preview_pending = await _count_media(session, MediaItem.preview_status == MediaPreviewStatus.PENDING)
    preview_in_progress = await _count_media(session, MediaItem.preview_status == MediaPreviewStatus.IN_PROGRESS)
    preview_failed = await _count_media(session, MediaItem.preview_status == MediaPreviewStatus.FAILED)
    redownload_flagged = await _count_media(session, MediaItem.redownload_requested.is_(True))

    probe_oldest_pending_result = await session.exec(
        select(MediaItem)
        .where(MediaItem.probe_status == MediaProbeStatus.PENDING)
        .order_by(MediaItem.probe_requested_at.asc(), MediaItem.id.asc())
        .limit(1)
    )
    probe_oldest_pending = probe_oldest_pending_result.one_or_none()

    probe_oldest_in_progress_result = await session.exec(
        select(MediaItem)
        .where(MediaItem.probe_status == MediaProbeStatus.IN_PROGRESS)
        .order_by(MediaItem.probe_started_at.asc(), MediaItem.id.asc())
        .limit(1)
    )
    probe_oldest_in_progress = probe_oldest_in_progress_result.one_or_none()

    preview_oldest_pending_result = await session.exec(
        select(MediaItem)
        .where(MediaItem.preview_status == MediaPreviewStatus.PENDING)
        .order_by(MediaItem.preview_requested_at.asc(), MediaItem.id.asc())
        .limit(1)
    )
    preview_oldest_pending = preview_oldest_pending_result.one_or_none()

    preview_oldest_in_progress_result = await session.exec(
        select(MediaItem)
        .where(MediaItem.preview_status == MediaPreviewStatus.IN_PROGRESS)
        .order_by(MediaItem.preview_started_at.asc(), MediaItem.id.asc())
        .limit(1)
    )
    preview_oldest_in_progress = preview_oldest_in_progress_result.one_or_none()

    probe_failed_result = await session.exec(
        select(MediaItem)
        .where(MediaItem.probe_status == MediaProbeStatus.FAILED)
        .order_by(MediaItem.probe_started_at.desc(), MediaItem.id.desc())
        .limit(5)
    )
    preview_failed_result = await session.exec(
        select(MediaItem)
        .where(MediaItem.preview_status == MediaPreviewStatus.FAILED)
        .order_by(MediaItem.preview_started_at.desc(), MediaItem.id.desc())
        .limit(5)
    )
    redownload_recent_result = await session.exec(
        select(MediaItem)
        .where(MediaItem.redownload_requested.is_(True))
        .order_by(MediaItem.redownload_requested_at.desc(), MediaItem.id.desc())
        .limit(5)
    )

    return AdminQueueStatus(
        probe_worker_enabled=settings.probe_worker_enabled,
        preview_worker_enabled=settings.preview_worker_enabled,
        probe=WorkerQueueStatus(
            pending=probe_pending,
            in_progress=probe_in_progress,
            failed=probe_failed,
            oldest_pending=(
                _build_sample(
                    probe_oldest_pending,
                    requested_at=probe_oldest_pending.probe_requested_at,
                    started_at=probe_oldest_pending.probe_started_at,
                    error=probe_oldest_pending.probe_error,
                )
                if probe_oldest_pending is not None
                else None
            ),
            oldest_in_progress=(
                _build_sample(
                    probe_oldest_in_progress,
                    requested_at=probe_oldest_in_progress.probe_requested_at,
                    started_at=probe_oldest_in_progress.probe_started_at,
                    error=probe_oldest_in_progress.probe_error,
                )
                if probe_oldest_in_progress is not None
                else None
            ),
            failed_samples=[
                _build_sample(
                    media,
                    requested_at=media.probe_requested_at,
                    started_at=media.probe_started_at,
                    error=media.probe_error,
                )
                for media in probe_failed_result.all()
            ],
        ),
        preview=WorkerQueueStatus(
            pending=preview_pending,
            in_progress=preview_in_progress,
            failed=preview_failed,
            oldest_pending=(
                _build_sample(
                    preview_oldest_pending,
                    requested_at=preview_oldest_pending.preview_requested_at,
                    started_at=preview_oldest_pending.preview_started_at,
                    error=preview_oldest_pending.preview_error,
                )
                if preview_oldest_pending is not None
                else None
            ),
            oldest_in_progress=(
                _build_sample(
                    preview_oldest_in_progress,
                    requested_at=preview_oldest_in_progress.preview_requested_at,
                    started_at=preview_oldest_in_progress.preview_started_at,
                    error=preview_oldest_in_progress.preview_error,
                )
                if preview_oldest_in_progress is not None
                else None
            ),
            failed_samples=[
                _build_sample(
                    media,
                    requested_at=media.preview_requested_at,
                    started_at=media.preview_started_at,
                    error=media.preview_error,
                )
                for media in preview_failed_result.all()
            ],
        ),
        redownload=RedownloadQueueStatus(
            flagged=redownload_flagged,
            recent_samples=[
                _build_sample(
                    media,
                    requested_at=media.redownload_requested_at,
                    started_at=None,
                    error=media.redownload_reason,
                )
                for media in redownload_recent_result.all()
            ],
        ),
    )
