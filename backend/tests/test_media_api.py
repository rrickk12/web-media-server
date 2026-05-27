"""Tests for media listing and facets endpoints."""

from __future__ import annotations

import os
import asyncio
import time
from pathlib import Path
from typing import Generator
from uuid import uuid4
import shutil

import pytest
from fastapi.testclient import TestClient
from sqlmodel import SQLModel, select

REPO_ROOT = Path(__file__).resolve().parents[2]
TEST_DB_DIR = REPO_ROOT / ".var" / "pytest_dbs"
TEST_DB_DIR.mkdir(parents=True, exist_ok=True)
TEST_MEDIA_ROOT = TEST_DB_DIR / "media_sources"
TEST_MEDIA_ROOT.mkdir(parents=True, exist_ok=True)
os.environ.setdefault("WMS_DEBUG", "true")

CURRENT_DB_PATH: Path | None = None

from app.core.config import get_settings
from app.db.session import get_engine, get_session_factory
from app.models import MediaPreference

get_settings.cache_clear()
get_engine.cache_clear()
get_session_factory.cache_clear()

from app.main import create_app
from app.models import (
    Library,
    MediaClassification,
    MediaItem,
    MediaKind,
    MediaPreference,
    MediaTag,
    Tag,
)


def cleanup_db(db_path: Path) -> None:
    if db_path.exists():
        for attempt in range(5):
            try:
                db_path.unlink()
                break
            except PermissionError:
                time.sleep(0.1)
        else:
            db_path.unlink(missing_ok=True)


@pytest.fixture(name="client")
def client_fixture() -> Generator[TestClient, None, None]:
    global CURRENT_DB_PATH
    db_path = TEST_DB_DIR / f"test_{uuid4().hex}.db"
    CURRENT_DB_PATH = db_path

    previous_probe = os.environ.get("WMS_PROBE_WORKER_ENABLED")
    previous_preview = os.environ.get("WMS_PREVIEW_WORKER_ENABLED")
    os.environ["WMS_DATABASE_URL"] = f"sqlite+aiosqlite:///{db_path.as_posix()}"
    os.environ["WMS_PROBE_WORKER_ENABLED"] = "false"
    os.environ["WMS_PREVIEW_WORKER_ENABLED"] = "false"
    get_settings.cache_clear()
    get_engine.cache_clear()
    get_session_factory.cache_clear()

    app = create_app()
    with TestClient(app) as client:
        yield client

    engine = get_engine()
    asyncio.run(engine.dispose())
    get_engine.cache_clear()
    get_session_factory.cache_clear()
    if previous_probe is None:
        os.environ.pop("WMS_PROBE_WORKER_ENABLED", None)
    else:
        os.environ["WMS_PROBE_WORKER_ENABLED"] = previous_probe
    if previous_preview is None:
        os.environ.pop("WMS_PREVIEW_WORKER_ENABLED", None)
    else:
        os.environ["WMS_PREVIEW_WORKER_ENABLED"] = previous_preview
    cleanup_db(db_path)
    CURRENT_DB_PATH = None


async def seed_media_async() -> Library:
    photos_dir = TEST_MEDIA_ROOT / "photos"
    videos_dir = TEST_MEDIA_ROOT / "videos"
    photos_dir.mkdir(parents=True, exist_ok=True)
    videos_dir.mkdir(parents=True, exist_ok=True)

    photo_path = photos_dir / "photo.jpg"
    video_path = videos_dir / "video.mp4"
    photo_path.write_bytes(b"fake-jpeg")
    video_path.write_bytes(b"fake-mp4")

    async with get_session_factory()() as session:
        library = Library(
            name="Gallery",
            root_path=None,
            include_patterns=None,
            exclude_patterns=None,
            recursive=True,
        )
        session.add(library)
        await session.commit()
        await session.refresh(library)

        photo = MediaItem(
            library_id=library.id,
            path=str(photo_path),
            filename="photo.jpg",
            extension=".jpg",
            kind=MediaKind.IMAGE,
            preference=MediaPreference.FAVORITE,
            classification=MediaClassification.GENERAL,
            size_bytes=1_024,
            sha1="a" * 40,
            relative_dir="photos",
            shuffle_key=12345,
        )

        video = MediaItem(
            library_id=library.id,
            path=str(video_path),
            filename="video.mp4",
            extension=".mp4",
            kind=MediaKind.VIDEO,
            preference=MediaPreference.NEUTRAL,
            classification=MediaClassification.SENSITIVE,
            size_bytes=2_048,
            sha1="b" * 40,
            relative_dir="videos",
            shuffle_key=67890,
        )

        session.add_all([photo, video])
        await session.commit()
        await session.refresh(photo)
        await session.refresh(video)

        featured_tag = Tag(name="featured")
        session.add(featured_tag)
        await session.commit()
        await session.refresh(featured_tag)

        session.add(MediaTag(media_id=photo.id, tag_id=featured_tag.id))
        await session.commit()

    return library


async def get_shuffle_keys(library_id: int) -> list[int]:
    async with get_session_factory()() as session:
        stmt = (
            select(MediaItem.shuffle_key)
            .where(MediaItem.library_id == library_id)
            .order_by(MediaItem.id)
        )
        result = await session.exec(stmt)
        return [int(value) for value in result.all()]


async def seed_disliked_media_async(root: Path) -> tuple[Library, Path, Path]:
    albums_dir = root / "albums"
    albums_dir.mkdir(parents=True, exist_ok=True)

    disliked_path = albums_dir / "bad.jpg"
    keep_path = albums_dir / "good.jpg"
    disliked_path.write_bytes(b"fake-disliked")
    keep_path.write_bytes(b"fake-keep")

    async with get_session_factory()() as session:
        library = Library(
            name="Trashable",
            root_path=str(root),
            include_patterns=None,
            exclude_patterns=None,
            recursive=True,
        )
        session.add(library)
        await session.commit()
        await session.refresh(library)

        disliked_item = MediaItem(
            library_id=library.id,
            path=str(disliked_path),
            filename=disliked_path.name,
            extension=disliked_path.suffix,
            kind=MediaKind.IMAGE,
            preference=MediaPreference.DISLIKED,
            classification=MediaClassification.GENERAL,
            size_bytes=disliked_path.stat().st_size,
            sha1="e" * 40,
            relative_dir="albums",
            shuffle_key=22222,
        )

        keep_item = MediaItem(
            library_id=library.id,
            path=str(keep_path),
            filename=keep_path.name,
            extension=keep_path.suffix,
            kind=MediaKind.IMAGE,
            preference=MediaPreference.NEUTRAL,
            classification=MediaClassification.GENERAL,
            size_bytes=keep_path.stat().st_size,
            sha1="f" * 40,
            relative_dir="albums",
            shuffle_key=33333,
        )

        session.add_all([disliked_item, keep_item])
        await session.commit()

    return library, disliked_path, keep_path


    async with get_session_factory()() as session:
        library = Library(
            name="Gallery",
            root_path=None,
            include_patterns=None,
            exclude_patterns=None,
            recursive=True,
        )
        session.add(library)
        await session.commit()
        await session.refresh(library)

        photo = MediaItem(
            library_id=library.id,
            path=str(photo_path),
            filename="photo.jpg",
            extension=".jpg",
            kind=MediaKind.IMAGE,
            preference=MediaPreference.LIKED,
            classification=MediaClassification.GENERAL,
            size_bytes=1_024,
            sha1="a" * 40,
            relative_dir="photos",
            shuffle_key=12345,
        )

        video = MediaItem(
            library_id=library.id,
            path=str(video_path),
            filename="video.mp4",
            extension=".mp4",
            kind=MediaKind.VIDEO,
            preference=MediaPreference.NEUTRAL,
            classification=MediaClassification.SENSITIVE,
            size_bytes=2_048,
            sha1="b" * 40,
            relative_dir="videos",
            shuffle_key=67890,
        )

        session.add_all([photo, video])
        await session.commit()
        await session.refresh(photo)
        await session.refresh(video)

        tag = Tag(name="featured")
        session.add(tag)
        await session.commit()
        await session.refresh(tag)

        session.add(MediaTag(media_id=photo.id, tag_id=tag.id))
        await session.commit()

        return library


def test_list_media_pagination(client: TestClient) -> None:
    library = asyncio.run(seed_media_async())

    api_prefix = get_settings().api_prefix.rstrip("/")
    response = client.get(
        f"{api_prefix}/media/",
        params={"library_id": library.id, "page": 1, "page_size": 1},
    )
    assert response.status_code == 200
    payload = response.json()

    assert payload["total"] == 2
    assert payload["page"] == 1
    assert payload["has_next"] is True
    assert len(payload["items"]) == 1
    first_item = payload["items"][0]
    assert first_item["filename"] in {"photo.jpg", "video.mp4"}

    file_response = client.get(f"{api_prefix}/media/{first_item['id']}/file")
    assert file_response.status_code == 200
    assert first_item["preview_url"]
    assert first_item["file_url"]


def test_list_media_supports_filters(client: TestClient) -> None:
    library = asyncio.run(seed_media_async())

    api_prefix = get_settings().api_prefix.rstrip("/")

    folders_response = client.get(
        f"{api_prefix}/media/",
        params=[("library_id", library.id), ("folders", "photos")],
    )
    assert folders_response.status_code == 200
    folders_payload = folders_response.json()
    assert len(folders_payload["items"]) == 1
    assert folders_payload["items"][0]["filename"] == "photo.jpg"

    classification_response = client.get(
        f"{api_prefix}/media/",
        params=[("library_id", library.id), ("classifications", "sensitive")],
    )
    assert classification_response.status_code == 200
    classification_payload = classification_response.json()
    assert len(classification_payload["items"]) == 1
    assert classification_payload["items"][0]["filename"] == "video.mp4"

    preference_response = client.get(
        f"{api_prefix}/media/",
        params=[("library_id", library.id), ("preferences", "favorite")],
    )
    assert preference_response.status_code == 200
    preference_payload = preference_response.json()
    assert len(preference_payload["items"]) == 1
    assert preference_payload["items"][0]["filename"] == "photo.jpg"

    tag_response = client.get(
        f"{api_prefix}/media/",
        params=[("library_id", library.id), ("tags", "featured")],
    )
    assert tag_response.status_code == 200
    tag_payload = tag_response.json()
    assert len(tag_payload["items"]) == 1
    assert tag_payload["items"][0]["filename"] == "photo.jpg"


def test_list_media_supports_sorting(client: TestClient) -> None:
    library = asyncio.run(seed_media_async())
    api_prefix = get_settings().api_prefix.rstrip("/")

    name_response = client.get(
        f"{api_prefix}/media/",
        params={"library_id": library.id, "sort_by": "filename", "sort_direction": "asc", "page_size": 10},
    )
    assert name_response.status_code == 200
    name_items = name_response.json()["items"]
    assert [item["filename"] for item in name_items] == ["photo.jpg", "video.mp4"]

    size_response = client.get(
        f"{api_prefix}/media/",
        params={"library_id": library.id, "sort_by": "size_bytes", "sort_direction": "desc", "page_size": 10},
    )
    assert size_response.status_code == 200
    size_items = size_response.json()["items"]
    assert [item["filename"] for item in size_items] == ["video.mp4", "photo.jpg"]


def test_list_media_shuffle_seed_persists(client: TestClient) -> None:
    library = asyncio.run(seed_media_async())

    api_prefix = get_settings().api_prefix.rstrip("/")

    initial = client.get(
        f"{api_prefix}/media/",
        params={"library_id": library.id, "shuffle": "true", "page_size": 2},
    )
    assert initial.status_code == 200
    initial_payload = initial.json()
    assert initial_payload["shuffle_seed"] is not None

    seed = initial_payload["shuffle_seed"]
    repeat = client.get(
        f"{api_prefix}/media/",
        params={
            "library_id": library.id,
            "shuffle": "true",
            "shuffle_seed": seed,
            "page_size": 2,
        },
    )
    assert repeat.status_code == 200
    repeat_payload = repeat.json()
    assert repeat_payload["shuffle_seed"] == seed
    assert [item["id"] for item in repeat_payload["items"]] == [
        item["id"] for item in initial_payload["items"]
    ]


def test_reroll_shuffle_keys_for_library(client: TestClient) -> None:
    library = asyncio.run(seed_media_async())
    api_prefix = get_settings().api_prefix.rstrip("/")

    initial_keys = asyncio.run(get_shuffle_keys(library.id))
    response = client.post(
        f"{api_prefix}/media/shuffle/reroll",
        json={"library_id": library.id},
    )
    assert response.status_code == 200
    payload = response.json()
    assert payload["updated"] == len(initial_keys)

    updated_keys = asyncio.run(get_shuffle_keys(library.id))
    assert len(updated_keys) == len(initial_keys)
    # At least one key should change after a reroll.
    assert any(old != new for old, new in zip(initial_keys, updated_keys))
    assert all(key > 0 for key in updated_keys)


def test_reroll_shuffle_keys_respects_filters(client: TestClient) -> None:
    library = asyncio.run(seed_media_async())
    api_prefix = get_settings().api_prefix.rstrip("/")

    initial_keys = asyncio.run(get_shuffle_keys(library.id))
    response = client.post(
        f"{api_prefix}/media/shuffle/reroll",
        json={"library_id": library.id, "tags": ["featured"]},
    )
    assert response.status_code == 200
    payload = response.json()
    assert payload["updated"] == 1

    updated_keys = asyncio.run(get_shuffle_keys(library.id))
    assert sum(1 for old, new in zip(initial_keys, updated_keys) if old != new) == 1
    assert all(key > 0 for key in updated_keys)


def test_media_facets_summary(client: TestClient) -> None:
    library = asyncio.run(seed_media_async())

    api_prefix = get_settings().api_prefix.rstrip("/")
    response = client.get(f"{api_prefix}/media/facets", params={"library_id": library.id})
    assert response.status_code == 200

    facets = response.json()
    folder_values = {facet["value"] for facet in facets["folders"]}
    assert "photos" in folder_values
    assert "videos" in folder_values

    kinds = {facet["value"] for facet in facets["kinds"]}
    assert kinds == {"image", "video"}

    preferences = {facet["value"] for facet in facets["preferences"]}
    assert preferences == {"favorite", "neutral"}

    classifications = {facet["value"] for facet in facets["classifications"]}
    assert classifications == {"general", "sensitive"}

    tags = {facet["value"] for facet in facets["tags"]}
    assert "featured" in tags


def test_update_media_preference(client: TestClient) -> None:
    library = asyncio.run(seed_media_async())

    api_prefix = get_settings().api_prefix.rstrip("/")
    response = client.get(
        f"{api_prefix}/media/",
        params={"library_id": library.id, "page": 1, "page_size": 2},
    )
    assert response.status_code == 200
    payload = response.json()
    assert payload["items"]
    media_id = payload["items"][0]["id"]

    patch_response = client.patch(
        f"{api_prefix}/media/{media_id}",
        json={"preference": MediaPreference.LIKED.value},
    )
    assert patch_response.status_code == 200
    updated = patch_response.json()
    assert updated["preference"] == MediaPreference.LIKED.value

    # Fetch again to ensure persisted
    follow_up = client.get(f"{api_prefix}/media/{media_id}")
    assert follow_up.status_code == 200
    fetched = follow_up.json()
    assert fetched["preference"] == MediaPreference.LIKED.value


def test_toggle_media_tag_updates_item(client: TestClient) -> None:
    library = asyncio.run(seed_media_async())
    api_prefix = get_settings().api_prefix.rstrip("/")

    list_response = client.get(
        f"{api_prefix}/media/",
        params={"library_id": library.id, "page_size": 10},
    )
    assert list_response.status_code == 200
    items = {item["filename"]: item for item in list_response.json()["items"]}
    photo = items["photo.jpg"]

    remove_response = client.post(
        f"{api_prefix}/media/{photo['id']}/tags/toggle",
        json={"name": "featured"},
    )
    assert remove_response.status_code == 200
    assert remove_response.json()["tags"] == []

    add_response = client.post(
        f"{api_prefix}/media/{photo['id']}/tags/toggle",
        json={"name": "review"},
    )
    assert add_response.status_code == 200
    updated = add_response.json()
    assert updated["tags"] == ["review"]

    follow_up = client.get(f"{api_prefix}/media/{photo['id']}")
    assert follow_up.status_code == 200
    assert follow_up.json()["tags"] == ["review"]


def test_tag_crud_endpoints(client: TestClient) -> None:
    api_prefix = get_settings().api_prefix.rstrip("/")

    create_response = client.post(f"{api_prefix}/tags/", json={"name": "archive-review"})
    assert create_response.status_code == 201
    created = create_response.json()
    assert created["name"] == "archive-review"
    assert created["usage_count"] == 0

    update_response = client.patch(
        f"{api_prefix}/tags/{created['id']}",
        json={"name": "archive-reviewed"},
    )
    assert update_response.status_code == 200
    assert update_response.json()["name"] == "archive-reviewed"

    list_response = client.get(f"{api_prefix}/tags/")
    assert list_response.status_code == 200
    tag_names = {tag["name"] for tag in list_response.json()}
    assert "archive-reviewed" in tag_names

    delete_response = client.delete(f"{api_prefix}/tags/{created['id']}")
    assert delete_response.status_code == 204

    follow_up = client.get(f"{api_prefix}/tags/")
    assert follow_up.status_code == 200
    remaining = {tag["name"] for tag in follow_up.json()}
    assert "archive-reviewed" not in remaining


def test_redownload_flag_and_retry_job(client: TestClient) -> None:
    library = asyncio.run(seed_media_async())
    api_prefix = get_settings().api_prefix.rstrip("/")

    list_response = client.get(
        f"{api_prefix}/media/",
        params={"library_id": library.id, "page_size": 10},
    )
    assert list_response.status_code == 200
    photo = next(item for item in list_response.json()["items"] if item["filename"] == "photo.jpg")

    flag_response = client.post(
        f"{api_prefix}/media/{photo['id']}/redownload",
        json={"reason": "corrupt file"},
    )
    assert flag_response.status_code == 200
    flagged = flag_response.json()
    assert flagged["redownload_requested"] is True
    assert flagged["redownload_reason"] == "corrupt file"

    queue_response = client.get(f"{api_prefix}/admin/queue-status")
    assert queue_response.status_code == 200
    queue_payload = queue_response.json()
    assert queue_payload["redownload"]["flagged"] >= 1

    retry_response = client.post(
        f"{api_prefix}/media/redownload/retry",
        json={"library_id": library.id},
    )
    assert retry_response.status_code == 202
    job_id = retry_response.json()["id"]

    job_data = None
    for _ in range(100):
        job_response = client.get(f"{api_prefix}/jobs/{job_id}")
        assert job_response.status_code == 200
        job_data = job_response.json()
        if job_data["status"] in {"completed", "failed"}:
            break
        time.sleep(0.1)

    assert job_data is not None
    assert job_data["status"] == "completed", job_data
    summary = job_data.get("result", {}).get("summary", {})
    assert summary.get("total_flagged") == 1
    assert summary.get("cleared_redownload") == 1

    follow_up = client.get(f"{api_prefix}/media/{photo['id']}")
    assert follow_up.status_code == 200
    updated = follow_up.json()
    assert updated["redownload_requested"] is False
    assert updated["redownload_reason"] is None


def test_media_schema_includes_gallery_sort_index(client: TestClient) -> None:
    assert CURRENT_DB_PATH is not None

    import sqlite3

    connection = sqlite3.connect(CURRENT_DB_PATH)
    try:
        indexes = {
            row[1]
            for row in connection.execute("PRAGMA index_list('media_items')")
        }
    finally:
        connection.close()

    assert "ix_media_items_library_created_at_id" in indexes


def test_trash_disliked_moves_media_to_trash(client: TestClient) -> None:
    root = TEST_MEDIA_ROOT / f"trash_case_{uuid4().hex}"
    try:
        library, disliked_path, keep_path = asyncio.run(seed_disliked_media_async(root))
        api_prefix = get_settings().api_prefix.rstrip("/")

        response = client.post(f"{api_prefix}/libraries/{library.id}/trash-disliked")
        assert response.status_code == 200
        payload = response.json()
        assert payload["moved"] == 1
        assert payload["removed_missing"] == 0
        assert payload["missing_details"] == []
        assert payload["failure_details"] == []
        trash_dirs = {Path(entry) for entry in payload["trash_directories"]}
        assert (root / "trash") in trash_dirs
        assert not disliked_path.exists()
        trashed_path = root / "trash" / "albums" / disliked_path.name
        assert trashed_path.exists()
        assert keep_path.exists()

        media_response = client.get(f"{api_prefix}/media/", params={"library_id": library.id})
        assert media_response.status_code == 200
        media_payload = media_response.json()
        assert media_payload["total"] == 1
        assert [item["filename"] for item in media_payload["items"]] == [keep_path.name]

        repeat = client.post(f"{api_prefix}/libraries/{library.id}/trash-disliked")
        assert repeat.status_code == 200
        repeat_payload = repeat.json()
        assert repeat_payload["moved"] == 0
        assert repeat_payload["removed_missing"] == 0
        assert repeat_payload["missing_details"] == []
        assert repeat_payload["failure_details"] == []
    finally:
        shutil.rmtree(root, ignore_errors=True)


def test_trash_disliked_removes_missing_records(client: TestClient) -> None:
    root = TEST_MEDIA_ROOT / f"trash_missing_{uuid4().hex}"
    try:
        library, disliked_path, keep_path = asyncio.run(seed_disliked_media_async(root))
        api_prefix = get_settings().api_prefix.rstrip("/")

        disliked_path.unlink()

        response = client.post(f"{api_prefix}/libraries/{library.id}/trash-disliked")
        assert response.status_code == 200
        payload = response.json()
        assert payload["moved"] == 0
        assert payload["removed_missing"] == 1
        assert payload["skipped_missing"] == 1
        assert payload["missing_details"]
        missing_paths = {entry["path"] for entry in payload["missing_details"]}
        assert str(disliked_path) in missing_paths
        assert payload["failure_details"] == []

        media_response = client.get(f"{api_prefix}/media/", params={"library_id": library.id})
        assert media_response.status_code == 200
        media_payload = media_response.json()
        assert media_payload["total"] == 1
        filenames = {item["filename"] for item in media_payload["items"]}
        assert filenames == {keep_path.name}

        repeat = client.post(f"{api_prefix}/libraries/{library.id}/trash-disliked")
        assert repeat.status_code == 200
        repeat_payload = repeat.json()
        assert repeat_payload["moved"] == 0
        assert repeat_payload["removed_missing"] == 0
        assert repeat_payload["missing_details"] == []
        assert repeat_payload["failure_details"] == []
    finally:
        shutil.rmtree(root, ignore_errors=True)
