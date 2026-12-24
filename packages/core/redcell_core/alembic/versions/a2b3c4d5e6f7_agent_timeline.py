"""agents: objective, start and finish times, outcome and findings count

Revision ID: a2b3c4d5e6f7
Revises: e4f5a6b7c8d9
Create Date: 2026-12-24
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "a2b3c4d5e6f7"
down_revision: Union[str, None] = "e4f5a6b7c8d9"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("agents", sa.Column("objective_id", sa.String(), nullable=True))
    op.add_column("agents", sa.Column("objective", sa.Text(), nullable=True))
    op.add_column("agents", sa.Column("started_at", sa.String(), nullable=True))
    op.add_column("agents", sa.Column("finished_at", sa.String(), nullable=True))
    op.add_column("agents", sa.Column("outcome", sa.Text(), nullable=True))
    op.add_column("agents", sa.Column("findings_count", sa.Integer(), nullable=True))


def downgrade() -> None:
    op.drop_column("agents", "findings_count")
    op.drop_column("agents", "outcome")
    op.drop_column("agents", "finished_at")
    op.drop_column("agents", "started_at")
    op.drop_column("agents", "objective")
    op.drop_column("agents", "objective_id")
