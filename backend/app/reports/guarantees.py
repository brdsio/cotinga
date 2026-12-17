"""What the deposit guarantee covers in one portfolio's private fixed income.

Each portfolio is one CPF, as on the income tax pages. Rules (FGC's statute,
Resolução CMN 4.222/2013 and its updates; FGCoop's, Resolução CMN 4.284/2013):

- FGC: up to R$ 250 mil per CPF and conglomerate, principal and interest up
  to the decree, whatever the platform. CDB, RDB, LC, LCI, LCA and LCD (the
  CMN extended the guarantee to LCD in nov/2024). Payments to the same CPF
  are capped at R$ 1 milhão in four years, counted from the first
  intervention or liquidation it was paid for.
- FGCoop: up to R$ 250 mil per CPF and cooperative (each institution on its
  own: cooperatives have no conglomerate), without the four-year cap.
- Debentures, CRI and CRA have no guarantee: they are grouped by the issuer's
  CNPJ root (for CRI and CRA, the securitization company's).

The conglomerate is the one of IF.data's last quarter; a title of a
liquidated issuer keeps the one of the quarter before the decree (the
liquidated institution leaves its conglomerate afterwards).
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal

from sqlmodel import Session

from ..bank_securities.ledger import short_issuer
from ..bank_securities.services import bank_positions, issuer_of, liquidated_on, terms_of
from ..core.decimals import financial_precision
from ..corporate_debt.services import corporate_positions, debenture_of, kind_of, securitized_of
from ..models import Instrument
from ..schemas import GuaranteeGroupResponse, GuaranteesResponse, GuaranteeTitleResponse, PositionResponse
from ..sources.bank_issuers import BankIssuers
from ..sources.corporate_data import short_name
from ..sources.cvm_funds import digits
from .income_tax import tax_portfolio

ZERO = Decimal("0")
LIMIT = Decimal("250000")
CEILING = Decimal("1000000")


def _title(position: PositionResponse) -> GuaranteeTitleResponse:
    return GuaranteeTitleResponse(
        instrument_id=position.instrument_id,
        name=position.name or position.ticker,
        asset_class=position.asset_class,
        product=position.product,
        value=position.market_value or ZERO,
    )


def _bank_group(instrument: Instrument, issuers: BankIssuers | None) -> tuple[str, str, str, date | None]:
    """The FGC's unit of a title: its key, name, guarantor and the decree of
    the issuer's liquidation, when recorded."""
    terms = terms_of(instrument)
    decree = liquidated_on(instrument)
    issuer = issuers.issuer(terms.issuer, decree) if issuers is not None else None
    issuer = issuer or issuer_of(instrument)
    if issuer is None:
        return terms.issuer, short_issuer(terms.issuer_name), "FGC", decree
    if issuer.guarantor == "FGCoop":
        return issuer.code, short_issuer(issuer.name), "FGCoop", decree
    return issuer.group, short_issuer(issuer.group_name), "FGC", decree


def _corporate_issuer(instrument: Instrument) -> tuple[str, str]:
    if kind_of(instrument) == "debenture":
        entry = debenture_of(instrument)
        cnpj, name = entry.cnpj, entry.issuer
    else:
        securitized = securitized_of(instrument)
        cnpj, name = securitized.issuer_cnpj, securitized.issuer
    root = digits(cnpj or "")[:8]
    return root or name, short_name(name)


def _sorted(groups: dict[str, GuaranteeGroupResponse]) -> list[GuaranteeGroupResponse]:
    for group in groups.values():
        group.titles.sort(key=lambda item: item.value, reverse=True)
    return sorted(groups.values(), key=lambda item: item.value, reverse=True)


@financial_precision()
def guarantees_report(
    db: Session,
    user_id: int,
    portfolio_id: int | None,
    issuers: BankIssuers | None,
    today: date | None = None,
) -> GuaranteesResponse:
    today = today or date.today()
    portfolio = tax_portfolio(db, user_id, portfolio_id)
    assert portfolio.id is not None

    insured: dict[str, GuaranteeGroupResponse] = {}
    for position in bank_positions(db, user_id, portfolio.id):
        instrument = db.get(Instrument, position.instrument_id)
        key, name, guarantor, decree = _bank_group(instrument, issuers)
        group = insured.setdefault(
            f"{guarantor}:{key}",
            GuaranteeGroupResponse(key=key, name=name, guarantor=guarantor, liquidated_on=decree),
        )
        group.titles.append(_title(position))
        group.value += position.market_value or ZERO
    for group in insured.values():
        group.covered = min(group.value, LIMIT)
        group.above = group.value - group.covered

    unsecured: dict[str, GuaranteeGroupResponse] = {}
    for position in corporate_positions(db, user_id, portfolio.id):
        instrument = db.get(Instrument, position.instrument_id)
        key, name = _corporate_issuer(instrument)
        group = unsecured.setdefault(key, GuaranteeGroupResponse(key=key, name=name, guarantor=None))
        group.titles.append(_title(position))
        group.value += position.market_value or ZERO

    fgc = sum((group.covered for group in insured.values() if group.guarantor == "FGC"), ZERO)
    return GuaranteesResponse(
        portfolio_id=portfolio.id,
        as_of=today,
        limit=LIMIT,
        ceiling=CEILING,
        covered=sum((group.covered for group in insured.values()), ZERO),
        above=sum((group.above for group in insured.values()), ZERO),
        unsecured=sum((group.value for group in unsecured.values()), ZERO),
        fgc_covered=fgc,
        insured=_sorted(insured),
        unsecured_groups=_sorted(unsecured),
    )
