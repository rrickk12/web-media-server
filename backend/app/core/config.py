"""Application configuration and settings management."""

import os
import sys
from functools import lru_cache
from threading import Lock
from typing import Optional

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Central application settings loaded from environment variables."""

    app_name: str = "Web Media Server"
    api_prefix: str = "/api"
    debug: bool = False
    database_url: str = "sqlite+aiosqlite:///./var/media.db"
    database_pool_size: int = 10
    database_max_overflow: int = 20
    database_pool_timeout: int = 60
    media_root: str = "./media"
    cors_origins: list[str] = ["http://localhost:5173", "http://127.0.0.1:5173"]
    cors_origin_regex: str | None = None
    force_io_encoding: str | None = "utf-8"
    log_level: str = "INFO"
    log_file: str | None = "./logs/app.log"
    scan_disable_probe: bool = False
    scan_defer_probe: bool = True
    scan_probe_timeout_seconds: int | None = 0
    scan_probe_max_mb: int | None = None
    scan_ffprobe_probesize_mb: int | None = None
    scan_ffprobe_analyzeduration_ms: int | None = None
    scan_db_commit_interval_seconds: float = 1.0
    probe_worker_enabled: bool = True
    probe_worker_concurrency: int = 2
    probe_worker_poll_seconds: float = 2.0
    probe_worker_batch_size: int = 20
    probe_worker_priority_on_request: int = 1000
    probe_request_throttle_seconds: float = 15.0
    preview_worker_enabled: bool = True
    preview_worker_concurrency: int = 2
    preview_worker_poll_seconds: float = 1.0
    preview_request_throttle_seconds: float = 30.0
    preview_folder_name: str = "preview"
    preview_image_width: int = 640
    preview_generation_timeout_seconds: int = 45
    preview_request_wait_seconds: float = 1.5
    preview_background_queue_limit: int = 12
    storage_segmentation_enabled: bool = True
    storage_segment_threshold: int = 10000
    storage_segment_size: int = 10000
    storage_segment_folder_name: str = ".wms_segments"

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        env_prefix="WMS_",
        extra="ignore",
    )


_encoding_lock = Lock()
_encoding_configured = False


def _ensure_stdio_encoding(encoding: Optional[str]) -> None:
    if not encoding:
        return

    global _encoding_configured

    with _encoding_lock:
        if _encoding_configured:
            return
        os.environ.setdefault("PYTHONIOENCODING", encoding)
        for stream_name in ("stdin", "stdout", "stderr"):
            stream = getattr(sys, stream_name, None)
            if stream is None or not hasattr(stream, "reconfigure"):
                continue
            try:
                stream.reconfigure(encoding=encoding)
            except (LookupError, ValueError, OSError):
                # Ignore unsupported encodings or already-detached streams.
                pass
        _encoding_configured = True


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return a cached settings instance."""

    settings = Settings()
    if settings.cors_origin_regex is None:
        # Allow private-network origins by default so LAN devices can reach the API without extra config.
        settings.cors_origin_regex = (
            r"http://(localhost|127\.0\.0\.1|10\.\d+\.\d+\.\d+|192\.168\.\d+\.\d+|"
            r"172\.(1[6-9]|2\d|3[0-1])\.\d+\.\d+):\d+"
        )
    _ensure_stdio_encoding(settings.force_io_encoding)
    return settings

