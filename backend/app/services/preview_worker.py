"""Background worker for cached video preview generation."""

from __future__ import annotations

import asyncio
import logging
import time
from datetime import datetime
from pathlib import Path
from typing import Iterable

from sqlmodel import select

from app.core.config import get_settings
from app.db.session import get_session_factory
from app.models import Library, LibraryPath, MediaItem, MediaKind, MediaPreviewStatus
from app.services.media_preview import (
    build_preview_path,
    generate_video_preview,
    is_preview_current,
    PreviewGenerationError,
)
from app.services.storage import media_logical_path, media_physical_path

logger = logging.getLogger(__name__)
PREVIEW_PRIORITY_REQUESTED = 0
PREVIEW_PRIORITY_BACKGROUND = 10

_preview_queue: asyncio.PriorityQueue[tuple[int, int, int]] | None = None
_preview_lock: asyncio.Lock | None = None
_preview_running_ids: set[int] = set()
_preview_enqueued_priorities: dict[int, int] = {}
_preview_last_requested_at: dict[int, float] = {}
_preview_counter = 0


def _get_state() -> tuple[asyncio.PriorityQueue[tuple[int, int, int]], asyncio.Lock]:
    global _preview_queue, _preview_lock, _preview_counter
    current_loop = asyncio.get_running_loop()
    queue_loop = getattr(_preview_queue, "_loop", None)
    lock_loop = getattr(_preview_lock, "_loop", None)

    if queue_loop is not None and queue_loop is not current_loop:
        _preview_queue = None
        _preview_lock = None
        _preview_running_ids.clear()
        _preview_enqueued_priorities.clear()
        _preview_last_requested_at.clear()
        _preview_counter = 0

    if lock_loop is not None and lock_loop is not current_loop:
        _preview_lock = None

    if _preview_queue is None:
        _preview_queue = asyncio.PriorityQueue()
    if _preview_lock is None:
        _preview_lock = asyncio.Lock()
    return _preview_queue, _preview_lock


async def _start_preview_request(media_id: int, priority: int) -> bool:
    _, lock = _get_state()
    async with lock:
        queued_priority = _preview_enqueued_priorities.get(media_id)
        if queued_priority is None or queued_priority != priority:
            return False
        _preview_enqueued_priorities.pop(media_id, None)
        _preview_running_ids.add(media_id)
        return True


async def _finish_preview_request(media_id: int) -> None:
    _, lock = _get_state()
    async with lock:
        _preview_running_ids.discard(media_id)


async def request_media_previews(
    media_ids: Iterable[int],
    *,
    priority: int = PREVIEW_PRIORITY_BACKGROUND,
    bypass_throttle: bool = False,
) -> int:
    settings = get_settings()
    if not settings.preview_worker_enabled:
        return 0

    global _preview_counter
    queue, lock = _get_state()
    throttle_seconds = max(settings.preview_request_throttle_seconds, 0.0)
    now = time.monotonic()
    queued = 0

    async with lock:
        for media_id in dict.fromkeys(media_ids):
            last_requested_at = _preview_last_requested_at.get(media_id)
            existing_priority = _preview_enqueued_priorities.get(media_id)

            if media_id in _preview_running_ids:
                continue
            if (
                not bypass_throttle
                and
                throttle_seconds > 0
                and last_requested_at is not None
                and now - last_requested_at < throttle_seconds
            ):
                continue
            if existing_priority is not None and existing_priority <= priority:
                continue

            _preview_last_requested_at[media_id] = now
            _preview_enqueued_priorities[media_id] = priority
            _preview_counter += 1
            queue.put_nowait((priority, _preview_counter, media_id))
            queued += 1
    if queued > 0:
        logger.info(
            "preview queued: count=%s priority=%s bypass_throttle=%s queue_size=%s",
            queued,
            priority,
            bypass_throttle,
            queue.qsize(),
        )
    return queued


async def request_media_preview(
    media_id: int,
    *,
    priority: int = PREVIEW_PRIORITY_REQUESTED,
    bypass_throttle: bool = True,
) -> int:
    return await request_media_previews([media_id], priority=priority, bypass_throttle=bypass_throttle)


async def resolve_preview_path(session, media: MediaItem) -> Path | None:
    if media.id is None or media.kind != MediaKind.VIDEO:
        return None

    library = await session.get(Library, media.library_id)
    if library is None:
        return None

    paths_result = await session.exec(select(LibraryPath.path).where(LibraryPath.library_id == media.library_id))
    library_paths = [row for row in paths_result.all() if row]
    return build_preview_path(
        file_path=media_logical_path(media),
        filename=media.filename,
        relative_dir=media.relative_dir,
        root_path=library.root_path,
        library_paths=library_paths,
    )


async def generate_media_preview(media_id: int) -> None:
    session_factory = get_session_factory()

    async with session_factory() as session:
        media = await session.get(MediaItem, media_id)
        if media is None or media.kind != MediaKind.VIDEO:
            return

        source_path = media_physical_path(media)
        if not source_path.exists():
            media.is_missing = True
            media.preview_status = MediaPreviewStatus.FAILED
            media.preview_priority = 0
            media.preview_requested_at = None
            media.preview_started_at = datetime.utcnow()
            media.preview_error = "missing"
            media.redownload_requested = True
            media.redownload_reason = "preview failed: source file missing"
            media.redownload_requested_at = datetime.utcnow()
            session.add(media)
            await session.commit()
            return

        preview_path = await resolve_preview_path(session, media)
        if preview_path is None:
            media.preview_status = MediaPreviewStatus.FAILED
            media.preview_priority = 0
            media.preview_requested_at = None
            media.preview_started_at = datetime.utcnow()
            media.preview_error = "preview path unavailable"
            session.add(media)
            await session.commit()
            return

        if is_preview_current(source_path, preview_path):
            media.preview_status = MediaPreviewStatus.DONE
            media.preview_priority = 0
            media.preview_requested_at = None
            media.preview_started_at = None
            media.preview_error = None
            session.add(media)
            await session.commit()
            return

        media.preview_status = MediaPreviewStatus.IN_PROGRESS
        media.preview_started_at = datetime.utcnow()
        media.preview_error = None
        session.add(media)
        await session.commit()

        try:
            await generate_video_preview(
                source_path=source_path,
                output_path=preview_path,
                duration_ms=media.duration_ms,
            )
            media.preview_status = MediaPreviewStatus.DONE
            media.preview_priority = 0
            media.preview_requested_at = None
            media.preview_started_at = None
            media.preview_error = None
            session.add(media)
            await session.commit()
            logger.info(
                "preview generated: media_id=%s preview=%s source=%s",
                media_id,
                preview_path,
                source_path,
            )
        except asyncio.TimeoutError:
            media.preview_status = MediaPreviewStatus.FAILED
            media.preview_priority = 0
            media.preview_requested_at = None
            media.preview_error = "timed out"
            media.redownload_requested = True
            media.redownload_reason = "preview failed: timed out"
            media.redownload_requested_at = datetime.utcnow()
            session.add(media)
            await session.commit()
            logger.warning("preview generation timed out: media_id=%s source=%s", media_id, source_path)
        except PreviewGenerationError as exc:
            media.preview_status = MediaPreviewStatus.FAILED
            media.preview_priority = 0
            media.preview_requested_at = None
            media.preview_error = str(exc)
            media.redownload_requested = True
            media.redownload_reason = f"preview failed: {exc}"[:512]
            media.redownload_requested_at = datetime.utcnow()
            session.add(media)
            await session.commit()
            logger.warning(
                "preview generation failed: media_id=%s source=%s error_type=%s details=\n%s",
                media_id,
                source_path,
                type(exc).__name__,
                exc,
            )
        except Exception as exc:
            media.preview_status = MediaPreviewStatus.FAILED
            media.preview_priority = 0
            media.preview_requested_at = None
            media.preview_error = str(exc)
            media.redownload_requested = True
            media.redownload_reason = f"preview failed: {exc}"[:512]
            media.redownload_requested_at = datetime.utcnow()
            session.add(media)
            await session.commit()
            logger.warning(
                "preview generation failed: media_id=%s source=%s error_type=%s error=%r",
                media_id,
                source_path,
                type(exc).__name__,
                exc,
            )


async def run_preview_worker(stop_event: asyncio.Event) -> None:
    settings = get_settings()
    if not settings.preview_worker_enabled:
        return

    queue, _lock = _get_state()
    concurrency = max(settings.preview_worker_concurrency, 1)
    poll_seconds = max(settings.preview_worker_poll_seconds, 0.25)

    logger.info(
        "preview worker started: concurrency=%s poll_seconds=%s folder=%s",
        concurrency,
        poll_seconds,
        settings.preview_folder_name,
    )

    async def _run_consumer(worker_index: int) -> None:
        while not stop_event.is_set():
            try:
                priority, _sequence, media_id = await asyncio.wait_for(
                    queue.get(),
                    timeout=poll_seconds,
                )
            except asyncio.TimeoutError:
                continue

            try:
                if not await _start_preview_request(media_id, priority):
                    continue
                logger.info(
                    "preview dequeued: media_id=%s priority=%s worker=%s queue_size=%s",
                    media_id,
                    priority,
                    worker_index,
                    queue.qsize(),
                )
                await generate_media_preview(media_id)
            finally:
                await _finish_preview_request(media_id)

    consumers = [asyncio.create_task(_run_consumer(index)) for index in range(concurrency)]
    try:
        await asyncio.gather(*consumers)
    finally:
        for consumer in consumers:
            consumer.cancel()
        await asyncio.gather(*consumers, return_exceptions=True)
