from __future__ import annotations

from datetime import UTC, date, datetime
from decimal import Decimal

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Column,
    Date,
    DateTime,
    ForeignKey,
    Integer,
    LargeBinary,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.types import TypeDecorator
from sqlmodel import Field, SQLModel


def utc_now() -> datetime:
    return datetime.now(UTC)


class UtcDateTime(TypeDecorator):
    """An instant, kept in UTC. SQLite stores no zone: without this, a time
    written in São Paulo and one written in UTC read back alike, naive."""

    impl = DateTime(timezone=True)
    cache_ok = True

    def process_bind_param(self, value, dialect):
        if value is None:
            return None
        if value.tzinfo is None:
            raise ValueError("Horário sem fuso: informe o fuso para gravar.")
        return value.astimezone(UTC).replace(tzinfo=None)

    def process_result_value(self, value, dialect):
        return None if value is None else value.replace(tzinfo=UTC)


class ExactDecimal(TypeDecorator):
    """Stores Decimal as canonical text; SQLite NUMERIC would coerce it to float."""

    impl = String
    cache_ok = True

    def process_bind_param(self, value, dialect):
        return None if value is None else format(Decimal(value), "f")

    def process_result_value(self, value, dialect):
        return None if value is None else Decimal(value)


class User(SQLModel, table=True):
    __tablename__ = "users"
    id: int | None = Field(default=None, primary_key=True)
    name: str = Field(sa_column=Column(String(120), nullable=False))
    email: str = Field(sa_column=Column(String(320), nullable=False, unique=True, index=True))
    password_hash: str = Field(sa_column=Column(String(255), nullable=False))
    created_at: datetime = Field(default_factory=utc_now, sa_column=Column(UtcDateTime(), nullable=False))


class Portfolio(SQLModel, table=True):
    __tablename__ = "portfolios"
    __table_args__ = (UniqueConstraint("user_id", "normalized_name", name="uq_portfolio_user_name"),)
    id: int | None = Field(default=None, primary_key=True)
    user_id: int = Field(foreign_key="users.id", nullable=False, index=True)
    name: str = Field(sa_column=Column(String(120), nullable=False))
    normalized_name: str = Field(sa_column=Column(String(120), nullable=False))
    created_at: datetime = Field(default_factory=utc_now, sa_column=Column(UtcDateTime(), nullable=False))


class Institution(SQLModel, table=True):
    __tablename__ = "institutions"
    __table_args__ = (UniqueConstraint("owner_user_id", "normalized_name", name="uq_institution_owner_name"),)
    id: str = Field(primary_key=True, max_length=80)
    owner_user_id: int | None = Field(default=None, foreign_key="users.id", nullable=True, index=True)
    name: str = Field(sa_column=Column(String(160), nullable=False))
    normalized_name: str = Field(sa_column=Column(String(160), nullable=False))
    search_aliases: str = Field(default="", sa_column=Column(String(320), nullable=False))
    default_currency: str = Field(sa_column=Column(String(3), nullable=False))
    # CNPJ (digits only) printed on brokerage notes; identifies the broker on import.
    tax_id: str | None = Field(default=None, sa_column=Column(String(14), nullable=True))
    created_at: datetime = Field(default_factory=utc_now, sa_column=Column(UtcDateTime(), nullable=False))


class InvestmentAccount(SQLModel, table=True):
    __tablename__ = "investment_accounts"
    id: int | None = Field(default=None, primary_key=True)
    user_id: int = Field(foreign_key="users.id", nullable=False, index=True)
    institution_id: str | None = Field(default=None, foreign_key="institutions.id", nullable=True, index=True)
    default_currency: str = Field(sa_column=Column(String(3), nullable=False))
    nickname: str | None = Field(default=None, sa_column=Column(String(120), nullable=True))
    created_at: datetime = Field(default_factory=utc_now, sa_column=Column(UtcDateTime(), nullable=False))


class UserSession(SQLModel, table=True):
    __tablename__ = "user_sessions"
    id: int | None = Field(default=None, primary_key=True)
    user_id: int = Field(foreign_key="users.id", nullable=False, index=True)
    token_hash: str = Field(sa_column=Column(String(64), nullable=False, unique=True, index=True))
    csrf_token_hash: str = Field(sa_column=Column(String(64), nullable=False))
    expires_at: datetime = Field(sa_column=Column(UtcDateTime(), nullable=False, index=True))
    revoked_at: datetime | None = Field(default=None, sa_column=Column(UtcDateTime(), nullable=True))
    created_at: datetime = Field(default_factory=utc_now, sa_column=Column(UtcDateTime(), nullable=False))


class AllocationPreference(SQLModel, table=True):
    __tablename__ = "allocation_preferences"
    user_id: int = Field(foreign_key="users.id", primary_key=True, ondelete="CASCADE")
    instrument_id: int = Field(foreign_key="instruments.id", primary_key=True, ondelete="CASCADE")
    allocation_class: str | None = None
    version: int


class Instrument(SQLModel, table=True):
    __tablename__ = "instruments"
    __table_args__ = (UniqueConstraint("market", "ticker", name="uq_instrument_market_ticker"),)
    id: int | None = Field(default=None, primary_key=True)
    market: str = Field(sa_column=Column(String(16), nullable=False))
    ticker: str = Field(sa_column=Column(String(32), nullable=False))
    currency: str = Field(default="BRL", sa_column=Column(String(3), nullable=False))
    asset_class: str = Field(default="equity", sa_column=Column(String(24), nullable=False, server_default="equity"))
    instrument_type: str | None = Field(default=None)
    classification_source: str | None = Field(default=None)
    classification_updated_at: datetime | None = Field(default=None, sa_column=Column(UtcDateTime(), nullable=True))
    classification_checked_at: datetime | None = Field(default=None, sa_column=Column(UtcDateTime(), nullable=True))
    classification_confirmed_by: int | None = Field(default=None, foreign_key="users.id")
    yahoo_quote_type: str | None = Field(default=None)
    external_id: str | None = Field(default=None)
    isin: str | None = Field(default=None)
    name: str | None = Field(default=None)
    metadata_json: str = Field(default="{}", sa_column=Column(String, nullable=False, server_default="{}"))
    created_at: datetime = Field(default_factory=utc_now, sa_column=Column(UtcDateTime(), nullable=False))


# Instrument classes. Only equity (B3 listed) is tradable today; each other
# class gets its own detail table (indexer, rate, maturity, quota...) when added.
ASSET_CLASSES = ("equity", "government_bond", "private_credit", "fund")

# buy/sell for listed assets; subscription/redemption for funds and fixed
# income; amortization pays cash per unit held; come_cotas withdraws quotas;
# bond_* for Tesouro Direto (``BOND_MOVEMENTS``).
MOVEMENT_TYPES = (
    "buy",
    "sell",
    "subscription",
    "redemption",
    "amortization",
    "come_cotas",
    "bond_purchase",
    "bond_sale",
    "bond_coupon",
    "bank_buy",
    "bank_redeem",
    "bank_redeem_all",
    "debt_buy",
    "debt_sell",
    "debt_interest",
    "debt_amortize",
)
# The movements of listed assets (B3): the only ones the equity ledger,
# its taxes and the brokerage notes read. Funds have their own (fund_ledger).
LISTED_MOVEMENTS = ("buy", "sell")
FUND_MOVEMENTS = ("subscription", "redemption")
# Instruments of CVM's fund registry: code = CNPJ (+ subclass).
FUND_MARKET = "CVM"
# Tesouro Direto: purchases and sales of bonds, and a coupon typed from the
# statement where the Treasury's file has none. The Treasury's own payments
# (coupons, installments, maturity) are computed, not stored.
BOND_MOVEMENTS = ("bond_purchase", "bond_sale", "bond_coupon")
# Tesouro Direto's bonds: code = the Treasury's code and the maturity (NTNB-20350515).
BOND_MARKET = "TESOURO"
# Bank-issued fixed income marked to the curve (CDB, RDB, LC, LCI, LCA,
# LCD): an application, a redemption of an amount, and a full redemption at
# whatever the bank paid. Quantity is the amount in reais, unit price 1.
BANK_MOVEMENTS = ("bank_buy", "bank_redeem", "bank_redeem_all")
# A title: product, issuer (CNPJ root) and a digest of the terms (CDB-33264668-1A2B3C4D5E).
BANK_MARKET = "BANCO"
# Corporate debt: purchases and sales of debentures, CRI and CRA, and a
# payment of a CRI or CRA typed from the statement (CVM's report lacks it).
CORPORATE_MOVEMENTS = ("debt_buy", "debt_sell", "debt_interest", "debt_amortize")
# Debentures: the SND's code (IPIPA6). CRI and CRA: the CETIP code (CRA019003V2).
DEBENTURE_MARKET = "SND"
SECURITIZED_MARKET = "CETIP"
# Markets whose prices come from their own public files (CVM, Tesouro, the
# curve, SND and CVM's securitizers), each synced by its class: no B3 codes to
# merge, no official documents to look for.
OWN_SOURCE_MARKETS = frozenset({FUND_MARKET, BOND_MARKET, BANK_MARKET, DEBENTURE_MARKET, SECURITIZED_MARKET})


class BrokerageNote(SQLModel, table=True):
    """A broker's trade confirmation (nota de corretagem) that movements came from.

    The broker's CNPJ plus the note number identifies a note, so the same
    document cannot be imported twice. Totals are kept to audit the import.
    """

    __tablename__ = "brokerage_notes"
    __table_args__ = (UniqueConstraint("user_id", "broker_tax_id", "note_number", name="uq_brokerage_note_number"),)
    id: int | None = Field(default=None, primary_key=True)
    user_id: int = Field(foreign_key="users.id", nullable=False, index=True)
    investment_account_id: int = Field(foreign_key="investment_accounts.id", nullable=False, index=True)
    broker_tax_id: str = Field(sa_column=Column(String(14), nullable=False))
    note_number: str = Field(sa_column=Column(String(32), nullable=False))
    trading_date: date = Field(sa_column=Column(Date, nullable=False))
    settlement_date: date | None = Field(default=None, sa_column=Column(Date, nullable=True))
    operations_value: Decimal = Field(sa_column=Column(ExactDecimal(40), nullable=False))
    costs: Decimal = Field(sa_column=Column(ExactDecimal(40), nullable=False))
    withholding_tax: Decimal = Field(sa_column=Column(ExactDecimal(40), nullable=False))
    net_amount: Decimal = Field(sa_column=Column(ExactDecimal(40), nullable=False))
    source: str = Field(sa_column=Column(String(32), nullable=False))
    created_at: datetime = Field(default_factory=utc_now, sa_column=Column(UtcDateTime(), nullable=False))


class NoteSecurityTicker(SQLModel, table=True):
    """The ticker an investor confirmed for a security that older notes name
    only by trading name ("SINQIA ON" -> "SQIA3"), so later imports assume it."""

    __tablename__ = "note_security_tickers"
    __table_args__ = (UniqueConstraint("user_id", "specification", name="uq_note_security_ticker"),)
    id: int | None = Field(default=None, primary_key=True)
    user_id: int = Field(foreign_key="users.id", nullable=False, index=True)
    specification: str = Field(sa_column=Column(String(200), nullable=False))
    ticker: str = Field(sa_column=Column(String(12), nullable=False))
    updated_at: datetime = Field(default_factory=utc_now, sa_column=Column(UtcDateTime(), nullable=False))


class Movement(SQLModel, table=True):
    """Anything that changes a holding: trades, fund flows, amortizations.

    The table was created as ``trades``; constraint names keep that origin.
    ``fees`` holds costs only. ``withholding_tax`` (IRRF) is a tax prepayment
    credited against income tax, so it never changes cost or proceeds.
    """

    __tablename__ = "movements"
    __table_args__ = (
        UniqueConstraint("user_id", "submission_id", name="uq_trade_user_submission"),
        CheckConstraint("quantity > '0'", name="ck_trade_quantity_positive"),
    )
    id: int | None = Field(default=None, primary_key=True)
    user_id: int = Field(foreign_key="users.id", nullable=False, index=True)
    instrument_id: int = Field(foreign_key="instruments.id", nullable=False, index=True)
    portfolio_id: int = Field(foreign_key="portfolios.id", nullable=False, index=True)
    investment_account_id: int = Field(foreign_key="investment_accounts.id", nullable=False, index=True)
    submission_id: str = Field(sa_column=Column(String(64), nullable=False))
    movement_date: date = Field(sa_column=Column(Date, nullable=False, index=True))
    movement_type: str = Field(default="buy", sa_column=Column(String(16), nullable=False, server_default="buy"))
    quantity: Decimal = Field(sa_column=Column(ExactDecimal(40), nullable=False))
    unit_price: Decimal = Field(sa_column=Column(ExactDecimal(40), nullable=False))
    fees: Decimal = Field(default=Decimal("0"), sa_column=Column(ExactDecimal(40), nullable=False))
    withholding_tax: Decimal = Field(
        default=Decimal("0"), sa_column=Column(ExactDecimal(40), nullable=False, server_default="0")
    )
    day_trade: bool = Field(default=False, sa_column=Column(Boolean, nullable=False, server_default="0"))
    # The investor confirmed this sale may go below zero (venda a descoberto).
    short_sale: bool = Field(default=False, sa_column=Column(Boolean, nullable=False, server_default="0"))
    brokerage_note_id: int | None = Field(
        default=None, sa_column=Column(ForeignKey("brokerage_notes.id"), nullable=True, index=True)
    )
    # Funds and pension plans. The tax table of an application: a fund's
    # (long_term, short_term, equity) or the plan's (regressive, progressive).
    tax_regime: str | None = Field(default=None, sa_column=Column(String(16), nullable=True))
    # PGBL or VGBL: each is its own plan; a redemption takes from its own.
    pension_plan: str | None = Field(default=None, sa_column=Column(String(4), nullable=True))
    # IOF withheld on a redemption (a tax, so not in ``fees``).
    iof: Decimal = Field(default=Decimal("0"), sa_column=Column(ExactDecimal(40), nullable=False, server_default="0"))
    # A bank title bought in the secondary market: the purchase's rate (taxa
    # de compra), in the title's indexer; each purchase may have its own.
    rate: Decimal | None = Field(default=None, sa_column=Column(ExactDecimal(40), nullable=True))
    # Checked against B3's official quotes after it is saved: None (not yet),
    # "ok", or "failed" with the reason in market_check_note.
    market_check: str | None = Field(default=None, sa_column=Column(String(16), nullable=True))
    market_check_note: str | None = Field(default=None, sa_column=Column(String(300), nullable=True))
    version: int = Field(default=1, nullable=False)
    deleted_at: datetime | None = Field(default=None, sa_column=Column(UtcDateTime(), nullable=True))
    created_at: datetime = Field(default_factory=utc_now, sa_column=Column(UtcDateTime(), nullable=False))


class MovementRevision(SQLModel, table=True):
    __tablename__ = "movement_revisions"
    id: int | None = Field(default=None, primary_key=True)
    movement_id: int = Field(foreign_key="movements.id", nullable=False, index=True)
    user_id: int = Field(foreign_key="users.id", nullable=False, index=True)
    action: str = Field(sa_column=Column(String(16), nullable=False))
    before_snapshot: str = Field(sa_column=Column(String, nullable=False))
    after_snapshot: str = Field(sa_column=Column(String, nullable=False))
    created_at: datetime = Field(default_factory=utc_now, sa_column=Column(UtcDateTime(), nullable=False))


class DailyPrice(SQLModel, table=True):
    __tablename__ = "daily_prices"
    __table_args__ = (UniqueConstraint("instrument_id", "trading_date", name="uq_daily_price_instrument_date"),)
    id: int | None = Field(default=None, primary_key=True)
    instrument_id: int = Field(foreign_key="instruments.id", nullable=False, index=True)
    trading_date: date = Field(sa_column=Column(Date, nullable=False, index=True))
    close: Decimal = Field(sa_column=Column(ExactDecimal(40), nullable=False))
    open: Decimal | None = Field(default=None, sa_column=Column(ExactDecimal(40), nullable=True))
    high: Decimal | None = Field(default=None, sa_column=Column(ExactDecimal(40), nullable=True))
    low: Decimal | None = Field(default=None, sa_column=Column(ExactDecimal(40), nullable=True))
    adjustment_basis: str = Field(
        default="unadjusted", sa_column=Column(String(32), nullable=False, server_default="unknown")
    )
    basis_date: date | None = Field(default=None, sa_column=Column(Date, nullable=True))
    raw_data: str | None = Field(default=None, sa_column=Column(String, nullable=True))
    currency: str = Field(sa_column=Column(String(3), nullable=False))
    source: str = Field(sa_column=Column(String(32), nullable=False))
    created_at: datetime = Field(default_factory=utc_now, sa_column=Column(UtcDateTime(), nullable=False))
    updated_at: datetime = Field(default_factory=utc_now, sa_column=Column(UtcDateTime(), nullable=False))


class ListedSecurity(SQLModel, table=True):
    """A code traded on B3's spot market, from the official daily quotes.

    One row per code and ISIN: a code reused for another security is another
    row. Dates and closes cover the years already read (``ListedSecurityYear``).
    ``successor_ticker`` links a code that stopped trading to the one that
    continued it on the next session (a ticker change).
    """

    __tablename__ = "listed_securities"
    __table_args__ = (UniqueConstraint("market", "ticker", "isin", name="uq_listed_security_code"),)
    id: int | None = Field(default=None, primary_key=True)
    market: str = Field(default="B3", sa_column=Column(String(16), nullable=False))
    ticker: str = Field(sa_column=Column(String(32), nullable=False, index=True))
    isin: str = Field(sa_column=Column(String(12), nullable=False))
    name: str = Field(sa_column=Column(String(32), nullable=False))
    specification: str = Field(sa_column=Column(String(16), nullable=False))
    bdi: str = Field(sa_column=Column(String(2), nullable=False))
    first_trade_date: date = Field(sa_column=Column(Date, nullable=False))
    last_trade_date: date = Field(sa_column=Column(Date, nullable=False))
    first_close: Decimal = Field(sa_column=Column(ExactDecimal(40), nullable=False))
    last_close: Decimal = Field(sa_column=Column(ExactDecimal(40), nullable=False))
    successor_ticker: str | None = Field(default=None, sa_column=Column(String(32), nullable=True))
    # same_isin: the code changed, the security did not; inferred: same name,
    # class and price on consecutive sessions.
    successor_basis: str | None = Field(default=None, sa_column=Column(String(16), nullable=True))
    updated_at: datetime = Field(default_factory=utc_now, sa_column=Column(UtcDateTime(), nullable=False))


class ListedSecurityYear(SQLModel, table=True):
    """Which COTAHIST years the catalog already merged, and up to which day."""

    __tablename__ = "listed_security_years"
    year: int = Field(primary_key=True)
    through: date = Field(sa_column=Column(Date, nullable=False))
    updated_at: datetime = Field(default_factory=utc_now, sa_column=Column(UtcDateTime(), nullable=False))


class CurrentQuote(SQLModel, table=True):
    __tablename__ = "current_quotes"
    __table_args__ = (UniqueConstraint("instrument_id", name="uq_current_quote_instrument"),)
    id: int | None = Field(default=None, primary_key=True)
    instrument_id: int = Field(foreign_key="instruments.id", nullable=False, index=True)
    price: Decimal = Field(sa_column=Column(ExactDecimal(40), nullable=False))
    quoted_at: datetime = Field(sa_column=Column(UtcDateTime(), nullable=False))
    currency: str = Field(sa_column=Column(String(3), nullable=False))
    source: str = Field(sa_column=Column(String(32), nullable=False))
    updated_at: datetime = Field(default_factory=utc_now, sa_column=Column(UtcDateTime(), nullable=False))


class CorporateAction(SQLModel, table=True):
    __tablename__ = "corporate_actions"
    __table_args__ = (
        UniqueConstraint("instrument_id", "source", "source_event_id", name="uq_corporate_action_source_event"),
        CheckConstraint(
            "(event_type = 'cash_distribution' AND amount_per_share IS NOT NULL AND currency IS NOT NULL "
            "AND ratio_numerator IS NULL AND ratio_denominator IS NULL) OR "
            "(event_type IN ('split', 'reverse_split', 'stock_bonus') AND amount_per_share IS NULL "
            "AND ratio_numerator IS NOT NULL AND ratio_denominator IS NOT NULL)",
            name="ck_corporate_action_fields",
        ),
    )
    id: int | None = Field(default=None, primary_key=True)
    instrument_id: int = Field(foreign_key="instruments.id", nullable=False, index=True)
    target_instrument_id: int | None = Field(
        default=None, sa_column=Column(ForeignKey("instruments.id"), nullable=True)
    )
    event_type: str = Field(sa_column=Column(String(32), nullable=False))
    source: str = Field(sa_column=Column(String(32), nullable=False))
    source_event_id: str = Field(sa_column=Column(String(160), nullable=False))
    reported_date: date | None = Field(default=None, sa_column=Column(Date, nullable=True))
    eligibility_date: date | None = Field(default=None, sa_column=Column(Date, nullable=True))
    distribution_type: str | None = Field(default=None, sa_column=Column(String(24), nullable=True))
    ex_date: date | None = Field(default=None, sa_column=Column(Date, nullable=True, index=True))
    effective_date: date | None = Field(default=None, sa_column=Column(Date, nullable=True, index=True))
    payment_date: date | None = Field(default=None, sa_column=Column(Date, nullable=True))
    amount_per_share: Decimal | None = Field(default=None, sa_column=Column(ExactDecimal(40), nullable=True))
    withholding_per_share: Decimal | None = Field(default=None, sa_column=Column(ExactDecimal(40), nullable=True))
    currency: str | None = Field(default=None, sa_column=Column(String(3), nullable=True))
    ratio_numerator: Decimal | None = Field(default=None, sa_column=Column(ExactDecimal(40), nullable=True))
    ratio_denominator: Decimal | None = Field(default=None, sa_column=Column(ExactDecimal(40), nullable=True))
    raw_data: str = Field(sa_column=Column(Text, nullable=False))
    # "superseded": an official document replaced this event (a Yahoo value
    # that sums several distributions of one ex-date, or differs from it).
    status: str = Field(default="active", sa_column=Column(String(16), nullable=False, server_default="active"))
    created_at: datetime = Field(default_factory=utc_now, sa_column=Column(UtcDateTime(), nullable=False))
    updated_at: datetime = Field(default_factory=utc_now, sa_column=Column(UtcDateTime(), nullable=False))


class SourceDocument(SQLModel, table=True):
    """A copy of a public document that backs market events (B3 notices,
    CVM reports, Fundos.NET notices). Sources expire or move; the copy stays."""

    __tablename__ = "source_documents"
    __table_args__ = (UniqueConstraint("document_key", name="uq_source_document_key"),)
    id: int | None = Field(default=None, primary_key=True)
    document_key: str = Field(sa_column=Column(String(200), nullable=False))
    source: str = Field(sa_column=Column(String(32), nullable=False))
    url: str = Field(sa_column=Column(String(1000), nullable=False))
    content_type: str = Field(sa_column=Column(String(80), nullable=False))
    content: bytes | None = Field(default=None, sa_column=Column(LargeBinary, nullable=True))
    sha256: str | None = Field(default=None, sa_column=Column(String(64), nullable=True))
    issuer: str | None = Field(default=None, sa_column=Column(String(20), nullable=True, index=True))
    reference_date: date | None = Field(default=None, sa_column=Column(Date, nullable=True))
    # Securities the parsed items refer to, ";ISIN;ISIN;", to find a security's documents.
    isins: str = Field(default=";", sa_column=Column(String, nullable=False, server_default=";"))
    parsed_json: str = Field(default="[]", sa_column=Column(String, nullable=False, server_default="[]"))
    status: str = Field(default="parsed", sa_column=Column(String(16), nullable=False))
    error: str | None = Field(default=None, sa_column=Column(String(500), nullable=True))
    fetched_at: datetime = Field(default_factory=utc_now, sa_column=Column(UtcDateTime(), nullable=False))
    # The readers (``official_distributions.PARSERS_VERSION``) that produced
    # ``parsed_json``: a copy is read again only when they change.
    parsers_version: int | None = Field(default=None, sa_column=Column(Integer, nullable=True))


class CorporateActionEvidence(SQLModel, table=True):
    """Which document supplied which fields of an event."""

    __tablename__ = "corporate_action_evidence"
    __table_args__ = (
        UniqueConstraint("corporate_action_id", "source_document_id", "reference", name="uq_corporate_action_evidence"),
    )
    id: int | None = Field(default=None, primary_key=True)
    corporate_action_id: int = Field(foreign_key="corporate_actions.id", nullable=False, index=True)
    source_document_id: int = Field(foreign_key="source_documents.id", nullable=False, index=True)
    # Stable identity of the item across document versions ("cvm:<protocol>:<isin>").
    reference: str = Field(sa_column=Column(String(160), nullable=False, index=True))
    values_json: str = Field(sa_column=Column(String, nullable=False))
    created_at: datetime = Field(default_factory=utc_now, sa_column=Column(UtcDateTime(), nullable=False))


class MarketDataSync(SQLModel, table=True):
    __tablename__ = "market_data_syncs"
    # One state per instrument, for the whole update (every source).
    __table_args__ = (UniqueConstraint("instrument_id", name="uq_market_data_sync_instrument"),)
    id: int | None = Field(default=None, primary_key=True)
    instrument_id: int = Field(foreign_key="instruments.id", nullable=False, index=True)
    covered_from: date | None = Field(default=None, sa_column=Column(Date, nullable=True))
    covered_through: date | None = Field(default=None, sa_column=Column(Date, nullable=True))
    status: str = Field(default="pending", sa_column=Column(String(16), nullable=False))
    last_error: str | None = Field(default=None, sa_column=Column(String(500), nullable=True))
    last_attempt_at: datetime | None = Field(default=None, sa_column=Column(UtcDateTime(), nullable=True))
    last_success_at: datetime | None = Field(default=None, sa_column=Column(UtcDateTime(), nullable=True))
    missing_dates: str = Field(default="[]", sa_column=Column(String, nullable=False, server_default="[]"))
    # The step a running sync is on, for the screen: quote, history,
    # official_prices (progress in years), verification, notices.
    stage: str | None = Field(default=None, sa_column=Column(String(32), nullable=True))
    stage_detail: str | None = Field(default=None, sa_column=Column(String(200), nullable=True))
    progress_done: int | None = Field(default=None, nullable=True)
    progress_total: int | None = Field(default=None, nullable=True)
    last_full_sync_at: datetime | None = Field(default=None, sa_column=Column(UtcDateTime(), nullable=True))
    # What the last sync reconciled against, so a sync with nothing new
    # skips the work (a full pass still runs every 30 days):
    # B3's file of each year stored ({"2024": "through|built_at"}), the
    # official documents applied and the events and trades the credits
    # were recognized from.
    official_marks: str = Field(default="{}", sa_column=Column(String, nullable=False, server_default="{}"))
    documents_mark: str | None = Field(default=None, sa_column=Column(String(64), nullable=True))
    credits_mark: str | None = Field(default=None, sa_column=Column(String(64), nullable=True))


class CorporateActionRevision(SQLModel, table=True):
    __tablename__ = "corporate_action_revisions"
    id: int | None = Field(default=None, primary_key=True)
    corporate_action_id: int = Field(foreign_key="corporate_actions.id", nullable=False, index=True)
    before_snapshot: str | None = Field(default=None)
    after_snapshot: str
    created_at: datetime = Field(default_factory=utc_now, sa_column=Column(UtcDateTime(), nullable=False))


class CorporateActionCredit(SQLModel, table=True):
    __tablename__ = "corporate_action_credits"
    __table_args__ = (
        UniqueConstraint("corporate_action_id", "portfolio_id", "investment_account_id", name="uq_action_credit_scope"),
    )
    id: int | None = Field(default=None, primary_key=True)
    corporate_action_id: int = Field(foreign_key="corporate_actions.id", nullable=False)
    portfolio_id: int = Field(foreign_key="portfolios.id", nullable=False)
    investment_account_id: int = Field(foreign_key="investment_accounts.id", nullable=False)
    credited_date: date = Field(sa_column=Column(Date, nullable=False))
    amount: Decimal = Field(sa_column=Column(ExactDecimal(40), nullable=False))
    gross_amount: Decimal | None = Field(default=None, sa_column=Column(ExactDecimal(40), nullable=True))
    withholding: Decimal | None = Field(default=None, sa_column=Column(ExactDecimal(40), nullable=True))
    eligible_quantity: Decimal | None = Field(default=None, sa_column=Column(ExactDecimal(40), nullable=True))
    note: str | None = Field(default=None, sa_column=Column(String(1000), nullable=True))
    receipt_account_id: int | None = Field(default=None, foreign_key="investment_accounts.id")
    event_fingerprint: str | None = Field(default=None, sa_column=Column(String(64), nullable=True))
    reconciliation_status: str = Field(
        default="confirmed", sa_column=Column(String(24), nullable=False, server_default="confirmed")
    )
    version: int = Field(default=1, nullable=False)
    currency: str = Field(sa_column=Column(String(3), nullable=False))
    created_at: datetime = Field(default_factory=utc_now, sa_column=Column(UtcDateTime(), nullable=False))


class DistributionReceiptRevision(SQLModel, table=True):
    __tablename__ = "distribution_receipt_revisions"
    id: int | None = Field(default=None, primary_key=True)
    credit_id: int = Field(foreign_key="corporate_action_credits.id", nullable=False, index=True)
    user_id: int = Field(foreign_key="users.id", nullable=False)
    before_snapshot: str | None = Field(default=None)
    after_snapshot: str
    created_at: datetime = Field(default_factory=utc_now, sa_column=Column(UtcDateTime(), nullable=False))


class BenchmarkQuote(SQLModel, table=True):
    """One session of a market benchmark, as its official source publishes it.

    ``cdi``: the day's CDI rate in percent per day (Banco Central, SGS 12),
    which accrues on the next session. ``ipca``: the month's IPCA in percent,
    dated the month's first day (SGS 433). ``usd``: PTAX dollar, sell rate
    (SGS 1). ``ibov``, ``smll``, ``ifix``: closes in points (B3's index
    statistics). ``imab``, ``imab5``, ``imab5p``, ``irfm``: ANBIMA's index
    numbers. ``spx``: S&P 500 Total Return in points (Yahoo Finance). See
    ``benchmarks.py``.
    """

    __tablename__ = "benchmark_quotes"
    __table_args__ = (UniqueConstraint("benchmark", "day", name="uq_benchmark_quote_day"),)
    id: int | None = Field(default=None, primary_key=True)
    benchmark: str = Field(sa_column=Column(String(16), nullable=False))
    day: date = Field(sa_column=Column(Date, nullable=False))
    value: Decimal = Field(sa_column=Column(ExactDecimal(40), nullable=False))
    source: str = Field(sa_column=Column(String(32), nullable=False))
    updated_at: datetime = Field(default_factory=utc_now, sa_column=Column(UtcDateTime(), nullable=False))


class FundRedemptionTerms(SQLModel, table=True):
    """A fund's redemption terms as the investor knows them: they prevail
    over CVM's annual statement, which many funds lack. Both terms are
    counted from the request (conversion D+30, payment D+32). A closed fund
    takes no request: both are zero and unused, and ``closes_on`` is when it
    is expected to end, if known."""

    __tablename__ = "fund_redemption_terms"
    __table_args__ = (UniqueConstraint("user_id", "instrument_id", name="uq_fund_redemption_terms_user_instrument"),)
    id: int | None = Field(default=None, primary_key=True)
    user_id: int = Field(foreign_key="users.id", nullable=False)
    instrument_id: int = Field(foreign_key="instruments.id", nullable=False)
    conversion_days: int = Field(nullable=False)
    payment_days: int = Field(nullable=False)
    business_days: bool = Field(sa_column=Column(Boolean, nullable=False))
    closed: bool = Field(default=False, sa_column=Column(Boolean, nullable=False, server_default="0"))
    closes_on: date | None = Field(default=None, sa_column=Column(Date, nullable=True))
    updated_at: datetime = Field(default_factory=utc_now, sa_column=Column(UtcDateTime(), nullable=False))


class FundTaxRegime(SQLModel, table=True):
    """A fund's income tax table as the investor knows it: it prevails over
    the one inferred from CVM's registry, which misses some funds."""

    __tablename__ = "fund_tax_regimes"
    __table_args__ = (UniqueConstraint("user_id", "instrument_id", name="uq_fund_tax_regimes_user_instrument"),)
    id: int | None = Field(default=None, primary_key=True)
    user_id: int = Field(foreign_key="users.id", nullable=False)
    instrument_id: int = Field(foreign_key="instruments.id", nullable=False)
    tax_regime: str = Field(sa_column=Column(String(16), nullable=False))
    updated_at: datetime = Field(default_factory=utc_now, sa_column=Column(UtcDateTime(), nullable=False))


class MarketRound(SQLModel, table=True):
    """A daily market data round that ended: the session close it covers
    (``latest_query_date``) and when it ended. A restart the same day does
    not run it again, and the screen says when it last ended."""

    __tablename__ = "market_rounds"
    __table_args__ = (UniqueConstraint("query_date", name="uq_market_rounds_query_date"),)
    id: int | None = Field(default=None, primary_key=True)
    query_date: date = Field(sa_column=Column(Date, nullable=False))
    completed_at: datetime = Field(default_factory=utc_now, sa_column=Column(UtcDateTime(), nullable=False))


class B3ListedFund(SQLModel, table=True):
    """A fund in one of B3's lists of listed funds (``fundsListedPage``):
    ETFs of shares (``ETF``), of fixed income (``ETF-RF``) and the others.
    The list says what a B3 code's type alone does not: whether an ETF is
    of fixed income, taxed as such. Replaced as a whole by each download
    (``market/listed_funds.py``)."""

    __tablename__ = "b3_listed_funds"
    __table_args__ = (UniqueConstraint("acronym", "fund_type", name="uq_b3_listed_funds_acronym_type"),)
    id: int | None = Field(default=None, primary_key=True)
    # The code's first four characters ("IMAB" for IMAB11).
    acronym: str = Field(sa_column=Column(String(12), nullable=False, index=True))
    fund_type: str = Field(sa_column=Column(String(24), nullable=False))
    fund_name: str = Field(sa_column=Column(String(300), nullable=False))
    trading_name: str | None = Field(default=None, sa_column=Column(String(60), nullable=True))
    updated_at: datetime = Field(default_factory=utc_now, sa_column=Column(UtcDateTime(), nullable=False))
