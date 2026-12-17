"""Marcas do que cada sincronização conferiu: arquivos da B3 por ano,
documentos oficiais aplicados e base dos créditos reconhecidos.

Revision ID: 0006_sync_marks
Revises: 0005_source_document_parsers_version
Create Date: 2026-11-23 17:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0006_sync_marks"
down_revision: str | Sequence[str] | None = "0005_source_document_parsers_version"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("market_data_syncs") as batch:
        batch.add_column(sa.Column("official_marks", sa.String(), nullable=False, server_default="{}"))
        batch.add_column(sa.Column("documents_mark", sa.String(length=64), nullable=True))
        batch.add_column(sa.Column("credits_mark", sa.String(length=64), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("market_data_syncs") as batch:
        batch.drop_column("credits_mark")
        batch.drop_column("documents_mark")
        batch.drop_column("official_marks")
