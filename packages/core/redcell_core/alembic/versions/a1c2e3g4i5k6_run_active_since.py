"""runs: when the current active stretch began

Revision ID: a1c2e3g4i5k6
Revises: c4d5e6f7a8b9
Create Date: 2026-12-28
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "a1c2e3g4i5k6"
down_revision: Union[str, None] = "c4d5e6f7a8b9"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("runs", sa.Column("active_since", sa.String(), nullable=True))


def downgrade() -> None:
    op.drop_column("runs", "active_since")
