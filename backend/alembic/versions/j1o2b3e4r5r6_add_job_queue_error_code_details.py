"""Add error_code and error_details to job_queue

Revision ID: j1o2b3e4r5r6
Revises: q3r4a5g6d7i8
Create Date: 2026-12-15
"""

from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "j1o2b3e4r5r6"
down_revision: Union[str, Sequence[str], None] = "q3r4a5g6d7i8"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("job_queue", sa.Column("error_code", sa.String(), nullable=True))
    op.add_column("job_queue", sa.Column("error_details", sa.JSON(), nullable=True))
    op.create_index("ix_job_queue_error_code", "job_queue", ["error_code"])


def downgrade() -> None:
    op.drop_index("ix_job_queue_error_code", table_name="job_queue")
    op.drop_column("job_queue", "error_details")
    op.drop_column("job_queue", "error_code")
