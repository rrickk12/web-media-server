"""Media listing endpoints."""

from __future__ import annotations

import logging
import secrets
from datetime import datetime
import mimetypes
from pathlib import Path
from typing import List

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from fastapi.responses import FileResponse, StreamingResponse
from sqlalchemy import func, literal, or_
from sqlmodel import Field, SQLModel, select
from sqlmodel.ext.asyncio.session import AsyncSession

from app.core.config import get_settings
from app.db.session import get_session
from app.models import (
    MediaClassification,
    MediaItem,
    MediaKind,
    MediaPreference,
    MediaTag,
    Tag,
)

router = APIRouter(prefix="/media", tags=["media"])
logger = logging.getLogger(__name__)


class MediaRead(SQLModel):
    """Response model for media items."""

    id: int
    library_id: int
    path: str
    filename: str
    extension: str
    kind: MediaKind
    preference: MediaPreference
    classification: MediaClassification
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
    relative_dir: str | None = None
    preview_url: str
    file_url: str

    model_config = {"from_attributes": True}


class FacetCount(SQLModel):
    """Generic facet value/count pair for the gallery filters."""

    value: str
    count: int


class MediaFacets(SQLModel):
    """Available facet values for filtering media."""

    folders: List[FacetCount]
    kinds: List[FacetCount]
    preferences: List[FacetCount]
    classifications: List[FacetCount]
    tags: List[FacetCount]


class MediaPage(SQLModel):
    """Paged response wrapper for media listings."""

    items: List[MediaRead]
    total: int
    page: int
    page_size: int
    has_next: bool
    has_previous: bool
    shuffle_seed: int | None = None


class MediaUpdate(SQLModel):
    """Payload for updating a media item."""

    preference: MediaPreference | None = Field(default=None)
    classification: MediaClassification | None = Field(default=None)


def _normalise_api_prefix(api_prefix: str) -> str:
    return api_prefix.rstrip("/")


def _build_media_read(media: MediaItem, *, api_prefix: str) -> MediaRead:
    prefix = _normalise_api_prefix(api_prefix)
    preview_path = f"{prefix}/media/{media.id}/file"
    return MediaRead.model_validate(
        media,
        update={
            "preview_url": preview_path,
            "file_url": preview_path,
        },
    )


@router.get("/", response_model=MediaPage)
async def list_media(
    session: AsyncSession = Depends(get_session),
    library_id: int | None = Query(default=None, description="Filter by library id"),
    folders: list[str] | None = Query(default=None, description="Filter by relative folder"),
    kinds: list[MediaKind] | None = Query(default=None, description="Filter by media kinds"),
    preferences: list[MediaPreference] | None = Query(default=None, description="Filter by preference"),
    classifications: list[MediaClassification] | None = Query(
        default=None,
        description="Filter by classification",
    ),
    tags: list[str] | None = Query(default=None, description="Filter by tag name"),
    search: str | None = Query(default=None, min_length=1, description="Search filename/path"),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=48, ge=1, le=200),
    shuffle: bool = Query(default=False, description="Randomise ordering"),
    shuffle_seed: int | None = Query(default=None, description="Seed for shuffle ordering"),
) -> MediaPage:
    item_filters: list = []
    if library_id is not None:
        item_filters.append(MediaItem.library_id == library_id)
    if folders:
        normalised_folders = [folder.lower() for folder in folders]
        item_filters.append(func.lower(MediaItem.relative_dir).in_(normalised_folders))
    if kinds:
        normalised_kinds = [kind.value if hasattr(kind, "value") else str(kind) for kind in kinds]
        item_filters.append(MediaItem.kind.in_(normalised_kinds))
    if preferences:
        normalised_preferences = [
            (pref.value if hasattr(pref, "value") else str(pref)).lower() for pref in preferences
        ]
        item_filters.append(func.lower(MediaItem.preference).in_(normalised_preferences))
    if classifications:
        normalised_classifications = [
            (classification.value if hasattr(classification, "value") else str(classification)).lower()
            for classification in classifications
        ]
        item_filters.append(func.lower(MediaItem.classification).in_(normalised_classifications))
    if search:
        term = f"%{search.lower()}%"
        item_filters.append(
            or_(
                func.lower(MediaItem.filename).like(term),
                func.lower(MediaItem.path).like(term),
            )
        )

    shuffle_enabled = shuffle or (shuffle_seed is not None)
    active_seed = (
        shuffle_seed
        if shuffle_seed is not None
        else (secrets.randbits(31) if shuffle_enabled else None)
    )

    page = max(page, 1)
    page_size = min(max(page_size, 1), 200)
    offset = (page - 1) * page_size

    statement = select(MediaItem)
    count_stmt = select(func.count()).select_from(MediaItem)

    if tags:
        statement = (
            statement.join(MediaTag, MediaTag.media_id == MediaItem.id)
            .join(Tag, Tag.id == MediaTag.tag_id)
            .where(Tag.name.in_(tags))
            .distinct()
        )
        count_stmt = (
            select(func.count(func.distinct(MediaItem.id)))
            .select_from(MediaItem)
            .join(MediaTag, MediaTag.media_id == MediaItem.id)
            .join(Tag, Tag.id == MediaTag.tag_id)
            .where(Tag.name.in_(tags))
        )

    for condition in item_filters:
        statement = statement.where(condition)
        count_stmt = count_stmt.where(condition)

    if shuffle_enabled and active_seed is not None:
        lcg_expr = func.mod(
            (MediaItem.shuffle_key * 1103515245) + literal(int(active_seed)),
            2147483647,
        )
        statement = statement.order_by(lcg_expr, MediaItem.id)
    else:
        statement = statement.order_by(MediaItem.created_at.desc(), MediaItem.id.desc())

    statement = statement.offset(offset).limit(page_size)

    total_result = await session.exec(count_stmt)
    total = int(total_result.one()) if total_result is not None else 0

    result = await session.exec(statement)
    raw_items = result.unique().all() if tags else result.all()

    settings = get_settings()
    payload = [
        _build_media_read(item, api_prefix=settings.api_prefix)
        for item in raw_items
    ]

    has_previous = page > 1 and total > 0
    has_next = offset + len(payload) < total

    response_page = MediaPage(
        items=payload,
        total=total,
        page=page,
        page_size=page_size,
        has_next=has_next,
        has_previous=has_previous,
        shuffle_seed=active_seed if shuffle_enabled else None,
    )

    logger.debug(
        "list_media: library=%s folders=%s kinds=%s preferences=%s page=%s size=%s returned=%s total=%s shuffle=%s seed=%s",
        library_id,
        folders,
        kinds,
        preferences,
        page,
        page_size,
        len(response_page.items),
        response_page.total,
        shuffle_enabled,
        response_page.shuffle_seed,
    )

    return response_page


@router.get("/facets", response_model=MediaFacets)
async def get_media_facets(
    session: AsyncSession = Depends(get_session),
    library_id: int | None = Query(default=None, description="Restrict facets to a library"),
) -> MediaFacets:
    filters: list = []
    if library_id is not None:
        filters.append(MediaItem.library_id == library_id)

    def apply_filters(statement):
        for condition in filters:
            statement = statement.where(condition)
        return statement

    folders_count = func.count().label("count")
    folders_stmt = (
        apply_filters(select(MediaItem.relative_dir, folders_count).select_from(MediaItem))
        .where(MediaItem.relative_dir.is_not(None))
        .group_by(MediaItem.relative_dir)
        .order_by(folders_count.desc())
        .limit(200)
    )
    folders_result = await session.exec(folders_stmt)
    folders = [
        FacetCount(value=str(row[0]).lower(), count=int(row[1]))
        for row in folders_result.all()
        if row[0]
    ]

    kind_count = func.count().label("count")
    kind_stmt = (
        apply_filters(select(MediaItem.kind, kind_count).select_from(MediaItem))
        .group_by(MediaItem.kind)
        .order_by(kind_count.desc())
    )
    kind_result = await session.exec(kind_stmt)
    kinds = [
        FacetCount(
            value=(row[0].value if hasattr(row[0], "value") else str(row[0])).lower(),
            count=int(row[1]),
        )
        for row in kind_result.all()
    ]

    preference_count = func.count().label("count")
    preference_stmt = (
        apply_filters(select(MediaItem.preference, preference_count).select_from(MediaItem))
        .group_by(MediaItem.preference)
        .order_by(preference_count.desc())
    )
    preference_result = await session.exec(preference_stmt)
    preferences = [
        FacetCount(
            value=(row[0].value if hasattr(row[0], "value") else str(row[0])).lower(),
            count=int(row[1]),
        )
        for row in preference_result.all()
    ]

    classification_count = func.count().label("count")
    classification_stmt = (
        apply_filters(select(MediaItem.classification, classification_count).select_from(MediaItem))
        .group_by(MediaItem.classification)
        .order_by(classification_count.desc())
    )
    classification_result = await session.exec(classification_stmt)
    classifications = [
        FacetCount(
            value=(row[0].value if hasattr(row[0], "value") else str(row[0])).lower(),
            count=int(row[1]),
        )
        for row in classification_result.all()
    ]

    tag_count = func.count().label("count")
    tag_stmt = (
        apply_filters(
            select(Tag.name, tag_count)
            .select_from(Tag)
            .join(MediaTag, MediaTag.tag_id == Tag.id)
            .join(MediaItem, MediaItem.id == MediaTag.media_id)
        )
        .group_by(Tag.name)
        .order_by(tag_count.desc())
        .limit(200)
    )
    tag_result = await session.exec(tag_stmt)
    tags = [FacetCount(value=row[0], count=int(row[1])) for row in tag_result.all()]

    return MediaFacets(
        folders=folders,
        kinds=kinds,
        preferences=preferences,
        classifications=classifications,
        tags=tags,
    )


@router.get("/{media_id}", response_model=MediaRead)
async def get_media(
    media_id: int,
    session: AsyncSession = Depends(get_session),
) -> MediaRead:
    media = await session.get(MediaItem, media_id)
    if media is None:
        raise HTTPException(status_code=404, detail="Media not found")

    settings = get_settings()
    return _build_media_read(media, api_prefix=settings.api_prefix)


@router.patch("/{media_id}", response_model=MediaRead)
async def update_media(
    media_id: int,
    payload: MediaUpdate,
    session: AsyncSession = Depends(get_session),
) -> MediaRead:
    media = await session.get(MediaItem, media_id)
    if media is None:
        raise HTTPException(status_code=404, detail="Media not found")

    updated = False

    if payload.preference is not None and payload.preference != media.preference:
        media.preference = payload.preference
        updated = True

    if payload.classification is not None and payload.classification != media.classification:
        media.classification = payload.classification
        updated = True

    if updated:
        session.add(media)
        await session.commit()
        await session.refresh(media)

    settings = get_settings()
    return _build_media_read(media, api_prefix=settings.api_prefix)


@router.get("/{media_id}/file")
async def get_media_file(
    media_id: int,
    request: Request,
    session: AsyncSession = Depends(get_session),
):
    media = await session.get(MediaItem, media_id)
    if media is None:
        raise HTTPException(status_code=404, detail="Media not found")

    source_path = Path(media.path)
    logger.debug("get_media_file request", extra={
        "media_id": media_id,
        "path": str(source_path),
    })
    if not source_path.exists():
        logger.warning("Media file missing", extra={
            "media_id": media_id,
            "path": str(source_path),
        })
        raise HTTPException(status_code=404, detail="Media not available")

    mime_type, _ = mimetypes.guess_type(source_path.name)
    media_type = mime_type or "application/octet-stream"

    headers = {"Cache-Control": "private, max-age=0, must-revalidate", "Accept-Ranges": "bytes"}
    file_size = source_path.stat().st_size

    range_header = request.headers.get("range")
    if range_header:
        try:
            range_value = range_header.strip().lower()
            if not range_value.startswith("bytes="):
                raise ValueError("Unsupported range unit")
            start_str, end_str = range_value.replace("bytes=", "").split("-", 1)
            start = int(start_str) if start_str else 0
            end = int(end_str) if end_str else file_size - 1
        except (ValueError, IndexError):
            logger.warning("Invalid range header", extra={"media_id": media_id, "range": range_header})
            raise HTTPException(status_code=status.HTTP_416_REQUESTED_RANGE_NOT_SATISFIABLE)

        if start >= file_size or start < 0:
            logger.warning(
                "Requested range starts beyond file",
                extra={"media_id": media_id, "range": range_header, "size": file_size},
            )
            raise HTTPException(status_code=status.HTTP_416_REQUESTED_RANGE_NOT_SATISFIABLE)

        end = min(end, file_size - 1)
        chunk_size = 1024 * 1024

        def iter_file() -> bytes:
            with source_path.open("rb") as file:
                file.seek(start)
                remaining = end - start + 1
                while remaining > 0:
                    read_amount = min(chunk_size, remaining)
                    data = file.read(read_amount)
                    if not data:
                        break
                    remaining -= len(data)
                    yield data

        content_length = end - start + 1
        headers.update(
            {
                "Content-Range": f"bytes {start}-{end}/{file_size}",
                "Content-Length": str(content_length),
            }
        )

        logger.info(
            "Streaming media file range",
            extra={
                "media_id": media_id,
                "path": str(source_path),
                "media_type": media_type,
                "size": file_size,
                "range": f"{start}-{end}",
            },
        )

        return StreamingResponse(
            iter_file(),
            status_code=status.HTTP_206_PARTIAL_CONTENT,
            media_type=media_type,
            headers=headers,
        )

    logger.info(
        "Streaming media file full",
        extra={
            "media_id": media_id,
            "path": str(source_path),
            "media_type": media_type,
            "size": file_size,
        },
    )

    return FileResponse(
        source_path,
        media_type=media_type,
        filename=media.filename,
        content_disposition_type="inline",
        headers=headers,
    )
