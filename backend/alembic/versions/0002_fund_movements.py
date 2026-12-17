"""Movimentações de fundos e previdência: tabela do imposto, plano e IOF.

Revision ID: 0002_fund_movements
Revises: 0001_initial_schema
Create Date: 2026-11-21 12:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0002_fund_movements"
down_revision: str | Sequence[str] | None = "0001_initial_schema"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("movements") as batch:
        batch.add_column(sa.Column("tax_regime", sa.String(length=16), nullable=True))
        batch.add_column(sa.Column("pension_plan", sa.String(length=4), nullable=True))
        batch.add_column(sa.Column("iof", sa.String(length=40), server_default="0", nullable=False))


def downgrade() -> None:
    with op.batch_alter_table("movements") as batch:
        batch.drop_column("iof")
        batch.drop_column("pension_plan")
        batch.drop_column("tax_regime")
