"""Media item model definitions."""

from __future__ import annotations

from datetime import datetime
from enum import Enum
from typing import Optional

import sqlalchemy as sa
from sqlmodel import Field, SQLModel


class MediaKind(str, Enum):
    IMAGE = "image"
    GIF = "gif"
    VIDEO = "video"
    AUDIO = "audio"


class MediaPreference(str, Enum):
    NEUTRAL = "neutral"
    LIKED = "liked"
    FAVORITE = "favorite"
    DISLIKED = "disliked"


class MediaClassification(str, Enum):
    """High-level classification applied to media items."""

    UNCLASSIFIED = "unclassified"
    GENERAL = "general"
    PERSONAL = "personal"
    SENSITIVE = "sensitive"
    ARCHIVE = "archive"


class MediaProbeStatus(str, Enum):
    PENDING = "pending"
    IN_PROGRESS = "in_progress"
    DONE = "done"
    FAILED = "failed"


class MediaPreviewStatus(str, Enum):
    PENDING = "pending"
    IN_PROGRESS = "in_progress"
    DONE = "done"
    FAILED = "failed"


class MediaItem(SQLModel, table=True):
    """Represents a single media asset stored in a library."""

    __tablename__ = "media_items"
    __table_args__ = (
        sa.Index(
            "ix_media_items_library_created_at_id",
            "library_id",
            sa.text("created_at DESC"),
            sa.text("id DESC"),
        ),
    )

    id: Optional[int] = Field(default=None, primary_key=True)
    library_id: int = Field(foreign_key="libraries.id", nullable=False, index=True)
    path: str = Field(index=True, max_length=2048)
    physical_path: Optional[str] = Field(default=None, max_length=2048, index=True)
    filename: str = Field(max_length=512)
    extension: str = Field(min_length=1, max_length=16)
    kind: MediaKind = Field(index=True)
    preference: MediaPreference = Field(default=MediaPreference.NEUTRAL, index=True)
    classification: MediaClassification = Field(default=MediaClassification.UNCLASSIFIED, index=True)
    size_bytes: Optional[int] = Field(default=None, sa_column=sa.Column(sa.BigInteger()))
    duration_ms: Optional[int] = Field(default=None, sa_column=sa.Column(sa.BigInteger()))
    width: Optional[int] = Field(default=None)
    height: Optional[int] = Field(default=None)
    codec: Optional[str] = Field(default=None, max_length=128)
    bitrate: Optional[int] = Field(default=None, sa_column=sa.Column(sa.BigInteger()))
    fps: Optional[float] = Field(default=None)
    sha1: Optional[str] = Field(default=None, max_length=40, index=True)
    phash: Optional[str] = Field(default=None, max_length=64, index=True)
    relative_dir: Optional[str] = Field(default=None, max_length=1024, index=True)
    storage_segment: Optional[str] = Field(default=None, max_length=1024, index=True)
    shuffle_key: int = Field(
        default=0,
        sa_column=sa.Column(
            sa.BigInteger(),
            nullable=False,
            server_default="0",
            index=True,
        ),
    )
    captured_at: Optional[datetime] = Field(default=None)
    modified_at: datetime = Field(default_factory=datetime.utcnow, nullable=False)
    created_at: datetime = Field(default_factory=datetime.utcnow, nullable=False, index=True)
    is_missing: bool = Field(default=False, index=True)
    probe_status: MediaProbeStatus = Field(
        default=MediaProbeStatus.DONE,
        sa_column=sa.Column(
            sa.Enum(
                MediaProbeStatus,
                values_callable=lambda enum: [item.value for item in enum],
                native_enum=False,
                name="mediaprobestatus",
            ),
            nullable=False,
            index=True,
        ),
    )
    probe_priority: int = Field(default=0, index=True)
    probe_requested_at: Optional[datetime] = Field(default=None, index=True)
    probe_started_at: Optional[datetime] = Field(default=None)
    probe_error: Optional[str] = Field(default=None, max_length=512)
    preview_status: MediaPreviewStatus = Field(
        default=MediaPreviewStatus.DONE,
        sa_column=sa.Column(
            sa.Enum(
                MediaPreviewStatus,
                values_callable=lambda enum: [item.value for item in enum],
                native_enum=False,
                name="mediapreviewstatus",
            ),
            nullable=False,
            index=True,
        ),
    )
    preview_priority: int = Field(default=0, index=True)
    preview_requested_at: Optional[datetime] = Field(default=None, index=True)
    preview_started_at: Optional[datetime] = Field(default=None)
    preview_error: Optional[str] = Field(default=None, max_length=512)
    redownload_requested: bool = Field(default=False, index=True)
    redownload_reason: Optional[str] = Field(default=None, max_length=512)
    redownload_requested_at: Optional[datetime] = Field(default=None, index=True)
