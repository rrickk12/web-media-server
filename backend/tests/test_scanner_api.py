"""Tests for the library scanning endpoint."""

from __future__ import annotations

import asyncio
import logging
import os
import time
from pathlib import Path
from typing import Generator

import pytest
from fastapi.testclient import TestClient
from sqlmodel import select

REPO_ROOT = Path(__file__).resolve().parents[2]
TEST_DB_PATH = REPO_ROOT / ".var" / "test_backend.db"
TEST_DB_PATH.parent.mkdir(parents=True, exist_ok=True)

logging.getLogger("sqlalchemy.engine").setLevel(logging.WARNING)

from app.core.config import get_settings
from app.db.session import get_engine, get_session_factory

get_settings.cache_clear()
get_engine.cache_clear()
get_session_factory.cache_clear()

from app.main import create_app
from app.models import Library, LibraryPath, MediaItem
from app.services.scanner import ScanPath, scan_library


def cleanup_db() -> None:
    if TEST_DB_PATH.exists():
        for _ in range(5):
            try:
                TEST_DB_PATH.unlink()
                break
            except PermissionError:
                time.sleep(0.1)
        else:
            TEST_DB_PATH.unlink(missing_ok=True)


@pytest.fixture(name="client")
def client_fixture() -> Generator[TestClient, None, None]:
    previous_env = {
        "WMS_DATABASE_URL": os.environ.get("WMS_DATABASE_URL"),
        "WMS_DEBUG": os.environ.get("WMS_DEBUG"),
        "WMS_PROBE_WORKER_ENABLED": os.environ.get("WMS_PROBE_WORKER_ENABLED"),
        "WMS_PREVIEW_WORKER_ENABLED": os.environ.get("WMS_PREVIEW_WORKER_ENABLED"),
        "WMS_STORAGE_SEGMENTATION_ENABLED": os.environ.get("WMS_STORAGE_SEGMENTATION_ENABLED"),
        "WMS_STORAGE_SEGMENT_THRESHOLD": os.environ.get("WMS_STORAGE_SEGMENT_THRESHOLD"),
        "WMS_STORAGE_SEGMENT_SIZE": os.environ.get("WMS_STORAGE_SEGMENT_SIZE"),
    }
    os.environ["WMS_DATABASE_URL"] = f"sqlite+aiosqlite:///{TEST_DB_PATH.as_posix()}"
    os.environ["WMS_DEBUG"] = "true"
    os.environ["WMS_PROBE_WORKER_ENABLED"] = "false"
    os.environ["WMS_PREVIEW_WORKER_ENABLED"] = "false"
    os.environ["WMS_STORAGE_SEGMENTATION_ENABLED"] = "true"
    os.environ["WMS_STORAGE_SEGMENT_THRESHOLD"] = "2"
    os.environ["WMS_STORAGE_SEGMENT_SIZE"] = "2"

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
    for key, value in previous_env.items():
        if value is None:
            os.environ.pop(key, None)
        else:
            os.environ[key] = value
    cleanup_db()


def test_scan_creates_media_items(client: TestClient, tmp_path: Path) -> None:
    root_dir = tmp_path / "library"
    root_dir.mkdir()
    (root_dir / "photo.JPG").write_bytes(b"fake image")
    (root_dir / "clip.mp4").write_bytes(b"fake video")
    (root_dir / "ignore.txt").write_text("noop")

    payload = {
        "name": "Temp Library",
        "root_path": str(root_dir),
        "paths": [{"path": str(root_dir), "recursive": True}],
        "include_patterns": "*.jpg;*.mp4",
        "recursive": True,
    }
    create_response = client.post("/api/libraries/", json=payload)
    assert create_response.status_code == 201
    library = create_response.json()

    scan_response = client.post(
        f"/api/libraries/{library['id']}/scan",
        json={
            "paths": [{"path": str(root_dir), "recursive": True}],
            "tags": ["liked"],
            "preference": "liked",
            "persist_paths": False,
        },
    )
    assert scan_response.status_code == 202
    job = scan_response.json()

    job_id = job["id"]
    job_data = None
    for _ in range(100):
        job_response = client.get(f"/api/jobs/{job_id}")
        assert job_response.status_code == 200
        job_data = job_response.json()
        if job_data["status"] in {"completed", "failed"}:
            break
        time.sleep(0.1)

    assert job_data is not None
    assert job_data["status"] == "completed", job_data
    summary = job_data.get("result", {}).get("summary", {})
    assert summary.get("created") == 2
    assert summary.get("discovered") == 2
    assert summary.get("tagged") == 2

    media_response = client.get("/api/media/?preference=liked")
    assert media_response.status_code == 200
    media_items = media_response.json()["items"]
    assert len(media_items) == 2
    assert {item["filename"] for item in media_items} == {"photo.JPG", "clip.mp4"}
    assert all(item["preference"] == "liked" for item in media_items)


def _wait_for_job(client: TestClient, job_id: int) -> dict:
    job_data = None
    for _ in range(100):
        job_response = client.get(f"/api/jobs/{job_id}")
        assert job_response.status_code == 200
        job_data = job_response.json()
        if job_data["status"] in {"completed", "failed"}:
            break
        time.sleep(0.1)
    assert job_data is not None
    return job_data


async def _load_media_items(library_id: int) -> list[MediaItem]:
    async with get_session_factory()() as session:
        result = await session.exec(
            select(MediaItem)
            .where(MediaItem.library_id == library_id)
            .order_by(MediaItem.filename)
        )
        return result.all()


async def _create_library_and_scan(root_dir: Path) -> int:
    async with get_session_factory()() as session:
        library = Library(
            name="Segmented",
            root_path=str(root_dir),
            include_patterns="*.jpg",
            recursive=True,
        )
        session.add(library)
        await session.commit()
        await session.refresh(library)
        session.add(LibraryPath(library_id=library.id, path=str(root_dir), recursive=True))
        await session.commit()
        await scan_library(
            session,
            library=library,
            source_paths=[ScanPath(path=root_dir, recursive=True)],
            mark_missing=True,
            defer_probe=True,
        )
        return library.id


async def _rescan_library(library_id: int, root_dir: Path) -> None:
    async with get_session_factory()() as session:
        library = await session.get(Library, library_id)
        assert library is not None
        await scan_library(
            session,
            library=library,
            source_paths=[ScanPath(path=root_dir, recursive=True)],
            mark_missing=True,
            defer_probe=True,
        )


def test_scan_segments_large_folder_and_rescan_places_new_files(
    client: TestClient,
    tmp_path: Path,
) -> None:
    root_dir = tmp_path / "library"
    album_dir = root_dir / "album"
    album_dir.mkdir(parents=True)
    for name in ("a.jpg", "b.jpg", "c.jpg"):
        (album_dir / name).write_bytes(f"fake {name}".encode())

    library_id = asyncio.run(_create_library_and_scan(root_dir))

    items = asyncio.run(_load_media_items(library_id))
    assert len(items) == 3
    assert {item.relative_dir for item in items} == {"album"}
    assert all(item.storage_segment for item in items)
    assert all(item.physical_path and ".wms_segments" in item.physical_path for item in items)
    assert all(Path(item.path).parent == album_dir for item in items)
    assert not any((album_dir / name).exists() for name in ("a.jpg", "b.jpg", "c.jpg"))
    assert all(Path(item.physical_path or "").exists() for item in items)

    facets_response = client.get("/api/media/facets", params={"library_id": library_id})
    assert facets_response.status_code == 200
    assert facets_response.json()["folders"] == [{"value": "album", "count": 3}]

    new_file = album_dir / "d.jpg"
    new_file.write_bytes(b"fake d")
    asyncio.run(_rescan_library(library_id, root_dir))

    rescanned_items = asyncio.run(_load_media_items(library_id))
    assert len(rescanned_items) == 4
    added = next(item for item in rescanned_items if item.filename == "d.jpg")
    assert added.path == str(new_file)
    assert added.physical_path is not None
    assert ".wms_segments" in added.physical_path
    assert not new_file.exists()
    assert Path(added.physical_path).exists()
