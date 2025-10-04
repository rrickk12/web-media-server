"""FastAPI application factory for the Web Media Server backend."""

from __future__ import annotations

from contextlib import asynccontextmanager

from fastapi import FastAPI

from .api import router
from .core.config import get_settings
from .db.session import init_db


@asynccontextmanager
async def lifespan(_: FastAPI):
    settings = get_settings()
    if settings.debug and settings.database_url.startswith("sqlite"):  # dev convenience
        await init_db()
    yield


def create_app() -> FastAPI:
    """Instantiate and configure the FastAPI application."""

    settings = get_settings()
    application = FastAPI(title=settings.app_name, debug=settings.debug, lifespan=lifespan)
    application.include_router(router, prefix=settings.api_prefix)
    return application


app = create_app()
