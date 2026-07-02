"""Media listing endpoints."""

from __future__ import annotations

import asyncio
import json
import logging
import mimetypes
import secrets
from datetime import datetime
from enum import Enum
from pathlib import Path
from typing import List, Literal
from email.utils import formatdate

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from fastapi.responses import FileResponse, StreamingResponse, Response
from sqlalchemy import delete, func, literal, or_
from sqlmodel import Field, SQLModel, select
from sqlmodel.ext.asyncio.session import AsyncSession

from app.api.endpoints.jobs import JobRead
from app.core.config import get_settings
from app.db.session import commit_with_retry, get_session
from app.models import (
    Job,
    JobStatus,
    MediaClassification,
    MediaItem,
    MediaKind,
    MediaPreference,
    MediaTag,
    Tag,
)
from app.core.shuffle import random_shuffle_key
from app.services.media_preview import is_preview_current
from app.services.preview_worker import request_media_preview, request_media_previews, resolve_preview_path
from app.services.probe_worker import request_media_probe
from app.services.jobs import run_redownload_retry_job
from app.services.storage import media_physical_path

router = APIRouter(prefix="/media", tags=["media"])
logger = logging.getLogger(__name__)
MAX_PAGE_SIZE = 480
ONE_DAY_SECONDS = 60 * 60 * 24


class MediaRead(SQLModel):
    """Response model for media items."""

    id: int
    library_id: int
    path: str
    physical_path: str | None = None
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
    tags: list[str] = []
    preview_url: str
    file_url: str
    redownload_requested: bool = False
    redownload_reason: str | None = None
    redownload_requested_at: datetime | None = None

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


class ShuffleRerollRequest(SQLModel):
    """Request payload for regenerating shuffle keys."""

    library_id: int | None = None
    folders: list[str] | None = None
    kinds: list[MediaKind] | None = None
    preferences: list[MediaPreference] | None = None
    classifications: list[MediaClassification] | None = None
    tags: list[str] | None = None
    search: str | None = None


class ShuffleRerollResponse(SQLModel):
    """Summary of the shuffle reroll operation."""

    updated: int


class MediaSortField(str, Enum):
    CREATED_AT = "created_at"
    MODIFIED_AT = "modified_at"
    FILENAME = "filename"
    SIZE_BYTES = "size_bytes"


class MediaTagToggle(SQLModel):
    name: str = Field(min_length=1, max_length=128)


class MediaRedownloadRequest(SQLModel):
    reason: str | None = Field(default=None, max_length=512)


class RetryFlaggedRedownloadRequest(SQLModel):
    library_id: int | None = None


def _normalise_api_prefix(api_prefix: str) -> str:
    return api_prefix.rstrip("/")


def _normalise_tag_name(name: str) -> str:
    value = name.strip()
    if not value:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="Tag name cannot be empty")
    return value


async def _load_media_tags(
    session: AsyncSession,
    media_ids: list[int],
) -> dict[int, list[str]]:
    if not media_ids:
        return {}

    statement = (
        select(MediaTag.media_id, Tag.name)
        .join(Tag, Tag.id == MediaTag.tag_id)
        .where(MediaTag.media_id.in_(media_ids))
        .order_by(func.lower(Tag.name).asc())
    )
    result = await session.exec(statement)
    tags_by_media_id: dict[int, list[str]] = {media_id: [] for media_id in media_ids}
    for media_id, tag_name in result.all():
        tags_by_media_id.setdefault(int(media_id), []).append(str(tag_name))
    return tags_by_media_id


def _build_media_order_by(
    sort_by: MediaSortField,
    sort_direction: Literal["asc", "desc"],
):
    descending = sort_direction == "desc"
    if sort_by == MediaSortField.FILENAME:
        if descending:
            return [func.lower(MediaItem.filename).desc(), MediaItem.id.desc()]
        return [func.lower(MediaItem.filename).asc(), MediaItem.id.asc()]

    if sort_by == MediaSortField.MODIFIED_AT:
        if descending:
            return [MediaItem.modified_at.desc(), MediaItem.id.desc()]
        return [MediaItem.modified_at.asc(), MediaItem.id.asc()]

    if sort_by == MediaSortField.SIZE_BYTES:
        if descending:
            return [MediaItem.size_bytes.is_(None).asc(), MediaItem.size_bytes.desc(), MediaItem.id.desc()]
        return [MediaItem.size_bytes.is_(None).asc(), MediaItem.size_bytes.asc(), MediaItem.id.asc()]

    if descending:
        return [MediaItem.created_at.desc(), MediaItem.id.desc()]
    return [MediaItem.created_at.asc(), MediaItem.id.asc()]


def _build_media_read(
    media: MediaItem,
    *,
    api_prefix: str,
    tags: list[str] | None = None,
) -> MediaRead:
    prefix = _normalise_api_prefix(api_prefix)
    file_path = f"{prefix}/media/{media.id}/file"
    preview_path = file_path
    if media.kind == MediaKind.VIDEO:
        preview_path = f"{prefix}/media/{media.id}/preview"
    return MediaRead.model_validate(
        media,
        update={
            "preview_url": preview_path,
            "file_url": file_path,
            "tags": tags or [],
        },
    )


def _build_media_statements(
    *,
    library_id: int | None,
    folders: list[str] | None,
    kinds: list[MediaKind] | None,
    preferences: list[MediaPreference] | None,
    classifications: list[MediaClassification] | None,
    tags: list[str] | None,
    is_missing: bool | None,
    search: str | None,
):
    filters: list = []
    if library_id is not None:
        filters.append(MediaItem.library_id == library_id)
    if folders:
        normalised_folders = [folder.lower() for folder in folders]
        filters.append(func.lower(MediaItem.relative_dir).in_(normalised_folders))
    if kinds:
        normalised_kinds = [
            kind.value if hasattr(kind, "value") else str(kind)
            for kind in kinds
        ]
        filters.append(MediaItem.kind.in_(normalised_kinds))
    if preferences:
        normalised_preferences = [
            (pref.value if hasattr(pref, "value") else str(pref)).lower()
            for pref in preferences
        ]
        filters.append(func.lower(MediaItem.preference).in_(normalised_preferences))
    if classifications:
        normalised_classifications = [
            (classification.value if hasattr(classification, "value") else str(classification)).lower()
            for classification in classifications
        ]
        filters.append(func.lower(MediaItem.classification).in_(normalised_classifications))
    if is_missing is not None:
        filters.append(MediaItem.is_missing == is_missing)
    if search:
        term = f"%{search.lower()}%"
        filters.append(
            or_(
                func.lower(MediaItem.filename).like(term),
                func.lower(MediaItem.path).like(term),
            )
        )

    statement = select(MediaItem)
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
    else:
        count_stmt = select(func.count()).select_from(MediaItem)

    for condition in filters:
        statement = statement.where(condition)
        count_stmt = count_stmt.where(condition)

    return statement, count_stmt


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
    is_missing: bool | None = Query(default=None, description="Filter by missing state"),
    search: str | None = Query(default=None, min_length=1, description="Search filename/path"),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=48, ge=1, le=MAX_PAGE_SIZE),
    sort_by: MediaSortField = Query(default=MediaSortField.CREATED_AT, description="Sort field"),
    sort_direction: Literal["asc", "desc"] = Query(default="desc", description="Sort direction"),
    shuffle: bool = Query(default=False, description="Randomise ordering"),
    shuffle_seed: int | None = Query(default=None, description="Seed for shuffle ordering"),
) -> MediaPage:
    statement, count_stmt = _build_media_statements(
        library_id=library_id,
        folders=folders,
        kinds=kinds,
        preferences=preferences,
        classifications=classifications,
        tags=tags,
        is_missing=is_missing,
        search=search,
    )

    shuffle_enabled = shuffle or (shuffle_seed is not None)
    active_seed = (
        shuffle_seed
        if shuffle_seed is not None
        else (secrets.randbits(31) if shuffle_enabled else None)
    )

    page = max(page, 1)
    page_size = min(max(page_size, 1), MAX_PAGE_SIZE)
    offset = (page - 1) * page_size

    if shuffle_enabled and active_seed is not None:
        lcg_expr = func.mod(
            (MediaItem.shuffle_key * 1103515245) + literal(int(active_seed)),
            2147483647,
        )
        statement = statement.order_by(lcg_expr, MediaItem.id)
    else:
        statement = statement.order_by(*_build_media_order_by(sort_by, sort_direction))

    statement = statement.offset(offset).limit(page_size)

    total_result = await session.exec(count_stmt)
    total = int(total_result.one()) if total_result is not None else 0

    result = await session.exec(statement)
    raw_items = result.unique().all() if tags else result.all()

    settings = get_settings()
    tags_by_media_id = await _load_media_tags(
        session,
        [item.id for item in raw_items if item.id is not None],
    )
    payload = [
        _build_media_read(
            item,
            api_prefix=settings.api_prefix,
            tags=tags_by_media_id.get(item.id or 0, []),
        )
        for item in raw_items
    ]
    background_limit = max(settings.preview_background_queue_limit, 0)
    video_ids = [
        item.id
        for item in raw_items
        if item.id is not None and item.kind == MediaKind.VIDEO
    ][:background_limit]
    if video_ids:
        await request_media_previews(video_ids)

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
        "list_media: library=%s folders=%s kinds=%s preferences=%s page=%s size=%s sort_by=%s sort_direction=%s returned=%s total=%s shuffle=%s seed=%s",
        library_id,
        folders,
        kinds,
        preferences,
        page,
        page_size,
        sort_by.value,
        sort_direction,
        len(response_page.items),
        response_page.total,
        shuffle_enabled,
        response_page.shuffle_seed,
    )

    return response_page


@router.post("/shuffle/reroll", response_model=ShuffleRerollResponse)
async def reroll_shuffle_keys(
    payload: ShuffleRerollRequest,
    session: AsyncSession = Depends(get_session),
) -> ShuffleRerollResponse:
    statement, _ = _build_media_statements(
        library_id=payload.library_id,
        folders=payload.folders,
        kinds=payload.kinds,
        preferences=payload.preferences,
        classifications=payload.classifications,
        tags=payload.tags,
        is_missing=None,
        search=payload.search,
    )

    result = await session.exec(statement)
    items = result.unique().all()
    if not items:
        return ShuffleRerollResponse(updated=0)

    for item in items:
        new_key = random_shuffle_key()
        while new_key == item.shuffle_key:
            new_key = random_shuffle_key()
        item.shuffle_key = new_key

    await commit_with_retry(session)

    logger.info(
        "reroll_shuffle_keys: filters=%s updated=%s",
        payload.model_dump(),
        len(items),
    )

    return ShuffleRerollResponse(updated=len(items))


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


@router.get("/{media_id}/preview")
async def get_media_preview(
    media_id: int,
    session: AsyncSession = Depends(get_session),
):
    media = await session.get(MediaItem, media_id)
    if media is None:
        raise HTTPException(status_code=404, detail="Media not found")
    if media.kind != MediaKind.VIDEO:
        raise HTTPException(status_code=404, detail="Preview not available")

    source_path = media_physical_path(media)
    if not source_path.exists():
        if not media.is_missing:
            media.is_missing = True
        if not media.redownload_requested:
            media.redownload_requested = True
            media.redownload_reason = "file missing"
            media.redownload_requested_at = datetime.utcnow()
        session.add(media)
        await commit_with_retry(session)
        return Response(status_code=status.HTTP_404_NOT_FOUND, headers={"Cache-Control": "no-store"})

    preview_path = await resolve_preview_path(session, media)
    if preview_path is not None and is_preview_current(source_path, preview_path):
        return FileResponse(
            preview_path,
            media_type="image/jpeg",
            headers={"Cache-Control": f"public, max-age={ONE_DAY_SECONDS}"},
        )

    await request_media_preview(media_id)
    if preview_path is not None:
        settings = get_settings()
        deadline = max(settings.preview_request_wait_seconds, 0.0)
        if deadline > 0:
            loop = asyncio.get_running_loop()
            end_time = loop.time() + deadline
            while loop.time() < end_time:
                if is_preview_current(source_path, preview_path):
                    return FileResponse(
                        preview_path,
                        media_type="image/jpeg",
                        headers={"Cache-Control": f"public, max-age={ONE_DAY_SECONDS}"},
                    )
                await asyncio.sleep(0.1)
    return Response(status_code=status.HTTP_404_NOT_FOUND, headers={"Cache-Control": "no-store"})


@router.get("/{media_id}", response_model=MediaRead)
async def get_media(
    media_id: int,
    session: AsyncSession = Depends(get_session),
) -> MediaRead:
    media = await session.get(MediaItem, media_id)
    if media is None:
        raise HTTPException(status_code=404, detail="Media not found")

    settings = get_settings()
    tags_by_media_id = await _load_media_tags(session, [media.id or 0])
    return _build_media_read(
        media,
        api_prefix=settings.api_prefix,
        tags=tags_by_media_id.get(media.id or 0, []),
    )


@router.post("/{media_id}/tags/toggle", response_model=MediaRead)
async def toggle_media_tag(
    media_id: int,
    payload: MediaTagToggle,
    session: AsyncSession = Depends(get_session),
) -> MediaRead:
    media = await session.get(MediaItem, media_id)
    if media is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Media not found")

    tag_name = _normalise_tag_name(payload.name)
    existing_tag_result = await session.exec(
        select(Tag).where(func.lower(Tag.name) == tag_name.lower())
    )
    tag = existing_tag_result.one_or_none()
    if tag is None:
        tag = Tag(name=tag_name)
        session.add(tag)
        await commit_with_retry(session)
        await session.refresh(tag)

    link_result = await session.exec(
        select(MediaTag).where(MediaTag.media_id == media_id, MediaTag.tag_id == tag.id)
    )
    link = link_result.one_or_none()
    if link is None:
        session.add(MediaTag(media_id=media_id, tag_id=tag.id))
    else:
        await session.delete(link)

    await commit_with_retry(session)

    settings = get_settings()
    tags_by_media_id = await _load_media_tags(session, [media.id or 0])
    return _build_media_read(
        media,
        api_prefix=settings.api_prefix,
        tags=tags_by_media_id.get(media.id or 0, []),
    )


@router.post("/{media_id}/redownload", response_model=MediaRead)
async def flag_media_for_redownload(
    media_id: int,
    payload: MediaRedownloadRequest | None = None,
    session: AsyncSession = Depends(get_session),
) -> MediaRead:
    media = await session.get(MediaItem, media_id)
    if media is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Media not found")

    reason = payload.reason.strip() if payload and payload.reason else None
    if not reason:
        reason = media.preview_error or media.probe_error or ("file missing" if media.is_missing else "manual review")

    media.redownload_requested = True
    media.redownload_reason = reason[:512]
    media.redownload_requested_at = datetime.utcnow()
    session.add(media)
    await commit_with_retry(session)

    settings = get_settings()
    tags_by_media_id = await _load_media_tags(session, [media.id or 0])
    return _build_media_read(
        media,
        api_prefix=settings.api_prefix,
        tags=tags_by_media_id.get(media.id or 0, []),
    )


@router.delete("/{media_id}/redownload", response_model=MediaRead)
async def clear_media_redownload(
    media_id: int,
    session: AsyncSession = Depends(get_session),
) -> MediaRead:
    media = await session.get(MediaItem, media_id)
    if media is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Media not found")

    media.redownload_requested = False
    media.redownload_reason = None
    media.redownload_requested_at = None
    session.add(media)
    await commit_with_retry(session)

    settings = get_settings()
    tags_by_media_id = await _load_media_tags(session, [media.id or 0])
    return _build_media_read(
        media,
        api_prefix=settings.api_prefix,
        tags=tags_by_media_id.get(media.id or 0, []),
    )


@router.post("/redownload/retry", response_model=JobRead, status_code=status.HTTP_202_ACCEPTED)
async def retry_flagged_redownload(
    payload: RetryFlaggedRedownloadRequest,
    session: AsyncSession = Depends(get_session),
) -> JobRead:
    job = Job(
        type="redownload_retry",
        status=JobStatus.QUEUED,
        progress=0,
        total=0,
        payload_json=json.dumps(payload.model_dump(), default=str),
    )
    session.add(job)
    await commit_with_retry(session)
    await session.refresh(job)

    asyncio.create_task(
        run_redownload_retry_job(
            job_id=job.id,
            library_id=payload.library_id,
        )
    )

    return JobRead.model_validate(job)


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
        await commit_with_retry(session)
        await session.refresh(media)

    settings = get_settings()
    tags_by_media_id = await _load_media_tags(session, [media.id or 0])
    return _build_media_read(
        media,
        api_prefix=settings.api_prefix,
        tags=tags_by_media_id.get(media.id or 0, []),
    )


@router.get("/{media_id}/file")
async def get_media_file(
    media_id: int,
    request: Request,
    session: AsyncSession = Depends(get_session),
):
    try:
        media = await session.get(MediaItem, media_id)
        if media is None:
            raise HTTPException(status_code=404, detail="Media not found")

        source_path = media_physical_path(media)
        logger.debug("get_media_file request", extra={
            "media_id": media_id,
            "path": str(source_path),
        })
        if not source_path.exists():
            if not media.is_missing:
                media.is_missing = True
            if not media.redownload_requested:
                media.redownload_requested = True
                media.redownload_reason = "file missing"
                media.redownload_requested_at = datetime.utcnow()
            session.add(media)
            await commit_with_retry(session)
            logger.warning("Media file missing", extra={
                "media_id": media_id,
                "path": str(source_path),
            })
            raise HTTPException(status_code=404, detail="Media not available")
        elif media.is_missing:
            media.is_missing = False
            session.add(media)
            await commit_with_retry(session)

        settings = get_settings()
        await request_media_probe(
            media.id,
            priority=settings.probe_worker_priority_on_request,
            force=False,
        )

        mime_type, _ = mimetypes.guess_type(source_path.name)
        media_type = mime_type or "application/octet-stream"

        stat_result = source_path.stat()
        client_ip = request.client.host if request.client else None
        user_agent = request.headers.get("user-agent", "")
        file_size = stat_result.st_size
        last_modified_http = formatdate(stat_result.st_mtime, usegmt=True)
        etag = f'W/"{file_size}-{int(stat_result.st_mtime)}"'

        headers = {
            "Cache-Control": f"public, max-age={ONE_DAY_SECONDS}",
            "Accept-Ranges": "bytes",
            "ETag": etag,
            "Last-Modified": last_modified_http,
        }

        if request.headers.get("if-none-match") == etag:
            logger.info(
                "media 304 media_id=%s path=\"%s\" etag=%s client=%s ua=\"%s\"",
                media_id,
                source_path,
                etag,
                client_ip,
                user_agent,
            )
            return Response(status_code=status.HTTP_304_NOT_MODIFIED, headers=headers)

        range_header = request.headers.get("range")
        if range_header:
            if_range = request.headers.get("if-range")
            if if_range and if_range != etag and if_range != last_modified_http:
                range_header = None

        if range_header:
            try:
                range_value = range_header.strip().lower()
                if not range_value.startswith("bytes="):
                    raise ValueError("Unsupported range unit")
                start_str, end_str = range_value.replace("bytes=", "").split("-", 1)

                if not start_str and end_str:
                    # Suffix range: last N bytes.
                    length = int(end_str)
                    if length <= 0:
                        raise ValueError("Invalid suffix length")
                    start = max(file_size - length, 0)
                    end = file_size - 1
                else:
                    start = int(start_str) if start_str else 0
                    end = int(end_str) if end_str else file_size - 1

                if end < start:
                    raise ValueError("Invalid range span")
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
                "media 206 media_id=%s path=\"%s\" media_type=%s size=%s range=%s etag=%s if_range=%s if_none_match=%s client=%s ua=\"%s\"",
                media_id,
                source_path,
                media_type,
                file_size,
                f"{start}-{end}",
                etag,
                request.headers.get("if-range"),
                request.headers.get("if-none-match"),
                client_ip,
                user_agent,
            )

            return StreamingResponse(
                iter_file(),
                status_code=status.HTTP_206_PARTIAL_CONTENT,
                media_type=media_type,
                headers=headers,
            )

        logger.info(
            "media 200 media_id=%s path=\"%s\" media_type=%s size=%s etag=%s client=%s ua=\"%s\"",
            media_id,
            source_path,
            media_type,
            file_size,
            etag,
            client_ip,
            user_agent,
        )

        return FileResponse(
            source_path,
            media_type=media_type,
            filename=media.filename,
            content_disposition_type="inline",
            headers=headers,
        )
    finally:
        await session.close()
