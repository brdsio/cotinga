"""Versão dos leitores que produziram os itens de cada documento guardado.

Revision ID: 0005_source_document_parsers_version
Revises: 0004_fund_redemption_terms
Create Date: 2026-11-23 15:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0005_source_document_parsers_version"
down_revision: str | Sequence[str] | None = "0004_fund_redemption_terms"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("source_documents") as batch:
        batch.add_column(sa.Column("parsers_version", sa.Integer(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("source_documents") as batch:
        batch.drop_column("parsers_version")
