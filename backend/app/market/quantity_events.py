"""Quantity events (bonus shares, splits, reverse splits) beyond Yahoo.

Two sources fill what Yahoo lacks, a delisted security above all:

- B3's company page lists the company's stock events (``stockDividends``):
  type, factor and data-com, per ISIN. Not every company keeps its history
  there; a company that left the exchange has none.
- B3's daily quotes mark the session a security goes ex: the specification
  gains a code ("PN EB N2": ex-bonificação; "ON EG": ex-grupamento). The
  proportion is not in the quotes. A large one is read from the price: the
  close before and the opening on the ex-date differ by about the ratio
  (68.86 before and 22.39 after a bonus of 2 new shares for 1: 3.08, so 3),
  to the nearest usual proportion (2, 3, 4, 5, 10, 20...) within 8%.
  Small bonuses (10%) are not told apart from a day's move: none is guessed.

One source per event, by priority: B3's page, then Yahoo, then the estimate
from the price (``PRIORITY``). An event near one from a source above it is
superseded, not deleted: Yahoo's superseded splits stay the basis of its
closes and dividends, which come adjusted by them.
"""

from __future__ import annotations

import json
import logging
from collections.abc import Callable
from datetime import date, timedelta
from decimal import Decimal

import httpx
from sqlalchemy import func
from sqlmodel import Session, select

from ..models import CorporateAction, DailyPrice, Instrument, Movement, SourceDocument, utc_now

logger = logging.getLogger(__name__)

QUANTITY_TYPES = ("split", "reverse_split", "stock_bonus")
# B3's company page states the event; Yahoo's ratio is exact but unofficial;
# the quotes only estimate it (and miss bonuses below 1.4).
PRIORITY = {"b3_cash": 3, "yahoo": 2, "b3_cotahist": 1}
NEARBY = 3  # days: the same event dated a session apart by another source
# B3's layout ("Tabela de ESPECI"): the letters after "E" in the code, as
# the screen names them (grammatical gender for "encontrado"). "A"
# (atualização) names no event: it only goes with another letter.
MARKERS = {
    "B": ("bonificação", "f"),
    "D": ("dividendo", "m"),
    "G": ("grupamento", "m"),
    "J": ("JCP", "m"),
    "R": ("rendimento", "m"),
    "S": ("direito de subscrição", "m"),
}
KNOWN_LETTERS = set(MARKERS) | {"A"}
TOLERANCE = Decimal("0.08")
SMALLEST = Decimal("1.4")  # below it a bonus is not told apart from the day's move
# Proportions companies use: the price picks the nearest one. A grouping of
# 10 into 1 that fell 6% on the day reads 9.4, and is 10, not 9.
RATIOS = tuple(
    Decimal(value) for value in (2, 3, 4, 5, 6, 8, 10, 12, 15, 20, 25, 30, 40, 50, 60, 80, 100, 200, 250, 500, 1000)
)


def ex_marker(specification: str | None) -> str | None:
    """The ex code of a specification ("PN EB N2" -> "EB"), if any."""
    for token in (specification or "").split()[1:]:
        if token.startswith("E") and len(token) > 1 and token[1:].isalpha():
            return token
    return None


def update_only(specification: str | None) -> bool:
    """B3's "atualização" (Tabela de ESPECI): "ATZ" after the class, with or
    without the listing segment ("CI ATZ", "ON ATZ NM", "PN ATZ N2"), or an ex
    code of "A" alone ("CI EA"). The distribution number changes but nothing
    goes ex: ETFs such as BOVA11 enter one every couple of months. Combined
    codes ("CI ERA") still carry the other event."""
    marker = ex_marker(specification)
    return "ATZ" in (specification or "").split()[1:] or (marker is not None and set(marker[1:]) == {"A"})


def marker_names(marker: str | None) -> list[tuple[str, str]] | None:
    """What went ex by B3's code: "EDJ" -> dividendo, JCP. None when a letter
    is not in B3's layout."""
    if not marker or not marker.startswith("E") or len(marker) < 2 or not set(marker[1:]) <= KNOWN_LETTERS:
        return None
    names = [MARKERS[letter] for letter in marker[1:] if letter in MARKERS]
    return names or None


def _join(words: list[str]) -> str:
    return words[0] if len(words) == 1 else ", ".join(words[:-1]) + " e " + words[-1]


def marker_label(marker: str | None) -> str | None:
    """ "EDJ" -> "Possíveis dividendo e JCP não encontrados"; "EB" ->
    "Possível bonificação não encontrada"."""
    names = marker_names(marker)
    if names is None:
        return None
    if len(names) == 1:
        name, gender = names[0]
        return f"Possível {name} não {'encontrada' if gender == 'f' else 'encontrado'}"
    feminine = all(gender == "f" for _, gender in names)
    return f"Possíveis {_join([name for name, _ in names])} não {'encontradas' if feminine else 'encontrados'}"


def marker_text(marker: str | None) -> str | None:
    """ "EDJ" -> "dividendo e JCP", for a sentence."""
    names = marker_names(marker)
    return _join([name for name, _ in names]) if names else None


def ex_sessions(db: Session, instrument_id: int, first: date, last: date) -> dict[date, dict]:
    """Sessions where B3's distribution number (DISMES) changed, with the ex
    code, the close before and the opening of the day. A ticker or ISIN
    change restarts the numbering. An update (``update_only``) carries
    nothing."""
    rows = db.exec(
        select(DailyPrice)
        .where(
            DailyPrice.instrument_id == instrument_id,
            DailyPrice.source == "b3_cotahist",
            DailyPrice.trading_date >= first - timedelta(days=10),
            DailyPrice.trading_date <= last,
        )
        .order_by(DailyPrice.trading_date)
    ).all()
    found, previous = {}, None
    for row in rows:
        try:
            raw = json.loads(row.raw_data or "{}")
        except ValueError:
            continue
        specification = raw.get("specification")
        if (
            previous is not None
            and raw.get("isin") == previous.get("isin")
            and raw.get("distribution") != previous.get("distribution")
            and row.trading_date >= first
            and not update_only(specification)
        ):
            found[row.trading_date] = {
                "marker": ex_marker(specification),
                "previous_close": previous.get("close"),
                "open": raw.get("open"),
                "close": raw.get("close"),
            }
        previous = raw
    return found


def _nearest(value: Decimal) -> Decimal | None:
    best = min(RATIOS, key=lambda ratio: abs(value / ratio - 1))
    return best if abs(value / best - 1) <= TOLERANCE else None


def ratio_from_price(marker: str | None, previous_close, opening) -> Decimal | None:
    """A usual ratio (3 for 1, or 1 for 10) the price confirms within 8%."""
    try:
        before, after = Decimal(str(previous_close)), Decimal(str(opening))
    except (ArithmeticError, TypeError, ValueError):
        return None
    if not marker or before <= 0 or after <= 0:
        return None
    ratio = before / after
    if "B" in marker[1:] and ratio >= SMALLEST:
        return _nearest(ratio)
    if "G" in marker[1:] and ratio <= 1 / SMALLEST:
        grouped = _nearest(1 / ratio)
        return 1 / grouped if grouped is not None else None
    return None


def _upsert(
    db: Session,
    instrument_id: int,
    source: str,
    key: str,
    event_type: str,
    day: date,
    numerator: Decimal,
    denominator: Decimal,
    raw: dict,
) -> CorporateAction:
    action = db.exec(
        select(CorporateAction).where(
            CorporateAction.instrument_id == instrument_id,
            CorporateAction.source == source,
            CorporateAction.source_event_id == key,
        )
    ).one_or_none()
    if action is None:
        action = CorporateAction(
            instrument_id=instrument_id, source=source, source_event_id=key, event_type=event_type, raw_data="{}"
        )
    values = (event_type, day, day, numerator, denominator)
    if action.status == "retired":
        action.status = "active"  # Read again: settle decides if it stands.
    if (
        action.event_type,
        action.ex_date,
        action.effective_date,
        action.ratio_numerator,
        action.ratio_denominator,
    ) != values:
        action.event_type, action.ex_date, action.effective_date, action.ratio_numerator, action.ratio_denominator = (
            values
        )
        action.updated_at = utc_now()
    action.raw_data = json.dumps(raw, ensure_ascii=False, sort_keys=True, default=str)
    db.add(action)
    return action


def _retire_others(db: Session, instrument_id: int, source: str, keep: set[str]) -> None:
    for action in db.exec(
        select(CorporateAction).where(
            CorporateAction.instrument_id == instrument_id,
            CorporateAction.source == source,
            CorporateAction.event_type.in_(QUANTITY_TYPES),
        )
    ).all():
        if action.source_event_id not in keep and action.status != "retired":
            action.status, action.updated_at = "retired", utc_now()
            db.add(action)


def infer_from_quotes(db: Session, instrument: Instrument, first: date, last: date) -> None:
    """Bonus and reverse-split sessions of B3's quotes, with a ratio the price
    gives clearly. Kept in step with the quotes: a session no longer read so
    retires its event."""
    keep = set()
    for day, session in ex_sessions(db, instrument.id, first, last).items():
        ratio = ratio_from_price(session["marker"], session["previous_close"], session["open"])
        if ratio is None:
            continue
        key = f"cotahist:{day.isoformat()}"
        keep.add(key)
        numerator, denominator = (ratio, Decimal(1)) if ratio > 1 else (Decimal(1), (1 / ratio).to_integral_value())
        _upsert(
            db,
            instrument.id,
            "b3_cotahist",
            key,
            "stock_bonus" if ratio > 1 else "reverse_split",
            day,
            numerator,
            denominator,
            {
                "basis": "price",
                "marker": session["marker"],
                "previous_close": session["previous_close"],
                "open": session["open"],
            },
        )
    _retire_others(db, instrument.id, "b3_cotahist", keep)
    db.flush()
    settle(db, instrument.id)


STOCK_LABELS = {"BONIFICACAO": "stock_bonus", "DESDOBRAMENTO": "split", "GRUPAMENTO": "reverse_split"}


def stock_items(content: bytes) -> list[dict]:
    """B3's stock events of a company document: ISIN, type, data-com, ratio
    (final units over initial ones). Bonus and split factors are a
    percentage of new shares (200: 1 becomes 3); a reverse split's factor is
    the multiplier itself (0,1: 10 become 1)."""
    from ..sources.b3 import parse_day, parse_number

    items = []
    for row in json.loads(content.decode("utf-8")).get("stock") or []:
        kind = STOCK_LABELS.get(str(row.get("label") or "").strip())
        factor, com_date, isin = (
            parse_number(row.get("factor")),
            parse_day(row.get("lastDatePrior")),
            str(row.get("isinCode") or ""),
        )
        if kind is None or factor is None or factor <= 0 or com_date is None or not isin:
            continue
        ratio = factor if kind == "reverse_split" else 1 + factor / 100
        items.append({"isin": isin, "type": kind, "com_date": com_date, "ratio": ratio, "label": row.get("label")})
    return items


def _state(db: Session, instrument_id: int) -> set[tuple]:
    return {
        (a.id, a.status, a.effective_date, a.ratio_numerator, a.ratio_denominator)
        for a in db.exec(
            select(CorporateAction).where(
                CorporateAction.instrument_id == instrument_id, CorporateAction.event_type.in_(QUANTITY_TYPES)
            )
        ).all()
    }


def apply_company_stock_events(
    db: Session, instrument: Instrument, isins: set[str], sessions: Callable[[int], list[date]] | None = None
) -> bool:
    """The company's stock events from B3's page, for the instrument's ISINs.
    True when the instrument's quantity events changed."""
    from .official_distributions import next_session

    before = _state(db, instrument.id)
    keep = set()
    # The company's page, under any code of the security ("@EMBR3" and "@EMBJ3").
    issuers = sorted({code[1:5] for code in isins if code.startswith("@")})
    for document in db.exec(
        select(SourceDocument).where(
            SourceDocument.source == "b3_cash",
            SourceDocument.status == "parsed",
            SourceDocument.content.is_not(None),
            SourceDocument.issuer.in_(issuers or ["-"]),
        )
    ).all():
        try:
            items = stock_items(document.content)
        except (ValueError, KeyError):
            continue
        for item in items:
            if item["isin"] not in isins:
                continue
            day = next_session(item["com_date"], sessions)
            key = f"b3stock:{item['isin']}:{item['com_date'].isoformat()}:{item['label']}"
            keep.add(key)
            ratio = item["ratio"]
            numerator, denominator = (ratio, Decimal(1)) if ratio >= 1 else (Decimal(1), (1 / ratio).normalize())
            _upsert(
                db,
                instrument.id,
                "b3_cash",
                key,
                item["type"],
                day,
                numerator,
                denominator,
                {
                    "basis": "b3_company_page",
                    "document": document.document_key,
                    "com_date": item["com_date"].isoformat(),
                },
            )
    _retire_others(db, instrument.id, "b3_cash", keep)
    db.flush()
    settle(db, instrument.id)
    return _state(db, instrument.id) != before


def settle(db: Session, instrument_id: int) -> None:
    """One source per event: a lower source's event near a higher one's is
    superseded (and active again when that one goes)."""
    actions = [
        a
        for a in db.exec(
            select(CorporateAction).where(
                CorporateAction.instrument_id == instrument_id, CorporateAction.event_type.in_(QUANTITY_TYPES)
            )
        ).all()
        if a.status != "retired" and a.effective_date and a.source in PRIORITY
    ]
    # Highest source first: its state is settled before the ones below read it.
    for action in sorted(actions, key=lambda item: -PRIORITY[item.source]):
        above = any(
            other.source != action.source
            and PRIORITY[other.source] > PRIORITY[action.source]
            and abs((other.effective_date - action.effective_date).days) <= NEARBY
            and other.status == "active"
            for other in actions
        )
        status = "superseded" if above else "active"
        if action.status != status:
            action.status, action.updated_at = status, utc_now()
            db.add(action)
    db.flush()


# --- At the import of brokerage notes ---------------------------------------

# (market, ticker, since) -> Yahoo's events of the instrument (``MarketEvent``).
YahooEvents = Callable[[str, str, date], list]
# Issuer ("PETR") -> B3's company document (``b3_cash_dividends.fetch_company``).
CompanyPage = Callable[[str], "bytes | None"]
COMPANY_REFRESH = timedelta(days=1)


def refresh_for_import(
    db: Session,
    instrument: Instrument,
    *,
    history=None,
    company_page: CompanyPage | None = None,
    yahoo: YahooEvents | None = None,
) -> bool:
    """A sale above the holding, found while importing notes: the
    instrument's quantity events since its first trade, before asking
    whether the sale is short. The sources of the sync, cheapest first:

    1. B3's quotes (COTAHIST) of the years already cached: the session the
       security went ex and, for large events, the ratio read from the price.
    2. B3's company page: the official ratio (one request per company, kept
       as a document and fetched again after a day).
    3. Yahoo: what neither has.

    ``settle`` keeps one source per event (B3's page, Yahoo, the estimate).
    Nothing here commits: the import commits or rolls back as a whole. True
    when the instrument's quantity events changed."""
    first = db.exec(select(func.min(Movement.movement_date)).where(Movement.instrument_id == instrument.id)).one()
    if first is None:
        return False
    before = _state(db, instrument.id)
    today = date.today()
    sessions = None
    if history is not None and instrument.market == "B3":
        from ..sources.b3_history import B3HistoryUnavailable
        from .data import session_calendar, store_b3_prices

        try:
            store_b3_prices(db, history, instrument, first, today, download=False)
        except (B3HistoryUnavailable, OSError) as error:
            logger.warning("Cotações da B3 indisponíveis na importação de %s: %s", instrument.ticker, error)
        else:
            infer_from_quotes(db, instrument, first, today)
            sessions = session_calendar(history)
    if company_page is not None and instrument.market == "B3":
        _company_events(db, instrument, company_page, sessions, today)
    if yahoo is not None:
        _yahoo_events(db, instrument, yahoo, first)
    settle(db, instrument.id)
    return _state(db, instrument.id) != before


def _company_events(
    db: Session,
    instrument: Instrument,
    company_page: CompanyPage,
    sessions: Callable[[int], list[date]] | None,
    today: date,
) -> None:
    from .listed_securities import ticker_chain
    from .official_distributions import instrument_isins, store_company

    chain = ticker_chain(db, instrument.ticker)
    issuer = (chain[-1].ticker if chain else instrument.ticker)[:4]  # B3 lists the company under its current code.
    fetched = db.exec(
        select(SourceDocument.fetched_at).where(SourceDocument.document_key == f"b3_cash:{issuer}")
    ).first()
    now = utc_now()
    if fetched is None or now - fetched >= COMPANY_REFRESH:
        try:
            content = company_page(issuer)
        except (httpx.HTTPError, ValueError) as error:
            logger.warning("Página da B3 indisponível na importação de %s: %s", instrument.ticker, error)
            content = None
        if content is not None:
            store_company(db, issuer, content, today)
    apply_company_stock_events(db, instrument, instrument_isins(db, instrument), sessions)


def _yahoo_events(db: Session, instrument: Instrument, fetch: YahooEvents, since: date) -> None:
    """Yahoo's splits and bonuses, stored as the sync stores them (same source
    and event id): the sync later only completes them."""
    try:
        events = [
            item for item in fetch(instrument.market, instrument.ticker, since) if item.event_type in QUANTITY_TYPES
        ]
    except Exception as error:  # The source being down must not block the import.
        logger.warning("Yahoo indisponível na importação de %s: %s", instrument.ticker, error)
        return
    for item in events:
        stored = db.exec(
            select(CorporateAction).where(
                CorporateAction.instrument_id == instrument.id,
                CorporateAction.source == "yahoo",
                CorporateAction.source_event_id == item.source_event_id,
            )
        ).one_or_none()
        values = (item.event_type, item.event_date, item.ratio_numerator, item.ratio_denominator)
        if (
            stored is not None
            and (stored.event_type, stored.effective_date, stored.ratio_numerator, stored.ratio_denominator) == values
        ):
            continue
        stored = stored or CorporateAction(
            instrument_id=instrument.id,
            source="yahoo",
            source_event_id=item.source_event_id,
            event_type=item.event_type,
            raw_data="{}",
        )
        stored.event_type, stored.effective_date, stored.ratio_numerator, stored.ratio_denominator = values
        stored.raw_data = json.dumps(item.raw, ensure_ascii=False, sort_keys=True, separators=(",", ":"), default=str)
        stored.updated_at = utc_now()
        db.add(stored)
    db.flush()
