"""FastAPI application factory for the Web Media Server backend."""

from __future__ import annotations

import asyncio
import logging
import time
from datetime import datetime
from pathlib import Path
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy import func
from sqlalchemy.exc import OperationalError, SQLAlchemyError
from sqlmodel import select

from .api import router
from .core.config import get_settings
from .db.session import get_session_factory
from .db.session import init_db
from .models import MediaItem, MediaProbeStatus
from .services.preview_worker import run_preview_worker
from .services.probe_worker import run_probe_worker

logger = logging.getLogger(__name__)


def _configure_logging(settings) -> None:
    log_file = settings.log_file
    if not log_file:
        return

    root_logger = logging.getLogger()
    log_path = Path(log_file)
    try:
        log_path.parent.mkdir(parents=True, exist_ok=True)
    except OSError:
        return

    for handler in root_logger.handlers:
        if isinstance(handler, logging.FileHandler):
            try:
                if Path(handler.baseFilename) == log_path:
                    return
            except OSError:
                continue

    file_handler = logging.FileHandler(log_path, encoding="utf-8")
    file_handler.setFormatter(
        logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s")
    )
    root_logger.addHandler(file_handler)
    level = getattr(logging, str(settings.log_level).upper(), logging.INFO)
    root_logger.setLevel(level)


async def _log_startup_probe_summary() -> None:
    session_factory = get_session_factory()
    started_at = time.perf_counter()

    async with session_factory() as session:
        total_media = int((await session.exec(select(func.count()).select_from(MediaItem))).one())
        pending_count = int(
            (
                await session.exec(
                    select(func.count())
                    .select_from(MediaItem)
                    .where(MediaItem.probe_status == MediaProbeStatus.PENDING)
                )
            ).one()
        )
        in_progress_count = int(
            (
                await session.exec(
                    select(func.count())
                    .select_from(MediaItem)
                    .where(MediaItem.probe_status == MediaProbeStatus.IN_PROGRESS)
                )
            ).one()
        )
        failed_count = int(
            (
                await session.exec(
                    select(func.count())
                    .select_from(MediaItem)
                    .where(MediaItem.probe_status == MediaProbeStatus.FAILED)
                )
            ).one()
        )

        oldest_pending_rows = (
            await session.exec(
                select(MediaItem.id, MediaItem.path, MediaItem.probe_requested_at)
                .where(MediaItem.probe_status == MediaProbeStatus.PENDING)
                .order_by(MediaItem.probe_requested_at.asc(), MediaItem.id.asc())
                .limit(1)
            )
        ).all()
        oldest_in_progress_rows = (
            await session.exec(
                select(MediaItem.id, MediaItem.path, MediaItem.probe_started_at)
                .where(MediaItem.probe_status == MediaProbeStatus.IN_PROGRESS)
                .order_by(MediaItem.probe_started_at.asc(), MediaItem.id.asc())
                .limit(1)
            )
        ).all()

    logger.info(
        "startup probe summary: total_media=%s pending=%s in_progress=%s failed=%s checked_in=%.3fs",
        total_media,
        pending_count,
        in_progress_count,
        failed_count,
        time.perf_counter() - started_at,
    )

    now = datetime.utcnow()
    if oldest_pending_rows:
        media_id, path, requested_at = oldest_pending_rows[0]
        age_seconds = (now - requested_at).total_seconds() if requested_at is not None else None
        logger.info(
            "startup oldest pending probe: media_id=%s age_seconds=%s path=%s",
            media_id,
            f"{age_seconds:.1f}" if age_seconds is not None else "-",
            path,
        )
    if oldest_in_progress_rows:
        media_id, path, started_at_value = oldest_in_progress_rows[0]
        age_seconds = (now - started_at_value).total_seconds() if started_at_value is not None else None
        logger.info(
            "startup oldest in-progress probe: media_id=%s age_seconds=%s path=%s",
            media_id,
            f"{age_seconds:.1f}" if age_seconds is not None else "-",
            path,
        )


@asynccontextmanager
async def lifespan(_: FastAPI):
    settings = get_settings()
    startup_started_at = time.perf_counter()
    logger.info(
        "lifespan startup: debug=%s database=%s probe_worker_enabled=%s preview_worker_enabled=%s",
        settings.debug,
        settings.database_url,
        settings.probe_worker_enabled,
        settings.preview_worker_enabled,
    )
    if settings.debug and settings.database_url.startswith("sqlite"):  # dev convenience
        init_started_at = time.perf_counter()
        await init_db()
        logger.info("lifespan startup: init_db completed in %.3fs", time.perf_counter() - init_started_at)
    await _log_startup_probe_summary()
    stop_event = asyncio.Event()
    worker_tasks: list[asyncio.Task] = []
    if settings.probe_worker_enabled:
        worker_started_at = time.perf_counter()
        worker_tasks.append(asyncio.create_task(run_probe_worker(stop_event)))
        logger.info(
            "lifespan startup: probe worker task created in %.3fs",
            time.perf_counter() - worker_started_at,
        )
    if settings.preview_worker_enabled:
        preview_started_at = time.perf_counter()
        worker_tasks.append(asyncio.create_task(run_preview_worker(stop_event)))
        logger.info(
            "lifespan startup: preview worker task created in %.3fs",
            time.perf_counter() - preview_started_at,
        )
    logger.info("lifespan startup complete in %.3fs", time.perf_counter() - startup_started_at)
    try:
        yield
    finally:
        shutdown_started_at = time.perf_counter()
        logger.info("lifespan shutdown: stopping background tasks")
        stop_event.set()
        for worker_task in worker_tasks:
            worker_task.cancel()
        for worker_task in worker_tasks:
            try:
                await worker_task
            except asyncio.CancelledError:
                pass
            except Exception:
                logger.exception("lifespan shutdown: background worker exited with an unexpected error")
        logger.info("lifespan shutdown complete in %.3fs", time.perf_counter() - shutdown_started_at)


async def _handle_db_operational_error(request: Request, exc: OperationalError) -> JSONResponse:
    logger.exception("Database operational error during %s %s", request.method, request.url.path)
    return JSONResponse(
        status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
        content={"detail": "Temporary database issue. Please retry."},
    )


async def _handle_db_error(request: Request, exc: SQLAlchemyError) -> JSONResponse:
    logger.exception("Database error during %s %s", request.method, request.url.path)
    return JSONResponse(
        status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
        content={"detail": "Database error. Please retry shortly."},
    )


def create_app() -> FastAPI:
    """Instantiate and configure the FastAPI application."""

    settings = get_settings()
    _configure_logging(settings)
    application = FastAPI(title=settings.app_name, debug=settings.debug, lifespan=lifespan)
    if settings.cors_origins:
        application.add_middleware(
            CORSMiddleware,
            allow_origins=settings.cors_origins,
            allow_origin_regex=settings.cors_origin_regex,
            allow_credentials=True,
            allow_methods=["*"],
            allow_headers=["*"],
        )
    application.add_exception_handler(OperationalError, _handle_db_operational_error)
    application.add_exception_handler(SQLAlchemyError, _handle_db_error)
    application.include_router(router, prefix=settings.api_prefix)
    return application


app = create_app()

