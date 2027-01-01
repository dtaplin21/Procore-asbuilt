"""baseline

Revision ID: 4b4d295677d1
Revises:
Create Date: 2026-02-17 14:49:23.005561

"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = "4b4d295677d1"
down_revision = "b1o2o3t4s5t6"
branch_labels = None
depends_on = None


_JQ_PROJECT_FK = "job_queue_project_id_fkey"


def upgrade() -> None:
    # Bootstrap already created job_queue. This revision only adds project_id.
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    if not inspector.has_table("job_queue"):
        return
    columns = {column["name"] for column in inspector.get_columns("job_queue")}
    if "project_id" not in columns:
        op.add_column("job_queue", sa.Column("project_id", sa.Integer(), nullable=False))
        op.create_foreign_key(
            _JQ_PROJECT_FK,
            "job_queue",
            "projects",
            ["project_id"],
            ["id"],
        )


def downgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    if not inspector.has_table("job_queue"):
        return
    columns = {column["name"] for column in inspector.get_columns("job_queue")}
    fks = {fk["name"] for fk in inspector.get_foreign_keys("job_queue")}
    if _JQ_PROJECT_FK in fks:
        op.drop_constraint(_JQ_PROJECT_FK, "job_queue", type_="foreignkey")
    if "project_id" in columns:
        op.drop_column("job_queue", "project_id")
