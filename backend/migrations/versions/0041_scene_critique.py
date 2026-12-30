"""Последний разбор сцены для писателя.
Старые сцены остаются без разбора до явного запуска.
"""

import sqlalchemy as sa
from alembic import op

revision = "0041"
down_revision = "0040"
branch_labels = None
depends_on = None


def upgrade() -> None:
    """Добавляет необязательный результат проверки."""
    op.add_column("scenes", sa.Column("critique", sa.JSON(), nullable=True))


def downgrade() -> None:
    """Возвращает прежний формат сцены."""
    op.drop_column("scenes", "critique")
