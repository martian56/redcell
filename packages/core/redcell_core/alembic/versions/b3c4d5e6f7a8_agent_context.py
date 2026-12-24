"""agents and runs: context use, input and output tokens, cost; compaction records

Revision ID: b3c4d5e6f7a8
Revises: a2b3c4d5e6f7
Create Date: 2026-12-24
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "b3c4d5e6f7a8"
down_revision: Union[str, None] = "a2b3c4d5e6f7"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("agents", sa.Column("model", sa.String(), nullable=True))
    op.add_column("agents", sa.Column("context_tokens", sa.Integer(), nullable=True))
    op.add_column("agents", sa.Column("context_window", sa.Integer(), nullable=True))
    op.add_column("agents", sa.Column("context_estimated", sa.Boolean(), nullable=False, server_default=sa.false()))
    op.add_column("agents", sa.Column("input_tokens", sa.BigInteger(), nullable=False, server_default="0"))
    op.add_column("agents", sa.Column("output_tokens", sa.BigInteger(), nullable=False, server_default="0"))
    op.add_column("agents", sa.Column("cost_usd", sa.Float(), nullable=False, server_default="0"))
    op.add_column("agents", sa.Column("compactions", sa.Integer(), nullable=False, server_default="0"))
    op.add_column("runs", sa.Column("input_tokens", sa.BigInteger(), nullable=False, server_default="0"))
    op.add_column("runs", sa.Column("output_tokens", sa.BigInteger(), nullable=False, server_default="0"))
    op.create_table(
        "context_compactions",
        sa.Column("id", sa.String(), primary_key=True),
        sa.Column("run_id", sa.String(), nullable=False),
        sa.Column("session_id", sa.String(), nullable=False),
        sa.Column("agent_id", sa.String(), nullable=True),
        sa.Column("agent", sa.String(), nullable=False),
        sa.Column("trigger", sa.String(), nullable=False),
        sa.Column("method", sa.String(), nullable=False),
        sa.Column("focus", sa.Text(), nullable=True),
        sa.Column("model", sa.String(), nullable=True),
        sa.Column("tokens_before", sa.Integer(), nullable=False),
        sa.Column("tokens_after", sa.Integer(), nullable=False),
        sa.Column("window", sa.Integer(), nullable=True),
        sa.Column("messages_dropped", sa.Integer(), nullable=False),
        sa.Column("summary", sa.Text(), nullable=False),
        sa.Column("facts", sa.Text(), nullable=False),
        sa.Column("note", sa.Text(), nullable=True),
        sa.Column("cost_usd", sa.Float(), nullable=False),
        sa.Column("ts", sa.String(), nullable=False),
    )
    op.create_index("ix_context_compactions_run_id", "context_compactions", ["run_id"])
    op.create_index("ix_context_compactions_session_id", "context_compactions", ["session_id"])


def downgrade() -> None:
    op.drop_index("ix_context_compactions_session_id", table_name="context_compactions")
    op.drop_index("ix_context_compactions_run_id", table_name="context_compactions")
    op.drop_table("context_compactions")
    op.drop_column("runs", "output_tokens")
    op.drop_column("runs", "input_tokens")
    for name in ("compactions", "cost_usd", "output_tokens", "input_tokens", "context_estimated",
                 "context_window", "context_tokens", "model"):
        op.drop_column("agents", name)
