"""Media listing endpoints."""

from __future__ import annotations

from datetime import datetime
from typing import List

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlmodel import SQLModel, select
from sqlmodel.ext.asyncio.session import AsyncSession

from app.db.session import get_session
from app.models import MediaItem, MediaKind, MediaPreference

router = APIRouter(prefix="/media", tags=["media"])


class MediaRead(SQLModel):
    """Response model for media items."""

    id: int
    library_id: int
    path: str
    filename: str
    extension: str
    kind: MediaKind
    preference: MediaPreference
    size_bytes: int | None = None
    duration_ms: int | None = None
    width: int | None = None
    height: int | None = None
    codec: str | None = None
    bitrate: int | None = None
    fps: float | None = None
    sha1: str | None = None
    phash: str | None = None
    captured_at: datetime | None = None
    modified_at: datetime
    created_at: datetime
    is_missing: bool

    model_config = {"from_attributes": True}


@router.get("/", response_model=List[MediaRead])
async def list_media(
    session: AsyncSession = Depends(get_session),
    library_id: int | None = Query(default=None, description="Filter by library id"),
    kind: MediaKind | None = Query(default=None, description="Filter by media kind"),
    preference: MediaPreference | None = Query(default=None, description="Filter by like/dislike status"),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
) -> List[MediaItem]:
    statement = select(MediaItem)
    if library_id is not None:
        statement = statement.where(MediaItem.library_id == library_id)
    if kind is not None:
        statement = statement.where(MediaItem.kind == kind)
    if preference is not None:
        statement = statement.where(MediaItem.preference == preference)

    statement = statement.order_by(MediaItem.created_at.desc()).offset(offset).limit(limit)

    result = await session.exec(statement)
    return result.all()


@router.get("/{media_id}", response_model=MediaRead)
async def get_media(
    media_id: int,
    session: AsyncSession = Depends(get_session),
) -> MediaItem:
    media = await session.get(MediaItem, media_id)
    if media is None:
        raise HTTPException(status_code=404, detail="Media not found")
    return media
