"""Add library paths and media preference"""

from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision = "20240926_0002"
down_revision = "20240926_0001"
branch_labels = None
depends_on = None


LIBRARY_PATH_UNIQUE = "uq_library_paths_library_id_path"


def upgrade() -> None:
    op.create_table(
        "library_paths",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "library_id",
            sa.Integer(),
            sa.ForeignKey("libraries.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("path", sa.String(length=1024), nullable=False),
        sa.Column("recursive", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.UniqueConstraint("library_id", "path", name=LIBRARY_PATH_UNIQUE),
    )
    op.create_index(
        "ix_library_paths_library_id",
        "library_paths",
        ["library_id"],
    )

    with op.batch_alter_table("libraries", schema=None) as batch_op:
        batch_op.alter_column(
            "root_path",
            existing_type=sa.String(length=1024),
            nullable=True,
        )
        batch_op.create_index(batch_op.f("ix_libraries_name"), ["name"], unique=False)

    with op.batch_alter_table("media_items", schema=None) as batch_op:
        batch_op.add_column(
            sa.Column(
                "preference",
                sa.String(length=16),
                nullable=False,
                server_default="neutral",
            )
        )
        batch_op.create_index(batch_op.f("ix_media_items_preference"), ["preference"], unique=False)
        batch_op.create_index(batch_op.f("ix_media_items_path"), ["path"], unique=False)

    op.execute("UPDATE media_items SET preference = 'neutral' WHERE preference IS NULL")

    with op.batch_alter_table("media_items", schema=None) as batch_op:
        batch_op.alter_column(
            "preference",
            existing_type=sa.String(length=16),
            nullable=False,
            server_default=None,
        )


def downgrade() -> None:
    with op.batch_alter_table("media_items", schema=None) as batch_op:
        batch_op.alter_column(
            "preference",
            existing_type=sa.String(length=16),
            nullable=False,
            server_default="neutral",
        )
        batch_op.drop_index(batch_op.f("ix_media_items_path"))
        batch_op.drop_index(batch_op.f("ix_media_items_preference"))
        batch_op.drop_column("preference")

    with op.batch_alter_table("libraries", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_libraries_name"))
        batch_op.alter_column(
            "root_path",
            existing_type=sa.String(length=1024),
            nullable=False,
        )

    op.drop_index("ix_library_paths_library_id", table_name="library_paths")
    op.drop_table("library_paths")
