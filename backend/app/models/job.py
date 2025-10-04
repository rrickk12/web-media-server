"""Job model definitions for background tasks."""

from __future__ import annotations

from datetime import datetime
from enum import Enum
from typing import Optional

from sqlmodel import Field, SQLModel


class JobStatus(str, Enum):
    QUEUED = "queued"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"


class Job(SQLModel, table=True):
    """Represents a background job (e.g., library scan)."""

    __tablename__ = "jobs"

    id: Optional[int] = Field(default=None, primary_key=True)
    type: str = Field(index=True, max_length=64)
    status: JobStatus = Field(default=JobStatus.QUEUED, index=True)
    progress: int = Field(default=0)
    total: int = Field(default=0)
    payload_json: str | None = Field(default=None)
    result_json: str | None = Field(default=None)
    error: str | None = Field(default=None)
    created_at: datetime = Field(default_factory=datetime.utcnow, nullable=False)
    started_at: datetime | None = Field(default=None)
    finished_at: datetime | None = Field(default=None)
