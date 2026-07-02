"""Storage helpers for logical and physical media paths."""

from __future__ import annotations

import shutil
from pathlib import Path

from app.core.config import get_settings
from app.models import MediaItem

ROOT_SEGMENT_NAME = "__root__"


def media_physical_path(media: MediaItem) -> Path:
    """Return the path used for disk IO."""

    return Path(media.physical_path or media.path)


def media_logical_path(media: MediaItem) -> Path:
    """Return the user-facing media path."""

    return Path(media.path)


def normalise_relative_dir(relative_dir: str | None) -> str:
    if not relative_dir or relative_dir in ("", "."):
        return "."
    return Path(relative_dir).as_posix().strip("/") or "."


def is_segment_storage_path(candidate: Path, root: Path) -> bool:
    segment_folder = get_settings().storage_segment_folder_name.strip().lower()
    if not segment_folder:
        return False
    try:
        relative = candidate.relative_to(root)
    except ValueError:
        return False
    return bool(relative.parts) and relative.parts[0].lower() == segment_folder


def segment_root_for(source_root: Path) -> Path:
    return source_root / get_settings().storage_segment_folder_name


def storage_segment_for(relative_dir: str | None, bucket_index: int) -> str:
    logical_dir = normalise_relative_dir(relative_dir)
    bucket = f"{bucket_index:06d}"
    if logical_dir == ".":
        return f"{ROOT_SEGMENT_NAME}/{bucket}"
    return f"{logical_dir}/{bucket}"


def physical_segment_dir(source_root: Path, storage_segment: str) -> Path:
    return segment_root_for(source_root).joinpath(*Path(storage_segment).parts)


def resolve_unique_destination(destination: Path) -> Path:
    if not destination.exists():
        return destination

    stem = destination.stem
    suffix = destination.suffix
    index = 1
    while True:
        candidate = destination.with_name(f"{stem}_{index}{suffix}")
        if not candidate.exists():
            return candidate
        index += 1


def move_file_to_segment(source_path: Path, source_root: Path, relative_dir: str | None, bucket_index: int) -> tuple[Path, str]:
    storage_segment = storage_segment_for(relative_dir, bucket_index)
    target_dir = physical_segment_dir(source_root, storage_segment)
    target_dir.mkdir(parents=True, exist_ok=True)
    destination = resolve_unique_destination(target_dir / source_path.name)
    if source_path != destination:
        shutil.move(str(source_path), str(destination))
    return destination, storage_segment
