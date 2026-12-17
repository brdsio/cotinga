"""Turn parsed brokerage notes into movements, only when the note adds up.

Checks use the note's own totals: line values against "Valor das operações",
buys and sells against their totals, and costs against "Líquido para". A note
that does not reconcile is never imported.

Costs are allocated to each movement in proportion to its gross value; the
cent left over by rounding goes to the largest movement so the allocation
adds up exactly. IRRF is a tax prepayment, not a cost: it is allocated only
across sales and kept apart from fees.
"""

from __future__ import annotations

import re
from collections import defaultdict
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date
from decimal import ROUND_DOWN, Decimal

from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlmodel import Session, select

from ..core.catalog import aliases_list, normalize_name
from ..core.portfolio import visible_institutions
from ..listed.analytics import validate_ledger
from ..listed.ledger import ShortSaleRequired
from ..models import (
    BrokerageNote,
    Institution,
    Instrument,
    InvestmentAccount,
    Movement,
    NoteSecurityTicker,
    Portfolio,
    utc_now,
)
from .parser import SUPPORTED_MARKETS, ParsedNote

CENT = Decimal("0.01")
ZERO = Decimal("0")
UNIT_PRICE_PLACES = Decimal("0.0000000001")


@dataclass
class PlannedMovement:
    ticker: str | None  # None until the investor confirms it (older notes)
    movement_type: str  # buy | sell
    specification: str  # how the note names the security
    quantity: Decimal
    gross_value: Decimal
    unit_price: Decimal
    fees: Decimal = ZERO
    withholding_tax: Decimal = ZERO
    day_trade: bool = False


@dataclass
class AccountMatch:
    """Where a note's movements go: the investor's account at its broker."""

    status: str  # existing | create | choose
    institution_id: str | None = None
    institution_name: str | None = None
    account_id: int | None = None


@dataclass
class NotePlan:
    note: ParsedNote
    costs: Decimal | None
    movements: list[PlannedMovement]
    issues: list[str]
    already_imported: bool = False
    account: AccountMatch = field(default_factory=lambda: AccountMatch("choose"))

    @property
    def key(self) -> str:
        return note_key(self.note)


def note_key(note: ParsedNote) -> str:
    """How the screen names a note: "<broker CNPJ>:<note number>"."""
    return f"{note.broker_tax_id or '?'}:{note.note_number}"


def allocate(total: Decimal, weights: list[Decimal]) -> list[Decimal]:
    """Split ``total`` in cents proportionally; the remainder goes to the largest weight."""
    if not weights:
        return []
    base = sum(weights, ZERO)
    if base == 0 or total == 0:
        return [ZERO for _ in weights]
    shares = [(total * weight / base).quantize(CENT, rounding=ROUND_DOWN) for weight in weights]
    largest = max(range(len(weights)), key=lambda i: weights[i])
    shares[largest] += total - sum(shares, ZERO)
    return shares


def _money(value: Decimal) -> str:
    return f"R$ {value:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")


def _check(note: ParsedNote) -> tuple[Decimal | None, list[str]]:
    """Reconcile the note with itself; returns the costs that exclude IRRF."""
    issues = list(note.issues)
    if not note.lines:
        issues.append("A nota não tem negócios de renda variável.")
    for line in note.lines:
        if line.market not in SUPPORTED_MARKETS:
            issues.append(f"{line.specification}: mercado {line.market.lower()} ainda não é suportado.")
        if abs(line.quantity * line.unit_price - line.value) > CENT:
            issues.append(f"{line.specification}: quantidade × preço não bate com o valor da operação.")
    required = {
        "Valor das operações": note.operations_value,
        "Vendas à vista": note.sales,
        "Compras à vista": note.purchases,
        "Valor líquido das operações": note.operations_net,
        "Total CBLC": note.clearing_total,
        "Total Bovespa": note.exchange_fees,
        "Total corretagem / despesas": note.brokerage_fees,
        "Líquido para": note.net_amount,
        "CNPJ da corretora": note.broker_tax_id,
    }
    missing = [label for label, value in required.items() if value is None]
    if missing:
        return None, issues + [f"Não encontramos na nota: {', '.join(missing)}."]
    sales = sum((line.value for line in note.lines if line.side == "V"), ZERO)
    purchases = sum((line.value for line in note.lines if line.side == "C"), ZERO)
    if sales != note.sales or purchases != note.purchases:
        issues.append(
            f"A soma dos negócios ({_money(purchases)} em compras, {_money(sales)} em vendas) "
            f"não bate com o resumo da nota ({_money(note.purchases)} e {_money(note.sales)})."
        )
    if sales + purchases != note.operations_value:
        issues.append(
            f"A soma dos negócios ({_money(sales + purchases)}) não bate com o valor das operações "
            f"({_money(note.operations_value)})."
        )
    if sales - purchases != note.operations_net:
        issues.append("O valor líquido das operações não bate com compras e vendas.")
    # Fees itemized by the note; IRRF may or may not be deducted from the net.
    itemized = (note.operations_net - note.clearing_total) + note.exchange_fees + note.brokerage_fees
    charged = note.operations_net - note.net_amount
    if charged not in (itemized, itemized + note.withholding_tax):
        issues.append(
            f"Os custos ({_money(charged)}) não batem com as taxas discriminadas na nota ({_money(itemized)})."
        )
    if itemized < 0:
        issues.append("A nota indica custos negativos.")
    return itemized, issues


def apply_ticker_choices(notes: list[ParsedNote], choices: dict[str, str]) -> None:
    """Fill tickers the investor confirmed for securities the note names only by name."""
    from ..sources.b3_names import security_key

    if not choices:
        return
    for note in notes:
        for line in note.lines:
            if line.ticker is None:
                line.ticker = choices.get(security_key(line.specification))


def unresolved_securities(notes: list[ParsedNote]) -> list[str]:
    """Securities still without a ticker, once each, in document order."""
    from ..sources.b3_names import security_key

    keys = [security_key(line.specification) for note in notes for line in note.lines if line.ticker is None]
    return list(dict.fromkeys(keys))


def unnamed_days(notes: list[ParsedNote]) -> dict[str, set[date]]:
    """The note days of each security still without a ticker, by how the
    notes name it: the official quotes are compared on those days."""
    from ..sources.b3_names import security_key

    days: dict[str, set[date]] = {}
    for note in notes:
        for line in note.lines:
            if line.ticker is None:
                days.setdefault(security_key(line.specification), set()).add(note.trading_date)
    return days


def known_tickers(
    db: Session,
    user_id: int,
    days: dict[str, set[date]],
    check_listing: ListingCheck | None = None,
    suggest: Callable[[str, set[date]], list[str]] | None = None,
) -> dict[str, str]:
    """Tickers the investor already confirmed for securities the notes name
    only by name (``days``, from ``unnamed_days``): one saved by an earlier
    import or, before tickers were saved, the only suggestion they already
    trade. Each must have traded on the note days; otherwise the investor is
    asked again."""
    if not days:
        return {}
    saved = {
        row.specification: row.ticker
        for row in db.exec(
            select(NoteSecurityTicker).where(
                NoteSecurityTicker.user_id == user_id, NoteSecurityTicker.specification.in_(list(days))
            )
        ).all()
    }
    traded: set[str] | None = None
    found = {}
    for key, on in days.items():
        ticker = saved.get(key)
        if ticker is None and suggest is not None:
            if traded is None:
                traded = set(
                    db.exec(
                        select(Instrument.ticker)
                        .join(Movement, Movement.instrument_id == Instrument.id)
                        .where(Movement.user_id == user_id, Movement.deleted_at.is_(None))
                    ).all()
                )
            candidates = [code for code in dict.fromkeys(suggest(key, on)) if code in traded]
            ticker = candidates[0] if len(candidates) == 1 else None
        if ticker is None:
            continue
        try:
            for day in on:
                if check_listing is not None:
                    check_listing(db, ticker, day)
        except ValueError:
            continue
        found[key] = ticker
    return found


def remember_tickers(db: Session, user_id: int, choices: dict[str, str]) -> None:
    """Keep the tickers the investor confirmed, for later imports."""
    for key, ticker in choices.items():
        row = db.exec(
            select(NoteSecurityTicker).where(
                NoteSecurityTicker.user_id == user_id, NoteSecurityTicker.specification == key
            )
        ).one_or_none()
        if row is None:
            row = NoteSecurityTicker(user_id=user_id, specification=key, ticker=ticker)
        row.ticker, row.updated_at = ticker, utc_now()
        db.add(row)


def plan_note(note: ParsedNote) -> NotePlan:
    from ..sources.b3_names import security_key

    costs, issues = _check(note)
    # Lines still without a ticker are grouped by how the note names them.
    groups: dict[tuple[str, str], list] = defaultdict(list)
    for line in note.lines:
        groups[(line.ticker or security_key(line.specification), line.side)].append(line)
    sides_by_ticker: dict[str, set[str]] = defaultdict(set)
    for ticker, side in groups:
        sides_by_ticker[ticker].add(side)
    movements: list[PlannedMovement] = []
    # Buys first: on a day trade the purchase must exist before the sale.
    for (ticker, side), lines in sorted(groups.items(), key=lambda item: (item[0][1] != "C", item[0][0])):
        quantity = sum((line.quantity for line in lines), ZERO)
        gross = sum((line.value for line in lines), ZERO)
        movements.append(
            PlannedMovement(
                ticker=lines[0].ticker,
                specification=security_key(lines[0].specification),
                movement_type="buy" if side == "C" else "sell",
                quantity=quantity,
                gross_value=gross,
                unit_price=(gross / quantity).quantize(UNIT_PRICE_PLACES),
                day_trade=len(sides_by_ticker[ticker]) == 2 or any("D" in line.observations for line in lines),
            )
        )
    if costs is not None and not issues:
        for movement, fee in zip(movements, allocate(costs, [m.gross_value for m in movements]), strict=False):
            movement.fees = fee
        sells = [m for m in movements if m.movement_type == "sell"]
        for movement, tax in zip(sells, allocate(note.withholding_tax, [m.gross_value for m in sells]), strict=False):
            movement.withholding_tax = tax
    return NotePlan(note=note, costs=costs, movements=movements, issues=issues)


def _existing(db: Session, user_id: int, note: ParsedNote) -> BrokerageNote | None:
    if note.broker_tax_id is None:
        return None
    return db.exec(
        select(BrokerageNote).where(
            BrokerageNote.user_id == user_id,
            BrokerageNote.broker_tax_id == note.broker_tax_id,
            BrokerageNote.note_number == note.note_number,
        )
    ).one_or_none()


def identify_institution(db: Session, user_id: int, note: ParsedNote) -> Institution | None:
    """The broker by its registered CNPJ; failing that, by a unique name or alias match."""
    visible = visible_institutions(db, user_id)
    by_tax_id = [item for item in visible if note.broker_tax_id and item.tax_id == note.broker_tax_id]
    if len(by_tax_id) == 1:
        return by_tax_id[0]
    broker = f" {normalize_name(note.broker_name or '')} "
    if not broker.strip():
        return None
    found = [
        item
        for item in visible
        if any(
            name and f" {name} " in broker
            for name in (normalize_name(n) for n in (item.name, *aliases_list(item.search_aliases)))
        )
    ]
    return found[0] if len(found) == 1 else None


def match_account(db: Session, user_id: int, note: ParsedNote) -> AccountMatch:
    institution = identify_institution(db, user_id, note)
    if institution is None:
        return AccountMatch("choose")
    accounts = db.exec(
        select(InvestmentAccount).where(
            InvestmentAccount.user_id == user_id,
            InvestmentAccount.institution_id == institution.id,
            InvestmentAccount.default_currency == "BRL",
        )
    ).all()
    status = "existing" if len(accounts) == 1 else "create" if not accounts else "choose"
    return AccountMatch(status, institution.id, institution.name, accounts[0].id if len(accounts) == 1 else None)


def preview(db: Session, user_id: int, notes: list[ParsedNote]) -> list[NotePlan]:
    """Plan every note; repeated notes (stored or earlier in the batch) are skipped."""
    plans = [plan_note(note) for note in notes]
    seen: set[str] = set()
    for plan in plans:
        plan.already_imported = plan.key in seen or _existing(db, user_id, plan.note) is not None
        plan.account = match_account(db, user_id, plan.note)
        seen.add(plan.key)
    return plans


class ImportRejected(ValueError):
    pass


def _chosen_account(db: Session, user_id: int, account_id: int) -> InvestmentAccount:
    account = db.exec(
        select(InvestmentAccount).where(InvestmentAccount.id == account_id, InvestmentAccount.user_id == user_id)
    ).one_or_none()
    if account is None:
        raise LookupError("Banco ou corretora não encontrado.")
    if account.default_currency != "BRL":
        raise ImportRejected("Notas da B3 devem ser importadas numa conta em reais.")
    return account


# (session, instrument id) -> refresh the instrument's splits, reverse splits
# and bonuses (``quantity_events.refresh_for_import``); True when they changed.
QuantityEvents = Callable[[Session, int], bool]
# Raises ValueError when a code did not trade on a day (official B3 history).
ListingCheck = Callable[[Session, str, date], None]


def _short_sentence(ticker: str, refusal: ShortSaleRequired) -> str:
    """What the first uncovered sale of a security finds, as the trade form says it."""
    from ..listed.ledger import _units

    if refusal.quantity is None or refusal.day is None or refusal.available is None:
        return f"As vendas de {ticker} excedem a quantidade em carteira e abririam posição vendida."
    day = f"{refusal.day:%d/%m/%Y}"
    if refusal.available == 0:
        return (
            f"Você não tinha {ticker} neste portfólio e corretora em {day}. "
            f"A venda de {_units(refusal.quantity)} abre uma posição vendida até a recompra."
        )
    rest = refusal.quantity - refusal.available
    return (
        f"Você tinha {_units(refusal.available)} {ticker} em {day}. "
        f"As outras {_units(rest)} da venda abrem uma posição vendida até a recompra."
    )


def import_notes(
    db: Session,
    user_id: int,
    notes: list[ParsedNote],
    portfolio_id: int,
    account_choices: dict[str, int] | None = None,
    allow_short_sales: bool = False,
    quantity_events: QuantityEvents | None = None,
    check_listing: ListingCheck | None = None,
) -> tuple[list[NotePlan], list[int], list[str]]:
    """Import every new note atomically; repeated notes are skipped.

    Each note goes to the investor's account at the broker identified in the
    note; when there is none yet, it is created. With several accounts there,
    or an unknown broker, ``account_choices`` (note key -> account id) decides.
    ``quantity_events`` refreshes an instrument's splits and bonuses when a
    sale seems to exceed holdings, before asking whether it is a short sale.
    """
    choices = account_choices or {}
    portfolio = db.exec(
        select(Portfolio).where(Portfolio.id == portfolio_id, Portfolio.user_id == user_id)
    ).one_or_none()
    if portfolio is None:
        raise LookupError("Portfólio não encontrado.")
    plans = preview(db, user_id, notes)
    if any(plan.issues for plan in plans):
        raise ImportRejected("Há nota que não fecha com os próprios totais. Revise os avisos antes de importar.")
    if any(m.ticker is None for plan in plans if not plan.already_imported for m in plan.movements):
        raise ImportRejected("Confirme o ticker de cada papel antes de importar.")
    if check_listing is not None:
        # Every refusal at once, before anything is written.
        refused = []
        for ticker, day in sorted(
            {
                (m.ticker, plan.note.trading_date)
                for plan in plans
                if not plan.already_imported
                for m in plan.movements
                if m.ticker
            }
        ):
            try:
                check_listing(db, ticker, day)
            except ValueError as error:
                refused.append(str(error))
        if refused:
            # One piece of advice at the end, not one after each code.
            facts = [re.sub(r"\s*Confira [^.]*\.$", "", item) for item in refused]
            raise ImportRejected(" ".join(facts) + " Confira o código de cada papel e a data das notas.")
    imported: list[NotePlan] = []
    touched: set[int] = set()
    tickers: dict[int, str] = {}
    sales_by_instrument: dict[int, list[Movement]] = {}
    created: dict[str, InvestmentAccount] = {}
    try:
        for plan in plans:
            if plan.already_imported:
                continue
            note, match = plan.note, plan.account
            assert (
                note.broker_tax_id
                and plan.costs is not None
                and note.operations_value is not None
                and note.net_amount is not None
            )
            if plan.key in choices:
                account = _chosen_account(db, user_id, choices[plan.key])
            elif match.status == "existing" and match.account_id is not None:
                account = _chosen_account(db, user_id, match.account_id)
            elif match.status == "create" and match.institution_id is not None:
                account = created.get(match.institution_id)
                if account is None:
                    account = InvestmentAccount(
                        user_id=user_id, institution_id=match.institution_id, default_currency="BRL"
                    )
                    db.add(account)
                    db.flush()
                    created[match.institution_id] = account
            else:
                raise ImportRejected(f"Escolha a corretora da nota {note.note_number}.")
            record = BrokerageNote(
                user_id=user_id,
                investment_account_id=account.id,
                broker_tax_id=note.broker_tax_id,
                note_number=note.note_number,
                trading_date=note.trading_date,
                settlement_date=note.settlement_date,
                operations_value=note.operations_value,
                costs=plan.costs,
                withholding_tax=note.withholding_tax,
                net_amount=note.net_amount,
                source="sinacor_pdf",
            )
            db.add(record)
            db.flush()
            for planned in plan.movements:
                db.exec(
                    sqlite_insert(Instrument)
                    .values(market="B3", ticker=planned.ticker, currency="BRL", created_at=utc_now())
                    .on_conflict_do_nothing(index_elements=["market", "ticker"])
                )
                instrument = db.exec(
                    select(Instrument).where(Instrument.market == "B3", Instrument.ticker == planned.ticker)
                ).one()
                sales_by_instrument.setdefault(instrument.id, [])
                movement = Movement(
                    user_id=user_id,
                    instrument_id=instrument.id,
                    portfolio_id=portfolio.id,
                    investment_account_id=account.id,
                    submission_id=f"note:{record.id}:{planned.ticker}:{planned.movement_type}",
                    movement_date=note.trading_date,
                    movement_type=planned.movement_type,
                    quantity=planned.quantity,
                    unit_price=planned.unit_price,
                    fees=planned.fees,
                    withholding_tax=planned.withholding_tax,
                    day_trade=planned.day_trade,
                    brokerage_note_id=record.id,
                )
                db.add(movement)
                if planned.movement_type == "sell":
                    sales_by_instrument[instrument.id].append(movement)
                tickers[instrument.id] = planned.ticker
                touched.add(instrument.id)
            imported.append(plan)
        db.flush()
        # Replays in date order, so a sale may rely on an earlier note in the batch.
        shorts = []
        for instrument_id in sorted(touched):
            try:
                validate_ledger(db, user_id, instrument_id)
            except ShortSaleRequired as first_refusal:
                refusal = first_refusal
                # A new instrument has no splits yet: 4 units bought before a
                # 1:10 split are 40 at the later sale. Fetch them and retry.
                if quantity_events is not None and quantity_events(db, instrument_id):
                    try:
                        validate_ledger(db, user_id, instrument_id)
                        continue
                    except ShortSaleRequired as again:
                        refusal = again
                if not allow_short_sales:
                    shorts.append(_short_sentence(tickers[instrument_id], refusal))
                    continue
                # Confirmed: these sales may open a short position.
                for movement in sales_by_instrument[instrument_id]:
                    movement.short_sale = True
                db.flush()
                validate_ledger(db, user_id, instrument_id)
        if shorts:
            raise ShortSaleRequired(
                " ".join(sorted(shorts)) + " Confira se faltam notas de compra anteriores, "
                "ou importe como venda a descoberto."
            )
        db.commit()
    except Exception:
        db.rollback()
        raise
    created_names = sorted(
        {
            plan.account.institution_name or ""
            for plan in imported
            if plan.account.institution_id in created and plan.key not in choices
        }
    )
    return imported, sorted(touched), created_names
