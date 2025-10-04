"""Database base model definitions."""

from sqlmodel import SQLModel


class BaseModel(SQLModel):
    """Base SQLModel subclass to share metadata configuration."""

    pass
