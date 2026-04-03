"""Helpers for resolving and generating cached video preview posters."""

from __future__ import annotations

import asyncio
import secrets
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable

from app.core.config import get_settings


@dataclass(slots=True)
class PreviewGenerationAttempt:
    label: str
    command: list[str]
    returncode: int | None = None
    stderr: str = ""
    stdout: str = ""
    timed_out: bool = False


class PreviewGenerationError(RuntimeError):
    def __init__(self, source_path: Path, output_path: Path, attempts: list[PreviewGenerationAttempt]) -> None:
        self.source_path = source_path
        self.output_path = output_path
        self.attempts = attempts
        super().__init__(self._build_message())

    def _build_message(self) -> str:
        lines = [
            f"failed to generate preview for source={self.source_path} output={self.output_path}",
        ]
        for attempt in self.attempts:
            status = "timed_out" if attempt.timed_out else f"returncode={attempt.returncode}"
            lines.append(f"attempt={attempt.label} status={status}")
            lines.append(f"command={' '.join(repr(part) for part in attempt.command)}")
            if attempt.stderr:
                lines.append(f"stderr={attempt.stderr}")
            if attempt.stdout:
                lines.append(f"stdout={attempt.stdout}")
        return "\n".join(lines)


def _normalise_root(candidate: str | Path | None) -> Path | None:
    if candidate is None:
        return None
    try:
        return Path(candidate).expanduser().resolve(strict=False)
    except OSError:
        return Path(candidate).expanduser()


def _unique_roots(root_path: str | None, library_paths: Iterable[str]) -> list[Path]:
    unique: list[Path] = []
    seen: set[str] = set()
    candidates = []
    if root_path:
        candidates.append(root_path)
    candidates.extend(path for path in library_paths if path)
    for candidate in candidates:
        resolved = _normalise_root(candidate)
        if resolved is None:
            continue
        key = resolved.as_posix().lower()
        if key in seen:
            continue
        seen.add(key)
        unique.append(resolved)
    return unique


def determine_media_root(
    file_path: Path,
    relative_dir: str | None,
    *,
    root_path: str | None,
    library_paths: Iterable[str],
) -> Path:
    resolved_file = file_path.expanduser().resolve(strict=False)
    matches: list[Path] = []
    for root in _unique_roots(root_path, library_paths):
        try:
            resolved_file.relative_to(root)
        except ValueError:
            continue
        matches.append(root)

    if matches:
        matches.sort(key=lambda item: len(item.parts), reverse=True)
        return matches[0]

    if relative_dir:
        parts = [part for part in Path(relative_dir).parts if part not in ("", ".")]
        depth = len(parts)
        try:
            if depth == 0:
                return resolved_file.parent
            return resolved_file.parents[depth]
        except IndexError:
            return resolved_file.parent
    return resolved_file.parent


def build_preview_path(
    *,
    file_path: Path,
    filename: str,
    relative_dir: str | None,
    root_path: str | None,
    library_paths: Iterable[str],
) -> Path:
    settings = get_settings()
    media_root = determine_media_root(
        file_path,
        relative_dir,
        root_path=root_path,
        library_paths=library_paths,
    )
    preview_root = media_root / settings.preview_folder_name
    preview_dir = preview_root
    if relative_dir and relative_dir not in ("", "."):
        preview_dir = preview_dir.joinpath(*[part for part in Path(relative_dir).parts if part not in ("", ".")])
    return preview_dir / f"{filename}.jpg"


def is_preview_current(source_path: Path, preview_path: Path) -> bool:
    try:
        source_stat = source_path.stat()
        preview_stat = preview_path.stat()
    except OSError:
        return False
    return preview_stat.st_size > 0 and preview_stat.st_mtime >= source_stat.st_mtime


def choose_preview_timestamp_seconds(duration_ms: int | None) -> float:
    if duration_ms is None or duration_ms <= 0:
        return 1.0
    duration_seconds = duration_ms / 1000
    if duration_seconds <= 8:
        return max(duration_seconds * 0.5, 0.5)
    if duration_seconds <= 30:
        return max(duration_seconds * 0.2, 1.0)
    return min(max(duration_seconds * 0.15, 1.0), duration_seconds * 0.5)


def _fallback_timestamps(duration_ms: int | None) -> list[float]:
    primary = choose_preview_timestamp_seconds(duration_ms)
    candidates = [primary]
    if duration_ms is not None and duration_ms > 0:
        duration_seconds = duration_ms / 1000
        candidates.extend(
            [
                min(max(duration_seconds * 0.1, 0.5), max(duration_seconds - 0.25, 0.5)),
                min(max(duration_seconds * 0.5, 0.5), max(duration_seconds - 0.25, 0.5)),
            ]
        )
    candidates.extend([1.0, 0.25])

    unique: list[float] = []
    seen: set[float] = set()
    for candidate in candidates:
        rounded = round(max(candidate, 0.0), 3)
        if rounded in seen:
            continue
        seen.add(rounded)
        unique.append(rounded)
    return unique


def _build_ffmpeg_command(
    *,
    source_path: Path,
    output_path: Path,
    timestamp_seconds: float,
    seek_mode: str,
    width: int | None,
) -> list[str]:
    args = [
        "ffmpeg",
        "-hide_banner",
        "-loglevel",
        "error",
        "-y",
    ]
    if seek_mode == "fast":
        args.extend(["-ss", f"{timestamp_seconds:.3f}", "-i", str(source_path)])
    else:
        args.extend(["-i", str(source_path), "-ss", f"{timestamp_seconds:.3f}"])
    args.extend([
        "-map",
        "0:v:0",
        "-frames:v",
        "1",
        "-f",
        "image2",
    ])
    if width is not None and width > 0:
        args.extend(["-vf", f"scale={width}:-2"])
    args.append(str(output_path))
    return args


async def _run_ffmpeg_attempt(
    *,
    source_path: Path,
    output_path: Path,
    timestamp_seconds: float,
    seek_mode: str,
    width: int | None,
    timeout_seconds: int,
    label: str,
) -> PreviewGenerationAttempt:
    command = _build_ffmpeg_command(
        source_path=source_path,
        output_path=output_path,
        timestamp_seconds=timestamp_seconds,
        seek_mode=seek_mode,
        width=width,
    )
    attempt = PreviewGenerationAttempt(label=label, command=command)
    timeout = max(timeout_seconds, 1)

    def _run_blocking() -> subprocess.CompletedProcess[bytes]:
        return subprocess.run(
            command,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            check=False,
            timeout=timeout,
        )

    try:
        completed = await asyncio.to_thread(_run_blocking)
        attempt.returncode = completed.returncode
        attempt.stdout = (completed.stdout or b"").decode("utf-8", errors="replace").strip()
        attempt.stderr = (completed.stderr or b"").decode("utf-8", errors="replace").strip()
    except subprocess.TimeoutExpired as exc:
        attempt.timed_out = True
        attempt.stdout = (exc.stdout or b"").decode("utf-8", errors="replace").strip()
        attempt.stderr = (exc.stderr or b"").decode("utf-8", errors="replace").strip()
        return attempt
    return attempt


async def generate_video_preview(
    *,
    source_path: Path,
    output_path: Path,
    duration_ms: int | None,
) -> None:
    settings = get_settings()
    output_path.parent.mkdir(parents=True, exist_ok=True)
    attempts: list[PreviewGenerationAttempt] = []
    widths = [settings.preview_image_width if settings.preview_image_width > 0 else None]
    if widths[0] is not None:
        widths.append(None)

    for timestamp_seconds in _fallback_timestamps(duration_ms):
        for seek_mode in ("fast", "accurate"):
            for width in widths:
                temp_path = output_path.with_name(
                    f"{output_path.stem}.{seek_mode}.{int(timestamp_seconds * 1000)}.tmp-{secrets.token_hex(4)}{output_path.suffix}"
                )
                try:
                    attempt = await _run_ffmpeg_attempt(
                        source_path=source_path,
                        output_path=temp_path,
                        timestamp_seconds=timestamp_seconds,
                        seek_mode=seek_mode,
                        width=width,
                        timeout_seconds=settings.preview_generation_timeout_seconds,
                        label=f"{seek_mode}@{timestamp_seconds:.3f}s width={width or 'source'}",
                    )
                    attempts.append(attempt)
                    if attempt.timed_out or attempt.returncode != 0:
                        try:
                            temp_path.unlink(missing_ok=True)
                        except OSError:
                            pass
                        continue
                    if not temp_path.exists():
                        attempts[-1].stderr = (
                            f"{attempts[-1].stderr}\nffmpeg reported success but did not create the preview file".strip()
                        )
                        continue
                    temp_path.replace(output_path)
                    return
                finally:
                    if temp_path.exists() and temp_path != output_path:
                        try:
                            temp_path.unlink(missing_ok=True)
                        except OSError:
                            pass

    raise PreviewGenerationError(source_path, output_path, attempts)
