"""which plugin of a marketplace repository was installed

Revision ID: e4f5a6b7c8d9
Revises: b0c1d2e3f4a5
Create Date: 2026-12-24
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "e4f5a6b7c8d9"
down_revision: Union[str, None] = "b0c1d2e3f4a5"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("plugins", sa.Column("entry", sa.String(), nullable=False, server_default=""))


def downgrade() -> None:
    op.drop_column("plugins", "entry")
