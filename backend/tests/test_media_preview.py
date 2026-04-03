"""Tests for preview generation helpers."""

from __future__ import annotations

import asyncio
import subprocess
from pathlib import Path

import pytest

from app.services.media_preview import _run_ffmpeg_attempt


def test_run_ffmpeg_attempt_uses_threaded_subprocess(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    asyncio.run(_run_run_ffmpeg_attempt_uses_threaded_subprocess(monkeypatch, tmp_path))


async def _run_run_ffmpeg_attempt_uses_threaded_subprocess(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    source_path = tmp_path / "clip.mp4"
    output_path = tmp_path / "clip.jpg"
    source_path.write_bytes(b"fake-video")

    captured: dict[str, object] = {}

    def fake_run(command, *, stdout, stderr, check, timeout):
        captured["command"] = command
        captured["timeout"] = timeout
        Path(command[-1]).write_bytes(b"preview")
        return subprocess.CompletedProcess(command, 0, stdout=b"ok", stderr=b"")

    monkeypatch.setattr("app.services.media_preview.subprocess.run", fake_run)

    attempt = await _run_ffmpeg_attempt(
        source_path=source_path,
        output_path=output_path,
        timestamp_seconds=1.0,
        seek_mode="fast",
        width=640,
        timeout_seconds=45,
        label="test",
    )

    assert attempt.returncode == 0
    assert attempt.timed_out is False
    assert captured["timeout"] == 45
    assert output_path.exists()
