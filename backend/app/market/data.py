from __future__ import annotations

import hashlib
import json
import logging
import re
import threading
from collections.abc import Callable
from datetime import date, datetime, time, timedelta
from decimal import Decimal
from zoneinfo import ZoneInfo

from sqlalchemy import func
from sqlmodel import Session, select

from ..background import cpu_lane, lane_acquire, lane_release
from ..database import Database
from ..models import (
    OWN_SOURCE_MARKETS,
    CorporateAction,
    CorporateActionRevision,
    CurrentQuote,
    DailyPrice,
    Instrument,
    MarketDataSync,
    Movement,
    utc_now,
)
from ..sources.b3_distributions import B3DistributionClient
from ..sources.b3_history import B3History, B3HistoryUnavailable
from ..sources.market_source import MarketSeries, MarketSource
from ..sources.yahoo import YahooError, YahooFinanceClient, YahooSymbolNotFound
from .listed_securities import ensure_catalog, ticker_chain
from .official_distributions import apply_documents, collect_notices, documents_mark, instrument_isins
from .refresh_queue import QUOTE_FAILED, RefreshFailure

_locks: dict[int, threading.Lock] = {}
_locks_guard = threading.Lock()
logger = logging.getLogger(__name__)


def latest_query_date(now: datetime | None = None) -> date:
    now = (now or datetime.now(ZoneInfo("America/Sao_Paulo"))).astimezone(ZoneInfo("America/Sao_Paulo"))
    return now.date() if now.time() >= time(18, 30) else now.date() - timedelta(days=1)


def _instrument_lock(instrument_id: int) -> threading.Lock:
    with _locks_guard:
        return _locks.setdefault(instrument_id, threading.Lock())


_b3_history: B3History | None = None


def configure_b3_history(history: B3History | None) -> None:
    """Official B3 history used by syncs that do not inject their own source."""
    global _b3_history
    _b3_history = history


# Who books the investors' distributions once an instrument's events or
# trades change: the listed class (``listed.analytics.review_credits``), wired
# by the runtime. Market data sits below the asset classes and does not
# import them.
_credit_reviewer: Callable[[Session, int, int], None] | None = None


def configure_credit_reviewer(review: Callable[[Session, int, int], None] | None) -> None:
    """``review(db, user_id, instrument_id)`` books one investor's credits."""
    global _credit_reviewer
    _credit_reviewer = review


def store_b3_prices(
    db: Session, history: B3History, instrument: Instrument, first: date, last: date, *, download: bool = True
) -> set[date]:
    """Official closes of the instrument (and of its earlier or later codes),
    as traded each day. They replace any other source for those days. The
    codes come from the catalog as it is (``ensure_catalog`` first, which
    commits); without download, only the years already cached are read."""
    tickers = {row.ticker for row in ticker_chain(db, instrument.ticker)} | {instrument.ticker}
    sessions = {}
    for session in history.sessions(tickers, first, last, download=download):
        # Overlapping codes on one day: the instrument's own code wins.
        if session.trading_date not in sessions or session.ticker == instrument.ticker:
            sessions[session.trading_date] = session
    stored = {
        item.trading_date: item
        for item in db.exec(
            select(DailyPrice).where(
                DailyPrice.instrument_id == instrument.id,
                DailyPrice.trading_date >= first,
                DailyPrice.trading_date <= last,
            )
        ).all()
    }
    for day, session in sessions.items():
        raw = json.dumps(
            {
                "ticker": session.ticker,
                "isin": session.isin,
                "distribution": session.distribution,
                "specification": session.specification,
                "close": str(session.close),
                "open": str(session.open),
                "high": str(session.high),
                "low": str(session.low),
            },
            sort_keys=True,
        )
        row = stored.get(day)
        if row is not None and row.source == "b3_cotahist" and row.raw_data == raw:
            continue
        if row is None:
            row = DailyPrice(
                instrument_id=instrument.id, trading_date=day, close=session.close, currency="BRL", source="b3_cotahist"
            )
        row.close, row.open, row.high, row.low = session.close, session.open, session.high, session.low
        row.adjustment_basis, row.basis_date, row.currency, row.source = "unadjusted", None, "BRL", "b3_cotahist"
        row.raw_data, row.updated_at = raw, utc_now()
        db.add(row)
    if sessions:
        # Within the published period, a day without an official session has
        # no close: other sources repeat the previous one on B3 holidays.
        current_year = history.now().year
        published = {}
        for year in range(first.year, last.year + 1):
            through = history.through(year)
            if through is not None:
                # A closed year's file covers every day of it.
                published[year] = date(year, 12, 31) if year < current_year else through
        for day, row in stored.items():
            through = published.get(day.year)
            if row.source != "b3_cotahist" and day not in sessions and through is not None and day <= through:
                db.delete(row)
    return set(sessions)


def session_calendar(history: B3History):
    """B3 sessions per year, read once per call; empty when unavailable."""
    cache: dict[int, list[date]] = {}
    current_year = history.now().year

    def sessions(year: int) -> list[date]:
        if year not in cache:
            try:
                cache[year] = history.trading_days(year) if year <= current_year else []
            except B3HistoryUnavailable:
                cache[year] = []
        return cache[year]

    return sessions


def notice_days(db: Session, instrument_id: int, first: date, last: date) -> list[date]:
    """Ex-dates worth a B3 notice: Yahoo's, and days the official quotes
    started a new distribution period (DISMES), within the notices' year."""
    from .quantity_events import ex_sessions

    since = max(first, date.today() - timedelta(days=365))
    days = {
        action.ex_date
        for action in db.exec(
            select(CorporateAction).where(
                CorporateAction.instrument_id == instrument_id,
                CorporateAction.event_type == "cash_distribution",
                CorporateAction.ex_date >= since,
                CorporateAction.ex_date <= min(last, date.today()),
            )
        ).all()
    }
    days |= set(ex_sessions(db, instrument_id, since, min(last, date.today())))
    return sorted(day for day in days if day)


def _stage(
    db: Session,
    sync: MarketDataSync,
    name: str,
    detail: str | None = None,
    done: int | None = None,
    total: int | None = None,
) -> None:
    """Publish the step a sync is on (committed: the screen polls it)."""
    sync.stage, sync.stage_detail, sync.progress_done, sync.progress_total = name, detail, done, total
    db.add(sync)
    db.commit()


def verify_trades(db: Session, history: B3History, instrument: Instrument) -> None:
    """Check trades saved before B3's year was available."""
    from .listed_securities import check_traded

    trades = db.exec(
        select(Movement).where(
            Movement.instrument_id == instrument.id, Movement.deleted_at.is_(None), Movement.market_check.is_(None)
        )
    ).all()
    for trade in trades:
        try:
            status = check_traded(db, history, instrument.ticker, trade.movement_date, download=False)
        except ValueError as error:
            # The reason only: the notice links to the trade, so "Confira a
            # data da operação" (said to the form) would repeat its link.
            reason = re.sub(r"\s*Confira [^.]*\.$", "", str(error))
            trade.market_check, trade.market_check_note = "failed", reason[:300]
        else:
            if status != "ok":
                continue
            trade.market_check, trade.market_check_note = "ok", None
        db.add(trade)
    db.flush()


def yahoo_close(ticker: str, day: date, client: MarketSource | None = None) -> Decimal | None:
    """Yahoo's close of a past day in that day's units (its closes are split
    adjusted to today), to suggest a price while B3's year is fetched."""
    try:
        chart = (client or YahooFinanceClient(attempts=1)).fetch("B3", ticker, day, date.today())
    except YahooError:
        return None
    price = next((item for item in chart.prices if item.trading_date == day), None)
    if price is None:
        return None
    factor = Decimal(1)
    if price.adjustment_basis == "split_adjusted":
        for event in chart.events:
            if (
                event.event_type in {"split", "reverse_split"}
                and event.event_date > day
                and event.ratio_numerator
                and event.ratio_denominator
            ):
                factor *= event.ratio_numerator / event.ratio_denominator
    return price.close * factor


def queue_sync(db: Session, instrument_id: int) -> None:
    """A sync was scheduled: the screen says so until it starts (syncs of an
    import run one after another, and the last state would read as ready)."""
    sync = sync_record(db, instrument_id)
    if sync is None:
        sync = MarketDataSync(instrument_id=instrument_id)
    elif sync.status == "syncing":
        return  # Running already; it ends in its own state.
    sync.status, sync.stage, sync.stage_detail, sync.progress_done, sync.progress_total = (
        "pending",
        None,
        None,
        None,
        None,
    )
    db.add(sync)
    db.commit()


def sync_record(db: Session, instrument_id: int) -> MarketDataSync | None:
    """The instrument's sync state (one record per instrument, every source)."""
    return db.exec(select(MarketDataSync).where(MarketDataSync.instrument_id == instrument_id)).one_or_none()


def official_marks(history: B3History, years) -> dict[str, str]:
    """B3's cached file of each year, as stored in ``MarketDataSync``."""
    marks = {}
    for year in years:
        mark = history.mark(year)
        if mark is not None:
            marks[str(year)] = mark
    return marks


def apply_official_documents(db: Session, instrument: Instrument, sessions, *, force: bool = False) -> bool:
    """``apply_documents`` when the documents changed since the last time
    (or forced); True when any event changed. Both the sync and the
    worker come through here, so each keeps the other's mark."""
    sync = sync_record(db, instrument.id)
    mark = documents_mark(db, instrument_isins(db, instrument))
    if not force and sync is not None and sync.documents_mark == mark:
        return False
    changed = apply_documents(db, instrument, sessions)
    if sync is not None:
        sync.documents_mark = mark
        db.add(sync)
    return changed


def credits_mark(db: Session, instrument_id: int, today: date) -> str:
    """What the credits of an instrument depend on: its events, the trades
    of every investor in it and the day (a payment date may have passed)."""
    actions = db.exec(
        select(
            func.count(CorporateAction.id),
            func.max(CorporateAction.id),
            func.max(CorporateAction.updated_at),
            func.count(CorporateAction.id).filter(CorporateAction.status == "active"),
        ).where(CorporateAction.instrument_id == instrument_id)
    ).one()
    trades = db.exec(
        select(
            func.count(Movement.id), func.max(Movement.id), func.sum(Movement.version), func.count(Movement.deleted_at)
        ).where(Movement.instrument_id == instrument_id)
    ).one()
    text = json.dumps([today.isoformat(), [str(value) for value in actions], [str(value) for value in trades]])
    return hashlib.sha256(text.encode()).hexdigest()


def reconcile_credits(db: Session, instrument_id: int, *, force: bool = False) -> bool:
    """Recognize every investor's credits of the instrument when its events
    or trades changed since the last time, or a day passed (or forced).
    True when it ran."""
    sync = sync_record(db, instrument_id)
    mark = credits_mark(db, instrument_id, date.today())
    if not force and sync is not None and sync.credits_mark == mark:
        return False
    if _credit_reviewer is None:
        return False  # Nobody books credits (market data alone, without the app).
    users = set(db.exec(select(Movement.user_id).where(Movement.instrument_id == instrument_id)).all())
    for user_id in users:
        _credit_reviewer(db, user_id, instrument_id)
    if sync is not None:
        sync.credits_mark = mark
        db.add(sync)
    return True


def requested_start(db: Session, instrument_id: int) -> date | None:
    return db.exec(
        select(Movement.movement_date)
        .where(Movement.instrument_id == instrument_id)
        .order_by(Movement.movement_date)
        .limit(1)
    ).first()


def store_current_quote(db: Session, instrument_id: int, chart: MarketSeries) -> None:
    """The price of the moment. ``updated_at`` is when it was last asked
    for, even when the price did not move: the screen says when."""
    if chart.market_price is None or chart.market_time is None:
        return
    quote = db.exec(select(CurrentQuote).where(CurrentQuote.instrument_id == instrument_id)).one_or_none()
    if quote is None:
        quote = CurrentQuote(
            instrument_id=instrument_id,
            price=chart.market_price,
            quoted_at=chart.market_time,
            currency=chart.currency,
            source="yahoo",
        )
    elif chart.market_time >= quote.quoted_at:
        quote.price, quote.quoted_at, quote.currency, quote.source, quote.updated_at = (
            chart.market_price,
            chart.market_time,
            chart.currency,
            "yahoo",
            utc_now(),
        )
    db.add(quote)


def store_quote_closes(db: Session, instrument_id: int, chart: MarketSeries) -> None:
    """The source's daily closes, where B3's official close is not stored yet."""
    for item in chart.prices:
        stored = db.exec(
            select(DailyPrice).where(
                DailyPrice.instrument_id == instrument_id, DailyPrice.trading_date == item.trading_date
            )
        ).one_or_none()
        if stored is not None and stored.source == "b3_cotahist":
            continue  # The official close of the day stays.
        if stored is None:
            stored = DailyPrice(
                instrument_id=instrument_id,
                trading_date=item.trading_date,
                close=item.close,
                currency=chart.currency,
                source="yahoo",
            )
        else:
            stored.close, stored.currency, stored.source, stored.updated_at = (
                item.close,
                chart.currency,
                "yahoo",
                utc_now(),
            )
        stored.open, stored.high, stored.low = item.open, item.high, item.low
        stored.adjustment_basis, stored.basis_date = item.adjustment_basis, item.basis_date
        stored.raw_data = json.dumps(
            {
                "close": str(item.close),
                "open": str(item.open) if item.open is not None else None,
                "high": str(item.high) if item.high is not None else None,
                "low": str(item.low) if item.low is not None else None,
                "basis": item.adjustment_basis,
                "basis_date": item.basis_date.isoformat() if item.basis_date else None,
            },
            sort_keys=True,
        )
        db.add(stored)


SAO_PAULO = ZoneInfo("America/Sao_Paulo")
# B3's session, Monday to Friday: inside it a quote is asked for again
# every minute.
SESSION_OPENS, SESSION_CLOSES = time(10, 0), time(18, 30)
# A quote younger than this is not asked for again: the page asks once a
# minute, and a round that runs long must not queue the same minute twice.
QUOTE_MIN_AGE = timedelta(seconds=45)


def quote_due(
    quote: CurrentQuote | None, now: datetime | None = None, is_session: Callable[[date], bool] | None = None
) -> bool:
    """Whether a quote is worth asking for again: every minute while B3 is
    open, and once after the close (the price does not move overnight).
    ``is_session`` says whether a weekday had a session (holidays)."""
    if quote is None:
        return True
    now = (now or utc_now()).astimezone(SAO_PAULO)
    updated = quote.updated_at.astimezone(SAO_PAULO)
    if now - updated < QUOTE_MIN_AGE:
        return False
    session = now.weekday() < 5 and (is_session is None or is_session(now.date()))
    if session and SESSION_OPENS <= now.time() <= SESSION_CLOSES:
        return True
    # Closed: once after the last close whose price is known.
    close = datetime.combine(latest_query_date(now), time(18, 30), SAO_PAULO)
    return updated < close


def refresh_quote(database: Database, instrument_id: int, *, client: MarketSource | None = None) -> bool:
    """The price of the moment and the closes of the last days, nothing
    else: what changes between two syncs. False when a sync is on the
    instrument (it fetches the quote too)."""
    lock = _instrument_lock(instrument_id)
    if not lock.acquire(blocking=False):
        return False
    try:
        with database.session() as db:
            instrument = db.get(Instrument, instrument_id)
            if instrument is None or instrument.market != "B3":
                return False
            provider = client or YahooFinanceClient()
            last = latest_query_date()
            try:
                chart = provider.fetch(instrument.market, instrument.ticker, last - timedelta(days=7), last)
            except YahooSymbolNotFound as exc:
                raise RefreshFailure("Código não encontrado nas fontes de cotação.") from exc
            except YahooError as exc:
                raise RefreshFailure(QUOTE_FAILED) from exc
            with cpu_lane(f"cotação de {instrument.ticker}"):
                store_current_quote(db, instrument_id, chart)
                store_quote_closes(db, instrument_id, chart)
                db.commit()
            return True
    finally:
        lock.release()


def synchronize_instrument(
    database: Database,
    instrument_id: int,
    start: date | None = None,
    end: date | None = None,
    *,
    client: MarketSource | None = None,
    distribution_client: B3DistributionClient | None = None,
    history: B3History | None = None,
) -> bool:
    """Sync a listed instrument (B3, or abroad through Yahoo): prices, events,
    official documents, the check of its trades and the investors' credits.
    Funds, Tesouro, bank titles and corporate debt have their own sync in
    their class (``investments.sync`` routes to it)."""
    with database.session() as db:
        instrument = db.get(Instrument, instrument_id)
        if instrument is not None and instrument.market in OWN_SOURCE_MARKETS:
            raise ValueError(f"{instrument.market} não é sincronizado pela B3.")
    lock = _instrument_lock(instrument_id)
    if not lock.acquire(blocking=False):
        return False
    lane = None
    try:
        with database.session() as db:
            instrument = db.get(Instrument, instrument_id)
            if instrument is None:
                return False
            sync = sync_record(db, instrument_id)
            if sync is None:
                sync = MarketDataSync(instrument_id=instrument_id)
            sync.status = "syncing"
            sync.last_attempt_at = utc_now()
            sync.last_error = None
            db.add(sync)
            db.commit()
            db.refresh(sync)
            first = start or requested_start(db, instrument_id)
            last = end or latest_query_date()
            if first is None:
                sync.status = "ready"
                db.add(sync)
                db.commit()
                return True
            try:
                # Incremental overlap corrects recent revisions. Retry explicitly
                # requested ranges, missing bars and an older retroactive purchase.
                fetch_from = first
                full_refresh_due = (
                    sync.last_full_sync_at is None or (utc_now().date() - sync.last_full_sync_at.date()).days >= 30
                )
                # Every 30 days, or on an explicit range, everything is
                # reconciled again; otherwise only what changed since.
                force = full_refresh_due or start is not None
                if (
                    start is None
                    and not full_refresh_due
                    and sync.covered_from
                    and sync.covered_through
                    and first >= sync.covered_from
                ):
                    fetch_from = max(first, sync.covered_through - timedelta(days=7))
                    missing = [date.fromisoformat(value) for value in json.loads(sync.missing_dates)]
                    if missing:
                        fetch_from = min(fetch_from, min(missing))
                # Injected sources (tests, tools) do not reach B3 unless asked to.
                history = history if history is not None else (_b3_history if client is None else None)
                official = history if instrument.market == "B3" else None
                provider = client or YahooFinanceClient()
                unknown_to_yahoo = None
                _stage(db, sync, "history")
                try:
                    chart = provider.fetch(instrument.market, instrument.ticker, fetch_from, last)
                except YahooSymbolNotFound as error:
                    # Codes no longer traded: the official history may still cover them.
                    if official is None:
                        raise
                    unknown_to_yahoo = error
                    chart = MarketSeries(
                        currency=instrument.currency, exchange_timezone="America/Sao_Paulo", prices=(), events=()
                    )
                if chart.metadata:
                    from .instrument_classification import apply_evidence

                    apply_evidence(instrument, chart.metadata)
                    db.add(instrument)
                if fetch_from > first:
                    for item in chart.events:
                        if item.event_type == "cash_distribution":
                            continue
                        old = db.exec(
                            select(CorporateAction).where(
                                CorporateAction.instrument_id == instrument_id,
                                CorporateAction.source == "yahoo",
                                CorporateAction.source_event_id == item.source_event_id,
                            )
                        ).one_or_none()
                        if (old is None and sync.covered_through and item.event_date <= sync.covered_through) or (
                            old is not None
                            and (old.effective_date, old.ratio_numerator, old.ratio_denominator)
                            != (item.event_date, item.ratio_numerator, item.ratio_denominator)
                        ):
                            chart = provider.fetch(instrument.market, instrument.ticker, first, last)
                            fetch_from = first
                            break
                # CPU from here to the commit: the lane keeps one such
                # stretch at a time, so the screens keep their share.
                lane = lane_acquire(f"fechamentos e eventos de {instrument.ticker}")
                store_current_quote(db, instrument_id, chart)
                store_quote_closes(db, instrument_id, chart)
                for item in chart.events:
                    stored = db.exec(
                        select(CorporateAction).where(
                            CorporateAction.instrument_id == instrument_id,
                            CorporateAction.source == "yahoo",
                            CorporateAction.source_event_id == item.source_event_id,
                        )
                    ).one_or_none()
                    before = stored.model_dump_json(exclude={"created_at", "updated_at"}) if stored else None
                    if stored is None:
                        stored = CorporateAction(
                            instrument_id=instrument_id,
                            event_type=item.event_type,
                            source="yahoo",
                            source_event_id=item.source_event_id,
                            raw_data="{}",
                        )
                    stored.event_type = item.event_type
                    stored.ex_date = item.event_date if item.event_type == "cash_distribution" else None
                    stored.effective_date = item.event_date if item.event_type != "cash_distribution" else None
                    stored.amount_per_share, stored.currency = item.amount_per_share, item.currency
                    stored.ratio_numerator, stored.ratio_denominator = item.ratio_numerator, item.ratio_denominator
                    # Yahoo's own data only: official documents become events of their own.
                    stored.distribution_type, stored.payment_date, stored.withholding_per_share = None, None, None
                    stored.raw_data = json.dumps(
                        dict(item.raw), ensure_ascii=False, sort_keys=True, separators=(",", ":"), default=str
                    )
                    stored.updated_at = utc_now()
                    db.add(stored)
                    db.flush()
                    after = stored.model_dump_json(exclude={"created_at", "updated_at"})
                    if before != after:
                        db.add(
                            CorporateActionRevision(
                                corporate_action_id=stored.id, before_snapshot=before, after_snapshot=after
                            )
                        )
                if any(item.event_type != "cash_distribution" for item in chart.events):
                    from .quantity_events import settle

                    settle(db, instrument_id)  # B3's own event, if any, stands above Yahoo's.
                # Yahoo's history is on screen now; the official one follows.
                db.commit()
                lane_release(lane)
                lane = None  # Downloads next: out of the lane.
                official_days: set[date] = set()
                if official is not None:
                    try:
                        missing_years = [year for year in range(first.year, last.year + 1) if not official.cached(year)]
                        for index, year in enumerate(missing_years):
                            _stage(db, sync, "official_prices", str(year), index, len(missing_years))
                            official.ensure_year(year)
                        _stage(db, sync, "official_prices", None, len(missing_years), len(missing_years))
                        for year in range(first.year, last.year + 1):
                            official.ensure_year(year)  # A stale current year: refreshed here, not while storing.
                        lane = lane_acquire(f"cotações oficiais de {instrument.ticker}")
                        years = range(first.year, last.year + 1)
                        ensure_catalog(db, official, years)
                        from .instrument_classification import classify_from_catalog

                        classify_from_catalog(db, instrument)
                        db.add(instrument)
                        # Only the years whose B3 file changed since the last
                        # sync are stored again: closed years never do, the
                        # current one once per publication.
                        marks = official_marks(official, years)
                        stored = json.loads(sync.official_marks or "{}")
                        changed = [year for year in years if force or marks.get(str(year)) != stored.get(str(year))]
                        if changed:
                            official_days = store_b3_prices(
                                db,
                                official,
                                instrument,
                                max(first, date(min(changed), 1, 1)),
                                min(last, date(max(changed), 12, 31)),
                                download=False,
                            )
                            # Bonus and reverse splits only B3's quotes show (a delisted security).
                            from .quantity_events import infer_from_quotes

                            infer_from_quotes(db, instrument, first, last)
                            sync.official_marks = json.dumps(marks)
                    except B3HistoryUnavailable:
                        logger.warning("Séries históricas da B3 indisponíveis para %s", instrument.ticker)
                has_official = (
                    bool(official_days)
                    or db.exec(
                        select(DailyPrice.id).where(
                            DailyPrice.instrument_id == instrument_id, DailyPrice.source == "b3_cotahist"
                        )
                    ).first()
                    is not None
                )
                if unknown_to_yahoo is not None and not has_official:
                    raise unknown_to_yahoo
                if official is not None:
                    _stage(db, sync, "verification")
                    verify_trades(db, official, instrument)
                if instrument.market == "B3":
                    # B3's notices of the last year: a copy is kept, they expire.
                    _stage(db, sync, "notices")
                    notices = (
                        distribution_client
                        if distribution_client is not None
                        else (B3DistributionClient() if client is None else None)
                    )
                    if notices is not None:
                        lane_release(lane)
                        lane = None
                        collect_notices(db, notices, notice_days(db, instrument_id, first, last))
                        lane = lane_acquire(f"documentos e proventos de {instrument.ticker}")
                    apply_official_documents(
                        db, instrument, session_calendar(official) if official is not None else None, force=force
                    )
                # A null bar is a known hole, not a fabricated closing price.
                missing = {date.fromisoformat(value) for value in json.loads(sync.missing_dates)}
                missing.difference_update(item.trading_date for item in chart.prices)
                missing.update(chart.missing_dates)
                missing.difference_update(official_days)
                if missing:  # Days B3's closes cover (stored by an earlier sync) are no holes.
                    missing.difference_update(
                        db.exec(
                            select(DailyPrice.trading_date).where(
                                DailyPrice.instrument_id == instrument_id,
                                DailyPrice.source == "b3_cotahist",
                                DailyPrice.trading_date.in_(sorted(missing)),
                            )
                        ).all()
                    )
                sync.missing_dates = json.dumps(sorted(day.isoformat() for day in missing))
                # Changes to instrument events can invalidate prior reconciliations.
                db.flush()
                reconcile_credits(db, instrument_id, force=force)
                sync.covered_from = min(first, sync.covered_from) if sync.covered_from else first
                sync.covered_through = max(last, sync.covered_through) if sync.covered_through else last
                sync.status, sync.last_error, sync.last_success_at = "ready", None, utc_now()
                sync.stage = sync.stage_detail = sync.progress_done = sync.progress_total = None
                if fetch_from <= first and (sync.covered_from is None or fetch_from <= sync.covered_from):
                    sync.last_full_sync_at = utc_now()
                db.add(sync)
                db.commit()
                return True
            except Exception as exc:
                logger.exception("Falha na sincronização do instrumento %s", instrument_id)
                db.rollback()
                sync = db.get(MarketDataSync, sync.id)
                assert sync is not None
                # The screen names no provider: what failed, not where.
                message = (
                    "Código não encontrado nas fontes de cotação."
                    if isinstance(exc, YahooSymbolNotFound)
                    else "Não foi possível atualizar as cotações. Tente novamente."
                )
                sync.status, sync.last_error, sync.last_attempt_at = "error", message[:500], utc_now()
                sync.stage = sync.stage_detail = sync.progress_done = sync.progress_total = None
                db.add(sync)
                db.commit()
                return False
    finally:
        lane_release(lane)
        lock.release()
