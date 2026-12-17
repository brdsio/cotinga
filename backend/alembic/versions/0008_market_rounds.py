"""Rodadas diárias de dados de mercado concluídas.

Revision ID: 0008_market_rounds
Revises: 0007_fund_tax_regimes
Create Date: 2026-11-28 19:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0008_market_rounds"
down_revision: str | Sequence[str] | None = "0007_fund_tax_regimes"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "market_rounds",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("query_date", sa.Date(), nullable=False),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("query_date", name="uq_market_rounds_query_date"),
    )


def downgrade() -> None:
    op.drop_table("market_rounds")
