"""Administrative API endpoints."""

from fastapi import APIRouter, Depends, HTTPException, status

from app.core.config import Settings, get_settings
from app.db.session import get_engine
from sqlmodel import SQLModel


router = APIRouter(prefix="/admin", tags=["admin"])


def ensure_sqlite(settings: Settings = Depends(get_settings)) -> Settings:
    """Guard that only allows destructive actions on SQLite databases."""

    if not settings.database_url.startswith("sqlite"):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Database reset is only available for SQLite backends.",
        )
    return settings


@router.post("/reset-db", status_code=status.HTTP_204_NO_CONTENT)
async def reset_database(_: Settings = Depends(ensure_sqlite)) -> None:
    """Drop and recreate all tables for quick local test resets."""

    engine = get_engine()
    async with engine.begin() as connection:
        await connection.run_sync(SQLModel.metadata.drop_all)
        await connection.run_sync(SQLModel.metadata.create_all)
