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


def cleanup_db() -> None:
    if TEST_DB_PATH.exists():
        TEST_DB_PATH.unlink()


@pytest.fixture(name="client")
def client_fixture() -> Generator[TestClient, None, None]:
    previous_env = {
        "WMS_DATABASE_URL": os.environ.get("WMS_DATABASE_URL"),
        "WMS_DEBUG": os.environ.get("WMS_DEBUG"),
        "WMS_PROBE_WORKER_ENABLED": os.environ.get("WMS_PROBE_WORKER_ENABLED"),
        "WMS_PREVIEW_WORKER_ENABLED": os.environ.get("WMS_PREVIEW_WORKER_ENABLED"),
    }
    os.environ["WMS_DATABASE_URL"] = f"sqlite+aiosqlite:///{TEST_DB_PATH.as_posix()}"
    os.environ["WMS_DEBUG"] = "true"
    os.environ["WMS_PROBE_WORKER_ENABLED"] = "false"
    os.environ["WMS_PREVIEW_WORKER_ENABLED"] = "false"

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
