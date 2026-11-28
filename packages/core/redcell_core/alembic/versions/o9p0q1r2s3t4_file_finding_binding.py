"""add finding_id to files for artifact binding

Revision ID: o9p0q1r2s3t4
Revises: n8o9p0q1r2s3
Create Date: 2026-11-28
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "o9p0q1r2s3t4"
down_revision: Union[str, None] = "n8o9p0q1r2s3"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("files", sa.Column("finding_id", sa.String(), nullable=True))
    op.create_index("ix_files_finding_id", "files", ["finding_id"])


def downgrade() -> None:
    op.drop_index("ix_files_finding_id", table_name="files")
    op.drop_column("files", "finding_id")
