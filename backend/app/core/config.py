"""Application configuration and settings management."""

from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Central application settings loaded from environment variables."""

    app_name: str = "Web Media Server"
    api_prefix: str = "/api"
    debug: bool = False
    database_url: str = "sqlite+aiosqlite:///./var/media.db"
    media_root: str = "./media"
    thumbnail_dir: str = "./var/thumbs"

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        env_prefix="WMS_",
        extra="ignore",
    )


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return a cached settings instance."""

    return Settings()
