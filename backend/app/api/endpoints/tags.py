"""Tag management endpoints."""

from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from sqlalchemy import delete, func
from sqlmodel import Field, SQLModel, select
from sqlmodel.ext.asyncio.session import AsyncSession

from app.db.session import commit_with_retry, get_session
from app.models import MediaTag, Tag

router = APIRouter(prefix="/tags", tags=["tags"])


class TagRead(SQLModel):
    id: int
    name: str
    color: str | None = None
    created_at: datetime
    usage_count: int = 0

    model_config = {"from_attributes": True}


class TagCreate(SQLModel):
    name: str = Field(min_length=1, max_length=128)
    color: str | None = Field(default=None, max_length=16)


class TagUpdate(SQLModel):
    name: str | None = Field(default=None, min_length=1, max_length=128)
    color: str | None = Field(default=None, max_length=16)


def _normalise_tag_name(name: str) -> str:
    value = name.strip()
    if not value:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="Tag name cannot be empty")
    return value


async def _find_tag_by_name(session: AsyncSession, name: str) -> Tag | None:
    statement = select(Tag).where(func.lower(Tag.name) == name.lower())
    result = await session.exec(statement)
    return result.one_or_none()


@router.get("/", response_model=list[TagRead])
async def list_tags(
    session: AsyncSession = Depends(get_session),
    search: str | None = Query(default=None, min_length=1, description="Filter tags by name"),
) -> list[TagRead]:
    usage_count = func.count(MediaTag.media_id).label("usage_count")
    statement = (
        select(Tag, usage_count)
        .select_from(Tag)
        .outerjoin(MediaTag, MediaTag.tag_id == Tag.id)
        .group_by(Tag.id)
        .order_by(usage_count.desc(), func.lower(Tag.name).asc())
    )
    if search:
        term = f"%{search.lower()}%"
        statement = statement.where(func.lower(Tag.name).like(term))

    result = await session.exec(statement)
    rows = result.all()
    return [
        TagRead.model_validate(tag, update={"usage_count": int(count or 0)})
        for tag, count in rows
    ]


@router.post("/", response_model=TagRead, status_code=status.HTTP_201_CREATED)
async def create_tag(
    payload: TagCreate,
    session: AsyncSession = Depends(get_session),
) -> TagRead:
    name = _normalise_tag_name(payload.name)
    existing = await _find_tag_by_name(session, name)
    if existing is not None:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Tag already exists")

    tag = Tag(name=name, color=payload.color.strip() if payload.color else None)
    session.add(tag)
    await commit_with_retry(session)
    await session.refresh(tag)
    return TagRead.model_validate(tag, update={"usage_count": 0})


@router.patch("/{tag_id}", response_model=TagRead)
async def update_tag(
    tag_id: int,
    payload: TagUpdate,
    session: AsyncSession = Depends(get_session),
) -> TagRead:
    tag = await session.get(Tag, tag_id)
    if tag is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Tag not found")

    if payload.name is not None:
        name = _normalise_tag_name(payload.name)
        existing = await _find_tag_by_name(session, name)
        if existing is not None and existing.id != tag.id:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Tag already exists")
        tag.name = name

    if payload.color is not None:
        tag.color = payload.color.strip() or None

    session.add(tag)
    await commit_with_retry(session)

    usage_result = await session.exec(
        select(func.count()).select_from(MediaTag).where(MediaTag.tag_id == tag.id)
    )
    usage_count = int(usage_result.one() or 0)
    return TagRead.model_validate(tag, update={"usage_count": usage_count})


@router.delete(
    "/{tag_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    response_class=Response,
)
async def delete_tag(
    tag_id: int,
    session: AsyncSession = Depends(get_session),
) -> Response:
    tag = await session.get(Tag, tag_id)
    if tag is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Tag not found")

    await session.exec(delete(MediaTag).where(MediaTag.tag_id == tag_id))
    await session.delete(tag)
    await commit_with_retry(session)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
