"""Tesouro Direto's open data (Tesouro Transparente): bonds, prices and payments.

Three CSV files (``;``, latin-1, decimal comma), each the whole history:

- Preço e taxa (``precotaxatesourodireto.csv``, dataset "taxas dos títulos
  ofertados"): per bond (``Tipo Titulo`` and ``Data Vencimento``) and day
  (``Data Base``), the morning's buy and sell rate and price and the base
  price. Since 31/12/2004, about 14 MB, with a lag of about three business
  days. The bond catalog comes from it: a bond is its type and maturity.
- Cupons (``cupomjurostesourodireto.csv``, dataset "resgates"): the coupon
  paid per bond (``PU``) on each payment day. Complete from mid-2012; before
  that the file has only the last coupon of each bond.
- Vencimentos (same dataset): the amount paid per bond at maturity. The
  monthly installments of Tesouro Educa+ (and of Renda+ from 2030) are here
  too, one row per month.

Peculiarities of the prices:

- The sell price (``PU Venda``) is what the Treasury pays on a sale: it
  values a position. ``PU Base`` equals it from 2021 on; before, it is
  another reference (and may exceed the buy price).
- The buy price goes ex-coupon one session before the sell price: a
  purchase the session before a payment does not receive it.
- A buy price of zero is a day the bond was not offered; a rate of zero is
  valid (Tesouro Selic).

Each file is reduced to Parquet under ``directory`` and downloaded again at
most every twelve hours.
"""

from __future__ import annotations

import csv
import io
import logging
import os
import re
import tempfile
import threading
import unicodedata
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from zoneinfo import ZoneInfo

import httpx
import pyarrow as pa
import pyarrow.compute as pc
import pyarrow.parquet as pq

from ..background import cpu_lane

logger = logging.getLogger(__name__)

SAO_PAULO = ZoneInfo("America/Sao_Paulo")
BASE_URL = "https://www.tesourotransparente.gov.br/ckan/dataset"
PRICES_URL = (
    f"{BASE_URL}/df56aa42-484a-4a59-8184-7676580c81e3/resource/796d2059-14e9-44e3-80c9-2d9e30b405c1"
    "/download/precotaxatesourodireto.csv"
)
COUPONS_URL = (
    f"{BASE_URL}/f30db6e4-6123-416c-b094-be8dfc823601/resource/de2af5cf-9dbd-4566-b933-da6871cce030"
    "/download/cupomjurostesourodireto.csv"
)
MATURITIES_URL = (
    f"{BASE_URL}/f30db6e4-6123-416c-b094-be8dfc823601/resource/9180ec46-5d73-49ab-bd26-f16e2b323f74"
    "/download/vencimentostesourodireto.csv"
)
MAX_AGE = timedelta(hours=12)
# Prices without the day the daily round wants: downloaded again after this.
MISSING_DAY_RETRY = timedelta(hours=1)
FORMAT_VERSION = "1"
# A payment a few days after the nominal date (a weekend, a holiday) is the same one.
PAYMENT_SLACK = timedelta(days=7)
# NTN-F: 10% a year on R$ 1.000, paid in halves: always this amount.
NTNF_COUPON = Decimal("48.808850")

PRICE_SCHEMA = pa.schema(
    [
        ("bond_type", pa.string()),
        ("maturity", pa.date32()),
        ("day", pa.date32()),
        # Exact decimals, as text: no float.
        ("buy_rate", pa.string()),
        ("sell_rate", pa.string()),
        ("buy_price", pa.string()),
        ("sell_price", pa.string()),
        ("base_price", pa.string()),
    ]
)
PAYMENT_SCHEMA = pa.schema(
    [
        ("bond_type", pa.string()),
        ("maturity", pa.date32()),
        ("day", pa.date32()),
        ("amount", pa.string()),
    ]
)


class TesouroDataUnavailable(RuntimeError):
    pass


@dataclass(frozen=True)
class Family:
    """A kind of bond: its code (the Treasury's own: LFT, LTN, NTN-B...),
    indexer and how it pays before maturity."""

    code: str
    indexer: str  # selic, prefixado, ipca, igpm
    label: str
    coupons: bool = False
    # Monthly installments before maturity (Educa+, Renda+): how many.
    installments: int = 0


FAMILIES = {
    "Tesouro Selic": Family("LFT", "selic", "Selic"),
    "Tesouro Prefixado": Family("LTN", "prefixado", "Prefixado"),
    "Tesouro Prefixado com Juros Semestrais": Family(
        "NTNF", "prefixado", "Prefixado com juros semestrais", coupons=True
    ),
    "Tesouro IPCA+": Family("NTNBP", "ipca", "IPCA+"),
    "Tesouro IPCA+ com Juros Semestrais": Family("NTNB", "ipca", "IPCA+ com juros semestrais", coupons=True),
    "Tesouro IGPM+ com Juros Semestrais": Family("NTNC", "igpm", "IGP-M+ com juros semestrais", coupons=True),
    "Tesouro Educa+": Family("EDUCA", "ipca", "Educa+", installments=60),
    "Tesouro Renda+ Aposentadoria Extra": Family("RENDA", "ipca", "Renda+", installments=240),
}
# Search aliases: the market calls the bonds by the Treasury's codes.
ALIASES = {
    "LFT": "lft selic",
    "LTN": "ltn pre prefixado",
    "NTNF": "ntn-f ntnf pre prefixado",
    "NTNBP": "ntn-b principal ntnb principal ipca",
    "NTNB": "ntn-b ntnb ipca",
    "NTNC": "ntn-c ntnc igpm igp-m",
    "EDUCA": "educa ntn-b1 ipca",
    "RENDA": "renda aposentadoria ntn-b1 ipca",
}
INDEXER_NAMES = {"selic": "Selic", "prefixado": "Prefixado", "ipca": "IPCA", "igpm": "IGP-M"}


def family_of(bond_type: str) -> Family:
    found = FAMILIES.get(bond_type)
    if found is not None:
        return found
    # A type the Treasury creates later: a code from its name, no payments known.
    code = re.sub(r"[^A-Z0-9]", "", normalize(bond_type.replace("Tesouro", "")).upper())[:10] or "TD"
    return Family(code, "outro", bond_type.replace("Tesouro ", ""))


def normalize(text: str) -> str:
    plain = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode("ascii")
    return re.sub(r"\s+", " ", plain.lower()).strip()


def bond_code(bond_type: str, maturity: date) -> str:
    return f"{family_of(bond_type).code}-{maturity:%Y%m%d}"


def parse_code(code: str) -> tuple[str, date]:
    """``NTNB-20350515`` -> ("NTNB", 15/05/2035)."""
    match = re.fullmatch(r"([A-Z0-9]{1,10})-(\d{8})", (code or "").strip().upper())
    if match is None:
        raise ValueError("Código de título inválido.")
    return match.group(1), datetime.strptime(match.group(2), "%Y%m%d").date()


@dataclass(frozen=True)
class BondEntry:
    bond_type: str  # "Tesouro IPCA+ com Juros Semestrais", as the Treasury writes it
    maturity: date
    first_day: date | None = None
    last_day: date | None = None
    # A second bond of the same type maturing the same year: the name gets the full date.
    same_year: bool = False

    @property
    def family(self) -> Family:
        return family_of(self.bond_type)

    @property
    def code(self) -> str:
        return bond_code(self.bond_type, self.maturity)

    @property
    def name(self) -> str:
        """As the Treasury sells it. Educa+ and Renda+ are named by the year
        the monthly income starts, not by the maturity: Educa+ 2026 matures
        on 15/12/2030 (60 installments), Renda+ 2065 on 15/12/2084 (240)."""
        if self.same_year:
            return f"{self.bond_type} {self.maturity:%d/%m/%Y}"
        return f"{self.bond_type} {self.income_year or self.maturity.year}"

    @property
    def income_year(self) -> int | None:
        """The year the monthly installments start (Educa+, Renda+)."""
        installments = self.family.installments
        return self.maturity.year - installments // 12 + 1 if installments else None

    def as_metadata(self) -> dict:
        return {
            "bond_type": self.bond_type,
            "maturity": self.maturity.isoformat(),
            "same_year": self.same_year,
            "first_day": self.first_day.isoformat() if self.first_day else None,
            "last_day": self.last_day.isoformat() if self.last_day else None,
        }

    @classmethod
    def from_metadata(cls, data: dict) -> BondEntry:
        day = lambda value: date.fromisoformat(value) if value else None  # noqa: E731
        return cls(
            bond_type=data["bond_type"],
            maturity=date.fromisoformat(data["maturity"]),
            first_day=day(data.get("first_day")),
            last_day=day(data.get("last_day")),
            same_year=bool(data.get("same_year")),
        )


@dataclass(frozen=True)
class BondPrice:
    day: date
    buy_rate: Decimal | None
    sell_rate: Decimal | None
    buy_price: Decimal | None  # None: not offered that day
    sell_price: Decimal | None


@dataclass(frozen=True)
class Payments:
    """What the Treasury paid per bond: coupons, installments and the
    redemption at maturity, each (payment day, amount per bond)."""

    coupons: tuple[tuple[date, Decimal], ...] = ()
    installments: tuple[tuple[date, Decimal], ...] = ()
    redemption: tuple[date, Decimal] | None = None

    def as_metadata(self) -> dict:
        pairs = lambda items: [[day.isoformat(), format(amount, "f")] for day, amount in items]  # noqa: E731
        return {
            "coupons": pairs(self.coupons),
            "installments": pairs(self.installments),
            "redemption": pairs([self.redemption])[0] if self.redemption else None,
        }

    @classmethod
    def from_metadata(cls, data: dict | None) -> Payments:
        data = data or {}
        pairs = lambda items: tuple((date.fromisoformat(d), Decimal(a)) for d, a in items or [])  # noqa: E731
        redemption = data.get("redemption")
        return cls(
            coupons=pairs(data.get("coupons")),
            installments=pairs(data.get("installments")),
            redemption=(date.fromisoformat(redemption[0]), Decimal(redemption[1])) if redemption else None,
        )


# Parsing ------------------------------------------------------------------------


def _decimal(text: str | None) -> str | None:
    text = (text or "").strip()
    if not text:
        return None
    value = Decimal(text.replace(".", "").replace(",", ".") if "," in text else text)
    return format(value.normalize(), "f") if value != value.to_integral() else format(value.quantize(Decimal(1)), "f")


def _date(text: str) -> date:
    return datetime.strptime(text.strip(), "%d/%m/%Y").date()


def _rows(content: bytes) -> list[dict[str, str]]:
    text = content.decode("utf-8-sig") if content.startswith(b"\xef\xbb\xbf") else content.decode("latin-1")
    reader = csv.DictReader(io.StringIO(text), delimiter=";")
    return [{(key or "").strip(): (value or "").strip() for key, value in row.items()} for row in reader]


def parse_prices(content: bytes) -> pa.Table:
    """The price file as a table sorted by bond and day; a repeated day keeps
    the last row."""
    rows: dict[tuple[str, date, date], tuple] = {}
    for row in _rows(content):
        if not row.get("Tipo Titulo") or not row.get("Data Base"):
            continue
        key = (row["Tipo Titulo"], _date(row["Data Vencimento"]), _date(row["Data Base"]))
        rows[key] = (
            *key,
            _decimal(row.get("Taxa Compra Manha")),
            _decimal(row.get("Taxa Venda Manha")),
            _decimal(row.get("PU Compra Manha")),
            _decimal(row.get("PU Venda Manha")),
            _decimal(row.get("PU Base Manha")),
        )
    ordered = [rows[key] for key in sorted(rows)]
    rows_by_name = [dict(zip(PRICE_SCHEMA.names, values, strict=True)) for values in ordered]
    return pa.Table.from_pylist(rows_by_name, schema=PRICE_SCHEMA)


def parse_payments(content: bytes) -> pa.Table:
    rows: dict[tuple[str, date, date], str] = {}
    for row in _rows(content):
        if not row.get("Tipo Titulo") or not row.get("Data Resgate"):
            continue
        amount = _decimal(row.get("PU"))
        if amount is None:
            continue
        rows[(row["Tipo Titulo"], _date(row["Vencimento do Titulo"]), _date(row["Data Resgate"]))] = amount
    return pa.Table.from_pylist(
        [{"bond_type": t, "maturity": m, "day": d, "amount": rows[(t, m, d)]} for t, m, d in sorted(rows)],
        schema=PAYMENT_SCHEMA,
    )


def _value(text: str | None) -> Decimal | None:
    if text is None:
        return None
    value = Decimal(text)
    return value if value > 0 else None


def same_year_bonds(pairs: list[tuple[str, date]]) -> set[tuple[str, date]]:
    """Bonds whose type has another maturity in the same year (Tesouro Selic
    07/03/2013 and 08/03/2013): they are named by the full date."""
    seen: dict[tuple[str, int], list[tuple[str, date]]] = {}
    for bond_type, maturity in pairs:
        seen.setdefault((bond_type, maturity.year), []).append((bond_type, maturity))
    return {pair for items in seen.values() if len(items) > 1 for pair in items}


class TesouroData:
    """Cache of Tesouro Direto's prices and payments under ``directory``."""

    FILES = {
        "prices": (PRICES_URL, parse_prices),
        "coupons": (COUPONS_URL, parse_payments),
        "maturities": (MATURITIES_URL, parse_payments),
    }

    def __init__(
        self, directory: Path, *, client: httpx.Client | None = None, now: Callable[[], datetime] | None = None
    ) -> None:
        self.directory = Path(directory)
        self.client = client
        self.now = now or (lambda: datetime.now(SAO_PAULO))
        self._lock = threading.Lock()
        self._tables: dict[str, tuple[float, pa.Table]] = {}
        self._catalog: tuple[float, list[BondEntry], dict[str, BondEntry]] | None = None

    def path(self, name: str) -> Path:
        return self.directory / f"{name}.parquet"

    def built_at(self, name: str = "prices") -> datetime | None:
        path = self.path(name)
        if not path.exists():
            return None
        metadata = pq.read_schema(path).metadata or {}
        value = metadata.get(b"built_at")
        if value is None or metadata.get(b"format_version", b"").decode() != FORMAT_VERSION:
            return None
        return datetime.fromisoformat(value.decode())

    @property
    def ready(self) -> bool:
        return self.built_at("prices") is not None

    def ensure(self, refresh: bool = True, wanted: date | None = None) -> bool:
        """Download what is missing (or older than twelve hours, with
        ``refresh``; an hour, for prices without the ``wanted`` day). False
        when there is no copy and the site is down."""
        with self._lock:
            for name, (url, parse) in self.FILES.items():
                built = self.built_at(name)
                if built is not None and (not refresh or self.now() - built < self._max_age(name, wanted)):
                    continue
                try:
                    content = self._download(url)
                except (httpx.HTTPError, OSError) as error:
                    logger.warning("Tesouro Transparente indisponível (%s): %s", name, error)
                    if built is None:
                        return False
                    continue
                with cpu_lane(f"Tesouro Direto: {name}"):
                    self.store(name, parse(content))
        return True

    def _max_age(self, name: str, wanted: date | None) -> timedelta:
        if name == "prices" and wanted is not None and (self.through() or date.min) < wanted:
            return MISSING_DAY_RETRY
        return MAX_AGE

    def _download(self, url: str) -> bytes:
        client = self.client or httpx.Client(
            timeout=httpx.Timeout(30, read=300), headers={"User-Agent": "Cotinga/0.1"}, follow_redirects=True
        )
        try:
            response = client.get(url)
            response.raise_for_status()
            return response.content
        finally:
            if self.client is None:
                client.close()

    def store(self, name: str, table: pa.Table) -> None:
        """Write one table (``prices``, ``coupons`` or ``maturities``)."""
        self.directory.mkdir(parents=True, exist_ok=True)
        table = table.replace_schema_metadata({"built_at": self.now().isoformat(), "format_version": FORMAT_VERSION})
        handle, temporary = tempfile.mkstemp(dir=self.directory, prefix=f"{name}_", suffix=".tmp")
        os.close(handle)
        try:
            pq.write_table(table, temporary, compression="zstd")
            os.replace(temporary, self.path(name))
        finally:
            Path(temporary).unlink(missing_ok=True)
        self._tables.pop(name, None)
        self._catalog = None

    def _table(self, name: str) -> pa.Table | None:
        path = self.path(name)
        if not path.exists():
            return None
        stamp = path.stat().st_mtime
        cached = self._tables.get(name)
        if cached is None or cached[0] != stamp:
            cached = (stamp, pq.read_table(path))
            self._tables[name] = cached
        return cached[1]

    # Catalog ---------------------------------------------------------------------
    def _bonds(self) -> tuple[list[BondEntry], dict[str, BondEntry]]:
        table = self._table("prices")
        stamp = self.path("prices").stat().st_mtime if table is not None else 0.0
        if self._catalog is not None and self._catalog[0] == stamp:
            return self._catalog[1], self._catalog[2]
        entries: list[BondEntry] = []
        if table is not None and table.num_rows:
            grouped = table.group_by(["bond_type", "maturity"]).aggregate([("day", "min"), ("day", "max")])
            pairs = list(zip(grouped["bond_type"].to_pylist(), grouped["maturity"].to_pylist(), strict=False))
            repeated = same_year_bonds(pairs)
            for (bond_type, maturity), first, last in zip(
                pairs, grouped["day_min"].to_pylist(), grouped["day_max"].to_pylist(), strict=False
            ):
                entries.append(
                    BondEntry(
                        bond_type=bond_type,
                        maturity=maturity,
                        first_day=first,
                        last_day=last,
                        same_year=(bond_type, maturity) in repeated,
                    )
                )
        entries.sort(key=lambda entry: (entry.bond_type, entry.maturity))
        self._catalog = (stamp, entries, {entry.code: entry for entry in entries})
        return entries, self._catalog[2]

    def bonds(self) -> list[BondEntry]:
        return self._bonds()[0]

    def entry(self, code: str) -> BondEntry | None:
        return self._bonds()[1].get(code.strip().upper())

    def through(self) -> date | None:
        """The last day the price file covers."""
        days = [entry.last_day for entry in self.bonds() if entry.last_day]
        return max(days) if days else None

    def search(self, query: str, *, limit: int = 80) -> list[BondEntry]:
        """Bonds by name, year or the market's code ("ipca 2035", "ntn-b"):
        those still offered first, by family (Selic, Prefixado, IPCA+...,
        Educa+, Renda+) and maturity."""
        words = normalize(query).replace("+", " ").split()
        last = self.through()
        found = []
        for entry in self.bonds():
            text = normalize(f"{entry.name} {entry.maturity:%d/%m/%Y} {ALIASES.get(entry.family.code, '')}").replace(
                "+", " "
            )
            if all(word in text for word in words):
                found.append(entry)
        order = list(FAMILIES)
        found.sort(
            key=lambda entry: (
                entry.last_day != last,
                order.index(entry.bond_type) if entry.bond_type in order else len(order),
                entry.bond_type,
                entry.maturity,
            )
        )
        return found[:limit]

    # Prices and payments ---------------------------------------------------------
    def prices(self, entry: BondEntry, start: date | None = None, end: date | None = None) -> list[BondPrice]:
        table = self._table("prices")
        if table is None:
            return []
        mask = pc.and_(pc.equal(table["bond_type"], entry.bond_type), pc.equal(table["maturity"], entry.maturity))
        if start is not None:
            mask = pc.and_(mask, pc.greater_equal(table["day"], start))
        if end is not None:
            mask = pc.and_(mask, pc.less_equal(table["day"], end))
        rows = table.filter(mask).to_pylist()
        return [
            BondPrice(
                day=row["day"],
                buy_rate=_rate(row["buy_rate"]),
                sell_rate=_rate(row["sell_rate"]),
                buy_price=_value(row["buy_price"]),
                sell_price=_value(row["sell_price"]),
            )
            for row in rows
        ]

    def quote_on(self, entry: BondEntry, day: date) -> BondPrice | None:
        """The prices of the day, or of the last day before it (up to a week)."""
        rows = self.prices(entry, day - timedelta(days=7), day)
        return rows[-1] if rows else None

    def payments(self, entry: BondEntry) -> Payments:
        def rows(name: str) -> list[tuple[date, Decimal]]:
            table = self._table(name)
            if table is None:
                return []
            mask = pc.and_(pc.equal(table["bond_type"], entry.bond_type), pc.equal(table["maturity"], entry.maturity))
            return [(row["day"], Decimal(row["amount"])) for row in table.filter(mask).to_pylist()]

        coupons = sorted(rows("coupons"))
        installments, redemption = [], None
        for day, amount in sorted(rows("maturities")):
            # The last payment, on (or right after) the maturity, ends the bond.
            if day >= entry.maturity - timedelta(days=1):
                redemption = (day, amount)
            else:
                installments.append((day, amount))
        return Payments(coupons=tuple(coupons), installments=tuple(installments), redemption=redemption)


def _rate(text: str | None) -> Decimal | None:
    return None if text is None else Decimal(text)


def coupon_dates(entry: BondEntry, start: date, end: date) -> list[date]:
    """The nominal days of the semiannual coupons between ``start`` and
    ``end`` (both included): the maturity's day and month, every six months
    back from it."""
    if not entry.family.coupons:
        return []
    days = []
    year, month = entry.maturity.year, entry.maturity.month
    while True:
        day = date(year, month, min(entry.maturity.day, 28 if month == 2 else entry.maturity.day))
        if day < start:
            break
        if day <= end:
            days.append(day)
        month -= 6
        if month <= 0:
            month, year = month + 12, year - 1
    return sorted(days)


def installment_dates(entry: BondEntry, start: date, end: date) -> list[date]:
    """The nominal days (the maturity's day of each month) of the monthly
    installments of Educa+ and Renda+, the last one being the maturity."""
    count = entry.family.installments
    if not count:
        return []
    days = []
    year, month = entry.maturity.year, entry.maturity.month
    for _ in range(count):
        day = date(year, month, entry.maturity.day)
        if start <= day <= end:
            days.append(day)
        month -= 1
        if month == 0:
            month, year = 12, year - 1
    return sorted(days)
