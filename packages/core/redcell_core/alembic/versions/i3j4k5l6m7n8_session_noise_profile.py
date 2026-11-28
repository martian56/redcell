"""add noise_profile to sessions

Revision ID: i3j4k5l6m7n8
Revises: a1b2c3d4e5f6
Create Date: 2026-11-28
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "i3j4k5l6m7n8"
down_revision: Union[str, None] = "a1b2c3d4e5f6"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("sessions", sa.Column("noise_profile", sa.String(), nullable=False, server_default="balanced"))


def downgrade() -> None:
    op.drop_column("sessions", "noise_profile")
