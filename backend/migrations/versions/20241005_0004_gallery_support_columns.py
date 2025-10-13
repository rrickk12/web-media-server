"""Add classification, relative dir, and shuffle key"""

from __future__ import annotations

from pathlib import Path
import hashlib

from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision = "20241005_0004"
down_revision = "20240927_0003"
branch_labels = None
depends_on = None


MEDIA_ITEMS = sa.Table(
    "media_items",
    sa.MetaData(),
    sa.Column("id", sa.Integer()),
    sa.Column("path", sa.String(length=2048)),
    sa.Column("sha1", sa.String(length=40)),
    sa.Column("library_id", sa.Integer()),
    sa.Column("relative_dir", sa.String(length=1024)),
    sa.Column("shuffle_key", sa.BigInteger()),
)

LIBRARIES = sa.Table(
    "libraries",
    sa.MetaData(),
    sa.Column("id", sa.Integer()),
    sa.Column("root_path", sa.String(length=1024)),
)


def _derive_relative_dir(path_str: str, root_str: str | None) -> str | None:
    path = Path(path_str)
    parent = path.parent
    if root_str:
        try:
            relative = parent.relative_to(Path(root_str))
            as_posix = relative.as_posix()
            return as_posix if as_posix else "."
        except ValueError:
            pass
    return parent.as_posix()


def _compute_shuffle_key(seed_value: str) -> int:
    digest = hashlib.sha1(seed_value.encode("utf-8", "ignore")).hexdigest()
    raw = int(digest[:16], 16)
    mask = (1 << 63) - 1
    masked = raw & mask
    if masked == 0:
        masked = (raw >> 1) & mask or 1
    return masked


def upgrade() -> None:
    with op.batch_alter_table("media_items", schema=None) as batch_op:
        batch_op.add_column(
            sa.Column(
                "classification",
                sa.String(length=32),
                nullable=False,
                server_default="unclassified",
            )
        )
        batch_op.add_column(
            sa.Column("relative_dir", sa.String(length=1024), nullable=True)
        )
        batch_op.add_column(
            sa.Column(
                "shuffle_key",
                sa.BigInteger(),
                nullable=False,
                server_default="0",
            )
        )
        batch_op.create_index(
            batch_op.f("ix_media_items_classification"),
            ["classification"],
            unique=False,
        )
        batch_op.create_index(
            batch_op.f("ix_media_items_relative_dir"),
            ["relative_dir"],
            unique=False,
        )
        batch_op.create_index(
            batch_op.f("ix_media_items_shuffle_key"),
            ["shuffle_key"],
            unique=False,
        )

    connection = op.get_bind()

    library_roots = {
        row.id: row.root_path
        for row in connection.execute(sa.select(LIBRARIES.c.id, LIBRARIES.c.root_path))
    }

    media_rows = connection.execute(
        sa.select(
            MEDIA_ITEMS.c.id,
            MEDIA_ITEMS.c.path,
            MEDIA_ITEMS.c.sha1,
            MEDIA_ITEMS.c.library_id,
        )
    ).all()

    for row in media_rows:
        seed_source = row.sha1 or row.path
        shuffle_key = _compute_shuffle_key(seed_source)
        relative_dir = _derive_relative_dir(row.path, library_roots.get(row.library_id))
        connection.execute(
            MEDIA_ITEMS.update()
            .where(MEDIA_ITEMS.c.id == row.id)
            .values(
                shuffle_key=shuffle_key,
                relative_dir=relative_dir,
                classification="unclassified",
            )
        )

    with op.batch_alter_table("media_items", schema=None) as batch_op:
        batch_op.alter_column(
            "classification",
            existing_type=sa.String(length=32),
            nullable=False,
            server_default=None,
        )
        batch_op.alter_column(
            "shuffle_key",
            existing_type=sa.BigInteger(),
            nullable=False,
            server_default=None,
        )


def downgrade() -> None:
    with op.batch_alter_table("media_items", schema=None) as batch_op:
        batch_op.alter_column(
            "shuffle_key",
            existing_type=sa.BigInteger(),
            nullable=False,
            server_default="0",
        )
        batch_op.alter_column(
            "classification",
            existing_type=sa.String(length=32),
            nullable=False,
            server_default="unclassified",
        )
        batch_op.drop_index(batch_op.f("ix_media_items_shuffle_key"))
        batch_op.drop_index(batch_op.f("ix_media_items_relative_dir"))
        batch_op.drop_index(batch_op.f("ix_media_items_classification"))
        batch_op.drop_column("shuffle_key")
        batch_op.drop_column("relative_dir")
        batch_op.drop_column("classification")
