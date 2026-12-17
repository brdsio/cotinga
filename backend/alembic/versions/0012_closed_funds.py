"""Fundo fechado, sem resgate, e a data prevista de encerramento.

Revision ID: 0012_closed_funds
Revises: 0011_more_institutions
Create Date: 2026-12-15 20:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0012_closed_funds"
down_revision: str | Sequence[str] | None = "0011_more_institutions"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("fund_redemption_terms") as batch:
        batch.add_column(sa.Column("closed", sa.Boolean(), nullable=False, server_default="0"))
        batch.add_column(sa.Column("closes_on", sa.Date(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("fund_redemption_terms") as batch:
        batch.drop_column("closes_on")
        batch.drop_column("closed")
