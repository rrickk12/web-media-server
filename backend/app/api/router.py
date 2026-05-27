"""Root API router and placeholder routes."""

from fastapi import APIRouter

from .endpoints import admin_router, jobs_router, libraries_router, media_router, tags_router

router = APIRouter(tags=["core"])

router.include_router(libraries_router)
router.include_router(media_router)
router.include_router(tags_router)
router.include_router(jobs_router)
router.include_router(admin_router)


@router.get("/health", summary="Service health probe")
def health_check() -> dict[str, str]:
    """Simple health endpoint for uptime monitoring."""
    return {"status": "ok"}
