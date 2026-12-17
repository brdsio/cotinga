"""Listas de fundos listados da B3 (ETF de ações, de renda fixa e outros).

Revision ID: 0010_b3_listed_funds
Revises: 0009_movement_rates
Create Date: 2026-12-02 15:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0010_b3_listed_funds"
down_revision: str | Sequence[str] | None = "0009_movement_rates"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "b3_listed_funds",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("acronym", sa.String(length=12), nullable=False),
        sa.Column("fund_type", sa.String(length=24), nullable=False),
        sa.Column("fund_name", sa.String(length=300), nullable=False),
        sa.Column("trading_name", sa.String(length=60), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("acronym", "fund_type", name="uq_b3_listed_funds_acronym_type"),
    )
    op.create_index("ix_b3_listed_funds_acronym", "b3_listed_funds", ["acronym"])


def downgrade() -> None:
    op.drop_index("ix_b3_listed_funds_acronym", table_name="b3_listed_funds")
    op.drop_table("b3_listed_funds")
