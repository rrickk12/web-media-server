"""Add composite index for library gallery ordering."""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision = "20260322_0007"
down_revision = "20260319_0006"
branch_labels = None
depends_on = None

INDEX_NAME = "ix_media_items_library_created_at_id"


def _index_names() -> set[str]:
    inspector = sa.inspect(op.get_bind())
    return {index["name"] for index in inspector.get_indexes("media_items")}


def upgrade() -> None:
    if INDEX_NAME in _index_names():
        return
    op.execute(
        sa.text(
            f"CREATE INDEX {INDEX_NAME} "
            "ON media_items (library_id, created_at DESC, id DESC)"
        )
    )


def downgrade() -> None:
    if INDEX_NAME not in _index_names():
        return
    op.execute(sa.text(f"DROP INDEX {INDEX_NAME}"))
