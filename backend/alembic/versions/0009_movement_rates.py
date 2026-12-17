"""Taxa de cada compra de um título bancário do mercado secundário.

Revision ID: 0009_movement_rates
Revises: 0008_market_rounds
Create Date: 2026-11-28 21:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0009_movement_rates"
down_revision: str | Sequence[str] | None = "0008_market_rounds"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("movements") as batch:
        batch.add_column(sa.Column("rate", sa.String(length=40), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("movements") as batch:
        batch.drop_column("rate")
