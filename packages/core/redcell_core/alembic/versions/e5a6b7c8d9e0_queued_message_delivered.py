"""queued messages: keep a delivered message until its reply is done

Revision ID: e5a6b7c8d9e0
Revises: d4f5a6b7c8d9
Create Date: 2027-01-02
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "e5a6b7c8d9e0"
down_revision: Union[str, None] = "d4f5a6b7c8d9"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("queued_messages",
                  sa.Column("delivered", sa.Boolean(), nullable=False, server_default=sa.false()))


def downgrade() -> None:
    op.execute("DELETE FROM queued_messages WHERE delivered")
    op.drop_column("queued_messages", "delivered")
