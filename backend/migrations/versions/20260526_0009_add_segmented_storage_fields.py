"""Add segmented storage fields."""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision = "20260526_0009"
down_revision = "20260403_0008"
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
        if "physical_path" not in columns:
            batch_op.add_column(sa.Column("physical_path", sa.String(length=2048), nullable=True))
        if "storage_segment" not in columns:
            batch_op.add_column(sa.Column("storage_segment", sa.String(length=1024), nullable=True))

        if "ix_media_items_physical_path" not in indexes:
            batch_op.create_index(batch_op.f("ix_media_items_physical_path"), ["physical_path"])
        if "ix_media_items_storage_segment" not in indexes:
            batch_op.create_index(batch_op.f("ix_media_items_storage_segment"), ["storage_segment"])

    op.execute("UPDATE media_items SET physical_path = path WHERE physical_path IS NULL")


def downgrade() -> None:
    columns = _column_names()
    indexes = _index_names()

    with op.batch_alter_table("media_items") as batch_op:
        if "ix_media_items_storage_segment" in indexes:
            batch_op.drop_index(batch_op.f("ix_media_items_storage_segment"))
        if "ix_media_items_physical_path" in indexes:
            batch_op.drop_index(batch_op.f("ix_media_items_physical_path"))
        if "storage_segment" in columns:
            batch_op.drop_column("storage_segment")
        if "physical_path" in columns:
            batch_op.drop_column("physical_path")
