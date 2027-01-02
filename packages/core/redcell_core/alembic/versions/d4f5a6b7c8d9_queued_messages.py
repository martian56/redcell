"""queued messages: operator messages that wait for the chat to finish its current reply

Revision ID: d4f5a6b7c8d9
Revises: c3e4f5a6b7c8
Create Date: 2027-01-02
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "d4f5a6b7c8d9"
down_revision: Union[str, None] = "c3e4f5a6b7c8"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "queued_messages",
        sa.Column("id", sa.String(), primary_key=True),
        sa.Column("run_id", sa.String(), nullable=False),
        sa.Column("text", sa.Text(), nullable=False),
        sa.Column("attachments", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("priority", sa.Boolean(), nullable=False),
        sa.Column("playbooks", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("ts", sa.String(), nullable=False),
    )
    op.create_index("ix_queued_messages_run_id", "queued_messages", ["run_id"])


def downgrade() -> None:
    op.drop_index("ix_queued_messages_run_id", table_name="queued_messages")
    op.drop_table("queued_messages")
