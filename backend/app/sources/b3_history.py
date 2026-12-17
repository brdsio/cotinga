"""B3's official daily quotes (Séries Históricas, COTAHIST) for the spot market.

One zip per year holds every session of every code, including codes that are
no longer traded. Prices are as traded that day: no split or dividend
adjustment. Each year is reduced to the spot market and kept as Parquet, sorted
by ticker, so later reads of one code are a filtered scan of a few megabytes.

Layout: "Séries Históricas – Layout do arquivo" (B3). Positions below are the
1-based ranges of that document, as Python slices.
"""

from __future__ import annotations

import logging
import os
import tempfile
import threading
import time as _time
import zipfile
from collections.abc import Iterable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from decimal import Decimal
from pathlib import Path
from zoneinfo import ZoneInfo

import httpx
import pyarrow as pa
import pyarrow.compute as pc
import pyarrow.parquet as pq

from ..background import cpu_lane

logger = logging.getLogger(__name__)

URL = "https://bvmf.bmfbovespa.com.br/InstDados/SerHist/COTAHIST_A{year}.ZIP"
# Prices before the Real (July 1994) are in older currencies: B3's files are
# read from the first whole year of the Real on.
FIRST_YEAR = 1995
SPOT_MARKET = b"010"
ODD_LOT = b"96"
FORMAT_VERSION = "1"
# B3 publishes the day's sessions in the evening; the current year is rebuilt
# at most once per publication.
PUBLICATION_TIME = time(21, 0)
CURRENT_YEAR_RETRY = timedelta(hours=3)
SAO_PAULO = ZoneInfo("America/Sao_Paulo")

SCHEMA = pa.schema(
    [
        ("ticker", pa.string()),
        ("trading_date", pa.date32()),
        ("bdi", pa.string()),
        ("name", pa.string()),
        ("specification", pa.string()),
        ("isin", pa.string()),
        ("distribution", pa.int16()),
        # Prices in centavos per quote factor (FATCOT) units: integers, no floats.
        ("open", pa.int64()),
        ("high", pa.int64()),
        ("low", pa.int64()),
        ("close", pa.int64()),
        ("quote_factor", pa.int32()),
        ("trades", pa.int32()),
        ("quantity", pa.int64()),
        ("volume", pa.int64()),
    ]
)


class B3HistoryUnavailable(RuntimeError):
    pass


def _try_lock(handle) -> bool:
    try:
        if os.name == "nt":
            import msvcrt

            handle.seek(0)
            msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl

            fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        return False
    return True


def _unlock(handle) -> None:
    if os.name == "nt":
        import msvcrt

        handle.seek(0)
        msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
    else:
        import fcntl

        fcntl.flock(handle.fileno(), fcntl.LOCK_UN)


@dataclass(frozen=True, slots=True)
class Session:
    """One code's spot-market session, prices in the units of that day."""

    ticker: str
    trading_date: date
    bdi: str
    name: str
    specification: str
    isin: str
    distribution: int
    open: Decimal
    high: Decimal
    low: Decimal
    close: Decimal


def parse_line(raw: bytes) -> dict | None:
    """One quote record (TIPREG 01) of the spot market, odd lots excluded."""
    if raw[:2] != b"01" or raw[24:27] != SPOT_MARKET or raw[10:12] == ODD_LOT:
        return None
    if raw[52:56].strip() != b"R$":
        return None
    line = raw.decode("latin-1")
    day = line[2:10]
    return {
        "ticker": line[12:24].strip(),
        "trading_date": date(int(day[:4]), int(day[4:6]), int(day[6:])),
        "bdi": line[10:12],
        "name": line[27:39].strip(),
        "specification": " ".join(line[39:49].split()),
        "isin": line[230:242],
        "distribution": int(line[242:245]),
        "open": int(line[56:69]),
        "high": int(line[69:82]),
        "low": int(line[82:95]),
        "close": int(line[108:121]),
        "quote_factor": int(line[210:217]) or 1,
        "trades": int(line[147:152]),
        "quantity": int(line[152:170]),
        "volume": int(line[170:188]),
    }


def read_zip(path: Path) -> pa.Table:
    columns: dict[str, list] = {name: [] for name in SCHEMA.names}
    with zipfile.ZipFile(path) as archive:
        names = [name for name in archive.namelist() if name.upper().startswith("COTAHIST")]
        if len(names) != 1:
            raise B3HistoryUnavailable("Arquivo de séries históricas da B3 em formato inesperado.")
        with archive.open(names[0]) as stream:
            for raw in stream:
                row = parse_line(raw)
                if row is None:
                    continue
                for name, value in row.items():
                    columns[name].append(value)
    table = pa.table(columns, schema=SCHEMA)
    return table.sort_by([("ticker", "ascending"), ("trading_date", "ascending")])


def price(value: int, quote_factor: int) -> Decimal:
    return Decimal(value) / 100 / quote_factor


def to_session(row: dict) -> Session:
    factor = row["quote_factor"]
    return Session(
        ticker=row["ticker"],
        trading_date=row["trading_date"],
        bdi=row["bdi"],
        name=row["name"],
        specification=row["specification"],
        isin=row["isin"],
        distribution=row["distribution"],
        open=price(row["open"], factor),
        high=price(row["high"], factor),
        low=price(row["low"], factor),
        close=price(row["close"], factor),
    )


def published_through(now: datetime | None = None) -> date:
    """Latest day whose sessions B3 has published (weekends included)."""
    now = (now or datetime.now(SAO_PAULO)).astimezone(SAO_PAULO)
    return now.date() if now.time() >= PUBLICATION_TIME else now.date() - timedelta(days=1)


class B3History:
    """Cache of COTAHIST years under ``directory``, one Parquet file per year."""

    def __init__(self, directory: Path, *, client: httpx.Client | None = None, now=None) -> None:
        self.directory = Path(directory)
        self.client = client
        self.now = now or (lambda: datetime.now(SAO_PAULO))
        self._locks: dict[int, threading.Lock] = {}
        self._guard = threading.Lock()
        self._tables: dict[int, tuple[float, pa.Table]] = {}
        # Years B3 answered it has no file for (the current year before its
        # first session): nothing to wait for.
        self._absent: set[int] = set()

    def path(self, year: int) -> Path:
        return self.directory / f"cotahist_{year}.parquet"

    def _lock(self, year: int) -> threading.Lock:
        with self._guard:
            return self._locks.setdefault(year, threading.Lock())

    def _metadata(self, year: int) -> dict[str, str]:
        try:
            raw = pq.read_schema(self.path(year)).metadata or {}
        except (OSError, pa.ArrowInvalid):
            return {}
        return {key.decode(): value.decode() for key, value in raw.items()}

    def through(self, year: int) -> date | None:
        """Last session date cached for the year."""
        value = self._metadata(year).get("through")
        return date.fromisoformat(value) if value else None

    def mark(self, year: int) -> str | None:
        """What identifies the cached copy of the year: its last session and
        when it was built. Equal marks, equal closes."""
        metadata = self._metadata(year)
        if not metadata:
            return None
        return f"{metadata.get('through', '')}|{metadata.get('built_at', '')}"

    def _fresh(self, year: int) -> bool:
        metadata = self._metadata(year)
        if metadata.get("format") != FORMAT_VERSION or not metadata.get("built_at"):
            return False
        built_at = datetime.fromisoformat(metadata["built_at"])
        if year < built_at.astimezone(SAO_PAULO).year:
            return True  # Built after the year ended: closed for good.
        now = self.now()
        published = published_through(now)
        # Rebuild once a newer publication may exist, but not in a loop when
        # B3 has not published yet (holidays, late files).
        through = date.fromisoformat(metadata["through"]) if metadata.get("through") else None
        if through is not None and through >= published:
            return True
        if built_at < datetime.combine(published, PUBLICATION_TIME, SAO_PAULO):
            return False  # Built before the day's file came out: it may be in now.
        return now - built_at < CURRENT_YEAR_RETRY

    def absent(self, year: int) -> bool:
        """B3 said it has no file for the year, and none is cached."""
        return year in self._absent and not self.cached(year)

    def cached(self, year: int) -> bool:
        """A copy of the year exists (fresh or not): usable without waiting."""
        return self.path(year).exists()

    @contextmanager
    def _file_lock(self, year: int):
        """One builder per year across processes (servers, tools).

        The operating system holds the lock and drops it when its process
        ends, even when killed: a server stopped mid-download does not hold
        the year back after a restart. The file itself stays, unlocked.
        """
        self.directory.mkdir(parents=True, exist_ok=True)
        with open(self.directory / f"cotahist_{year}.lock", "a+b") as handle:
            waited = 0.0
            while not _try_lock(handle):
                if waited > 900:
                    raise B3HistoryUnavailable("Outro processo está montando as séries históricas da B3.")
                _time.sleep(0.5)
                waited += 0.5
            try:
                yield
            finally:
                _unlock(handle)

    def ensure_year(self, year: int, refresh: bool = True) -> bool:
        """Cache the year if needed. False when B3 has no file for it yet.
        Without refresh, any existing copy will do (no waiting on a download
        of a newer one)."""
        today = self.now().date()
        if year < FIRST_YEAR or year > today.year:
            return False
        if not refresh and self.path(year).exists():
            return True
        if self.path(year).exists() and self._fresh(year):
            return True
        with self._lock(year), self._file_lock(year):
            if self.path(year).exists() and self._fresh(year):
                return True
            try:
                self._build(year)
            except (httpx.HTTPError, zipfile.BadZipFile, OSError, B3HistoryUnavailable) as error:
                if self.path(year).exists():
                    # A stale current year is better than none.
                    logger.warning("Séries históricas de %s não atualizadas: %s", year, error)
                    return True
                if isinstance(error, httpx.HTTPStatusError) and error.response.status_code == 404:
                    self._absent.add(year)
                    return False
                raise B3HistoryUnavailable("Não foi possível obter as séries históricas da B3.") from error
            return True

    def _build(self, year: int) -> None:
        self.directory.mkdir(parents=True, exist_ok=True)
        client = self.client or httpx.Client(timeout=httpx.Timeout(30, read=300), headers={"User-Agent": "Cotinga/0.1"})
        # Downloads cut short by a stopped server (this year's lock is ours).
        for leftover in self.directory.glob(f"cotahist_{year}_*.zip"):
            leftover.unlink(missing_ok=True)
        handle, temporary = tempfile.mkstemp(dir=self.directory, prefix=f"cotahist_{year}_", suffix=".zip")
        os.close(handle)
        try:
            with client.stream("GET", URL.format(year=year)) as response:
                response.raise_for_status()
                with open(temporary, "wb") as output:
                    for chunk in response.iter_bytes():
                        output.write(chunk)
            with cpu_lane(f"leitura das séries históricas da B3 de {year}"):
                table = read_zip(Path(temporary))
        finally:
            if self.client is None:
                client.close()
            Path(temporary).unlink(missing_ok=True)
        through = pc.max(table["trading_date"]).as_py() if table.num_rows else None
        metadata = {
            "format": FORMAT_VERSION,
            "year": str(year),
            "built_at": self.now().isoformat(),
            "through": through.isoformat() if through else "",
        }
        table = table.replace_schema_metadata(metadata)
        output = self.path(year).with_suffix(".tmp")
        pq.write_table(table, output, compression="zstd", row_group_size=20_000)
        os.replace(output, self.path(year))
        with self._guard:
            self._tables.pop(year, None)
        logger.info("Séries históricas de %s: %s pregões até %s", year, table.num_rows, through)

    def table(self, year: int) -> pa.Table:
        path = self.path(year)
        stamp = path.stat().st_mtime
        with self._guard:
            cached = self._tables.get(year)
            if cached and cached[0] == stamp:
                return cached[1]
        table = pq.read_table(path)
        with self._guard:
            self._tables = {y: v for y, v in self._tables.items() if y == year or len(self._tables) < 4}
            self._tables[year] = (stamp, table)
        return table

    def sessions(self, tickers: Iterable[str], start: date, end: date, *, download: bool = True) -> Iterator[Session]:
        """Sessions of the codes between two dates, caching the years needed.
        Without download, only the years already cached are read."""
        wanted = sorted(set(tickers))
        if not wanted or start > end:
            return
        for year in range(max(start.year, FIRST_YEAR), end.year + 1):
            if not (self.ensure_year(year) if download else self.cached(year)):
                continue
            rows = pq.read_table(
                self.path(year),
                filters=[("ticker", "in", wanted), ("trading_date", ">=", start), ("trading_date", "<=", end)],
            ).to_pylist()
            for row in rows:
                yield to_session(row)

    def session(self, tickers: Iterable[str], day: date) -> Session | None:
        return next(iter(self.sessions(tickers, day, day)), None)

    def trading_days(self, year: int) -> list[date]:
        if not self.ensure_year(year, refresh=False):
            return []
        days = pc.unique(self.table(year)["trading_date"]).to_pylist()
        return sorted(days)

    def summary(self, year: int) -> list[dict]:
        """Per code and ISIN: first and last session of the year, with closes."""
        if not self.ensure_year(year, refresh=False):
            return []
        table = self.table(year)
        rows = table.select(
            ["ticker", "isin", "trading_date", "bdi", "name", "specification", "close", "quote_factor"]
        ).to_pylist()
        result: dict[tuple[str, str], dict] = {}
        for row in rows:  # Sorted by ticker, then date.
            key = (row["ticker"], row["isin"])
            item = result.get(key)
            close = price(row["close"], row["quote_factor"])
            if item is None:
                result[key] = item = {
                    "ticker": row["ticker"],
                    "isin": row["isin"],
                    "first_trade_date": row["trading_date"],
                    "first_close": close,
                }
            item.update(
                last_trade_date=row["trading_date"],
                last_close=close,
                bdi=row["bdi"],
                name=row["name"],
                specification=row["specification"],
            )
        return list(result.values())
