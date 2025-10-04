"""Initial schema for media libraries and tags."""

from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision = "20240926_0001"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "libraries",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("name", sa.String(length=255), nullable=False),
        sa.Column("root_path", sa.String(length=1024), nullable=False, unique=True),
        sa.Column("include_patterns", sa.String(length=1024), nullable=True),
        sa.Column("exclude_patterns", sa.String(length=1024), nullable=True),
        sa.Column("recursive", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("created_at", sa.DateTime(), nullable=False, server_default=sa.func.now()),
        sa.Column(
            "updated_at",
            sa.DateTime(),
            nullable=False,
            server_default=sa.func.now(),
            server_onupdate=sa.func.now(),
        ),
    )

    op.create_table(
        "media_items",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("library_id", sa.Integer(), sa.ForeignKey("libraries.id", ondelete="CASCADE"), nullable=False),
        sa.Column("path", sa.String(length=2048), nullable=False),
        sa.Column("filename", sa.String(length=512), nullable=False),
        sa.Column("extension", sa.String(length=16), nullable=False),
        sa.Column("kind", sa.String(length=16), nullable=False),
        sa.Column("size_bytes", sa.BigInteger(), nullable=True),
        sa.Column("duration_ms", sa.BigInteger(), nullable=True),
        sa.Column("width", sa.Integer(), nullable=True),
        sa.Column("height", sa.Integer(), nullable=True),
        sa.Column("codec", sa.String(length=128), nullable=True),
        sa.Column("bitrate", sa.BigInteger(), nullable=True),
        sa.Column("fps", sa.Float(), nullable=True),
        sa.Column("sha1", sa.String(length=40), nullable=True),
        sa.Column("phash", sa.String(length=64), nullable=True),
        sa.Column("captured_at", sa.DateTime(), nullable=True),
        sa.Column("modified_at", sa.DateTime(), nullable=False, server_default=sa.func.now()),
        sa.Column("created_at", sa.DateTime(), nullable=False, server_default=sa.func.now()),
        sa.Column("is_missing", sa.Boolean(), nullable=False, server_default=sa.false()),
    )
    op.create_index("ix_media_items_library_id", "media_items", ["library_id"])
    op.create_index("ix_media_items_kind", "media_items", ["kind"])
    op.create_index("ix_media_items_sha1", "media_items", ["sha1"], unique=False)
    op.create_index("ix_media_items_phash", "media_items", ["phash"], unique=False)
    op.create_index("ix_media_items_is_missing", "media_items", ["is_missing"])
    op.create_index("ix_media_items_created_at", "media_items", ["created_at"])

    op.create_table(
        "tags",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("name", sa.String(length=128), nullable=False, unique=True),
        sa.Column("color", sa.String(length=16), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False, server_default=sa.func.now()),
    )

    op.create_table(
        "media_tags",
        sa.Column("media_id", sa.Integer(), sa.ForeignKey("media_items.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("tag_id", sa.Integer(), sa.ForeignKey("tags.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("created_at", sa.DateTime(), nullable=False, server_default=sa.func.now()),
    )


def downgrade() -> None:
    op.drop_table("media_tags")
    op.drop_table("tags")
    op.drop_index("ix_media_items_created_at", table_name="media_items")
    op.drop_index("ix_media_items_is_missing", table_name="media_items")
    op.drop_index("ix_media_items_phash", table_name="media_items")
    op.drop_index("ix_media_items_sha1", table_name="media_items")
    op.drop_index("ix_media_items_kind", table_name="media_items")
    op.drop_index("ix_media_items_library_id", table_name="media_items")
    op.drop_table("media_items")
    op.drop_table("libraries")
