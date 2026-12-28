"""runs: when the current active stretch began

Revision ID: a1c2e3g4i5k6
Revises: c4d5e6f7a8b9
Create Date: 2026-12-28
"""

import datetime as dt
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "a1c2e3g4i5k6"
down_revision: Union[str, None] = "c4d5e6f7a8b9"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("runs", sa.Column("active_since", sa.String(), nullable=True))
    # Runs already going have no recorded start for this stretch: count them from the upgrade on.
    runs = sa.table("runs", sa.column("status", sa.String), sa.column("active_since", sa.String))
    op.execute(runs.update().where(runs.c.status == "running")
               .values(active_since=dt.datetime.now(dt.UTC).isoformat()))


def downgrade() -> None:
    op.drop_column("runs", "active_since")
