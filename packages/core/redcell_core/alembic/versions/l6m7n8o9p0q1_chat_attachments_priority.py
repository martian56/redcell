"""chat attachments and priority

Revision ID: l6m7n8o9p0q1
Revises: k5l6m7n8o9p0
Create Date: 2026-11-28
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision: str = "l6m7n8o9p0q1"
down_revision: Union[str, None] = "k5l6m7n8o9p0"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("chat_messages", sa.Column("attachments", JSONB(), nullable=True))
    op.add_column("chat_messages", sa.Column("priority", sa.Boolean(), nullable=False, server_default="false"))


def downgrade() -> None:
    op.drop_column("chat_messages", "priority")
    op.drop_column("chat_messages", "attachments")
