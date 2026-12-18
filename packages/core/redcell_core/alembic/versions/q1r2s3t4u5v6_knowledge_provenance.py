"""add provenance columns to knowledge_entries for corpus ingestion

Revision ID: q1r2s3t4u5v6
Revises: p0q1r2s3t4u5
Create Date: 2026-12-18
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "q1r2s3t4u5v6"
down_revision: Union[str, None] = "p0q1r2s3t4u5"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("knowledge_entries", sa.Column("source", sa.String(), nullable=True))
    op.add_column("knowledge_entries", sa.Column("external_id", sa.String(), nullable=True))
    op.add_column("knowledge_entries", sa.Column("license", sa.String(), nullable=True))
    op.add_column("knowledge_entries", sa.Column("url", sa.String(), nullable=True))
    op.create_index("ix_knowledge_entries_source", "knowledge_entries", ["source"])


def downgrade() -> None:
    op.drop_index("ix_knowledge_entries_source", table_name="knowledge_entries")
    op.drop_column("knowledge_entries", "url")
    op.drop_column("knowledge_entries", "license")
    op.drop_column("knowledge_entries", "external_id")
    op.drop_column("knowledge_entries", "source")
