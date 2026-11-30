"""a scene remembers that the user ticked its pictures by hand

Owner's notes 30.11.2026, item 127: with every picture of a card unticked the card lacks a
reference, instead of the fixed rules picking pictures again. Older scenes start as not
chosen by hand: their pictures were picked by the rules or by the model.

Revision ID: 0034
Revises: 0033
Create Date: 2026-12-01 03:00:00

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0034"
down_revision: str | Sequence[str] | None = "0033"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "scenes",
        sa.Column(
            "references_chosen", sa.Boolean(), nullable=False, server_default=sa.text("false")
        ),
    )


def downgrade() -> None:
    op.drop_column("scenes", "references_chosen")
