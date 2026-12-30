"""add finding description, audit metadata, and finding_history table

Revision ID: c3e4f5a6b7c8
Revises: b2d3f4h5j6l7
Create Date: 2026-12-29
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "c3e4f5a6b7c8"
down_revision: Union[str, None] = "b2d3f4h5j6l7"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("findings", sa.Column("description", sa.Text(), nullable=True))
    op.add_column("findings", sa.Column("created_by", sa.String(), nullable=True))
    op.add_column("findings", sa.Column("updated_at", sa.String(), nullable=True))

    op.create_table(
        "finding_history",
        sa.Column("id", sa.String(), primary_key=True),
        sa.Column("finding_id", sa.String(), nullable=False),
        sa.Column("session_id", sa.String(), nullable=False),
        sa.Column("action", sa.String(), nullable=False),
        sa.Column("actor", sa.String(), nullable=False),
        sa.Column(
            "changes",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.Column("created_at", sa.String(), nullable=False),
    )
    op.create_index("ix_finding_history_finding_id", "finding_history", ["finding_id"])
    op.create_index("ix_finding_history_session_id", "finding_history", ["session_id"])
    op.create_index("ix_finding_history_finding_created", "finding_history", ["finding_id", "created_at"])


def downgrade() -> None:
    """Destructive: drops finding_history and description/created_by/updated_at."""
    op.drop_index("ix_finding_history_finding_created", table_name="finding_history")
    op.drop_index("ix_finding_history_session_id", table_name="finding_history")
    op.drop_index("ix_finding_history_finding_id", table_name="finding_history")
    op.drop_table("finding_history")

    op.drop_column("findings", "updated_at")
    op.drop_column("findings", "created_by")
    op.drop_column("findings", "description")
