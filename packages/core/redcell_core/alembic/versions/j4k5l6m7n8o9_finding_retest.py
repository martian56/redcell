"""finding retest columns

Revision ID: j4k5l6m7n8o9
Revises: g1h2i3j4k5l6
Create Date: 2026-11-28
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "j4k5l6m7n8o9"
down_revision: Union[str, None] = "g1h2i3j4k5l6"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("findings", sa.Column("retest_status", sa.String(), nullable=True))
    op.add_column("findings", sa.Column("retest_at", sa.String(), nullable=True))
    op.add_column("findings", sa.Column("retest_evidence", sa.Text(), nullable=True))


def downgrade() -> None:
    op.drop_column("findings", "retest_evidence")
    op.drop_column("findings", "retest_at")
    op.drop_column("findings", "retest_status")
