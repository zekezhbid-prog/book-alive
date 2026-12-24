"""one running analysis run per project, held by the database

Two quick clicks on "Find" could both pass the check for a running run and start two.
Runs still marked running from before are left as they are, except that only the newest of
each project keeps that mark (the server marks all of them interrupted on startup anyway).

Revision ID: 0039
Revises: 0038
Create Date: 2026-12-24 03:00:00

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0039"
down_revision: str | Sequence[str] | None = "0038"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute(
        """
        UPDATE analysis_runs SET status = 'failed', error = 'interrupted'
        WHERE status = 'running' AND id NOT IN (
            SELECT DISTINCT ON (project_id) id FROM analysis_runs
            WHERE status = 'running'
            ORDER BY project_id, created_at DESC
        )
        """
    )
    op.create_index(
        "uq_analysis_runs_one_running",
        "analysis_runs",
        ["project_id"],
        unique=True,
        postgresql_where=sa.text("status = 'running'"),
    )


def downgrade() -> None:
    op.drop_index("uq_analysis_runs_one_running", table_name="analysis_runs")
