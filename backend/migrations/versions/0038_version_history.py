"""current version and history of version actions

Owner's notes 05.12.2026, items 163, 165: going to a version no longer makes a version, so
the project remembers which version it is on and what was done with versions. Existing
versions stay as they are; the history of an older book is told from its versions.

Revision ID: 0038
Revises: 0037
Create Date: 2026-12-06 03:00:00

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0038"
down_revision: str | Sequence[str] | None = "0037"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "projects",
        sa.Column("current_version_id", sa.String(32), nullable=False, server_default=""),
    )
    op.add_column(
        "projects",
        sa.Column("version_history", sa.JSON(), nullable=False, server_default=sa.text("'[]'")),
    )


def downgrade() -> None:
    op.drop_column("projects", "version_history")
    op.drop_column("projects", "current_version_id")
