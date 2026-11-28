"""engagement memory and knowledge base with pgvector

Revision ID: m7n8o9p0q1r2
Revises: l6m7n8o9p0q1
Create Date: 2026-11-28
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision: str = "m7n8o9p0q1r2"
down_revision: Union[str, None] = "l6m7n8o9p0q1"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute("CREATE EXTENSION IF NOT EXISTS vector")

    op.execute("""
        CREATE TABLE engagement_memories (
            id VARCHAR PRIMARY KEY,
            session_id VARCHAR NOT NULL,
            run_id VARCHAR NOT NULL,
            summary TEXT NOT NULL,
            category VARCHAR NOT NULL DEFAULT 'general',
            tags JSONB NOT NULL DEFAULT '[]',
            embedding vector(1536),
            created_at VARCHAR NOT NULL
        )
    """)
    op.create_index("ix_engagement_memories_session_id", "engagement_memories", ["session_id"])
    op.create_index("ix_engagement_memories_run_id", "engagement_memories", ["run_id"])

    op.execute("""
        CREATE TABLE knowledge_entries (
            id VARCHAR PRIMARY KEY,
            content TEXT NOT NULL,
            category VARCHAR NOT NULL DEFAULT 'technique',
            tags JSONB NOT NULL DEFAULT '[]',
            source_sessions JSONB NOT NULL DEFAULT '[]',
            confidence FLOAT NOT NULL DEFAULT 1.0,
            embedding vector(1536),
            created_at VARCHAR NOT NULL,
            updated_at VARCHAR NOT NULL
        )
    """)
    op.create_index("ix_knowledge_entries_category", "knowledge_entries", ["category"])


def downgrade() -> None:
    op.drop_index("ix_knowledge_entries_category", table_name="knowledge_entries")
    op.drop_table("knowledge_entries")
    op.drop_index("ix_engagement_memories_run_id", table_name="engagement_memories")
    op.drop_index("ix_engagement_memories_session_id", table_name="engagement_memories")
    op.drop_table("engagement_memories")
