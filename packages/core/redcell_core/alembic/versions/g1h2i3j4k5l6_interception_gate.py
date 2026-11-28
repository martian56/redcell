"""interception gate for human-in-the-loop tool approval

Revision ID: g1h2i3j4k5l6
Revises: h2i3j4k5l6m7
Create Date: 2026-11-28
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision: str = "g1h2i3j4k5l6"
down_revision: Union[str, None] = "h2i3j4k5l6m7"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "interception_rules",
        sa.Column("id", sa.String(), primary_key=True),
        sa.Column("session_id", sa.String(), nullable=False),
        sa.Column("pattern", sa.String(), nullable=False),
        sa.Column("pattern_type", sa.String(), nullable=False, server_default="literal"),
        sa.Column("tool_filter", sa.String(), nullable=True),
        sa.Column("action", sa.String(), nullable=False, server_default="pause"),
        sa.Column("created_at", sa.String(), nullable=False),
    )
    op.create_index("ix_interception_rules_session_id", "interception_rules", ["session_id"])

    op.create_table(
        "interception_events",
        sa.Column("id", sa.String(), primary_key=True),
        sa.Column("run_id", sa.String(), nullable=False),
        sa.Column("session_id", sa.String(), nullable=False),
        sa.Column("agent_id", sa.String(), nullable=True),
        sa.Column("tool_name", sa.String(), nullable=False),
        sa.Column("arguments", JSONB(), nullable=False, server_default="{}"),
        sa.Column("rule_id", sa.String(), nullable=True),
        sa.Column("status", sa.String(), nullable=False, server_default="pending"),
        sa.Column("decided_by", sa.String(), nullable=True),
        sa.Column("decided_at", sa.String(), nullable=True),
        sa.Column("created_at", sa.String(), nullable=False),
    )
    op.create_index("ix_interception_events_run_id", "interception_events", ["run_id"])
    op.create_index("ix_interception_events_session_id", "interception_events", ["session_id"])
    op.create_index("ix_interception_events_status", "interception_events", ["status"])

    op.add_column("sessions", sa.Column("interception_mode", sa.String(), server_default="autonomous"))


def downgrade() -> None:
    op.drop_column("sessions", "interception_mode")
    op.drop_index("ix_interception_events_status", table_name="interception_events")
    op.drop_index("ix_interception_events_session_id", table_name="interception_events")
    op.drop_index("ix_interception_events_run_id", table_name="interception_events")
    op.drop_table("interception_events")
    op.drop_index("ix_interception_rules_session_id", table_name="interception_rules")
    op.drop_table("interception_rules")
