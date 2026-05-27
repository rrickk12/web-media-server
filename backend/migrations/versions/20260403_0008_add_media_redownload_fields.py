"""Add media re-download tracking fields."""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision = "20260403_0008"
down_revision = "20260322_0007"
branch_labels = None
depends_on = None


def _column_names() -> set[str]:
    inspector = sa.inspect(op.get_bind())
    return {column["name"] for column in inspector.get_columns("media_items")}


def _index_names() -> set[str]:
    inspector = sa.inspect(op.get_bind())
    return {index["name"] for index in inspector.get_indexes("media_items")}


def upgrade() -> None:
    columns = _column_names()
    indexes = _index_names()

    with op.batch_alter_table("media_items") as batch_op:
        if "redownload_requested" not in columns:
            batch_op.add_column(
                sa.Column("redownload_requested", sa.Boolean(), nullable=False, server_default=sa.false())
            )
        if "redownload_reason" not in columns:
            batch_op.add_column(sa.Column("redownload_reason", sa.String(length=512), nullable=True))
        if "redownload_requested_at" not in columns:
            batch_op.add_column(sa.Column("redownload_requested_at", sa.DateTime(), nullable=True))

        if "ix_media_items_redownload_requested" not in indexes:
            batch_op.create_index(
                batch_op.f("ix_media_items_redownload_requested"),
                ["redownload_requested"],
            )
        if "ix_media_items_redownload_requested_at" not in indexes:
            batch_op.create_index(
                batch_op.f("ix_media_items_redownload_requested_at"),
                ["redownload_requested_at"],
            )


def downgrade() -> None:
    columns = _column_names()
    indexes = _index_names()

    with op.batch_alter_table("media_items") as batch_op:
        if "ix_media_items_redownload_requested_at" in indexes:
            batch_op.drop_index(batch_op.f("ix_media_items_redownload_requested_at"))
        if "ix_media_items_redownload_requested" in indexes:
            batch_op.drop_index(batch_op.f("ix_media_items_redownload_requested"))
        if "redownload_requested_at" in columns:
            batch_op.drop_column("redownload_requested_at")
        if "redownload_reason" in columns:
            batch_op.drop_column("redownload_reason")
        if "redownload_requested" in columns:
            batch_op.drop_column("redownload_requested")
