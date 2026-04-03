"""Regression tests for permission handling in the scanner service."""

from __future__ import annotations

import asyncio
import os
import time
from pathlib import Path

import pytest
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlmodel import SQLModel, select
from sqlmodel.ext.asyncio.session import AsyncSession

from app.models import Library, MediaItem, MediaPreference, MediaPreviewStatus
from app.services.scanner import ScanPath, scan_library


def test_scan_library_skips_permission_errors(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Ensure the scanner does not abort when media probes fail with permission errors."""

    asyncio.run(_run_scan_with_permission_error(tmp_path, monkeypatch))


async def _run_scan_with_permission_error(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    db_path = tmp_path / "scanner.db"
    engine = create_async_engine(f"sqlite+aiosqlite:///{db_path.as_posix()}", future=True)
    async_session = async_sessionmaker(bind=engine, expire_on_commit=False, class_=AsyncSession)

    async with engine.begin() as conn:
        await conn.run_sync(SQLModel.metadata.create_all)

    library_root = tmp_path / "library"
    library_root.mkdir()
    media_file = library_root / "photo.jpg"
    media_file.write_bytes(b"fake")

    async with async_session() as session:
        library = Library(name="Test Library", root_path=str(library_root), recursive=False)
        session.add(library)
        await session.commit()
        library_id = library.id
        library = await session.get(Library, library_id)
        assert library is not None

        async def deny_probe(path: Path, kind: object, **_: object) -> object:  # type: ignore[override]
            raise PermissionError("denied")

        monkeypatch.setattr("app.services.scanner.probe_media", deny_probe)

        progress_updates: list[tuple[int, int]] = []

        async def report(current: int, total: int) -> None:
            progress_updates.append((current, total))

        summary = await scan_library(
            session,
            library=library,
            source_paths=[ScanPath(path=library_root, recursive=False)],
            tags=[],
            preference=MediaPreference.NEUTRAL,
            report_progress=report,
            defer_probe=False,
        )

        assert summary.discovered == 1
        assert summary.created == 0
        assert summary.skipped == 1

        media_items = await session.exec(select(MediaItem))
        assert media_items.all() == []

        assert progress_updates and progress_updates[-1] == (1, 1)

    await engine.dispose()


def test_scan_library_initialises_preview_status_for_videos(tmp_path: Path) -> None:
    asyncio.run(_run_scan_with_video_preview_defaults(tmp_path))


async def _run_scan_with_video_preview_defaults(tmp_path: Path) -> None:
    db_path = tmp_path / "scanner_preview.db"
    engine = create_async_engine(f"sqlite+aiosqlite:///{db_path.as_posix()}", future=True)
    async_session = async_sessionmaker(bind=engine, expire_on_commit=False, class_=AsyncSession)

    async with engine.begin() as conn:
        await conn.run_sync(SQLModel.metadata.create_all)

    library_root = tmp_path / "video_library"
    library_root.mkdir()
    media_file = library_root / "clip.mp4"
    media_file.write_bytes(b"fake video")

    async with async_session() as session:
        library = Library(name="Video Library", root_path=str(library_root), recursive=False)
        session.add(library)
        await session.commit()
        await session.refresh(library)

        summary = await scan_library(
            session,
            library=library,
            source_paths=[ScanPath(path=library_root, recursive=False)],
            tags=[],
            preference=MediaPreference.NEUTRAL,
            defer_probe=True,
        )

        assert summary.discovered == 1
        assert summary.created == 1

        media_items = await session.exec(select(MediaItem))
        items = media_items.all()
        assert len(items) == 1
        assert items[0].preview_status == MediaPreviewStatus.PENDING
        assert items[0].preview_requested_at is not None

    await engine.dispose()


def test_scan_library_reports_collection_progress_for_large_directory(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    asyncio.run(_run_scan_with_collection_progress(tmp_path, monkeypatch))


async def _run_scan_with_collection_progress(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    db_path = tmp_path / "scanner_collection.db"
    engine = create_async_engine(f"sqlite+aiosqlite:///{db_path.as_posix()}", future=True)
    async_session = async_sessionmaker(bind=engine, expire_on_commit=False, class_=AsyncSession)

    async with engine.begin() as conn:
        await conn.run_sync(SQLModel.metadata.create_all)

    library_root = tmp_path / "slow_library"
    library_root.mkdir()
    for index in range(4):
        (library_root / f"photo-{index}.jpg").write_bytes(b"fake")

    real_scandir = os.scandir

    class SlowScandir:
        def __init__(self, path: str | bytes | os.PathLike[str] | os.PathLike[bytes]) -> None:
            self._path = path
            self._entries = None

        def __enter__(self) -> "SlowScandir":
            self._entries = real_scandir(self._path)
            return self

        def __exit__(self, exc_type, exc, tb) -> None:
            assert self._entries is not None
            self._entries.close()

        def __iter__(self):
            assert self._entries is not None
            for entry in self._entries:
                time.sleep(0.03)
                yield entry

    monkeypatch.setattr("app.services.scanner.SCAN_COLLECTION_PROGRESS_SECONDS", 0.01)
    monkeypatch.setattr("app.services.scanner.os.scandir", SlowScandir)

    async with async_session() as session:
        library = Library(name="Slow Library", root_path=str(library_root), recursive=True)
        session.add(library)
        await session.commit()
        await session.refresh(library)

        progress_updates: list[tuple[int, int]] = []

        async def report(current: int, total: int) -> None:
            progress_updates.append((current, total))

        summary = await scan_library(
            session,
            library=library,
            source_paths=[ScanPath(path=library_root, recursive=True)],
            tags=[],
            preference=MediaPreference.NEUTRAL,
            report_progress=report,
            defer_probe=True,
        )

        assert summary.discovered == 4
        assert any(total == 0 and current > 0 for current, total in progress_updates)
        assert progress_updates[-1] == (4, 4)

    await engine.dispose()
