"""Bens e Direitos of the annual return: where each investment goes, and its
cost on 31 December of the year before and of the year.

The group and code are the IRPF 2026 program's own tables
(``lib/resources/tipoBens.xml``); ``docs/telas/imposto-de-renda.md`` lists
the ones used here. Check them against the program each year.

Every asset is declared at its acquisition cost (custo de aquisição), as the
Receita asks for bens e direitos: listed assets by the CPF's average cost
(``income_tax``), the others by the cost of the lots still held, from each
asset class's ledger. A VGBL is declared by the premiums paid, the cost of
its contributions still held; a PGBL is not a bem (its contributions go to
Pagamentos Efetuados), so it is only named.

Income of the year (``incomes``), for the return's Rendimentos Isentos (code
12: LCI, LCA, LCD, CRI, CRA and incentivized debentures) and Tributação
Exclusiva (code 06: everything else, by the net amount): what was realized
in the year, by redemptions, sales, maturities, coupons and interest. A
fund's is each redemption's gain (before the come-cotas withheld from the
quotas redeemed) and the tax it made final; the other classes', from the
ledger's cash flows and the cost held on each 31 December: what came in
(sales, maturities, payments) less the cost that left. A loss is not
declared.

Pension plans (P&R IRPF 2026, pergunta 187): a PGBL's contributions of the
year go to Pagamentos Efetuados (code 36, deductible up to 12% of the
taxable income); a redemption is taxed on the whole amount in a PGBL and on
the gain in a VGBL. In the regressive table it is tributação exclusiva (the
program has no code of its own: "12 – Outros"); in the progressive one, a
taxable income from a company, its 15% withheld offset in the return.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from sqlmodel import Session, select

from ..models import BANK_MOVEMENTS, BOND_MOVEMENTS, CORPORATE_MOVEMENTS, FUND_MOVEMENTS, Instrument, Movement
from ..schemas import TaxContributionResponse, TaxHoldingResponse, TaxIncomeResponse
from .allocation import fund_class

ZERO = Decimal("0")

# (code, short name) of each kind, from the program's table of bens.
STOCKS = ("03.01", "Ações")
LISTED_ASSETS = ("04.04", "Ativos negociados em bolsa")
TAXED_TITLES = ("04.02", "Títulos sujeitos à tributação")
EXEMPT_TITLES = ("04.03", "Títulos isentos de tributação")
COME_COTAS_FUNDS = ("07.01", "Fundos com come-cotas")
FIAGRO = ("07.02", "Fiagro")
FII = ("07.03", "FII")
EQUITY_FUNDS = ("07.04", "Fundos de ações")
ETF = ("07.06", "ETF")
FIP_IE = ("07.07", "FIP-IE")
FI_INFRA = ("07.10", "FI-Infra")
VGBL = ("99.06", "VGBL")

# Listed assets by their tax category (``income_tax.CATEGORIES``) and type.
LISTED_CODES: dict[str, tuple[str, str]] = {
    "STOCK": STOCKS,
    "BDR": LISTED_ASSETS,
    "BDR_ETF": LISTED_ASSETS,
    "ETF": ETF,
    "FII": FII,
    "FIAGRO": FIAGRO,
    "FI_INFRA": FI_INFRA,
    "FIP_IE": FIP_IE,
}


FIXED_INCOME_ETF = ("07.08", "ETF de renda fixa")


def listed_code(instrument_type: str | None, fixed_income: bool = False) -> tuple[str, str]:
    """A fixed income ETF (B3's "ETF-RF" list) has its own code."""
    if fixed_income and instrument_type == "ETF":
        return FIXED_INCOME_ETF
    return LISTED_CODES.get(instrument_type or "", STOCKS)


@dataclass
class OtherAssets:
    holdings: list[TaxHoldingResponse]
    # PGBL plans held: not a bem, named so the page can say where they go.
    pgbl: list[str]
    # Multimarket funds: the program has their own code (07.13) besides 07.01.
    multimarket: list[str]
    incomes: list[TaxIncomeResponse]
    contributions: list[TaxContributionResponse]


def _movements(db: Session, user_id: int, portfolio_id: int, types: tuple[str, ...]) -> dict[int, list[Movement]]:
    grouped: dict[int, list[Movement]] = defaultdict(list)
    for movement in db.exec(
        select(Movement).where(
            Movement.user_id == user_id,
            Movement.portfolio_id == portfolio_id,
            Movement.deleted_at.is_(None),
            Movement.movement_type.in_(types),
        )
    ).all():
        grouped[movement.instrument_id].append(movement)
    return grouped


def movement_years(db: Session, user_id: int, portfolio_id: int) -> set[int]:
    """Years with some movement of any class but the listed ones."""
    types = FUND_MOVEMENTS + BOND_MOVEMENTS + BANK_MOVEMENTS + CORPORATE_MOVEMENTS
    return {
        day.year
        for day in db.exec(
            select(Movement.movement_date).where(
                Movement.user_id == user_id,
                Movement.portfolio_id == portfolio_id,
                Movement.deleted_at.is_(None),
                Movement.movement_type.in_(types),
            )
        ).all()
    }


def _holding(
    instrument: Instrument,
    name: str,
    code: tuple[str, str],
    category: str,
    product: str | None,
    snapshots: tuple,
) -> TaxHoldingResponse | None:
    (previous_quantity, previous_cost), (quantity, cost) = snapshots
    if not (previous_cost or cost):
        return None
    return TaxHoldingResponse(
        instrument_id=instrument.id,
        ticker=name,
        name=instrument.name,
        category=category,
        code=code[0],
        code_name=code[1],
        asset_class=instrument.asset_class,
        product=product,
        previous_quantity=previous_quantity,
        previous_cost=previous_cost,
        quantity=quantity,
        cost=cost,
    )


def _snapshots(state, days: tuple[date, date], quantity: bool = True) -> tuple:
    """(quantity, cost) on each day; nothing held before the first movement."""
    values = []
    for day in days:
        snapshot = state.snapshots.get(day)
        if snapshot is None:
            values.append((ZERO, ZERO) if quantity else (None, ZERO))
        else:
            values.append((snapshot.quantity if quantity else None, snapshot.cost))
    return tuple(values)


def _income(
    out: OtherAssets, instrument: Instrument, name: str, category: str, exempt: bool, gross, withholding
) -> None:
    """A row of the year's income, when there was some."""
    if gross <= 0:
        return
    withholding = ZERO if exempt else withholding
    out.incomes.append(
        TaxIncomeResponse(
            instrument_id=instrument.id,
            ticker=name,
            category=category,
            kind="exempt_fixed_income" if exempt else "fixed_income",
            gross=gross,
            withholding=withholding,
            net=gross - withholding,
        )
    )


def _flow_income(state, days: tuple[date, date]) -> tuple[Decimal, Decimal]:
    """(income, tax and fees withheld) realized between the two days, from a
    ledger's cash flows: what came in less the cost that left."""
    costs = [state.snapshots[day].cost if day in state.snapshots else ZERO for day in days]
    purchases = sales = distributions = kept = ZERO
    for day, flow in state.flows.items():
        if days[0] < day <= days[1]:
            purchases += flow.purchases
            sales += flow.sales
            distributions += getattr(flow, "distributions", ZERO)
            kept += flow.kept
    return sales + distributions - (costs[0] + purchases - costs[1]), kept


def _pension_income(out: OtherAssets, instrument, name: str, plan: str, movements, state, days) -> None:
    """A plan's contributions (PGBL) and redemptions of the year."""
    from ..funds.ledger import amount_of

    in_year = [m for m in movements if days[0] < m.movement_date <= days[1]]
    if plan == "PGBL":
        paid = sum((amount_of(m) for m in in_year if m.movement_type == "subscription"), ZERO)
        if paid > 0:
            out.contributions.append(TaxContributionResponse(instrument_id=instrument.id, ticker=name, amount=paid))
    # A redemption saved without the table takes the plan's, when it has one.
    tables = {m.tax_regime for m in movements if m.movement_type == "subscription" and m.tax_regime}
    totals: dict[str, list[Decimal]] = {}
    for redemption in state.redemptions:
        movement = redemption.movement
        if not days[0] < movement.movement_date <= days[1]:
            continue
        table = movement.tax_regime or (next(iter(tables)) if len(tables) == 1 else "regressive")
        kind = "pension_taxable" if table == "progressive" else "pension_exclusive"
        base = redemption.gross if plan == "PGBL" else max(redemption.gross - redemption.cost, ZERO)
        entry = totals.setdefault(kind, [ZERO, ZERO])
        entry[0] += base
        entry[1] += movement.withholding_tax
    for kind, (gross, withholding) in totals.items():
        if gross > 0:
            out.incomes.append(
                TaxIncomeResponse(
                    instrument_id=instrument.id,
                    ticker=f"{name} · {plan}",
                    category="pension",
                    kind=kind,
                    gross=gross,
                    withholding=withholding,
                    net=gross - withholding,
                )
            )


def _funds(db, grouped, instruments, days, through, out: OtherAssets) -> None:
    from ..funds.ledger import replay
    from ..funds.services import entry_of, product_of, quotes_of, regime_of

    for instrument_id, items in grouped.items():
        instrument = instruments[instrument_id]
        entry = entry_of(instrument)
        product = product_of(instrument)
        quotes = quotes_of(db, instrument_id, through)
        if product == "pension":
            for plan in sorted({m.pension_plan for m in items if m.pension_plan}):
                own = [m for m in items if m.pension_plan == plan]
                state = replay(own, quotes, through, product=product, come_cotas=entry.come_cotas, days=days)
                _pension_income(out, instrument, entry.short_name, plan, own, state, days)
                if plan != "VGBL":
                    if any(m.movement_date <= days[1] for m in own):
                        out.pgbl.append(entry.short_name)
                    continue
                holding = _holding(instrument, entry.short_name, VGBL, "pension", product, _snapshots(state, days))
                if holding:
                    out.holdings.append(holding)
            continue
        regime = regime_of(db, items[0].user_id, instrument)
        state = replay(items, quotes, through, product=product, come_cotas=entry.come_cotas, days=days, regime=regime)
        code = EQUITY_FUNDS if regime == "equity" else COME_COTAS_FUNDS
        gross = withholding = ZERO
        for redemption in state.redemptions:
            movement = redemption.movement
            if days[0] < movement.movement_date <= days[1]:
                taxes = movement.withholding_tax + movement.iof
                gross += redemption.gross - redemption.cost + redemption.withheld
                withholding += taxes + redemption.withheld
        _income(out, instrument, entry.short_name, "fund", False, gross, withholding)
        holding = _holding(instrument, entry.short_name, code, "fund", product, _snapshots(state, days))
        if holding:
            out.holdings.append(holding)
            names = " ".join(filter(None, (entry.name, entry.fund_name)))
            if code == COME_COTAS_FUNDS and fund_class(entry.classification, entry.anbima_classification, names)[0] == (
                "multimarket"
            ):
                out.multimarket.append(entry.short_name)


def _bonds(db, user_id, grouped, instruments, days, through, out: OtherAssets) -> None:
    from ..government_bonds.services import bond_ledger, entry_of, taxable_shares

    shares = taxable_shares(db, user_id, through)
    for instrument_id, items in grouped.items():
        instrument = instruments[instrument_id]
        state = bond_ledger(db, instrument, items, through, days=days, shares=shares)
        name = entry_of(instrument).name
        _income(out, instrument, name, "government_bond", False, *_flow_income(state, days))
        holding = _holding(instrument, name, TAXED_TITLES, "government_bond", None, _snapshots(state, days))
        if holding:
            out.holdings.append(holding)


def _banks(db, grouped, instruments, days, through, out: OtherAssets) -> None:
    from ..bank_securities.services import bank_ledger, curve, terms_of

    if not grouped:
        return
    first = min(m.movement_date for items in grouped.values() for m in items)
    rates = curve(db, first, through)
    for instrument_id, items in grouped.items():
        instrument = instruments[instrument_id]
        terms = terms_of(instrument)
        state = bank_ledger(db, instrument, items, through, days=days, rates=rates)
        code = EXEMPT_TITLES if terms.exempt else TAXED_TITLES
        _income(out, instrument, terms.name, "bank", terms.exempt, *_flow_income(state, days))
        holding = _holding(instrument, terms.name, code, "bank", terms.kind, _snapshots(state, days, quantity=False))
        if holding:
            out.holdings.append(holding)


def _debts(db, grouped, instruments, days, through, out: OtherAssets) -> None:
    from ..corporate_debt.services import corporate_ledger, exempt_of, name_of

    for instrument_id, items in grouped.items():
        instrument = instruments[instrument_id]
        state = corporate_ledger(db, instrument, items, through, days=days)
        exempt = exempt_of(instrument)
        code = EXEMPT_TITLES if exempt else TAXED_TITLES
        product = instrument.instrument_type
        _income(out, instrument, name_of(instrument), "corporate", exempt, *_flow_income(state, days))
        holding = _holding(instrument, name_of(instrument), code, "corporate", product, _snapshots(state, days))
        if holding:
            out.holdings.append(holding)


def other_assets(db: Session, user_id: int, portfolio_id: int, year: int, today: date) -> OtherAssets:
    """Funds, pension plans, Tesouro, bank titles and corporate debt held on
    31 December of the year before and of the year (today, in the year
    still running)."""
    days = (date(year - 1, 12, 31), min(date(year, 12, 31), today))
    through = days[1]
    out = OtherAssets(holdings=[], pgbl=[], multimarket=[], incomes=[], contributions=[])
    by_class = {
        types: _movements(db, user_id, portfolio_id, types)
        for types in (FUND_MOVEMENTS, BOND_MOVEMENTS, BANK_MOVEMENTS, CORPORATE_MOVEMENTS)
    }
    ids = {instrument_id for grouped in by_class.values() for instrument_id in grouped}
    if not ids:
        return out
    instruments = {i.id: i for i in db.exec(select(Instrument).where(Instrument.id.in_(ids))).all()}
    _funds(db, by_class[FUND_MOVEMENTS], instruments, days, through, out)
    _bonds(db, user_id, by_class[BOND_MOVEMENTS], instruments, days, through, out)
    _banks(db, by_class[BANK_MOVEMENTS], instruments, days, through, out)
    _debts(db, by_class[CORPORATE_MOVEMENTS], instruments, days, through, out)
    return out
