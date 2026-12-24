"""decisions and events: the agent they belong to, by id

Revision ID: c4d5e6f7a8b9
Revises: b3c4d5e6f7a8
Create Date: 2026-12-24
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "c4d5e6f7a8b9"
down_revision: Union[str, None] = "b3c4d5e6f7a8"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("decisions", sa.Column("agent_id", sa.String(), nullable=True))
    op.add_column("events", sa.Column("agent_id", sa.String(), nullable=True))


def downgrade() -> None:
    op.drop_column("events", "agent_id")
    op.drop_column("decisions", "agent_id")
