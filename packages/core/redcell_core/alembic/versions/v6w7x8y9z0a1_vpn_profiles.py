"""vpn profiles, the session vpn choice and server vpn readiness

Revision ID: v6w7x8y9z0a1
Revises: u5v6w7x8y9z0
Create Date: 2026-12-19
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision: str = "v6w7x8y9z0a1"
down_revision: Union[str, None] = "u5v6w7x8y9z0"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "vpn_profiles",
        sa.Column("id", sa.String(), primary_key=True),
        sa.Column("name", sa.String(), nullable=False),
        sa.Column("kind", sa.String(), nullable=False),
        sa.Column("config_ref", sa.Text(), nullable=False),
        sa.Column("username", sa.String(), nullable=True),
        sa.Column("secret_ref", sa.Text(), nullable=True),
        sa.Column("summary", JSONB(), nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("status", sa.String(), nullable=False, server_default="unchecked"),
        sa.Column("last_check", sa.String(), nullable=True),
        sa.Column("last_error", sa.Text(), nullable=True),
        sa.Column("tunnel_ip", sa.String(), nullable=True),
        sa.Column("routes", JSONB(), nullable=True),
        sa.Column("created_at", sa.String(), nullable=False),
    )
    op.add_column("sessions", sa.Column("vpn_profile_id", sa.String(), nullable=True))
    op.add_column("sessions", sa.Column("vpn_state", JSONB(), nullable=True))
    op.create_check_constraint("ck_sessions_proxy_or_vpn", "sessions",
                               "proxy_id IS NULL OR vpn_profile_id IS NULL")
    op.add_column("servers", sa.Column("vpn_ready", sa.Boolean(), nullable=True))


def downgrade() -> None:
    op.drop_column("servers", "vpn_ready")
    op.drop_constraint("ck_sessions_proxy_or_vpn", "sessions", type_="check")
    op.drop_column("sessions", "vpn_state")
    op.drop_column("sessions", "vpn_profile_id")
    op.drop_table("vpn_profiles")
