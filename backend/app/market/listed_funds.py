"""B3's lists of listed funds, kept in the database: which ETFs are of fixed
income.

A B3 code's type (``instrument_classification``) says "ETF" for every
index fund. B3's own lists tell them apart: an ETF in the "ETF-RF" list
follows a fixed income index (Lei 13.043/2014, art. 2º). Its gains are
taxed at source as fixed income, not in the monthly DARF of the stock
exchange (Perguntas e Respostas IRPF 2026, pergunta 736); in the annual
return it is the code 07.08 of Bens e Direitos; and the allocation counts
it as fixed income, by the index it follows.

The lists are downloaded in the daily round and replace the stored ones
as a whole, only when every list came: a failed download keeps the last
lists. A code matches a fund by its first four characters (the fund's
"acronym": IMAB11 is IMAB).
"""

from __future__ import annotations

import logging
import re

from sqlmodel import Session, delete, select

from ..database import Database
from ..models import B3ListedFund
from ..sources.b3_funds import ETF_TYPES, ListedFund, listed_funds, new_client

logger = logging.getLogger(__name__)
FIXED_INCOME_ETF = "ETF-RF"
_CODE = re.compile(r"^([A-Z0-9]{4})\d{2}B?$")


def acronym_of(ticker: str) -> str | None:
    match = _CODE.match((ticker or "").upper())
    return match.group(1) if match else None


def store(db: Session, funds: list[ListedFund]) -> None:
    db.exec(delete(B3ListedFund))
    seen: set[tuple[str, str]] = set()
    for fund in funds:
        key = (fund.acronym, fund.fund_type)
        if key in seen:
            continue
        seen.add(key)
        db.add(
            B3ListedFund(
                acronym=fund.acronym,
                fund_type=fund.fund_type,
                fund_name=fund.fund_name[:300],
                trading_name=(fund.trading_name or None) and fund.trading_name[:60],
            )
        )
    db.commit()


def refresh(database: Database) -> int:
    """Download every list of ETFs and store them; the count stored."""
    with new_client() as client:
        funds = [fund for fund_type in ETF_TYPES for fund in listed_funds(client, fund_type)]
    if not funds:
        raise ValueError("As listas de ETF da B3 vieram vazias.")
    with database.session() as db:
        store(db, funds)
    logger.info("Listas de ETF da B3: %s fundos", len(funds))
    return len(funds)


def listed_fund(db: Session, ticker: str) -> B3ListedFund | None:
    """The fund of a B3 code in B3's lists; None when no list has it."""
    acronym = acronym_of(ticker)
    if acronym is None:
        return None
    rows = db.exec(select(B3ListedFund).where(B3ListedFund.acronym == acronym)).all()
    # A fixed income list wins over the general one, should both have it.
    return next((row for row in rows if row.fund_type == FIXED_INCOME_ETF), rows[0] if rows else None)


def is_fixed_income_etf(db: Session, ticker: str, instrument_type: str | None) -> bool:
    if instrument_type != "ETF":
        return False
    fund = listed_fund(db, ticker)
    return fund is not None and fund.fund_type == FIXED_INCOME_ETF
