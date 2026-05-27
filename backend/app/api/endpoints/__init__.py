"""API endpoint modules."""

from .admin import router as admin_router
from .jobs import router as jobs_router
from .libraries import router as libraries_router
from .media import router as media_router
from .tags import router as tags_router

__all__ = ["admin_router", "jobs_router", "libraries_router", "media_router", "tags_router"]
