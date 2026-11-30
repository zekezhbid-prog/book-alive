"""a scene's own star, set by the owner

Owner's notes 30.11.2026, item 118: the model's "vivid" mark is no longer shown; the owner
stars the scenes they like. The old mark stays in its column.

Revision ID: 0035
Revises: 0034
Create Date: 2026-12-01 04:00:00

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0035"
down_revision: str | Sequence[str] | None = "0034"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "scenes",
        sa.Column("starred", sa.Boolean(), nullable=False, server_default=sa.text("false")),
    )


def downgrade() -> None:
    op.drop_column("scenes", "starred")
