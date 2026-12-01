"""a scene keeps the shot plan of its last export

Owner's notes 30.11.2026, item 105: the episode's archive takes a scene's plan as it is and
asks the model only for the scenes without one.

Revision ID: 0036
Revises: 0035
Create Date: 2026-12-01 05:00:00

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0036"
down_revision: str | Sequence[str] | None = "0035"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "scenes",
        sa.Column("shot_plan", sa.JSON(), nullable=False, server_default=sa.text("'{}'")),
    )


def downgrade() -> None:
    op.drop_column("scenes", "shot_plan")
