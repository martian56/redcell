"""plugins table and the link from a skill to its plugin

Revision ID: b0c1d2e3f4a5
Revises: z0a1b2c3d4e5
Create Date: 2026-12-24
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "b0c1d2e3f4a5"
down_revision: Union[str, None] = "z0a1b2c3d4e5"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "plugins",
        sa.Column("id", sa.String(), nullable=False),
        sa.Column("name", sa.String(), nullable=False),
        sa.Column("description", sa.Text(), nullable=False, server_default=""),
        sa.Column("version", sa.String(), nullable=False, server_default=""),
        sa.Column("source", sa.String(), nullable=False),
        sa.Column("commit", sa.String(), nullable=False),
        sa.Column("author", sa.String(), nullable=False, server_default=""),
        sa.Column("license", sa.String(), nullable=False, server_default=""),
        sa.Column("homepage", sa.String(), nullable=False, server_default=""),
        sa.Column("enabled", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("known_skills", postgresql.JSONB(astext_type=sa.Text()), nullable=False,
                  server_default=sa.text("'[]'::jsonb")),
        sa.Column("installed_at", sa.String(), nullable=False),
        sa.Column("updated_at", sa.String(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("name", name="uq_plugins_name"),
    )
    op.add_column("skills", sa.Column("plugin_id", sa.String(), nullable=True))
    op.add_column("skills", sa.Column("source_hash", sa.String(), nullable=True))
    op.create_index("ix_skills_plugin_id", "skills", ["plugin_id"])


def downgrade() -> None:
    op.execute("DELETE FROM skills WHERE plugin_id IS NOT NULL")
    op.drop_index("ix_skills_plugin_id", table_name="skills")
    op.drop_column("skills", "source_hash")
    op.drop_column("skills", "plugin_id")
    op.drop_table("plugins")
