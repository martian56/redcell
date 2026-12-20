"""target artifacts: what runs place on targets and whether it was cleaned up

Revision ID: y9z0a1b2c3d4
Revises: x8y9z0a1b2c3
Create Date: 2026-12-20
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "y9z0a1b2c3d4"
down_revision: Union[str, None] = "x8y9z0a1b2c3"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "target_artifacts",
        sa.Column("id", sa.String(), primary_key=True),
        sa.Column("session_id", sa.String(), nullable=False),
        sa.Column("run_id", sa.String(), nullable=True),
        sa.Column("kind", sa.String(), nullable=False, server_default="file"),
        sa.Column("host", sa.String(), nullable=False, server_default=""),
        sa.Column("location", sa.String(), nullable=False, server_default=""),
        sa.Column("description", sa.Text(), nullable=False, server_default=""),
        sa.Column("cleanup", sa.Text(), nullable=True),
        sa.Column("check_url", sa.String(), nullable=True),
        sa.Column("source", sa.String(), nullable=False, server_default="agent"),
        sa.Column("status", sa.String(), nullable=False, server_default="present"),
        sa.Column("note", sa.Text(), nullable=True),
        sa.Column("created_at", sa.String(), nullable=False),
        sa.Column("removed_at", sa.String(), nullable=True),
    )
    op.create_index("ix_target_artifacts_session_id", "target_artifacts", ["session_id"])


def downgrade() -> None:
    op.drop_index("ix_target_artifacts_session_id", table_name="target_artifacts")
    op.drop_table("target_artifacts")
