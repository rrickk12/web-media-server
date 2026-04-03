"""Add media preview queue fields."""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision = "20260319_0006"
down_revision = "20260302_0005"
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
    added_status = "preview_status" not in columns
    added_priority = "preview_priority" not in columns

    with op.batch_alter_table("media_items", schema=None) as batch_op:
        if added_status:
            batch_op.add_column(
                sa.Column(
                    "preview_status",
                    sa.String(length=32),
                    nullable=False,
                    server_default="done",
                )
            )
        if added_priority:
            batch_op.add_column(
                sa.Column(
                    "preview_priority",
                    sa.Integer(),
                    nullable=False,
                    server_default="0",
                )
            )
        if "preview_requested_at" not in columns:
            batch_op.add_column(sa.Column("preview_requested_at", sa.DateTime(), nullable=True))
        if "preview_started_at" not in columns:
            batch_op.add_column(sa.Column("preview_started_at", sa.DateTime(), nullable=True))
        if "preview_error" not in columns:
            batch_op.add_column(sa.Column("preview_error", sa.String(length=512), nullable=True))
        if "ix_media_items_preview_status" not in indexes:
            batch_op.create_index(
                batch_op.f("ix_media_items_preview_status"),
                ["preview_status"],
                unique=False,
            )
        if "ix_media_items_preview_priority" not in indexes:
            batch_op.create_index(
                batch_op.f("ix_media_items_preview_priority"),
                ["preview_priority"],
                unique=False,
            )
        if "ix_media_items_preview_requested_at" not in indexes:
            batch_op.create_index(
                batch_op.f("ix_media_items_preview_requested_at"),
                ["preview_requested_at"],
                unique=False,
            )

    if added_status or added_priority:
        with op.batch_alter_table("media_items", schema=None) as batch_op:
            if added_status:
                batch_op.alter_column(
                    "preview_status",
                    existing_type=sa.String(length=32),
                    nullable=False,
                    server_default=None,
                )
            if added_priority:
                batch_op.alter_column(
                    "preview_priority",
                    existing_type=sa.Integer(),
                    nullable=False,
                    server_default=None,
                )


def downgrade() -> None:
    columns = _column_names()
    indexes = _index_names()

    with op.batch_alter_table("media_items", schema=None) as batch_op:
        if "ix_media_items_preview_requested_at" in indexes:
            batch_op.drop_index(batch_op.f("ix_media_items_preview_requested_at"))
        if "ix_media_items_preview_priority" in indexes:
            batch_op.drop_index(batch_op.f("ix_media_items_preview_priority"))
        if "ix_media_items_preview_status" in indexes:
            batch_op.drop_index(batch_op.f("ix_media_items_preview_status"))
        if "preview_error" in columns:
            batch_op.drop_column("preview_error")
        if "preview_started_at" in columns:
            batch_op.drop_column("preview_started_at")
        if "preview_requested_at" in columns:
            batch_op.drop_column("preview_requested_at")
        if "preview_priority" in columns:
            batch_op.drop_column("preview_priority")
        if "preview_status" in columns:
            batch_op.drop_column("preview_status")
