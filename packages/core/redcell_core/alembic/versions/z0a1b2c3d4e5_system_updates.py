"""system updates: history of in-app updates

Revision ID: z0a1b2c3d4e5
Revises: y9z0a1b2c3d4
Create Date: 2026-12-21
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "z0a1b2c3d4e5"
down_revision: Union[str, None] = "y9z0a1b2c3d4"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "system_updates",
        sa.Column("id", sa.String(), primary_key=True),
        sa.Column("from_version", sa.String(), nullable=False, server_default=""),
        sa.Column("to_version", sa.String(), nullable=False, server_default=""),
        sa.Column("started_by", sa.String(), nullable=False, server_default=""),
        sa.Column("status", sa.String(), nullable=False, server_default="running"),
        sa.Column("error", sa.Text(), nullable=True),
        sa.Column("steps", postgresql.JSONB(astext_type=sa.Text()), nullable=False,
                  server_default=sa.text("'[]'::jsonb")),
        sa.Column("started_at", sa.String(), nullable=False),
        sa.Column("finished_at", sa.String(), nullable=True),
    )
    op.create_index("ix_system_updates_started_at", "system_updates", ["started_at"])


def downgrade() -> None:
    op.drop_index("ix_system_updates_started_at", table_name="system_updates")
    op.drop_table("system_updates")
