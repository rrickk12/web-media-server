"""Library-related model definitions."""

from __future__ import annotations

from datetime import datetime

from sqlmodel import Field, SQLModel


class Library(SQLModel, table=True):
    """Media library root configuration."""

    __tablename__ = "libraries"

    id: int | None = Field(default=None, primary_key=True)
    name: str = Field(index=True, min_length=1, max_length=255)
    root_path: str | None = Field(default=None, unique=True, max_length=1024)
    include_patterns: str | None = Field(
        default=None,
        description="Glob patterns separated by semicolon",
        max_length=1024,
    )
    exclude_patterns: str | None = Field(
        default=None,
        description="Glob patterns separated by semicolon",
        max_length=1024,
    )
    recursive: bool = Field(default=True)
    created_at: datetime = Field(default_factory=datetime.utcnow, nullable=False)
    updated_at: datetime = Field(default_factory=datetime.utcnow, nullable=False)


class LibraryPath(SQLModel, table=True):
    """Represents a folder tracked within a media library."""

    __tablename__ = "library_paths"

    id: int | None = Field(default=None, primary_key=True)
    library_id: int = Field(foreign_key="libraries.id", nullable=False, index=True)
    path: str = Field(max_length=1024)
    recursive: bool = Field(default=True)
