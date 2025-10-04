"""Integration tests for library endpoints."""

from __future__ import annotations

import asyncio
import os
from pathlib import Path
from typing import Generator

import pytest
from fastapi.testclient import TestClient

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
    assert response.json() == []
