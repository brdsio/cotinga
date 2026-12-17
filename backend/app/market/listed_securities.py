"""Catalog of B3 codes built from the official daily quotes (``b3_history``).

The catalog answers three questions without any per-request network call once
a year is cached: did this code trade on that day, which codes are the same
security across a ticker change, and what traded on a given session.
"""

from __future__ import annotations

import threading
from bisect import bisect_right
from collections import defaultdict
from datetime import date
from decimal import Decimal

import pyarrow.compute as pc
from sqlmodel import Session, select

from ..background import cpu_lane
from ..models import ListedSecurity, ListedSecurityYear, utc_now
from ..sources.b3_history import B3History, B3HistoryUnavailable
from ..sources.b3_names import ascii_upper, split_specification

_merge_lock = threading.Lock()

# BDI of subscription rights and receipts (ITSA10, "PN REC"): they carry the
# company's trading name and class, but a note only means them when it says so.
RIGHTS_BDI = "10"
RIGHTS_MARKERS = {"DIR", "REC", "DO", "RC"}

# A ticker change keeps the price: the old code's last close and the new
# code's first close differ only by one session's move.
CONTINUITY = (Decimal("0.95"), Decimal("1.05"))


def share_class(specification: str) -> str:
    """ON, PN, PNA, UNT, CI...: the first token of the specification."""
    return specification.split()[0] if specification.split() else ""


def merge_year(db: Session, history: B3History, year: int) -> bool:
    """Merge one cached year into the catalog. True when anything changed."""
    through = history.through(year)
    if through is None:
        return False
    # Another session may have merged it meanwhile: read the marker afresh.
    marker = db.exec(
        select(ListedSecurityYear).where(ListedSecurityYear.year == year).execution_options(populate_existing=True)
    ).first()
    if marker is not None and marker.through >= through:
        return False
    existing = {
        (row.ticker, row.isin): row
        for row in db.exec(select(ListedSecurity).where(ListedSecurity.market == "B3")).all()
    }
    for item in history.summary(year):
        row = existing.get((item["ticker"], item["isin"]))
        if row is None:
            row = ListedSecurity(market="B3", **item)
        else:
            if item["first_trade_date"] < row.first_trade_date:
                row.first_trade_date, row.first_close = item["first_trade_date"], item["first_close"]
            if item["last_trade_date"] >= row.last_trade_date:
                row.last_trade_date, row.last_close = item["last_trade_date"], item["last_close"]
                # The latest session names the security as it is now known.
                row.name, row.specification, row.bdi = item["name"], item["specification"], item["bdi"]
            row.updated_at = utc_now()
        db.add(row)
    if marker is None:
        marker = ListedSecurityYear(year=year, through=through)
    marker.through, marker.updated_at = through, utc_now()
    db.add(marker)
    db.flush()
    return True


def infer_successors(db: Session, history: B3History) -> None:
    """Link codes that stopped trading to the code that continued them.

    A link needs the old code's last session to be followed, on the very next
    session, by a new code's first one, and either the same ISIN (the security
    itself did not change) or the same trading name and share class at a
    continuous price. Ambiguous or discontinuous cases (mergers, conversions,
    subscription receipts) stay unlinked.
    """
    years = sorted(db.exec(select(ListedSecurityYear.year)).all())
    if not years:
        return
    calendar = sorted(day for year in years for day in history.trading_days(year))
    if not calendar:
        return
    covered_from, covered_through = calendar[0], calendar[-1]
    rows = list(db.exec(select(ListedSecurity).where(ListedSecurity.market == "B3")).all())
    starting: dict[date, list[ListedSecurity]] = defaultdict(list)
    for row in rows:
        if row.first_trade_date > covered_from:
            starting[row.first_trade_date].append(row)
    for row in rows:
        if row.successor_basis == "manual":
            continue
        successor, basis = None, None
        index = bisect_right(calendar, row.last_trade_date)
        # A code that traded until the last cached session simply continues.
        if row.last_trade_date < covered_through and index < len(calendar):
            following = calendar[index]
            # Consecutive years must both be cached to see the next session.
            if following.year - row.last_trade_date.year <= 1:
                candidates = [new for new in starting.get(following, []) if new.ticker != row.ticker]
                same_isin = [new for new in candidates if new.isin == row.isin]
                continuous = [
                    new
                    for new in candidates
                    if new.name == row.name
                    and share_class(new.specification) == share_class(row.specification)
                    and new.bdi == row.bdi
                    and new.first_close > 0
                    and CONTINUITY[0] <= row.last_close / new.first_close <= CONTINUITY[1]
                ]
                if len(same_isin) == 1:
                    successor, basis = same_isin[0].ticker, "same_isin"
                elif len(continuous) == 1:
                    successor, basis = continuous[0].ticker, "inferred"
        if (row.successor_ticker, row.successor_basis) != (successor, basis):
            row.successor_ticker, row.successor_basis, row.updated_at = successor, basis, utc_now()
            db.add(row)
    db.flush()


def years_since(history: B3History, first: int) -> list[int]:
    """The years a code of `first` needs to be followed to today: a ticker
    change is only seen with the years on both sides of it. Years B3 has no
    file for (the current one before its first session) are left out."""
    from ..sources.b3_history import FIRST_YEAR

    return [year for year in range(max(first, FIRST_YEAR), history.now().year + 1) if not history.absent(year)]


def ensure_catalog(db: Session, history: B3History, years: list[int] | set[int] | range, refresh: bool = True) -> bool:
    """Cache and merge the years. False when any of them is unavailable.
    Without refresh, only years already cached count (nothing downloads)."""
    complete, ready = True, []
    for year in sorted(set(years)):
        if not refresh and not history.cached(year):
            complete = False
            continue
        try:
            available = history.ensure_year(year, refresh=refresh)
        except B3HistoryUnavailable:
            available = False
        if available:
            ready.append(year)
        else:
            complete = False
    # Background refreshes, syncs and requests may merge the same year at
    # once. The lane first, then the merge lock, always in this order.
    with cpu_lane(f"catálogo da B3 de {', '.join(map(str, ready))}" if ready else ""), _merge_lock:
        changed = False
        for year in ready:
            changed |= merge_year(db, history, year)
        if changed:
            infer_successors(db, history)
            # Shared reference data: kept even if the caller's own change fails.
            db.commit()
    return complete


def ticker_chain(db: Session, ticker: str) -> list[ListedSecurity]:
    """Every code of the same security across ticker changes, oldest first."""
    rows = list(db.exec(select(ListedSecurity).where(ListedSecurity.market == "B3")).all())
    by_ticker: dict[str, list[ListedSecurity]] = defaultdict(list)
    previous: dict[str, list[str]] = defaultdict(list)
    for row in rows:
        by_ticker[row.ticker].append(row)
        if row.successor_ticker:
            previous[row.successor_ticker].append(row.ticker)
    seen, pending = set(), [ticker]
    while pending:
        current = pending.pop()
        if current in seen:
            continue
        seen.add(current)
        pending += previous.get(current, [])
        pending += [row.successor_ticker for row in by_ticker.get(current, []) if row.successor_ticker]
    chain = [row for code in seen for row in by_ticker.get(code, [])]
    return sorted(chain, key=lambda row: (row.first_trade_date, row.ticker))


def _day(value: date) -> str:
    return value.strftime("%d/%m/%Y")


def check_traded(db: Session, history: B3History, ticker: str, day: date, download: bool = True) -> str:
    """Refuse a trade on a day the code (or the same security under another
    code) was not traded: "ok", or "pending" when the official history of the
    year is not available yet (not cached, without download, or unavailable)."""
    from ..sources.b3_history import FIRST_YEAR

    if day.year < FIRST_YEAR:
        return "ok"  # No official quotes in reais: nothing to check against.
    # Every year from the trade to today, or a later ticker change is missed:
    # without them the answer waits ("pending") instead of being wrong.
    if not ensure_catalog(db, history, years_since(history, day.year), refresh=download):
        return "pending"
    marker = db.get(ListedSecurityYear, day.year)
    if marker is not None and day <= marker.through and day not in set(history.trading_days(day.year)):
        weekday = ("segunda-feira", "terça-feira", "quarta-feira", "quinta-feira", "sexta-feira", "sábado", "domingo")[
            day.weekday()
        ]
        raise ValueError(f"Não houve pregão na B3 em {_day(day)} ({weekday}). Confira a data da operação.")
    chain = ticker_chain(db, ticker)
    if any(row.first_trade_date <= day <= row.last_trade_date for row in chain):
        return "ok"
    # Sessions not published yet: accept codes still traded recently.
    if (
        marker is not None
        and day > marker.through
        and any((marker.through - row.last_trade_date).days <= 31 for row in chain)
    ):
        return "pending"
    if not chain:
        raise ValueError(f"{ticker} não teve negócios na B3 em {day.year}. Confira o código do instrumento.")
    first = min(row.first_trade_date for row in chain)
    last = max(row.last_trade_date for row in chain)
    if day < first:
        raise ValueError(
            f"{ticker} ainda não era negociado na B3 em {_day(day)}: o primeiro pregão disponível é de {_day(first)}."
        )
    if day > last:
        raise ValueError(f"{ticker} não era mais negociado na B3 em {_day(day)}: o último pregão foi em {_day(last)}.")
    raise ValueError(f"{ticker} não teve negócios na B3 em {_day(day)}. Confira a data da operação.")


def names_match(first: str, second: str) -> bool:
    """Trading names cut at different lengths: "MOVIDA" and "MOVIDA PARTI",
    "AES TIETE E" and "AES TIETE EN". Every word of the shorter name must match,
    and only its last word may be a cut of the other's word."""
    short, long = sorted((first.split(), second.split()), key=len)
    if not short:
        return False
    return short[:-1] == long[: len(short) - 1] and long[len(short) - 1].startswith(short[-1])


def note_suggestions(db: Session, history: B3History, specification: str, days: set[date]) -> list[tuple[str, str]]:
    """Codes a brokerage note's security name may refer to, on the note days.

    Notes print the trading name and class ("EMBRAER S.A. ON"); the official
    quotes carry the trading name of each session ("EMBRAER", "ON NM"). Names
    change over the years, so they are compared on the note days. The
    suggestion is the code the security is traded under now, following ticker
    changes. Returns (code, description) pairs.
    """
    name, wanted_class = split_specification(specification)
    if not name or wanted_class is None or not days:
        return []
    rights = bool(RIGHTS_MARKERS & set(ascii_upper(specification).split()))
    # Following the code to today needs every year since the note.
    ensure_catalog(db, history, years_since(history, min(days).year))
    traded: dict[str, str] = {}  # code -> trading name on a note day
    for day in sorted(days):
        if not history.ensure_year(day.year):
            continue
        table = history.table(day.year)
        rows = (
            table.filter(pc.equal(table["trading_date"], day))
            .select(["ticker", "name", "specification", "bdi"])
            .to_pylist()
        )
        for row in rows:
            listed = ascii_upper(row["name"])
            if share_class(row["specification"]) != wanted_class or not listed:
                continue
            if (row["bdi"] == RIGHTS_BDI) != rights:
                continue
            if names_match(listed, name):
                traded.setdefault(row["ticker"], row["name"])
    by_ticker = {row.ticker: row for row in db.exec(select(ListedSecurity).where(ListedSecurity.market == "B3")).all()}
    found: dict[str, str] = {}
    for code, listed in traded.items():
        current, seen = code, {code}
        while (row := by_ticker.get(current)) and row.successor_ticker and row.successor_ticker not in seen:
            current = row.successor_ticker
            seen.add(current)
        found.setdefault(current, listed if current == code else f"{listed}, negociada como {code} na data da nota")
    return sorted(found.items())
