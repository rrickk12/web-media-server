"""Background worker for deferred media probing."""

from __future__ import annotations

import asyncio
import logging
import time
from datetime import datetime

from sqlalchemy import update
from sqlalchemy import func
from sqlmodel import select

from app.core.config import get_settings
from app.db.session import get_session_factory
from app.media.probe import probe_media
from app.models import MediaItem, MediaProbeStatus
from app.services.storage import media_physical_path

logger = logging.getLogger(__name__)
SLOW_PROBE_WARNING_SECONDS = 10.0


async def _apply_probe_metadata(session, media: MediaItem) -> None:
    settings = get_settings()
    metadata = await probe_media(
        media_physical_path(media),
        media.kind,
        timeout_seconds=settings.scan_probe_timeout_seconds,
        probesize_bytes=(
            settings.scan_ffprobe_probesize_mb * 1024 * 1024
            if settings.scan_ffprobe_probesize_mb
            else None
        ),
        analyzeduration_us=(
            settings.scan_ffprobe_analyzeduration_ms * 1000
            if settings.scan_ffprobe_analyzeduration_ms
            else None
        ),
    )

    if metadata.duration_ms is not None:
        media.duration_ms = metadata.duration_ms
    if metadata.width is not None:
        media.width = metadata.width
    if metadata.height is not None:
        media.height = metadata.height
    if metadata.codec is not None:
        media.codec = metadata.codec

    media.probe_status = MediaProbeStatus.DONE
    media.probe_priority = 0
    media.probe_requested_at = None
    media.probe_error = None
    session.add(media)
    await session.commit()


async def process_media_probe(media_id: int, *, assume_claimed: bool = False) -> None:
    """Probe a single media item and update metadata."""

    session_factory = get_session_factory()
    started_at = time.perf_counter()
    media_path = None
    media_kind = None

    async with session_factory() as session:
        media = await session.get(MediaItem, media_id)
        if media is None:
            return
        media_path = str(media_physical_path(media))
        media_kind = media.kind

        if not assume_claimed:
            if media.probe_status == MediaProbeStatus.DONE:
                return
            if media.probe_status == MediaProbeStatus.IN_PROGRESS:
                return
            media.probe_status = MediaProbeStatus.IN_PROGRESS
            media.probe_started_at = datetime.utcnow()
            session.add(media)
            await session.commit()

        path = media_physical_path(media)
        if not path.exists():
            media.is_missing = True
            media.probe_status = MediaProbeStatus.FAILED
            media.probe_error = "missing"
            media.redownload_requested = True
            media.redownload_reason = "probe failed: source file missing"
            media.redownload_requested_at = datetime.utcnow()
            session.add(media)
            await session.commit()
            return

        try:
            await _apply_probe_metadata(session, media)
        except Exception as exc:
            logger.warning("probe failed for media_id=%s error=%s", media_id, exc)
            media.probe_status = MediaProbeStatus.FAILED
            media.probe_error = str(exc)
            media.redownload_requested = True
            media.redownload_reason = f"probe failed: {exc}"[:512]
            media.redownload_requested_at = datetime.utcnow()
            session.add(media)
            await session.commit()
        finally:
            elapsed_seconds = time.perf_counter() - started_at
            if elapsed_seconds >= SLOW_PROBE_WARNING_SECONDS:
                logger.warning(
                    "slow media probe: media_id=%s kind=%s elapsed=%.3fs path=%s",
                    media_id,
                    media_kind,
                    elapsed_seconds,
                    media_path,
                )


async def request_media_probe(media_id: int, *, priority: int, force: bool = False) -> None:
    """Queue a probe request and kick it to the front of the queue."""

    session_factory = get_session_factory()
    settings = get_settings()
    throttle_seconds = max(settings.probe_request_throttle_seconds, 0.0)

    async with session_factory() as session:
        media = await session.get(MediaItem, media_id)
        if media is None:
            return

        now = datetime.utcnow()

        def within_throttle_window(requested_at: datetime | None) -> bool:
            if requested_at is None or throttle_seconds <= 0:
                return False
            return (now - requested_at).total_seconds() < throttle_seconds

        if media.probe_status == MediaProbeStatus.IN_PROGRESS:
            if priority > media.probe_priority and not within_throttle_window(media.probe_requested_at):
                media.probe_priority = priority
                media.probe_requested_at = now
                session.add(media)
                await session.commit()
            return

        if media.probe_status == MediaProbeStatus.PENDING:
            if priority <= media.probe_priority and within_throttle_window(media.probe_requested_at):
                logger.debug(
                    "probe request throttled: media_id=%s priority=%s requested_at=%s",
                    media_id,
                    priority,
                    media.probe_requested_at,
                )
                return

            media.probe_priority = max(media.probe_priority, priority)
            media.probe_requested_at = now
            media.probe_error = None
            session.add(media)
            await session.commit()
            return

        if media.probe_status == MediaProbeStatus.DONE and not force:
            return

        media.probe_status = MediaProbeStatus.PENDING
        media.probe_priority = max(media.probe_priority, priority)
        media.probe_requested_at = now
        media.probe_error = None
        session.add(media)
        await session.commit()


async def run_probe_worker(stop_event: asyncio.Event) -> None:
    """Continuously process queued probe requests."""

    settings = get_settings()
    if not settings.probe_worker_enabled:
        return

    session_factory = get_session_factory()
    concurrency = max(settings.probe_worker_concurrency, 1)
    poll_seconds = max(settings.probe_worker_poll_seconds, 0.5)
    batch_size = max(settings.probe_worker_batch_size, concurrency)
    semaphore = asyncio.Semaphore(concurrency)
    logger.info(
        "probe worker started: concurrency=%s poll_seconds=%s batch_size=%s",
        concurrency,
        poll_seconds,
        batch_size,
    )

    async def _run_one(media_id: int) -> None:
        async with semaphore:
            await process_media_probe(media_id, assume_claimed=True)

    while not stop_event.is_set():
        async with session_factory() as session:
            statement = (
                select(MediaItem.id)
                .where(MediaItem.probe_status == MediaProbeStatus.PENDING)
                .order_by(MediaItem.probe_priority.desc(), MediaItem.probe_requested_at.asc(), MediaItem.id)
                .limit(batch_size)
            )
            result = await session.exec(statement)
            media_ids = result.all()

            if not media_ids:
                await asyncio.sleep(poll_seconds)
                continue

            pending_total = int(
                (
                    await session.exec(
                        select(func.count())
                        .select_from(MediaItem)
                        .where(MediaItem.probe_status == MediaProbeStatus.PENDING)
                    )
                ).one()
            )

            now = datetime.utcnow()
            await session.exec(
                update(MediaItem)
                .where(MediaItem.id.in_(media_ids), MediaItem.probe_status == MediaProbeStatus.PENDING)
                .values(probe_status=MediaProbeStatus.IN_PROGRESS, probe_started_at=now)
            )
            await session.commit()
            logger.info(
                "probe worker batch: claimed=%s pending_before_claim=%s first_media_id=%s",
                len(media_ids),
                pending_total,
                media_ids[0] if media_ids else None,
            )

        tasks = [asyncio.create_task(_run_one(media_id)) for media_id in media_ids]
        await asyncio.gather(*tasks, return_exceptions=True)
