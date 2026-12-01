"""pictures that show one's own style

Owner's notes 30.11.2026, item 116: samples put on the paperclip of one's own style go with
every drawing while that style is chosen.

Revision ID: 0037
Revises: 0036
Create Date: 2026-12-01 06:00:00

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0037"
down_revision: str | Sequence[str] | None = "0036"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "projects",
        sa.Column("style_sample_ids", sa.JSON(), nullable=False, server_default=sa.text("'[]'")),
    )


def downgrade() -> None:
    op.drop_column("projects", "style_sample_ids")
