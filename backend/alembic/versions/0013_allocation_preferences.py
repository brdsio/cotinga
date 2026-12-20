"""Classe de alocação escolhida por usuário e ativo."""

import sqlalchemy as sa

from alembic import op

revision = "0013_allocation_preferences"
down_revision = "0012_closed_funds"


def upgrade() -> None:
    op.create_table(
        "allocation_preferences",
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("instrument_id", sa.Integer(), sa.ForeignKey("instruments.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("allocation_class", sa.String(), nullable=True),
        sa.Column("version", sa.Integer(), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("allocation_preferences")
