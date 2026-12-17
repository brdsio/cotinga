"""Índices de referência: CDI (Banco Central) e Ibovespa (B3).

Revision ID: 0003_benchmark_quotes
Revises: 0002_fund_movements
Create Date: 2026-11-21 19:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0003_benchmark_quotes"
down_revision: str | Sequence[str] | None = "0002_fund_movements"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "benchmark_quotes",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("benchmark", sa.String(length=16), nullable=False),
        sa.Column("day", sa.Date(), nullable=False),
        sa.Column("value", sa.String(length=40), nullable=False),
        sa.Column("source", sa.String(length=32), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("benchmark", "day", name="uq_benchmark_quote_day"),
    )


def downgrade() -> None:
    op.drop_table("benchmark_quotes")
