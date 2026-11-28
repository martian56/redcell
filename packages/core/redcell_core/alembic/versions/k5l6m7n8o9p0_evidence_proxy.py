"""evidence proxy columns on proxy_entries

Revision ID: k5l6m7n8o9p0
Revises: j4k5l6m7n8o9
Create Date: 2026-11-28
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "k5l6m7n8o9p0"
down_revision: Union[str, None] = "j4k5l6m7n8o9"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("proxy_entries", sa.Column("request_headers", sa.Text(), nullable=True))
    op.add_column("proxy_entries", sa.Column("request_body", sa.Text(), nullable=True))
    op.add_column("proxy_entries", sa.Column("response_headers", sa.Text(), nullable=True))
    op.add_column("proxy_entries", sa.Column("response_body", sa.Text(), nullable=True))
    op.add_column("proxy_entries", sa.Column("response_status", sa.Integer(), nullable=False, server_default="0"))
    op.add_column("proxy_entries", sa.Column("content_type", sa.String(), nullable=True))
    op.add_column("proxy_entries", sa.Column("finding_id", sa.String(), nullable=True))
    op.create_index("ix_proxy_entries_finding_id", "proxy_entries", ["finding_id"])


def downgrade() -> None:
    op.drop_index("ix_proxy_entries_finding_id", table_name="proxy_entries")
    op.drop_column("proxy_entries", "finding_id")
    op.drop_column("proxy_entries", "content_type")
    op.drop_column("proxy_entries", "response_status")
    op.drop_column("proxy_entries", "response_body")
    op.drop_column("proxy_entries", "response_headers")
    op.drop_column("proxy_entries", "request_body")
    op.drop_column("proxy_entries", "request_headers")
