"""CVM's reports of private equity funds (FIP): a quota per class of quotas
every four months (``INF_QUADRIMESTRAL``, from 2024; every quarter before,
``INF_TRIMESTRAL``, from 2010 to 2023).

A FIP files no daily report: ``cvm_funds`` leaves it out of its registry.
Each year is one CSV (about 5 MB) with a row per fund (or class), date of
the report and class of quotas (``CLASSE_COTA``), whose quota is
``VL_QUOTA_CLASSE``. CVM publishes every year again when a report arrives
(dec/2026: all three files dated 05/12/2026), so a copy is asked again after
a day, with ``If-None-Match``.

The class of quotas is free text ("1", "A", "Única", "CLASSE A", "1ª
CLASSE"...): its code keeps the letters and digits without "classe" and
"cotas", and "UNICA" names the single class. A fund that reports more than
one class on the same date is a series per class (``CNPJ-CODE``); its CNPJ
alone names the first class (the single one, then numbers, then letters),
the one a fund had before issuing others. A fund with one class on every
date is its CNPJ.

A quota of zero or below (negative equity, about 6% of the rows in
dec/2026) values nothing and is left out. A fund that files the same date
and class again keeps the row that comes last.
"""

from __future__ import annotations

import csv
import io
import logging
import os
import re
import tempfile
import threading
from collections import defaultdict
from collections.abc import Callable
from dataclasses import replace
from datetime import date, datetime, timedelta
from decimal import Decimal, InvalidOperation
from pathlib import Path
from zoneinfo import ZoneInfo

import httpx
import pyarrow as pa
import pyarrow.parquet as pq

from .cvm_funds import (
    ACTIVE,
    FIP_TYPE,
    FundEntry,
    digits,
    format_cnpj,
    normalize,
    registry_table,
)

logger = logging.getLogger(__name__)

SAO_PAULO = ZoneInfo("America/Sao_Paulo")
BASE_URL = "https://dados.cvm.gov.br/dados/FIP/DOC"
FOUR_MONTH_URL = BASE_URL + "/INF_QUADRIMESTRAL/DADOS/inf_quadrimestral_fip_{year}.csv"
QUARTERLY_URL = BASE_URL + "/INF_TRIMESTRAL/DADOS/inf_trimestral_fip_{year}.csv"
FIRST_FOUR_MONTH_YEAR = 2024
FIRST_YEAR = 2010
FORMAT_VERSION = "1"
# CVM publishes every year again: the copy is asked again after a day
# (unchanged files cost a 304); the quarterly years, which only old
# corrections touch, after a week.
MAX_AGE = timedelta(days=1)
QUARTERLY_MAX_AGE = timedelta(days=7)
# A year CVM had no file for (January, before the first report): asked
# again after this, so a running app sees it once published.
ABSENT_RETRY = timedelta(hours=1)
# A fund without a report for longer than this is not shown as running.
STALE_AFTER = timedelta(days=400)
UNIQUE = "UNICA"
# How far back a day's quota is looked for: a report every four months,
# some filed late or skipped.
QUOTE_LOOKBACK = timedelta(days=730)

REPORT_SCHEMA = pa.schema(
    [
        ("cnpj", pa.int64()),
        ("share_class", pa.string()),
        ("label", pa.string()),
        ("date", pa.date32()),
        # The quota as CVM prints it, without trailing zeros: exact, no float.
        ("quota", pa.string()),
        ("name", pa.string()),
        ("target_public", pa.string()),
    ]
)


class FipDataUnavailable(RuntimeError):
    pass


def class_code(label: str | None) -> str:
    """The code of a class of quotas: "Classe A" is "A", "1ª CLASSE" is "1",
    "Única" (or nothing) is ``UNIQUE``; at most 15 letters and digits, as a
    subclass's."""
    text = normalize(label or "").upper()
    text = re.sub(r"\b(\d+)\s*[AO]\b", r"\1", text)  # "1ª", "2º"
    text = re.sub(r"\b(?:CLASSES?|DE|DAS?|DOS?|COTAS?)\b", " ", text)
    code = re.sub(r"[^A-Z0-9]", "", text)
    if code in ("", "UNICA", "UNICO", "U"):
        return UNIQUE
    return code[:15]


def class_order(code: str) -> tuple:
    """The single class first, then numbers in order, then letters."""
    return (code != UNIQUE, not code.isdigit(), int(code) if code.isdigit() else 0, code)


def _quota(text: str | None) -> str | None:
    try:
        value = Decimal((text or "").strip())
    except InvalidOperation:
        return None
    if not value.is_finite() or value <= 0:
        return None
    return format(value.normalize(), "f")


def _day(text: str | None) -> date | None:
    try:
        return date.fromisoformat((text or "").strip())
    except ValueError:
        return None


def _text(value: str | None) -> str | None:
    cleaned = " ".join((value or "").split())
    return cleaned or None


def read_report(stream) -> pa.Table:
    """(CNPJ, class of quotas, date, quota, name) of every row of a year's
    file, both layouts, one per fund, class and date."""
    reader = csv.DictReader(io.TextIOWrapper(stream, encoding="latin-1", newline=""), delimiter=";")
    columns = {(name or "").strip().upper() for name in reader.fieldnames or []}
    cnpj_column = "CNPJ_FUNDO_CLASSE" if "CNPJ_FUNDO_CLASSE" in columns else "CNPJ_FUNDO"
    if not {cnpj_column, "DT_COMPTC", "VL_QUOTA_CLASSE"} <= columns:
        raise FipDataUnavailable("Informe de FIP da CVM em formato inesperado.")
    rows: dict[tuple[int, str, date], dict] = {}
    for raw in reader:
        row = {(key or "").strip().upper(): (value or "").strip() for key, value in raw.items()}
        cnpj = digits(row.get(cnpj_column, ""))
        day = _day(row.get("DT_COMPTC"))
        quota = _quota(row.get("VL_QUOTA_CLASSE"))
        if len(cnpj) != 14 or day is None or quota is None:
            continue
        label = _text(row.get("CLASSE_COTA"))
        code = class_code(label)
        # A report filed again: the last row stays.
        rows[(int(cnpj), code, day)] = {
            "cnpj": int(cnpj),
            "share_class": code,
            "label": label,
            "date": day,
            "quota": quota,
            "name": _text(row.get("DENOM_SOCIAL")),
            "target_public": _text(row.get("PUBLICO_ALVO")),
        }
    ordered = [rows[key] for key in sorted(rows)]
    return pa.Table.from_pylist(ordered, schema=REPORT_SCHEMA)


def _file_metadata(path: Path) -> dict[str, str]:
    try:
        raw = pq.read_schema(path).metadata or {}
    except (OSError, pa.ArrowInvalid):
        return {}
    return {key.decode(): value.decode() for key, value in raw.items()}


def _years_key(paths: list[Path]) -> tuple:
    key = []
    for path in paths:
        try:
            key.append((path.name, path.stat().st_mtime_ns))
        except OSError:
            continue
    return tuple(key)


class FipData:
    """Cache of CVM's FIP reports under ``directory``, a Parquet per year."""

    def __init__(
        self, directory: Path, *, client: httpx.Client | None = None, now: Callable[[], datetime] | None = None
    ) -> None:
        self.directory = Path(directory)
        self.client = client
        self.now = now or (lambda: datetime.now(SAO_PAULO))
        self._locks: dict[int, threading.Lock] = {}
        self._guard = threading.Lock()
        # Years CVM answered 404 for, and when they may be asked again.
        self._absent: dict[int, datetime] = {}
        self._index: tuple[tuple, dict[tuple[str, str], FundEntry], pa.Table] | None = None

    # Files -------------------------------------------------------------------
    def report_path(self, year: int) -> Path:
        return self.directory / f"inf_fip_{year}.parquet"

    @staticmethod
    def url(year: int) -> str:
        return (FOUR_MONTH_URL if year >= FIRST_FOUR_MONTH_YEAR else QUARTERLY_URL).format(year=year)

    def cached_years(self) -> list[int]:
        return sorted(int(path.stem.rsplit("_", 1)[1]) for path in self.directory.glob("inf_fip_*.parquet"))

    def ready(self) -> bool:
        """Some year of the four-month reports is in: the registry can be searched."""
        return any(year >= FIRST_FOUR_MONTH_YEAR for year in self.cached_years())

    def _lock(self, year: int) -> threading.Lock:
        with self._guard:
            return self._locks.setdefault(year, threading.Lock())

    def _fresh(self, year: int) -> bool:
        metadata = _file_metadata(self.report_path(year))
        if metadata.get("format") != FORMAT_VERSION or not metadata.get("built_at"):
            return False
        age = self.now() - datetime.fromisoformat(metadata["built_at"])
        return age < (MAX_AGE if year >= FIRST_FOUR_MONTH_YEAR else QUARTERLY_MAX_AGE)

    def ensure(self) -> bool:
        """The four-month reports of every year, from 2024 to this one, each
        asked again after a day. False when none could be had."""
        for year in range(FIRST_FOUR_MONTH_YEAR, self.now().year + 1):
            self.ensure_year(year)
        return self.ready()

    def ensure_year(self, year: int, *, download: bool = True) -> bool:
        """Cache a year's file; a stale copy serves while CVM cannot be reached.
        False when there is none (a year not started, before 2010)."""
        path = self.report_path(year)
        if not download or year < FIRST_YEAR or year > self.now().year:
            return path.exists()
        if self._fresh(year):
            return True
        retry = self._absent.get(year)
        if retry is not None and not path.exists() and self.now() < retry:
            return False
        with self._lock(year):
            if self._fresh(year):
                return True
            try:
                self._build_year(year)
            except (httpx.HTTPError, OSError, csv.Error, UnicodeDecodeError, FipDataUnavailable) as error:
                if path.exists():
                    logger.warning("Informe de FIP de %s não atualizado: %s", year, error)
                    return True
                if isinstance(error, httpx.HTTPStatusError) and error.response.status_code == 404:
                    # January: the new year has no file yet.
                    self._absent[year] = self.now() + ABSENT_RETRY
                    return False
                logger.warning("Informe de FIP de %s indisponível: %s", year, error)
                return False
        return True

    def _build_year(self, year: int) -> None:
        path = self.report_path(year)
        etag = _file_metadata(path).get("etag") if path.exists() else None
        self.directory.mkdir(parents=True, exist_ok=True)
        client = self.client or httpx.Client(
            timeout=httpx.Timeout(30, read=300), headers={"User-Agent": "Cotinga/0.1"}, follow_redirects=True
        )
        handle, temporary = tempfile.mkstemp(dir=self.directory, prefix="download_", suffix=".csv")
        os.close(handle)
        try:
            with client.stream("GET", self.url(year), headers={"If-None-Match": etag} if etag else None) as response:
                if response.status_code == 304:
                    table, new_etag = pq.read_table(path), etag
                else:
                    response.raise_for_status()
                    with open(temporary, "wb") as output:
                        for chunk in response.iter_bytes():
                            output.write(chunk)
                    new_etag = response.headers.get("etag")
                    with open(temporary, "rb") as stream:
                        table = read_report(stream)
        finally:
            Path(temporary).unlink(missing_ok=True)
            if self.client is None:
                client.close()
        self.store_year(year, table, etag=new_etag)
        logger.info("Informe de FIP de %s: %s cotas", year, table.num_rows)

    def store_year(self, year: int, table: pa.Table, *, etag: str | None = None) -> None:
        """Write a year's table, whole, in place of the copy."""
        self.directory.mkdir(parents=True, exist_ok=True)
        metadata = {"format": FORMAT_VERSION, "year": str(year), "built_at": self.now().isoformat(), "etag": etag or ""}
        output = self.report_path(year).with_suffix(".tmp")
        pq.write_table(table.cast(REPORT_SCHEMA).replace_schema_metadata(metadata), output, compression="zstd")
        os.replace(output, self.report_path(year))
        with self._guard:
            self._index = None

    # Registry ----------------------------------------------------------------
    def _read(self, years: list[int], number: int | None = None) -> list[dict]:
        rows: list[dict] = []
        for year in years:
            path = self.report_path(year)
            if not path.exists():
                continue
            filters = [("cnpj", "=", number)] if number is not None else None
            rows += pq.read_table(path, filters=filters).to_pylist()
        return rows

    def _registry(self) -> tuple[dict[tuple[str, str], FundEntry], pa.Table]:
        """Every series of the years cached, and the table the search reads
        (without a fund's CNPJ alone when its classes are listed)."""
        paths = [self.report_path(year) for year in self.cached_years()]
        key = _years_key(paths)
        with self._guard:
            if self._index is not None and self._index[0] == key:
                return self._index[1], self._index[2]
        by_fund: dict[int, list[dict]] = defaultdict(list)
        for row in self._read(self.cached_years()):
            by_fund[row["cnpj"]].append(row)
        today = self.now().date()
        entries: dict[tuple[str, str], FundEntry] = {}
        listed: list[FundEntry] = []
        for number, rows in by_fund.items():
            rows.sort(key=lambda row: row["date"])
            cnpj = f"{number:014d}"
            latest = rows[-1]
            name = latest["name"] or format_cnpj(cnpj)
            codes_per_day: dict[date, set[str]] = defaultdict(set)
            for row in rows:
                codes_per_day[row["date"]].add(row["share_class"])
            several = any(len(codes) > 1 for codes in codes_per_day.values())
            fund = FundEntry(
                cnpj=cnpj,
                subclass=None,
                name=name,
                fund_name=None,
                fund_type=FIP_TYPE,
                classification=FIP_TYPE,
                anbima_classification=None,
                long_term=None,
                condominium="Fechado",
                exclusive=None,
                target_public=latest["target_public"],
                pension=False,
                status=ACTIVE if today - latest["date"] <= STALE_AFTER else f"Sem informe desde {latest['date']:%m/%Y}",
                started_on=rows[0]["date"],
                cancelled_on=None,
                source="cvm_fip",
            )
            entries[(cnpj, "")] = fund
            if not several:
                listed.append(fund)
                continue
            for code in sorted({row["share_class"] for row in rows}, key=class_order):
                own = [row for row in rows if row["share_class"] == code]
                label = own[-1]["label"] or code
                own_name = label if normalize(label).startswith("classe") else f"CLASSE DE COTAS {label}"
                entry = replace(
                    fund, subclass=code, name=f"{name} - {own_name}".upper(), fund_name=name, started_on=own[0]["date"]
                )
                entries[(cnpj, code)] = entry
                listed.append(entry)
        table = registry_table(sorted(listed, key=lambda entry: (entry.cnpj, entry.subclass or "")), {})
        with self._guard:
            self._index = (key, entries, table)
        return entries, table

    def entry(self, cnpj: str, subclass: str | None = None) -> FundEntry | None:
        if not self.cached_years():
            return None
        entries, _ = self._registry()
        return entries.get((digits(cnpj).zfill(14), subclass or ""))

    def search_table(self) -> pa.Table | None:
        """The FIPs the search lists, in the shape of the funds' registry."""
        if not self.cached_years():
            return None
        return self._registry()[1]

    # Quotas ------------------------------------------------------------------
    def quotes(
        self, cnpj: str, subclass: str | None, start: date, end: date, *, download: bool = True
    ) -> list[tuple[date, Decimal]]:
        """The reports' quotas of a series between two dates, oldest first:
        a class's own, or the first class on each date for the CNPJ alone."""
        number = int(digits(cnpj))
        years = list(range(max(start.year, FIRST_YEAR), end.year + 1))
        for year in years:
            self.ensure_year(year, download=download)
        per_day: dict[date, dict[str, str]] = defaultdict(dict)
        for row in self._read(years, number):
            if start <= row["date"] <= end:
                per_day[row["date"]][row["share_class"]] = row["quota"]
        series = []
        for day, quotas in sorted(per_day.items()):
            code = subclass if subclass else min(quotas, key=class_order)
            if code in quotas:
                series.append((day, Decimal(quotas[code])))
        return series

    def quote_on(
        self, cnpj: str, subclass: str | None, day: date, *, download: bool = True
    ) -> tuple[date, Decimal] | None:
        """The last report's quota up to a day, within two years: a FIP's
        quota holds until the next report."""
        found = self.quotes(cnpj, subclass, day - QUOTE_LOOKBACK, day, download=download)
        return found[-1] if found else None


def carried(reports: list[tuple[date, Decimal]], days: list[date]) -> list[tuple[date, Decimal]]:
    """Each day's quota is the last report's on or before it: the quota of a
    FIP repeated on the days of another series (the CDI's)."""
    series = []
    index, current = 0, None
    for day in sorted(days):
        while index < len(reports) and reports[index][0] <= day:
            current = reports[index][1]
            index += 1
        if current is not None:
            series.append((day, current))
    return series
