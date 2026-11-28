"""coverage tracking table

Revision ID: h2i3j4k5l6m7
Revises: i3j4k5l6m7n8
Create Date: 2026-11-28
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "h2i3j4k5l6m7"
down_revision: Union[str, None] = "i3j4k5l6m7n8"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "coverage",
        sa.Column("id", sa.String(), primary_key=True),
        sa.Column("session_id", sa.String(), nullable=False),
        sa.Column("host_id", sa.String(), nullable=False),
        sa.Column("tool", sa.String(), nullable=False),
        sa.Column("hits", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("last_tested", sa.String(), nullable=False),
    )
    op.create_index("ix_coverage_session_id", "coverage", ["session_id"])
    op.create_index("ix_coverage_host_id", "coverage", ["host_id"])


def downgrade() -> None:
    op.drop_index("ix_coverage_host_id", table_name="coverage")
    op.drop_index("ix_coverage_session_id", table_name="coverage")
    op.drop_table("coverage")
