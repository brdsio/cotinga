"""Cria o esquema do Cotinga e o catálogo inicial de instituições.

Revision ID: 0001_initial_schema
Revises:
Create Date: 2026-11-19 10:29:50.663230
"""

from collections.abc import Sequence
from datetime import UTC, datetime

import sqlalchemy as sa

from alembic import op

revision: str = "0001_initial_schema"
down_revision: str | Sequence[str] | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# The catalog as of this revision (id, name, normalized name, aliases, CNPJ on
# brokerage notes). Later changes go in new data migrations.
CATALOG = (
    ("btg-pactual", "BTG Pactual", "btg pactual", "BTG", "43815158000122"),
    ("xp", "XP", "xp", "", "02332886000104"),
    ("agora", "Ágora", "agora", "", "74014747000135"),
)


def upgrade() -> None:
    op.create_table(
        "listed_securities",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("market", sa.String(length=16), nullable=False),
        sa.Column("ticker", sa.String(length=32), nullable=False),
        sa.Column("isin", sa.String(length=12), nullable=False),
        sa.Column("name", sa.String(length=32), nullable=False),
        sa.Column("specification", sa.String(length=16), nullable=False),
        sa.Column("bdi", sa.String(length=2), nullable=False),
        sa.Column("first_trade_date", sa.Date(), nullable=False),
        sa.Column("last_trade_date", sa.Date(), nullable=False),
        sa.Column("first_close", sa.String(length=40), nullable=False),
        sa.Column("last_close", sa.String(length=40), nullable=False),
        sa.Column("successor_ticker", sa.String(length=32), nullable=True),
        sa.Column("successor_basis", sa.String(length=16), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("market", "ticker", "isin", name="uq_listed_security_code"),
    )
    with op.batch_alter_table("listed_securities", schema=None) as batch_op:
        batch_op.create_index(batch_op.f("ix_listed_securities_ticker"), ["ticker"], unique=False)

    op.create_table(
        "listed_security_years",
        sa.Column("year", sa.Integer(), nullable=False),
        sa.Column("through", sa.Date(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("year"),
    )
    op.create_table(
        "source_documents",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("document_key", sa.String(length=200), nullable=False),
        sa.Column("source", sa.String(length=32), nullable=False),
        sa.Column("url", sa.String(length=1000), nullable=False),
        sa.Column("content_type", sa.String(length=80), nullable=False),
        sa.Column("content", sa.LargeBinary(), nullable=True),
        sa.Column("sha256", sa.String(length=64), nullable=True),
        sa.Column("issuer", sa.String(length=20), nullable=True),
        sa.Column("reference_date", sa.Date(), nullable=True),
        sa.Column("isins", sa.String(), server_default=";", nullable=False),
        sa.Column("parsed_json", sa.String(), server_default="[]", nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("error", sa.String(length=500), nullable=True),
        sa.Column("fetched_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("document_key", name="uq_source_document_key"),
    )
    with op.batch_alter_table("source_documents", schema=None) as batch_op:
        batch_op.create_index(batch_op.f("ix_source_documents_issuer"), ["issuer"], unique=False)

    op.create_table(
        "users",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("name", sa.String(length=120), nullable=False),
        sa.Column("email", sa.String(length=320), nullable=False),
        sa.Column("password_hash", sa.String(length=255), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    with op.batch_alter_table("users", schema=None) as batch_op:
        batch_op.create_index(batch_op.f("ix_users_email"), ["email"], unique=True)

    op.create_table(
        "institutions",
        sa.Column("id", sa.String(length=80), nullable=False),
        sa.Column("owner_user_id", sa.Integer(), nullable=True),
        sa.Column("name", sa.String(length=160), nullable=False),
        sa.Column("normalized_name", sa.String(length=160), nullable=False),
        sa.Column("search_aliases", sa.String(length=320), nullable=False),
        sa.Column("default_currency", sa.String(length=3), nullable=False),
        sa.Column("tax_id", sa.String(length=14), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["owner_user_id"],
            ["users.id"],
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("owner_user_id", "normalized_name", name="uq_institution_owner_name"),
    )
    with op.batch_alter_table("institutions", schema=None) as batch_op:
        batch_op.create_index(batch_op.f("ix_institutions_owner_user_id"), ["owner_user_id"], unique=False)

    op.create_table(
        "instruments",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("market", sa.String(length=16), nullable=False),
        sa.Column("ticker", sa.String(length=32), nullable=False),
        sa.Column("currency", sa.String(length=3), nullable=False),
        sa.Column("asset_class", sa.String(length=24), server_default="equity", nullable=False),
        sa.Column("instrument_type", sa.String(), nullable=True),
        sa.Column("classification_source", sa.String(), nullable=True),
        sa.Column("classification_updated_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("classification_checked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("classification_confirmed_by", sa.Integer(), nullable=True),
        sa.Column("yahoo_quote_type", sa.String(), nullable=True),
        sa.Column("external_id", sa.String(), nullable=True),
        sa.Column("isin", sa.String(), nullable=True),
        sa.Column("name", sa.String(), nullable=True),
        sa.Column("metadata_json", sa.String(), server_default="{}", nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["classification_confirmed_by"],
            ["users.id"],
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("market", "ticker", name="uq_instrument_market_ticker"),
    )
    op.create_table(
        "note_security_tickers",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("specification", sa.String(length=200), nullable=False),
        sa.Column("ticker", sa.String(length=12), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("user_id", "specification", name="uq_note_security_ticker"),
    )
    with op.batch_alter_table("note_security_tickers", schema=None) as batch_op:
        batch_op.create_index(batch_op.f("ix_note_security_tickers_user_id"), ["user_id"], unique=False)

    op.create_table(
        "portfolios",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("name", sa.String(length=120), nullable=False),
        sa.Column("normalized_name", sa.String(length=120), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("user_id", "normalized_name", name="uq_portfolio_user_name"),
    )
    with op.batch_alter_table("portfolios", schema=None) as batch_op:
        batch_op.create_index(batch_op.f("ix_portfolios_user_id"), ["user_id"], unique=False)

    op.create_table(
        "user_sessions",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("token_hash", sa.String(length=64), nullable=False),
        sa.Column("csrf_token_hash", sa.String(length=64), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    with op.batch_alter_table("user_sessions", schema=None) as batch_op:
        batch_op.create_index(batch_op.f("ix_user_sessions_expires_at"), ["expires_at"], unique=False)
        batch_op.create_index(batch_op.f("ix_user_sessions_token_hash"), ["token_hash"], unique=True)
        batch_op.create_index(batch_op.f("ix_user_sessions_user_id"), ["user_id"], unique=False)

    op.create_table(
        "corporate_actions",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("instrument_id", sa.Integer(), nullable=False),
        sa.Column("target_instrument_id", sa.Integer(), nullable=True),
        sa.Column("event_type", sa.String(length=32), nullable=False),
        sa.Column("source", sa.String(length=32), nullable=False),
        sa.Column("source_event_id", sa.String(length=160), nullable=False),
        sa.Column("reported_date", sa.Date(), nullable=True),
        sa.Column("eligibility_date", sa.Date(), nullable=True),
        sa.Column("distribution_type", sa.String(length=24), nullable=True),
        sa.Column("ex_date", sa.Date(), nullable=True),
        sa.Column("effective_date", sa.Date(), nullable=True),
        sa.Column("payment_date", sa.Date(), nullable=True),
        sa.Column("amount_per_share", sa.String(length=40), nullable=True),
        sa.Column("withholding_per_share", sa.String(length=40), nullable=True),
        sa.Column("currency", sa.String(length=3), nullable=True),
        sa.Column("ratio_numerator", sa.String(length=40), nullable=True),
        sa.Column("ratio_denominator", sa.String(length=40), nullable=True),
        sa.Column("raw_data", sa.Text(), nullable=False),
        sa.Column("status", sa.String(length=16), server_default="active", nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "(event_type = 'cash_distribution' AND amount_per_share IS NOT NULL AND currency IS NOT NULL AND ratio_numerator IS NULL AND ratio_denominator IS NULL) OR (event_type IN ('split', 'reverse_split', 'stock_bonus') AND amount_per_share IS NULL AND ratio_numerator IS NOT NULL AND ratio_denominator IS NOT NULL)",
            name="ck_corporate_action_fields",
        ),
        sa.ForeignKeyConstraint(
            ["instrument_id"],
            ["instruments.id"],
        ),
        sa.ForeignKeyConstraint(
            ["target_instrument_id"],
            ["instruments.id"],
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("instrument_id", "source", "source_event_id", name="uq_corporate_action_source_event"),
    )
    with op.batch_alter_table("corporate_actions", schema=None) as batch_op:
        batch_op.create_index(batch_op.f("ix_corporate_actions_effective_date"), ["effective_date"], unique=False)
        batch_op.create_index(batch_op.f("ix_corporate_actions_ex_date"), ["ex_date"], unique=False)
        batch_op.create_index(batch_op.f("ix_corporate_actions_instrument_id"), ["instrument_id"], unique=False)

    op.create_table(
        "current_quotes",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("instrument_id", sa.Integer(), nullable=False),
        sa.Column("price", sa.String(length=40), nullable=False),
        sa.Column("quoted_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("currency", sa.String(length=3), nullable=False),
        sa.Column("source", sa.String(length=32), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["instrument_id"],
            ["instruments.id"],
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("instrument_id", name="uq_current_quote_instrument"),
    )
    with op.batch_alter_table("current_quotes", schema=None) as batch_op:
        batch_op.create_index(batch_op.f("ix_current_quotes_instrument_id"), ["instrument_id"], unique=False)

    op.create_table(
        "daily_prices",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("instrument_id", sa.Integer(), nullable=False),
        sa.Column("trading_date", sa.Date(), nullable=False),
        sa.Column("close", sa.String(length=40), nullable=False),
        sa.Column("open", sa.String(length=40), nullable=True),
        sa.Column("high", sa.String(length=40), nullable=True),
        sa.Column("low", sa.String(length=40), nullable=True),
        sa.Column("adjustment_basis", sa.String(length=32), server_default="unknown", nullable=False),
        sa.Column("basis_date", sa.Date(), nullable=True),
        sa.Column("raw_data", sa.String(), nullable=True),
        sa.Column("currency", sa.String(length=3), nullable=False),
        sa.Column("source", sa.String(length=32), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["instrument_id"],
            ["instruments.id"],
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("instrument_id", "trading_date", name="uq_daily_price_instrument_date"),
    )
    with op.batch_alter_table("daily_prices", schema=None) as batch_op:
        batch_op.create_index(batch_op.f("ix_daily_prices_instrument_id"), ["instrument_id"], unique=False)
        batch_op.create_index(batch_op.f("ix_daily_prices_trading_date"), ["trading_date"], unique=False)

    op.create_table(
        "investment_accounts",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("institution_id", sa.String(), nullable=True),
        sa.Column("default_currency", sa.String(length=3), nullable=False),
        sa.Column("nickname", sa.String(length=120), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["institution_id"],
            ["institutions.id"],
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    with op.batch_alter_table("investment_accounts", schema=None) as batch_op:
        batch_op.create_index(batch_op.f("ix_investment_accounts_institution_id"), ["institution_id"], unique=False)
        batch_op.create_index(batch_op.f("ix_investment_accounts_user_id"), ["user_id"], unique=False)

    op.create_table(
        "market_data_syncs",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("instrument_id", sa.Integer(), nullable=False),
        sa.Column("covered_from", sa.Date(), nullable=True),
        sa.Column("covered_through", sa.Date(), nullable=True),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("last_error", sa.String(length=500), nullable=True),
        sa.Column("last_attempt_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_success_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("missing_dates", sa.String(), server_default="[]", nullable=False),
        sa.Column("stage", sa.String(length=32), nullable=True),
        sa.Column("stage_detail", sa.String(length=200), nullable=True),
        sa.Column("progress_done", sa.Integer(), nullable=True),
        sa.Column("progress_total", sa.Integer(), nullable=True),
        sa.Column("last_full_sync_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(
            ["instrument_id"],
            ["instruments.id"],
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("instrument_id", name="uq_market_data_sync_instrument"),
    )
    with op.batch_alter_table("market_data_syncs", schema=None) as batch_op:
        batch_op.create_index(batch_op.f("ix_market_data_syncs_instrument_id"), ["instrument_id"], unique=False)

    op.create_table(
        "brokerage_notes",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("investment_account_id", sa.Integer(), nullable=False),
        sa.Column("broker_tax_id", sa.String(length=14), nullable=False),
        sa.Column("note_number", sa.String(length=32), nullable=False),
        sa.Column("trading_date", sa.Date(), nullable=False),
        sa.Column("settlement_date", sa.Date(), nullable=True),
        sa.Column("operations_value", sa.String(length=40), nullable=False),
        sa.Column("costs", sa.String(length=40), nullable=False),
        sa.Column("withholding_tax", sa.String(length=40), nullable=False),
        sa.Column("net_amount", sa.String(length=40), nullable=False),
        sa.Column("source", sa.String(length=32), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["investment_account_id"],
            ["investment_accounts.id"],
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("user_id", "broker_tax_id", "note_number", name="uq_brokerage_note_number"),
    )
    with op.batch_alter_table("brokerage_notes", schema=None) as batch_op:
        batch_op.create_index(
            batch_op.f("ix_brokerage_notes_investment_account_id"), ["investment_account_id"], unique=False
        )
        batch_op.create_index(batch_op.f("ix_brokerage_notes_user_id"), ["user_id"], unique=False)

    op.create_table(
        "corporate_action_credits",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("corporate_action_id", sa.Integer(), nullable=False),
        sa.Column("portfolio_id", sa.Integer(), nullable=False),
        sa.Column("investment_account_id", sa.Integer(), nullable=False),
        sa.Column("credited_date", sa.Date(), nullable=False),
        sa.Column("amount", sa.String(length=40), nullable=False),
        sa.Column("gross_amount", sa.String(length=40), nullable=True),
        sa.Column("withholding", sa.String(length=40), nullable=True),
        sa.Column("eligible_quantity", sa.String(length=40), nullable=True),
        sa.Column("note", sa.String(length=1000), nullable=True),
        sa.Column("receipt_account_id", sa.Integer(), nullable=True),
        sa.Column("event_fingerprint", sa.String(length=64), nullable=True),
        sa.Column("reconciliation_status", sa.String(length=24), server_default="confirmed", nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("currency", sa.String(length=3), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["corporate_action_id"],
            ["corporate_actions.id"],
        ),
        sa.ForeignKeyConstraint(
            ["investment_account_id"],
            ["investment_accounts.id"],
        ),
        sa.ForeignKeyConstraint(
            ["portfolio_id"],
            ["portfolios.id"],
        ),
        sa.ForeignKeyConstraint(
            ["receipt_account_id"],
            ["investment_accounts.id"],
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "corporate_action_id", "portfolio_id", "investment_account_id", name="uq_action_credit_scope"
        ),
    )
    op.create_table(
        "corporate_action_evidence",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("corporate_action_id", sa.Integer(), nullable=False),
        sa.Column("source_document_id", sa.Integer(), nullable=False),
        sa.Column("reference", sa.String(length=160), nullable=False),
        sa.Column("values_json", sa.String(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["corporate_action_id"],
            ["corporate_actions.id"],
        ),
        sa.ForeignKeyConstraint(
            ["source_document_id"],
            ["source_documents.id"],
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "corporate_action_id", "source_document_id", "reference", name="uq_corporate_action_evidence"
        ),
    )
    with op.batch_alter_table("corporate_action_evidence", schema=None) as batch_op:
        batch_op.create_index(
            batch_op.f("ix_corporate_action_evidence_corporate_action_id"), ["corporate_action_id"], unique=False
        )
        batch_op.create_index(batch_op.f("ix_corporate_action_evidence_reference"), ["reference"], unique=False)
        batch_op.create_index(
            batch_op.f("ix_corporate_action_evidence_source_document_id"), ["source_document_id"], unique=False
        )

    op.create_table(
        "corporate_action_revisions",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("corporate_action_id", sa.Integer(), nullable=False),
        sa.Column("before_snapshot", sa.String(), nullable=True),
        sa.Column("after_snapshot", sa.String(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["corporate_action_id"],
            ["corporate_actions.id"],
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    with op.batch_alter_table("corporate_action_revisions", schema=None) as batch_op:
        batch_op.create_index(
            batch_op.f("ix_corporate_action_revisions_corporate_action_id"), ["corporate_action_id"], unique=False
        )

    op.create_table(
        "distribution_receipt_revisions",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("credit_id", sa.Integer(), nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("before_snapshot", sa.String(), nullable=True),
        sa.Column("after_snapshot", sa.String(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["credit_id"],
            ["corporate_action_credits.id"],
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    with op.batch_alter_table("distribution_receipt_revisions", schema=None) as batch_op:
        batch_op.create_index(batch_op.f("ix_distribution_receipt_revisions_credit_id"), ["credit_id"], unique=False)

    op.create_table(
        "movements",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("instrument_id", sa.Integer(), nullable=False),
        sa.Column("portfolio_id", sa.Integer(), nullable=False),
        sa.Column("investment_account_id", sa.Integer(), nullable=False),
        sa.Column("submission_id", sa.String(length=64), nullable=False),
        sa.Column("movement_date", sa.Date(), nullable=False),
        sa.Column("movement_type", sa.String(length=16), server_default="buy", nullable=False),
        sa.Column("quantity", sa.String(length=40), nullable=False),
        sa.Column("unit_price", sa.String(length=40), nullable=False),
        sa.Column("fees", sa.String(length=40), nullable=False),
        sa.Column("withholding_tax", sa.String(length=40), server_default="0", nullable=False),
        sa.Column("day_trade", sa.Boolean(), server_default="0", nullable=False),
        sa.Column("short_sale", sa.Boolean(), server_default="0", nullable=False),
        sa.Column("brokerage_note_id", sa.Integer(), nullable=True),
        sa.Column("market_check", sa.String(length=16), nullable=True),
        sa.Column("market_check_note", sa.String(length=300), nullable=True),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("quantity > '0'", name="ck_trade_quantity_positive"),
        sa.ForeignKeyConstraint(
            ["brokerage_note_id"],
            ["brokerage_notes.id"],
        ),
        sa.ForeignKeyConstraint(
            ["instrument_id"],
            ["instruments.id"],
        ),
        sa.ForeignKeyConstraint(
            ["investment_account_id"],
            ["investment_accounts.id"],
        ),
        sa.ForeignKeyConstraint(
            ["portfolio_id"],
            ["portfolios.id"],
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("user_id", "submission_id", name="uq_trade_user_submission"),
    )
    with op.batch_alter_table("movements", schema=None) as batch_op:
        batch_op.create_index(batch_op.f("ix_movements_brokerage_note_id"), ["brokerage_note_id"], unique=False)
        batch_op.create_index(batch_op.f("ix_movements_instrument_id"), ["instrument_id"], unique=False)
        batch_op.create_index(batch_op.f("ix_movements_investment_account_id"), ["investment_account_id"], unique=False)
        batch_op.create_index(batch_op.f("ix_movements_movement_date"), ["movement_date"], unique=False)
        batch_op.create_index(batch_op.f("ix_movements_portfolio_id"), ["portfolio_id"], unique=False)
        batch_op.create_index(batch_op.f("ix_movements_user_id"), ["user_id"], unique=False)

    op.create_table(
        "movement_revisions",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("movement_id", sa.Integer(), nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("action", sa.String(length=16), nullable=False),
        sa.Column("before_snapshot", sa.String(), nullable=False),
        sa.Column("after_snapshot", sa.String(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["movement_id"],
            ["movements.id"],
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    with op.batch_alter_table("movement_revisions", schema=None) as batch_op:
        batch_op.create_index(batch_op.f("ix_movement_revisions_movement_id"), ["movement_id"], unique=False)
        batch_op.create_index(batch_op.f("ix_movement_revisions_user_id"), ["user_id"], unique=False)

    now = datetime.now(UTC)
    op.bulk_insert(
        sa.table(
            "institutions",
            sa.column("id", sa.String),
            sa.column("name", sa.String),
            sa.column("normalized_name", sa.String),
            sa.column("search_aliases", sa.String),
            sa.column("default_currency", sa.String),
            sa.column("tax_id", sa.String),
            sa.column("created_at", sa.DateTime(timezone=True)),
        ),
        [
            {
                "id": identifier,
                "name": name,
                "normalized_name": normalized,
                "search_aliases": aliases,
                "default_currency": "BRL",
                "tax_id": tax_id,
                "created_at": now,
            }
            for identifier, name, normalized, aliases, tax_id in CATALOG
        ],
    )


def downgrade() -> None:
    with op.batch_alter_table("movement_revisions", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_movement_revisions_user_id"))
        batch_op.drop_index(batch_op.f("ix_movement_revisions_movement_id"))

    op.drop_table("movement_revisions")
    with op.batch_alter_table("movements", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_movements_user_id"))
        batch_op.drop_index(batch_op.f("ix_movements_portfolio_id"))
        batch_op.drop_index(batch_op.f("ix_movements_movement_date"))
        batch_op.drop_index(batch_op.f("ix_movements_investment_account_id"))
        batch_op.drop_index(batch_op.f("ix_movements_instrument_id"))
        batch_op.drop_index(batch_op.f("ix_movements_brokerage_note_id"))

    op.drop_table("movements")
    with op.batch_alter_table("distribution_receipt_revisions", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_distribution_receipt_revisions_credit_id"))

    op.drop_table("distribution_receipt_revisions")
    with op.batch_alter_table("corporate_action_revisions", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_corporate_action_revisions_corporate_action_id"))

    op.drop_table("corporate_action_revisions")
    with op.batch_alter_table("corporate_action_evidence", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_corporate_action_evidence_source_document_id"))
        batch_op.drop_index(batch_op.f("ix_corporate_action_evidence_reference"))
        batch_op.drop_index(batch_op.f("ix_corporate_action_evidence_corporate_action_id"))

    op.drop_table("corporate_action_evidence")
    op.drop_table("corporate_action_credits")
    with op.batch_alter_table("brokerage_notes", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_brokerage_notes_user_id"))
        batch_op.drop_index(batch_op.f("ix_brokerage_notes_investment_account_id"))

    op.drop_table("brokerage_notes")
    with op.batch_alter_table("market_data_syncs", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_market_data_syncs_instrument_id"))

    op.drop_table("market_data_syncs")
    with op.batch_alter_table("investment_accounts", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_investment_accounts_user_id"))
        batch_op.drop_index(batch_op.f("ix_investment_accounts_institution_id"))

    op.drop_table("investment_accounts")
    with op.batch_alter_table("daily_prices", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_daily_prices_trading_date"))
        batch_op.drop_index(batch_op.f("ix_daily_prices_instrument_id"))

    op.drop_table("daily_prices")
    with op.batch_alter_table("current_quotes", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_current_quotes_instrument_id"))

    op.drop_table("current_quotes")
    with op.batch_alter_table("corporate_actions", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_corporate_actions_instrument_id"))
        batch_op.drop_index(batch_op.f("ix_corporate_actions_ex_date"))
        batch_op.drop_index(batch_op.f("ix_corporate_actions_effective_date"))

    op.drop_table("corporate_actions")
    with op.batch_alter_table("user_sessions", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_user_sessions_user_id"))
        batch_op.drop_index(batch_op.f("ix_user_sessions_token_hash"))
        batch_op.drop_index(batch_op.f("ix_user_sessions_expires_at"))

    op.drop_table("user_sessions")
    with op.batch_alter_table("portfolios", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_portfolios_user_id"))

    op.drop_table("portfolios")
    with op.batch_alter_table("note_security_tickers", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_note_security_tickers_user_id"))

    op.drop_table("note_security_tickers")
    op.drop_table("instruments")
    with op.batch_alter_table("institutions", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_institutions_owner_user_id"))

    op.drop_table("institutions")
    with op.batch_alter_table("users", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_users_email"))

    op.drop_table("users")
    with op.batch_alter_table("source_documents", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_source_documents_issuer"))

    op.drop_table("source_documents")
    op.drop_table("listed_security_years")
    with op.batch_alter_table("listed_securities", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_listed_securities_ticker"))

    op.drop_table("listed_securities")
