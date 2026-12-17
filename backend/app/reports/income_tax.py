"""Imposto de renda de renda variável de uma pessoa física (um CPF).

Each portfolio is one taxpayer (a person: the user, a spouse, a child), so the
exemption, the losses and the DARF are kept apart per portfolio. Within a
portfolio, every platform is the same CPF: the average cost is the CPF's,
across platforms, not the per-platform cost the wallet shows.

Rules (IN RFB 1.585/2015):
- Day trade is a purchase and a sale of the same asset, on the same day, on
  the same platform; the matched quantity is taxed at 20% and its purchase
  never enters the average cost. The rest of the day goes to the swing ledger.
- Ações, ETF and BDR (swing) pay 15%; their losses offset each other.
  Gains on ações are exempt in a month whose swing sales of ações add up to
  R$ 20 mil or less; a loss in such a month still offsets later gains.
- FII and Fiagro pay 20%, swing or day trade, and their losses only offset
  their own gains. FI-Infra and FIP-IE gains are exempt for individuals.
- Day trade losses only offset day trade gains.
- The IRRF of the month's notes offsets the tax; what is left carries to the
  next months of the same year. A DARF under R$ 10 waits for the next month.
  The DARF (code 6015) is due on the last business day of the next month.
- A short sale realizes its result when it is bought back.
- Bonus shares enter at zero cost: the value the company attributes is not
  in any source the app reads, which overstates the gain, never understates it.
- A fixed income ETF (B3's "ETF-RF" list, ``market/listed_funds.py``) is
  taxed as fixed income, at source (Lei 13.043/2014, art. 2º): it stays out
  of the DARF and its gains go to the annual return's tributação exclusiva.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import ROUND_DOWN, ROUND_HALF_UP, Decimal

from sqlmodel import Session, select

from ..core.decimals import financial_precision
from ..listed.analytics import instrument_actions, recognize_distributions
from ..listed.ledger import QUANTITY_EVENTS, event_factor
from ..market.calendar import B3
from ..market.listed_funds import is_fixed_income_etf
from ..models import LISTED_MOVEMENTS, CorporateAction, CorporateActionCredit, Instrument, Movement, Portfolio
from ..schemas import (
    IncomeTaxResponse,
    TaxHoldingResponse,
    TaxIncomeResponse,
    TaxMonthResponse,
    TaxNoticeItem,
    TaxPoolResponse,
    TaxSaleResponse,
)
from .tax_assets import listed_code, movement_years, other_assets

ZERO = Decimal("0")
CENT = Decimal("0.01")
POOLS = ("common", "day_trade", "fii")
RATES = {"common": Decimal("0.15"), "day_trade": Decimal("0.20"), "fii": Decimal("0.20")}
EXEMPTION_LIMIT = Decimal("20000")
MINIMUM_DARF = Decimal("10")

CATEGORIES = {
    "STOCK": "stock",
    "ETF": "etf",
    "BDR": "bdr",
    "BDR_ETF": "bdr",
    "FII": "fii",
    "FIAGRO": "fiagro",
    "FI_INFRA": "exempt_fund",
    "FIP_IE": "exempt_fund",
}


def tax_category(instrument_type: str | None) -> str | None:
    """The tax treatment of an instrument type; None when the type is unknown."""
    return CATEGORIES.get(instrument_type or "")


def tax_pool(category: str, day_trade: bool) -> str | None:
    if category in ("fii", "fiagro"):
        return "fii"
    if category == "exempt_fund":
        return None
    return "day_trade" if day_trade else "common"


def darf_due_date(month: date) -> date:
    """Last B3 session of the month after ``month`` (banks close on the same days)."""
    following = (month.replace(day=28) + timedelta(days=4)).replace(day=1)
    day = (following.replace(day=28) + timedelta(days=4)).replace(day=1) - timedelta(days=1)
    while not B3.is_session(day):
        day -= timedelta(days=1)
    return day


@dataclass
class Realization:
    day: date
    instrument_id: int
    day_trade: bool
    quantity: Decimal
    sale_value: Decimal
    cost: Decimal

    @property
    def result(self) -> Decimal:
        return self.sale_value - self.cost


@dataclass
class TaxLedger:
    """Average cost of one instrument for the whole CPF.

    Units are kept per platform only to drop fractions at quantity events as
    custody does; the cost is one, so the average is the CPF's. A negative
    quantity is a short whose cost is minus its net proceeds.
    """

    instrument_id: int
    units: dict[int, Decimal] = field(default_factory=lambda: defaultdict(lambda: ZERO))
    cost: Decimal = ZERO

    @property
    def quantity(self) -> Decimal:
        return sum(self.units.values(), ZERO)

    def apply(self, factor: Decimal) -> None:
        for account, units in self.units.items():
            self.units[account] = (units * factor).to_integral_value(rounding=ROUND_DOWN)

    def buy(self, day: date, account: int, quantity: Decimal, paid: Decimal) -> Realization | None:
        held, realized = self.quantity, None
        self.units[account] += quantity
        if held < 0:
            cover = min(quantity, -held)
            released = self.cost if cover == -held else self.cost * cover / -held  # minus the proceeds
            cover_paid = paid if cover == quantity else paid * cover / quantity
            realized = Realization(day, self.instrument_id, False, cover, -released, cover_paid)
            self.cost -= released
            quantity, paid = quantity - cover, paid - cover_paid
        if quantity > 0:
            self.cost += paid
        return realized

    def sell(self, day: date, account: int, quantity: Decimal, received: Decimal) -> Realization | None:
        held, realized = self.quantity, None
        self.units[account] -= quantity
        if held > 0:
            close = min(quantity, held)
            removed = self.cost if close == held else self.cost * close / held
            share = received if close == quantity else received * close / quantity
            realized = Realization(day, self.instrument_id, False, close, share, removed)
            self.cost -= removed
            quantity, received = quantity - close, received - share
        if quantity > 0:
            self.cost -= received
        return realized


@dataclass
class InstrumentRun:
    realizations: list[Realization]
    # Swing sales of the month at their gross value (the R$ 20 mil test).
    gross_sales: dict[date, Decimal]
    snapshots: dict[int, tuple[Decimal, Decimal]]
    bonuses: list[date]


def run_instrument(
    instrument_id: int, trades: list[Movement], actions: list[CorporateAction], last_year: int
) -> InstrumentRun:
    """Replays one instrument for the CPF up to the end of ``last_year``."""
    ledger = TaxLedger(instrument_id)
    realizations: list[Realization] = []
    gross_sales: dict[date, Decimal] = defaultdict(lambda: ZERO)
    snapshots: dict[int, tuple[Decimal, Decimal]] = {}
    bonuses: list[date] = []
    end = date(last_year, 12, 31)
    by_day: dict[date, list[Movement]] = defaultdict(list)
    for trade in trades:
        if trade.movement_date <= end:
            by_day[trade.movement_date].append(trade)
    events = sorted(
        (a for a in actions if a.event_type in QUANTITY_EVENTS and a.effective_date and a.effective_date <= end),
        key=lambda a: (a.effective_date, a.id or 0),
    )
    days = sorted(set(by_day) | {a.effective_date for a in events})
    first_year = days[0].year if days else last_year
    year = first_year

    def close_years(until: int) -> None:
        nonlocal year
        while year < until:
            snapshots[year] = (ledger.quantity, ledger.cost)
            year += 1

    for day in days:
        close_years(day.year)
        # Events apply before the day's trades, as in the wallet's ledger.
        for action in (a for a in events if a.effective_date == day):
            if action.event_type == "stock_bonus" and ledger.quantity > 0:
                bonuses.append(day)
            ledger.apply(event_factor(action))
        remainders: list[tuple[str, int, Decimal, Decimal, Decimal]] = []
        accounts = sorted({t.investment_account_id for t in by_day.get(day, [])})
        for account in accounts:
            items = [t for t in by_day[day] if t.investment_account_id == account]
            buys = [t for t in items if t.movement_type == "buy"]
            sells = [t for t in items if t.movement_type == "sell"]
            bought = sum((t.quantity for t in buys), ZERO)
            paid = sum((t.quantity * t.unit_price + t.fees for t in buys), ZERO)
            sold = sum((t.quantity for t in sells), ZERO)
            gross = sum((t.quantity * t.unit_price for t in sells), ZERO)
            received = gross - sum((t.fees for t in sells), ZERO)
            matched = min(bought, sold)
            if matched > 0:
                realizations.append(
                    Realization(day, instrument_id, True, matched, received * matched / sold, paid * matched / bought)
                )
            if bought > matched:
                remainders.append(("buy", account, bought - matched, paid * (bought - matched) / bought, ZERO))
            if sold > matched:
                rest = (sold - matched) / sold
                remainders.append(("sell", account, sold - matched, received * rest, gross * rest))
        # Purchases first: on one day they exist before the sales, as on a note.
        for kind, account, quantity, value, gross in sorted(remainders, key=lambda row: row[0]):
            if kind == "buy":
                realized = ledger.buy(day, account, quantity, value)
            else:
                realized = ledger.sell(day, account, quantity, value)
                gross_sales[day.replace(day=1)] += gross
            if realized:
                realizations.append(realized)
    close_years(last_year + 1)
    return InstrumentRun(realizations, gross_sales, snapshots, bonuses)


@dataclass
class _Month:
    pools: dict[str, Decimal] = field(default_factory=lambda: {pool: ZERO for pool in POOLS})
    stock_result: Decimal = ZERO
    stock_sales: Decimal = ZERO
    exempt_fund_gain: Decimal = ZERO
    result: Decimal = ZERO
    withholding: Decimal = ZERO
    pool_withholding: dict[str, Decimal] = field(default_factory=lambda: {pool: ZERO for pool in POOLS})
    sales: list[TaxSaleResponse] = field(default_factory=list)


def _money(value: Decimal) -> Decimal:
    return value.quantize(CENT, rounding=ROUND_HALF_UP)


def _years_of(trades: list[Movement]) -> list[int]:
    return sorted({t.movement_date.year for t in trades})


def _distribution_kind(action: CorporateAction, category: str, withholding: Decimal | None) -> str:
    if category == "bdr":
        return "foreign"
    if category == "etf_rf":
        return "fixed_income"  # Taxed at source, as fixed income.
    if action.distribution_type in ("dividend", "income", "jcp"):
        return action.distribution_type
    if withholding:
        return "jcp"
    return "income" if category in ("fii", "fiagro", "exempt_fund", "etf") else "dividend"


class PortfolioNotFound(LookupError):
    pass


def tax_portfolio(db: Session, user_id: int, portfolio_id: int | None) -> Portfolio:
    """The taxpayer's portfolio: the one asked for, or the user's first."""
    query = select(Portfolio).where(Portfolio.user_id == user_id)
    if portfolio_id is not None:
        query = query.where(Portfolio.id == portfolio_id)
    portfolio = db.exec(query.order_by(Portfolio.id)).first()
    if portfolio is None:
        raise PortfolioNotFound("Portfólio não encontrado.")
    return portfolio


@financial_precision()
def income_tax_report(
    db: Session, user_id: int, year: int, portfolio_id: int | None = None, today: date | None = None
) -> IncomeTaxResponse:
    today = today or date.today()
    portfolio_id = tax_portfolio(db, user_id, portfolio_id).id
    assert portfolio_id is not None
    # Listed assets: funds and pension plans are taxed at source.
    trades = list(
        db.exec(
            select(Movement).where(
                Movement.user_id == user_id,
                Movement.portfolio_id == portfolio_id,
                Movement.deleted_at.is_(None),
                Movement.movement_type.in_(LISTED_MOVEMENTS),
            )
        ).all()
    )
    # Any movement makes a year: Bens e Direitos takes every asset class.
    years = sorted(set(_years_of(trades)) | movement_years(db, user_id, portfolio_id)) or [today.year]
    years = list(range(years[0], max(years[-1], today.year) + 1))
    instruments = {
        i.id: i for i in db.exec(select(Instrument).where(Instrument.id.in_({t.instrument_id for t in trades}))).all()
    }
    grouped: dict[int, list[Movement]] = defaultdict(list)
    for trade in trades:
        grouped[trade.instrument_id].append(trade)

    months: dict[date, _Month] = defaultdict(_Month)
    holdings: list[TaxHoldingResponse] = []
    # Gains of fixed income ETFs sold in the year: taxed at source.
    fixed_income_gains: dict[int, Decimal] = {}
    unclassified: list[TaxNoticeItem] = []
    unverified: list[TaxNoticeItem] = []
    bonuses: list[TaxNoticeItem] = []
    for instrument_id, items in sorted(grouped.items(), key=lambda pair: instruments[pair[0]].ticker):
        instrument = instruments[instrument_id]
        category = tax_category(instrument.instrument_type)
        if category == "etf" and is_fixed_income_etf(db, instrument.ticker, instrument.instrument_type):
            category = "etf_rf"
        in_year = [t for t in items if t.movement_date.year == year]
        failed = sum(1 for t in in_year if t.market_check == "failed")
        if failed:
            unverified.append(TaxNoticeItem(instrument_id=instrument_id, ticker=instrument.ticker, count=failed))
        if category is None:
            if any(t.movement_date.year <= year for t in items):
                unclassified.append(TaxNoticeItem(instrument_id=instrument_id, ticker=instrument.ticker))
            continue
        actions = instrument_actions(db, instrument_id)
        run = run_instrument(instrument_id, items, actions, year)
        bonuses += [
            TaxNoticeItem(instrument_id=instrument_id, ticker=instrument.ticker, day=day)
            for day in run.bonuses
            if day.year == year
        ]
        for trade in items:
            if category != "etf_rf" and trade.movement_date.year <= year:
                month = months[trade.movement_date.replace(day=1)]
                month.withholding += trade.withholding_tax
                # The note's day trade flag says which sheet its IRRF goes to.
                if (pool := tax_pool(category, trade.day_trade)) is not None:
                    month.pool_withholding[pool] += trade.withholding_tax
        for realized in run.realizations if category == "etf_rf" else ():
            if realized.day.year == year:
                fixed_income_gains[instrument_id] = fixed_income_gains.get(instrument_id, ZERO) + realized.result
        for month, gross in run.gross_sales.items():
            if category == "stock":
                months[month].stock_sales += gross
        for realized in run.realizations if category != "etf_rf" else ():
            month = months[realized.day.replace(day=1)]
            result = realized.result
            month.result += result
            pool = tax_pool(category, realized.day_trade)
            if pool is None:
                month.exempt_fund_gain += result
            elif pool == "common" and category == "stock":
                month.stock_result += result
            else:
                month.pools[pool] += result
            if realized.day.year == year:
                month.sales.append(
                    TaxSaleResponse(
                        trade_date=realized.day,
                        instrument_id=instrument_id,
                        ticker=instrument.ticker,
                        category=category,
                        day_trade=realized.day_trade,
                        quantity=realized.quantity,
                        sale_value=realized.sale_value,
                        cost=realized.cost,
                        result=result,
                    )
                )
        previous, current = run.snapshots.get(year - 1, (ZERO, ZERO)), run.snapshots.get(year, (ZERO, ZERO))
        if previous[0] or current[0]:
            code, code_name = listed_code(instrument.instrument_type, fixed_income=category == "etf_rf")
            holdings.append(
                TaxHoldingResponse(
                    instrument_id=instrument_id,
                    ticker=instrument.ticker,
                    name=instrument.name,
                    category=category,
                    code=code,
                    code_name=code_name,
                    asset_class=instrument.asset_class,
                    previous_quantity=previous[0],
                    previous_cost=previous[1],
                    quantity=current[0],
                    cost=current[1],
                )
            )

    # Month by month from the first trade, so losses and small DARFs carry over.
    losses = {pool: ZERO for pool in POOLS}
    withholding_left = darf_carry = ZERO
    exempt_stock_gains = exempt_fund_gains = ZERO
    result_months: list[TaxMonthResponse] = []
    last_month = date(year, 12, 1) if year < today.year else today.replace(day=1)
    month = date(years[0], 1, 1)
    while month <= last_month:
        data = months.get(month, _Month())
        if month.month == 1:
            withholding_left = ZERO  # IRRF left at year end goes to the annual return.
        exempt = data.stock_sales <= EXEMPTION_LIMIT
        exempt_gain = data.stock_result if exempt and data.stock_result > 0 else ZERO
        common = data.pools["common"] + data.stock_result - exempt_gain
        results = {"common": common, "day_trade": data.pools["day_trade"], "fii": data.pools["fii"]}
        pools: list[TaxPoolResponse] = []
        tax = ZERO
        for pool in POOLS:
            result = results[pool]
            before = losses[pool]
            used = min(before, result) if result > 0 else ZERO
            taxable = result - used if result > 0 else ZERO
            losses[pool] = before - used + (-result if result < 0 else ZERO)
            pool_tax = taxable * RATES[pool]
            tax += pool_tax
            if result or before or data.pool_withholding[pool]:
                pools.append(
                    TaxPoolResponse(
                        pool=pool,
                        rate=RATES[pool],
                        result=result,
                        loss_before=before,
                        loss_used=used,
                        taxable=taxable,
                        tax=pool_tax,
                        loss_after=losses[pool],
                        withholding=data.pool_withholding[pool],
                    )
                )
        available = withholding_left + data.withholding
        used_withholding = min(available, tax)
        withholding_left = available - used_withholding
        previous_darf = darf_carry
        due = _money(tax - used_withholding + darf_carry)
        darf, darf_carry = (due, ZERO) if due >= MINIMUM_DARF else (ZERO, due)
        if month.year == year:
            exempt_stock_gains += exempt_gain
            exempt_fund_gains += data.exempt_fund_gain
            result_months.append(
                TaxMonthResponse(
                    month=month,
                    stock_sales=data.stock_sales,
                    exempt=exempt and data.stock_sales > 0,
                    exempt_gain=exempt_gain,
                    result=data.result,
                    loss_after=sum(losses.values(), ZERO),
                    tax=tax,
                    withholding_month=data.withholding,
                    withholding_used=used_withholding,
                    previous_darf=previous_darf,
                    darf=darf,
                    carried=darf_carry,
                    due_date=darf_due_date(month) if darf else None,
                    pools=pools,
                    sales=sorted(data.sales, key=lambda sale: (sale.trade_date, sale.ticker)),
                )
            )
        month = (month.replace(day=28) + timedelta(days=4)).replace(day=1)

    others = other_assets(db, user_id, portfolio_id, year, today)
    holdings = sorted([*holdings, *others.holdings], key=lambda holding: (holding.code, holding.ticker.casefold()))
    return IncomeTaxResponse(
        year=year,
        years=years,
        portfolio_id=portfolio_id,
        months=result_months,
        holdings=holdings,
        listed=bool(trades),
        pgbl_plans=others.pgbl,
        pension_contributions=others.contributions,
        multimarket_funds=others.multimarket,
        incomes=[
            *_incomes(db, user_id, portfolio_id, year, today, instruments, grouped),
            # What the broker withheld on these sales is not in the notes.
            *(
                TaxIncomeResponse(
                    instrument_id=instrument_id,
                    ticker=instruments[instrument_id].ticker,
                    category="etf_rf",
                    kind="fixed_income",
                    gross=gain,
                    withholding=None,
                    net=gain,
                )
                for instrument_id, gain in sorted(fixed_income_gains.items())
                if gain > 0
            ),
            *others.incomes,
        ],
        exempt_stock_gains=exempt_stock_gains,
        exempt_fund_gains=exempt_fund_gains,
        losses=[
            TaxPoolResponse(
                pool=pool,
                rate=RATES[pool],
                result=ZERO,
                loss_used=ZERO,
                taxable=ZERO,
                tax=ZERO,
                loss_after=losses[pool],
            )
            for pool in POOLS
            if losses[pool]
        ],
        withholding_left=withholding_left,
        unclassified=unclassified,
        unverified=unverified,
        bonuses=bonuses,
    )


def _incomes(
    db: Session,
    user_id: int,
    portfolio_id: int,
    year: int,
    today: date,
    instruments: dict[int, Instrument],
    grouped: dict[int, list[Movement]],
) -> list[TaxIncomeResponse]:
    """Distributions credited in the year, by instrument and tax treatment."""
    for instrument_id in grouped:
        recognize_distributions(db, user_id, instrument_id)
    db.commit()
    rows = db.exec(
        select(CorporateActionCredit, CorporateAction)
        .join(CorporateAction, CorporateAction.id == CorporateActionCredit.corporate_action_id)
        .join(Portfolio, Portfolio.id == CorporateActionCredit.portfolio_id)
        .where(
            Portfolio.user_id == user_id,
            Portfolio.id == portfolio_id,
            CorporateActionCredit.reconciliation_status != "automatic_pending",
            CorporateActionCredit.credited_date >= date(year, 1, 1),
            CorporateActionCredit.credited_date <= min(date(year, 12, 31), today),
        )
    ).all()
    totals: dict[tuple[int, str], list] = {}
    for credit, action in rows:
        instrument = instruments.get(action.instrument_id) or db.get(Instrument, action.instrument_id)
        if instrument is None:
            continue
        category = tax_category(instrument.instrument_type) or "unknown"
        if category == "etf" and is_fixed_income_etf(db, instrument.ticker, instrument.instrument_type):
            category = "etf_rf"
        kind = _distribution_kind(action, category, credit.withholding)
        key = (instrument.id, kind)
        gross = credit.gross_amount if credit.gross_amount is not None else credit.amount + (credit.withholding or ZERO)
        entry = totals.setdefault(key, [instrument, category, ZERO, ZERO, ZERO, True])
        entry[2] += gross
        entry[3] += credit.withholding or ZERO
        entry[4] += credit.amount
        entry[5] = entry[5] and (credit.withholding is not None or kind not in ("jcp", "fixed_income"))
    return [
        TaxIncomeResponse(
            instrument_id=instrument.id,
            ticker=instrument.ticker,
            category=category,
            kind=kind,
            gross=gross,
            withholding=withholding if known else None,
            net=net,
        )
        for (_, kind), (instrument, category, gross, withholding, net, known) in sorted(
            totals.items(), key=lambda pair: (pair[0][1], pair[1][0].ticker)
        )
    ]
