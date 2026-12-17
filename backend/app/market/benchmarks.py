"""Market benchmarks for the charts, kept in the database as published.

- Banco Central (SGS, ``api.bcb.gov.br``): CDI (series 12, the day's DI rate
  in percent per day, ``0.050788``), PTAX dollar, sell rate (series 1, BRL per
  USD) and IPCA (series 433, percent in the month, dated the month's first
  day). The API takes at most 10 years per request of a daily series and
  answers 404 for a window without values. The CDI of a session accrues on
  the next one, as in B3's DI index.
- B3's index statistics (``indexStatisticsProxy``): Ibovespa, Small Caps
  (SMLL) and IFIX, one call per year with the close in points of every
  session, as a day × month table (``rateValue1`` is January). An answer can
  come empty: it is retried.
- ANBIMA's history spreadsheets (the "série histórica" of ANBIMA Data, an
  .xlsx under a .xls name): IMA-B, IMA-B 5, IMA-B 5+ and IRF-M, every
  session since the index began, one file per index.
- Yahoo Finance's chart API: the S&P 500 total return (``^SP500TR``), in
  points with dividends reinvested, like Ibovespa. The S&P 500 in reais is not
  stored: it is the index times the PTAX dollar of each day.

Refreshed with the market data, once after each B3 close: from the last
stored day (less a week, for late corrections) up to today. The first
refresh downloads everything since 1995.
"""

from __future__ import annotations

import base64
import calendar
import io
import json
import logging
import time
import warnings
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from datetime import time as day_time
from decimal import Decimal, InvalidOperation
from functools import partial
from zoneinfo import ZoneInfo

import httpx
from sqlmodel import Session, select

from ..database import Database
from ..models import BenchmarkQuote, utc_now
from ..sources.b3 import parse_number
from ..sources.yahoo import YahooError, parse_chart

logger = logging.getLogger(__name__)

CDI, IPCA, USD = "cdi", "ipca", "usd"
IBOV, SMLL, IFIX = "ibov", "smll", "ifix"
IMAB, IMAB5, IMAB5P, IRFM = "imab", "imab5", "imab5p", "irfm"
SPX, SPX_BRL = "spx", "spx_brl"
# Prices before July 1994 are in earlier currencies; COTAHIST is read from 1995.
FIRST_DAY = date(1995, 1, 1)
# Late corrections: the last week is fetched again on each refresh.
OVERLAP = timedelta(days=7)
SGS_URL = "https://api.bcb.gov.br/dados/serie/bcdata.sgs.{}/dados"
B3_INDEX_URL = "https://sistemaswebb3-listados.b3.com.br/indexStatisticsProxy/IndexCall/GetPortfolioDay"
ANBIMA_URL = "https://s3-data-prd-use1-precos.s3.us-east-1.amazonaws.com/arquivos/indices-historico/{}-HISTORICO.xls"
YAHOO_URL = "https://query1.finance.yahoo.com/v8/finance/chart/{}"
USER_AGENT = "Cotinga/0.1"
ATTEMPTS = 3
INDEX_PLACES = Decimal("1e-12")
SGS_SERIES = {CDI: 12, USD: 1, IPCA: 433}
B3_INDEXES = {IBOV: "IBOV", SMLL: "SMLL", IFIX: "IFIX"}
ANBIMA_INDEXES = {IMAB: "IMAB", IMAB5: "IMAB5", IMAB5P: "IMAB5MAIS", IRFM: "IRFM"}
YAHOO_SYMBOLS = {SPX: "^SP500TR"}
SOURCES = {
    **{code: f"bcb_sgs_{number}" for code, number in SGS_SERIES.items()},
    **{code: "b3_index_statistics" for code in B3_INDEXES},
    **{code: f"anbima_{name.lower()}" for code, name in ANBIMA_INDEXES.items()},
    SPX: "yahoo_sp500tr",
}


@dataclass(frozen=True, slots=True)
class Benchmark:
    code: str
    name: str
    source: str


# The order of the charts' choices.
BENCHMARKS = (
    Benchmark(CDI, "CDI", "Banco Central do Brasil, série SGS 12"),
    Benchmark(IPCA, "IPCA", "IBGE, pelo Banco Central do Brasil, série SGS 433"),
    Benchmark(IBOV, "Ibovespa", "B3, estatísticas do índice"),
    Benchmark(SMLL, "Small Caps", "B3, estatísticas do índice SMLL"),
    Benchmark(IFIX, "IFIX", "B3, estatísticas do índice"),
    Benchmark(IMAB, "IMA-B", "ANBIMA, série histórica"),
    Benchmark(IMAB5, "IMA-B 5", "ANBIMA, série histórica"),
    Benchmark(IMAB5P, "IMA-B 5+", "ANBIMA, série histórica"),
    Benchmark(IRFM, "IRF-M", "ANBIMA, série histórica"),
    Benchmark(SPX, "S&P 500", "S&P 500 Total Return (^SP500TR), Yahoo Finance"),
    Benchmark(SPX_BRL, "S&P 500 em R$", "S&P 500 Total Return vezes o dólar PTAX de venda"),
    Benchmark(USD, "Dólar", "Banco Central do Brasil, PTAX de venda, série SGS 1"),
)
CODES = tuple(item.code for item in BENCHMARKS)


class BenchmarkUnavailable(RuntimeError):
    pass


def _json(response: httpx.Response):
    return response.json()


def _get(
    client: httpx.Client,
    url: str,
    params: dict | None = None,
    *,
    empty_ok: Callable[[httpx.Response], bool],
    parse: Callable[[httpx.Response], object] = _json,
    sleep: Callable[[float], None] = time.sleep,
):
    """The parsed answer of a GET (JSON by default), retried on errors and
    empty answers. None when ``empty_ok`` says the answer means "no values".

    No request is conditional, yet Banco Central's gateway at times answers a
    URL with an empty 304 for minutes on end: the next attempt then changes
    the URL with a parameter the source ignores."""
    last: Exception | None = None
    for attempt in range(ATTEMPTS):
        try:
            response = client.get(url, params=params)
            if response.status_code == httpx.codes.NOT_MODIFIED and params is not None:
                params = {**params, "_": str(time.time_ns())}
            if empty_ok(response):
                return None
            response.raise_for_status()
            if response.content.strip():
                return parse(response)
            last = BenchmarkUnavailable("Resposta vazia.")
        except (httpx.HTTPError, ValueError, BenchmarkUnavailable) as exc:
            last = exc
        if attempt + 1 < ATTEMPTS:
            sleep(2.0 * (attempt + 1))
    raise BenchmarkUnavailable(f"Fonte indisponível: {url}") from last


def fetch_sgs(series: int, client: httpx.Client, start: date, end: date, **kwargs) -> Iterator[dict[date, Decimal]]:
    """A Banco Central series from start to end, one window of up to 10 years at a time."""
    window = start
    while window <= end:
        values: dict[date, Decimal] = {}
        last = min(date(window.year + 9, 12, 31), end)
        rows = _get(
            client,
            SGS_URL.format(series),
            {"formato": "json", "dataInicial": window.strftime("%d/%m/%Y"), "dataFinal": last.strftime("%d/%m/%Y")},
            empty_ok=lambda response: response.status_code == 404,
            **kwargs,
        )
        for row in rows or []:
            try:
                day = datetime.strptime(str(row["data"]), "%d/%m/%Y").date()
                value = Decimal(str(row["valor"]).strip())
            except (KeyError, TypeError, ValueError, InvalidOperation):
                continue
            if start <= day <= end and value.is_finite():
                values[day] = value
        yield values
        window = last + timedelta(days=1)


fetch_cdi = partial(fetch_sgs, SGS_SERIES[CDI])


def b3_index_url(year: int, index: str = "IBOV") -> str:
    """B3 takes the parameters as base64-encoded JSON in the path."""
    params = {"index": index, "language": "pt-br", "year": str(year)}
    return f"{B3_INDEX_URL}/{base64.b64encode(json.dumps(params, separators=(',', ':')).encode()).decode()}"


def parse_b3_index_year(year: int, payload) -> dict[date, Decimal]:
    """The closes of a year from B3's day × month table."""
    closes: dict[date, Decimal] = {}
    rows = payload.get("results") if isinstance(payload, dict) else None
    # A year before the index began: every field null.
    if isinstance(payload, dict) and "results" in payload and rows is None:
        return closes
    if not isinstance(rows, list):
        raise BenchmarkUnavailable("Estatísticas do índice com formato inesperado.")
    for row in rows:
        if not isinstance(row, dict):
            continue
        try:
            day_of_month = int(row.get("day"))
        except (TypeError, ValueError):
            continue
        for month in range(1, 13):
            value = row.get(f"rateValue{month}")
            if not value:
                continue
            close = parse_number(value)
            try:
                day = date(year, month, day_of_month)
            except ValueError:
                continue
            if close is not None and close > 0:
                closes[day] = close
    return closes


def fetch_b3_index(index: str, client: httpx.Client, start: date, end: date, **kwargs) -> Iterator[dict[date, Decimal]]:
    """A B3 index's closes from start to end, one year at a time. Years before
    the index began come empty."""
    for year in range(start.year, end.year + 1):
        payload = _get(client, b3_index_url(year, index), empty_ok=lambda response: False, **kwargs)
        yield {day: close for day, close in parse_b3_index_year(year, payload).items() if start <= day <= end}


def parse_anbima(content: bytes) -> dict[date, Decimal]:
    """ANBIMA's history spreadsheet: index, reference date, index number, then
    the changes, one row per session under a header."""
    from openpyxl import load_workbook

    with warnings.catch_warnings():
        warnings.simplefilter("ignore")  # "Workbook contains no default style".
        try:
            workbook = load_workbook(io.BytesIO(content), read_only=True, data_only=True)
        except Exception as exc:  # A zip or XML error: not a spreadsheet.
            raise BenchmarkUnavailable("Série histórica da ANBIMA ilegível.") from exc
        values: dict[date, Decimal] = {}
        try:
            for row in workbook.worksheets[0].iter_rows(min_row=2, values_only=True):
                if len(row) < 3 or not isinstance(row[1], datetime) or not isinstance(row[2], (int, float)):
                    continue
                value = Decimal(str(row[2]))
                if value > 0:
                    values[row[1].date()] = value
        finally:
            workbook.close()
    if not values:
        raise BenchmarkUnavailable("Série histórica da ANBIMA sem valores.")
    return values


def fetch_anbima(index: str, client: httpx.Client, start: date, end: date, **kwargs) -> Iterator[dict[date, Decimal]]:
    """An ANBIMA index from start to end: the file always holds the whole history."""
    values = _get(
        client,
        ANBIMA_URL.format(index),
        empty_ok=lambda response: False,
        parse=lambda response: parse_anbima(response.content),
        **kwargs,
    )
    yield {day: value for day, value in values.items() if start <= day <= end}


def fetch_yahoo(symbol: str, client: httpx.Client, start: date, end: date, **kwargs) -> Iterator[dict[date, Decimal]]:
    """Closes of a Yahoo Finance symbol from start to end, in one request; a
    session counts once its exchange's day is over."""
    new_york = ZoneInfo("America/New_York")
    params = {
        "interval": "1d",
        "period1": int(datetime.combine(start, day_time.min, new_york).timestamp()),
        "period2": int(datetime.combine(end + timedelta(days=1), day_time.min, new_york).timestamp()),
    }
    payload = _get(
        client,
        YAHOO_URL.format(symbol),
        params,
        empty_ok=lambda response: False,
        parse=lambda response: json.loads(response.text, parse_float=Decimal),
        **kwargs,
    )
    try:
        chart = parse_chart(payload)
    except YahooError as exc:
        raise BenchmarkUnavailable(f"Yahoo Finance sem {symbol}.") from exc
    yield {
        price.trading_date: price.close
        for price in chart.prices
        if start <= price.trading_date <= end and price.close > 0
    }


FETCHERS: dict[str, Callable[..., Iterator[dict[date, Decimal]]]] = {
    **{code: partial(fetch_sgs, number) for code, number in SGS_SERIES.items()},
    **{code: partial(fetch_b3_index, index) for code, index in B3_INDEXES.items()},
    **{code: partial(fetch_anbima, index) for code, index in ANBIMA_INDEXES.items()},
    **{code: partial(fetch_yahoo, symbol) for code, symbol in YAHOO_SYMBOLS.items()},
}


def _last_day(db: Session, code: str) -> date | None:
    return db.exec(
        select(BenchmarkQuote.day).where(BenchmarkQuote.benchmark == code).order_by(BenchmarkQuote.day.desc()).limit(1)
    ).first()


def store(db: Session, code: str, values: dict[date, Decimal]) -> int:
    """Insert new days and update changed values; the number written."""
    if not values:
        return 0
    stored = {
        row.day: row
        for row in db.exec(
            select(BenchmarkQuote).where(
                BenchmarkQuote.benchmark == code, BenchmarkQuote.day >= min(values), BenchmarkQuote.day <= max(values)
            )
        ).all()
    }
    written = 0
    for day, value in sorted(values.items()):
        row = stored.get(day)
        if row is None:
            db.add(BenchmarkQuote(benchmark=code, day=day, value=value, source=SOURCES[code]))
        elif row.value != value:
            row.value, row.updated_at = value, utc_now()
            db.add(row)
        else:
            continue
        written += 1
    db.commit()
    return written


def refresh(
    database: Database,
    client: httpx.Client | None = None,
    today: date | None = None,
    fetchers: dict[str, Callable[..., Iterator[dict[date, Decimal]]]] | None = None,
) -> dict[str, int]:
    """Download what is missing of each benchmark; the rows written by each.
    Each window is stored as it arrives; a source that fails keeps what it
    stored and resumes from there on the next refresh."""
    today = today or date.today()
    fetchers = fetchers or FETCHERS
    owned = client is None
    client = client or httpx.Client(timeout=httpx.Timeout(60.0), headers={"User-Agent": USER_AGENT})
    written: dict[str, int] = {}
    try:
        for code, fetch in fetchers.items():
            with database.session() as db:
                last = _last_day(db, code)
            start = max(FIRST_DAY, last - OVERLAP) if last else FIRST_DAY
            written[code] = 0
            try:
                for values in fetch(client, start, today):
                    with database.session() as db:
                        written[code] += store(db, code, values)
            except BenchmarkUnavailable:
                logger.warning("Índice %s indisponível; nova tentativa na próxima atualização", code, exc_info=True)
    finally:
        if owned:
            client.close()
    return written


def accumulated_cdi(rows: list[tuple[date, Decimal]]) -> list[tuple[date, Decimal]]:
    """The CDI factor of each session, 1 on the first: each session's rate
    accrues on the next one."""
    points: list[tuple[date, Decimal]] = []
    factor, previous = Decimal(1), None
    for day, rate in rows:
        if previous is not None:
            factor *= 1 + previous / 100
        points.append((day, factor))
        previous = rate
    return points


def _month_end(day: date) -> date:
    return day.replace(day=calendar.monthrange(day.year, day.month)[1])


def daily_ipca(months: list[tuple[date, Decimal]], start: date, end: date) -> list[tuple[date, Decimal]]:
    """IPCA as a daily factor, 1 at the end of the first day from ``start``:
    each month's rate compounded evenly over its calendar days. Through the
    last day of the last month published."""
    points: list[tuple[date, Decimal]] = []
    factor, base = Decimal(1), None
    for month, rate in months:
        days = calendar.monthrange(month.year, month.month)[1]
        daily = (1 + rate / 100) ** (Decimal(1) / days)
        for offset in range(days):
            day = month + timedelta(days=offset)
            if day > end:
                return points
            factor *= daily
            if day >= start:
                base = base or factor
                points.append((day, (factor / base).quantize(INDEX_PLACES)))
    return points


def _carried(rows: list[tuple[date, Decimal]], days: list[date]) -> list[Decimal | None]:
    """The last value on or before each day (days in order)."""
    result: list[Decimal | None] = []
    index, value = 0, None
    for day in days:
        while index < len(rows) and rows[index][0] <= day:
            value = rows[index][1]
            index += 1
        result.append(value)
    return result


def _rows(db: Session, code: str, start: date, end: date) -> list[tuple[date, Decimal]]:
    return [
        (row.day, row.value)
        for row in db.exec(
            select(BenchmarkQuote)
            .where(BenchmarkQuote.benchmark == code, BenchmarkQuote.day >= start, BenchmarkQuote.day <= end)
            .order_by(BenchmarkQuote.day)
        ).all()
    ]


def days(db: Session, code: str, start: date, end: date) -> list[date]:
    """The days a benchmark has between two dates: the CDI's are the
    business days a quota without a daily report is repeated on."""
    return [day for day, _ in _rows(db, code, start, end)]


def _series(db: Session, code: str, start: date, end: date) -> tuple[list[tuple[date, Decimal]], date | None]:
    """One benchmark's points between start and end and its last day."""
    if code == CDI:
        return [
            (day, factor.quantize(INDEX_PLACES)) for day, factor in accumulated_cdi(_rows(db, CDI, start, end))
        ], _last_day(db, CDI)
    if code == IPCA:
        last = _last_day(db, IPCA)
        months = _rows(db, IPCA, start.replace(day=1), end)
        return daily_ipca(months, start, end), _month_end(last) if last else None
    if code == SPX_BRL:
        # Each side's holidays carry its previous value; a week back covers
        # a holiday at the start of the range.
        spx, usd = _rows(db, SPX, start - OVERLAP, end), _rows(db, USD, start - OVERLAP, end)
        last_spx, last_usd = _last_day(db, SPX), _last_day(db, USD)
        through = min(last_spx, last_usd) if last_spx and last_usd else None
        days = sorted({day for day, _ in spx + usd if start <= day and (through is None or day <= through)})
        points = [
            (day, (index * dollar).quantize(Decimal("1e-6")))
            for day, index, dollar in zip(days, _carried(spx, days), _carried(usd, days), strict=False)
            if index is not None and dollar is not None
        ]
        return points, through
    return _rows(db, code, start, end), _last_day(db, code)


def series(
    db: Session, start: date, end: date, codes: tuple[str, ...] | None = None
) -> list[tuple[Benchmark, list[tuple[date, Decimal]], date | None]]:
    """Each benchmark (or the ones in ``codes``) between start and end: CDI
    and IPCA as accumulated factors (1 on the first day), the S&P 500 in reais
    as the index times the dollar, the others as published; and the last day
    with a value."""
    return [
        (benchmark, *_series(db, benchmark.code, start, end))
        for benchmark in BENCHMARKS
        if codes is None or benchmark.code in codes
    ]
