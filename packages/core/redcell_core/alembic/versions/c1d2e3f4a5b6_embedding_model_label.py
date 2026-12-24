"""vectors of any length, labelled with the model that made them

Revision ID: c1d2e3f4a5b6
Revises: b0c1d2e3f4a5
Create Date: 2026-12-24
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "c1d2e3f4a5b6"
down_revision: Union[str, None] = "b0c1d2e3f4a5"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

TABLES = ("engagement_memories", "knowledge_entries")
OLD_MODEL = "openai/text-embedding-3-small"

OTHER_ENDPOINT = """
    EXISTS (SELECT 1 FROM app_settings
            WHERE llm->>'provider' = 'custom' OR coalesce(llm->>'api_base', '') <> '')
    OR EXISTS (SELECT 1 FROM provider_credentials WHERE provider_id = 'custom' OR coalesce(api_base, '') <> '')
    OR EXISTS (SELECT 1 FROM runs WHERE provider = 'custom')
    OR EXISTS (SELECT 1 FROM sessions WHERE provider = 'custom')
"""


def upgrade() -> None:
    for table in TABLES:
        op.execute(f"ALTER TABLE {table} ALTER COLUMN embedding TYPE vector")
        op.add_column(table, sa.Column("embedding_model", sa.String(), nullable=True))
        op.execute(f"UPDATE {table} SET embedding_model = '{OLD_MODEL}' "
                   f"WHERE embedding IS NOT NULL AND NOT ({OTHER_ENDPOINT})")


def downgrade() -> None:
    for table in TABLES:
        op.execute(f"UPDATE {table} SET embedding = NULL WHERE embedding IS NOT NULL "
                   f"AND (embedding_model IS DISTINCT FROM '{OLD_MODEL}' OR vector_dims(embedding) <> 1536)")
        op.drop_column(table, "embedding_model")
        op.execute(f"ALTER TABLE {table} ALTER COLUMN embedding TYPE vector(1536)")
