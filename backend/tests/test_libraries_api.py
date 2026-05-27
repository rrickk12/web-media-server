"""Integration tests for library endpoints."""

from __future__ import annotations

import asyncio
import os
from datetime import datetime, timedelta
from pathlib import Path
from typing import Generator

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlmodel import SQLModel, select
from sqlmodel.ext.asyncio.session import AsyncSession

REPO_ROOT = Path(__file__).resolve().parents[2]
TEST_DB_PATH = REPO_ROOT / ".var" / "test_backend.db"
TEST_DB_PATH.parent.mkdir(parents=True, exist_ok=True)

os.environ["WMS_DATABASE_URL"] = f"sqlite+aiosqlite:///{TEST_DB_PATH.as_posix()}"
os.environ["WMS_DEBUG"] = "true"

from app.core.config import get_settings
from app.db.session import get_engine, get_session_factory

get_settings.cache_clear()
get_engine.cache_clear()
get_session_factory.cache_clear()

from app.main import create_app
from app.models import (
    Library,
    LibraryPath,
    MediaClassification,
    MediaItem,
    MediaKind,
    MediaPreference,
)
from app.services.library_ops import migrate_library_to_root


def cleanup_db() -> None:
    if TEST_DB_PATH.exists():
        TEST_DB_PATH.unlink()


@pytest.fixture(name="client")
def client_fixture() -> Generator[TestClient, None, None]:
    cleanup_db()
    get_settings.cache_clear()
    get_engine.cache_clear()
    get_session_factory.cache_clear()

    with TestClient(create_app()) as client:
        yield client

    engine = get_engine()
    asyncio.run(engine.dispose())
    get_session_factory.cache_clear()
    get_engine.cache_clear()
    cleanup_db()


def test_create_and_list_libraries(client: TestClient) -> None:
    payload = {
        "name": "Sample Library",
        "root_path": "D:/Media/Main",
        "paths": [
            {"path": "D:/Media/Main", "recursive": True},
            {"path": "E:/Extra", "recursive": False},
        ],
        "include_patterns": "*.jpg;*.png",
        "exclude_patterns": "*.tmp",
        "recursive": True,
    }

    response = client.post("/api/libraries/", json=payload)
    assert response.status_code == 201
    created = response.json()
    assert created["name"] == payload["name"]
    assert created["root_path"] == payload["root_path"]
    assert len(created["paths"]) == 2
    assert {p["path"] for p in created["paths"]} == {"D:/Media/Main", "E:/Extra"}

    list_response = client.get("/api/libraries/")
    assert list_response.status_code == 200
    libraries = list_response.json()
    assert len(libraries) == 1
    assert libraries[0]["id"] == created["id"]
    assert len(libraries[0]["paths"]) == 2


def test_media_listing_initially_empty(client: TestClient) -> None:
    response = client.get("/api/media/")
    assert response.status_code == 200
    assert response.json()["items"] == []


def test_migrate_library_updates_item_paths_and_preserves_metadata(tmp_path: Path) -> None:
    asyncio.run(_run_migrate_library_updates_item_paths_and_preserves_metadata(tmp_path))


async def _run_migrate_library_updates_item_paths_and_preserves_metadata(tmp_path: Path) -> None:
    db_path = tmp_path / "migration.db"
    engine = create_async_engine(f"sqlite+aiosqlite:///{db_path.as_posix()}", future=True)
    async_session = async_sessionmaker(bind=engine, expire_on_commit=False, class_=AsyncSession)

    async with engine.begin() as conn:
        await conn.run_sync(SQLModel.metadata.create_all)

    source_root = tmp_path / "source"
    destination_root = tmp_path / "destination"
    album_dir = source_root / "albums"
    album_dir.mkdir(parents=True)
    media_path = album_dir / "photo.jpg"
    media_path.write_bytes(b"fake photo")
    created_at = datetime.utcnow() - timedelta(days=3)

    async with async_session() as session:
        library = Library(name="Migrating", root_path=str(source_root), recursive=True)
        session.add(library)
        await session.commit()
        await session.refresh(library)
        session.add(LibraryPath(library_id=library.id, path=str(source_root), recursive=True))
        media = MediaItem(
            library_id=library.id,
            path=str(media_path),
            filename="photo.jpg",
            extension=".jpg",
            kind=MediaKind.IMAGE,
            preference=MediaPreference.LIKED,
            classification=MediaClassification.SENSITIVE,
            size_bytes=media_path.stat().st_size,
            relative_dir="albums",
            created_at=created_at,
            modified_at=datetime.fromtimestamp(media_path.stat().st_mtime),
            shuffle_key=42,
        )
        session.add(media)
        await session.commit()
        media_id = media.id

        summary = await migrate_library_to_root(
            session,
            library=library,
            destination_root=destination_root,
            conflict="rename",
            update_library_paths=True,
            merge_destination=False,
            preference=MediaPreference.NEUTRAL,
        )

        assert summary.moved == 1
        assert summary.failed == 0

        migrated = await session.get(MediaItem, media_id)
        assert migrated is not None
        expected_path = destination_root / "albums" / "photo.jpg"
        assert migrated.path == str(expected_path)
        assert migrated.relative_dir == "albums"
        assert migrated.preference == MediaPreference.LIKED
        assert migrated.classification == MediaClassification.SENSITIVE
        assert migrated.created_at == created_at
        assert migrated.shuffle_key == 42
        assert expected_path.exists()
        assert not media_path.exists()

        await session.refresh(library)
        assert library.root_path == str(destination_root)
        paths_result = await session.exec(
            select(LibraryPath).where(LibraryPath.library_id == library.id)
        )
        assert [path.path for path in paths_result.all()] == [str(destination_root)]

    await engine.dispose()


def test_partial_migration_adds_destination_path_without_dropping_old_paths(
    tmp_path: Path,
) -> None:
    asyncio.run(_run_partial_migration_adds_destination_path_without_dropping_old_paths(tmp_path))


async def _run_partial_migration_adds_destination_path_without_dropping_old_paths(
    tmp_path: Path,
) -> None:
    db_path = tmp_path / "partial_migration.db"
    engine = create_async_engine(f"sqlite+aiosqlite:///{db_path.as_posix()}", future=True)
    async_session = async_sessionmaker(bind=engine, expire_on_commit=False, class_=AsyncSession)

    async with engine.begin() as conn:
        await conn.run_sync(SQLModel.metadata.create_all)

    source_root = tmp_path / "source"
    destination_root = tmp_path / "destination"
    source_root.mkdir()
    destination_root.mkdir()
    source_file = source_root / "photo.jpg"
    source_file.write_bytes(b"source")
    (destination_root / "photo.jpg").write_bytes(b"destination")

    async with async_session() as session:
        library = Library(name="Partial", root_path=str(source_root), recursive=True)
        session.add(library)
        await session.commit()
        await session.refresh(library)
        session.add(LibraryPath(library_id=library.id, path=str(source_root), recursive=True))
        media = MediaItem(
            library_id=library.id,
            path=str(source_file),
            filename="photo.jpg",
            extension=".jpg",
            kind=MediaKind.IMAGE,
            preference=MediaPreference.FAVORITE,
            classification=MediaClassification.GENERAL,
            size_bytes=source_file.stat().st_size,
            relative_dir=".",
            modified_at=datetime.fromtimestamp(source_file.stat().st_mtime),
        )
        session.add(media)
        await session.commit()
        media_id = media.id

        summary = await migrate_library_to_root(
            session,
            library=library,
            destination_root=destination_root,
            conflict="skip",
            update_library_paths=True,
            merge_destination=False,
            preference=MediaPreference.NEUTRAL,
        )

        assert summary.skipped == 1
        skipped = await session.get(MediaItem, media_id)
        assert skipped is not None
        assert skipped.path == str(source_file)
        assert skipped.preference == MediaPreference.FAVORITE
        assert skipped.classification == MediaClassification.GENERAL

        paths_result = await session.exec(
            select(LibraryPath).where(LibraryPath.library_id == library.id)
        )
        assert {path.path for path in paths_result.all()} == {
            str(source_root),
            str(destination_root),
        }

    await engine.dispose()
