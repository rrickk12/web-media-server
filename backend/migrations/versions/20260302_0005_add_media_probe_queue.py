"""Add media probe queue fields."""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision = "20260302_0005"
down_revision = "20241005_0004"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("media_items", schema=None) as batch_op:
        batch_op.add_column(
            sa.Column(
                "probe_status",
                sa.String(length=32),
                nullable=False,
                server_default="done",
            )
        )
        batch_op.add_column(
            sa.Column(
                "probe_priority",
                sa.Integer(),
                nullable=False,
                server_default="0",
            )
        )
        batch_op.add_column(sa.Column("probe_requested_at", sa.DateTime(), nullable=True))
        batch_op.add_column(sa.Column("probe_started_at", sa.DateTime(), nullable=True))
        batch_op.add_column(sa.Column("probe_error", sa.String(length=512), nullable=True))
        batch_op.create_index(
            batch_op.f("ix_media_items_probe_status"),
            ["probe_status"],
            unique=False,
        )
        batch_op.create_index(
            batch_op.f("ix_media_items_probe_priority"),
            ["probe_priority"],
            unique=False,
        )
        batch_op.create_index(
            batch_op.f("ix_media_items_probe_requested_at"),
            ["probe_requested_at"],
            unique=False,
        )

    with op.batch_alter_table("media_items", schema=None) as batch_op:
        batch_op.alter_column(
            "probe_status",
            existing_type=sa.String(length=32),
            nullable=False,
            server_default=None,
        )
        batch_op.alter_column(
            "probe_priority",
            existing_type=sa.Integer(),
            nullable=False,
            server_default=None,
        )


def downgrade() -> None:
    with op.batch_alter_table("media_items", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_media_items_probe_requested_at"))
        batch_op.drop_index(batch_op.f("ix_media_items_probe_priority"))
        batch_op.drop_index(batch_op.f("ix_media_items_probe_status"))
        batch_op.drop_column("probe_error")
        batch_op.drop_column("probe_started_at")
        batch_op.drop_column("probe_requested_at")
        batch_op.drop_column("probe_priority")
        batch_op.drop_column("probe_status")
