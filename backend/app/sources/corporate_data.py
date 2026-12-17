"""Corporate debt's public data: debentures (SND and ANBIMA) and CRI/CRA (CVM).

Debentures, from the SND (``debentures.com.br``, run by ANBIMA and B3); each
export is a tab-separated latin-1 file with a few title lines:

- Características (``caracteristicas_e.asp?ativo=``): every debenture, about
  4,900, 2.9 MB: code, issuer and CNPJ, ISIN, issue and maturity, situation,
  index (``DI``, ``IPCA``, ``PRE``...), percent of the index, interest rate,
  amortization schedule and whether it is incentivized (Lei 12.431: no income
  tax for individuals). Kept as Parquet, refreshed every twelve hours.
- PU histórico (``puhistorico_e.asp``), per code and period: the PU on the
  curve each business day (nominal value, interest, premium). Its interest
  goes back to zero on the payment day.
- PU de eventos (``pudeeventos_e.asp``), per code: every payment made, per
  debenture (juros, amortização, prêmio, vencimento, resgate antecipado...),
  "LIQUIDADO" or "NÃO LIQUIDADO" (the issuer did not pay).
- Dates go as dd/mm/aaaa, except in the secondary trades (aaaammdd).

ANBIMA's indicative prices (``merc-sec-debentures/arqs/dbAAMMDD.txt``): one
``@``-separated file per business day, about 1,260 debentures, with the
indicative rate, PU and percent of the PU par. Only the last five business
days or so stay published: each refresh stores what it finds, one Parquet per
year, and the history grows from the installation on. Kept, not used: a
debenture is valued on the curve of its purchase (``corporate_debt.ledger``).

CRI and CRA, from CVM's monthly report of securitizers (``SECURIT``, one zip
a year since 2019): per series, keyed by the CETIP code, the issuer, maturity,
the rate as typed (``IPCA + 9%``, ``100% CDI + 5% a.a.``), quantity and value
of the certificates, the amount paid in and the interest and amortization
paid in the month. A month may come in several versions (the last one
stands) and payments may be missing: the value per certificate drops and
nothing is reported. The value is per certificate for some series and the
series' total for others (``read_values``).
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
import zipfile
from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import date, datetime, timedelta
from decimal import Decimal, InvalidOperation
from pathlib import Path
from zoneinfo import ZoneInfo

import httpx
import pyarrow as pa
import pyarrow.parquet as pq

logger = logging.getLogger(__name__)
# CVM's free-text fields (guarantees, notes) pass csv's default 128 KB.
csv.field_size_limit(16 * 1024 * 1024)

SAO_PAULO = ZoneInfo("America/Sao_Paulo")
SND_URL = "https://www.debentures.com.br/exploreosnd/consultaadados"
REGISTRY_URL = f"{SND_URL}/emissoesdedebentures/caracteristicas_e.asp"
PU_URL = f"{SND_URL}/emissoesdedebentures/puhistorico_e.asp"
EVENTS_URL = f"{SND_URL}/eventosfinanceiros/pudeeventos_e.asp"
ANBIMA_URL = "https://www.anbima.com.br/informacoes/merc-sec-debentures/arqs/db{:%y%m%d}.txt"
CVM_URL = "https://dados.cvm.gov.br/dados/SECURIT/DOC/INF_MENSAL_{kind}/DADOS/inf_mensal_{lower}_{year}.zip"
USER_AGENT = "Mozilla/5.0 (compatible; Cotinga/0.1)"
FORMAT_VERSION = "1"
# CRI and CRA's own: 2 keeps the amount paid in. ANBIMA's history cannot be
# downloaded again, so its files keep FORMAT_VERSION.
SECURITIZED_FORMAT = "2"
REGISTRY_MAX_AGE = timedelta(hours=12)
ANBIMA_LOOKBACK = 10  # calendar days checked on each refresh
CVM_FIRST_YEAR = 2019
CVM_MAX_AGE = timedelta(hours=12)
SECURITIZED_KINDS = ("CRI", "CRA")


class CorporateDataUnavailable(RuntimeError):
    pass


def file_format(name: str) -> str:
    return SECURITIZED_FORMAT if name.startswith("cvm_cr") else FORMAT_VERSION


def normalize(text: str) -> str:
    plain = unicodedata.normalize("NFKD", text or "")
    plain = "".join(char for char in plain if not unicodedata.combining(char))
    return " ".join(plain.lower().split())


def br_decimal(text: str | None) -> Decimal | None:
    """ "1.073,015459" → 1073.015459; "-" or empty → None."""
    value = (text or "").strip()
    if not value or value in ("-", "--"):
        return None
    try:
        return Decimal(value.replace(".", "").replace(",", "."))
    except InvalidOperation:
        return None


def br_date(text: str | None) -> date | None:
    value = (text or "").strip()
    if not value or value == "-":
        return None
    try:
        day, month, year = (int(part) for part in value.split("/"))
        return date(year, month, day)
    except ValueError:
        return None


def _text(value: str | None) -> str | None:
    value = (value or "").strip()
    return value or None


def _tsv(content: bytes) -> list[dict[str, str]]:
    """An SND export: title lines, then a tab-separated header and rows."""
    lines = content.decode("latin-1").replace("\r", "").split("\n")
    start = next((i for i, line in enumerate(lines) if line.count("\t") >= 2), None)
    if start is None:
        return []
    header = [name.strip() for name in lines[start].split("\t")]
    rows = []
    for line in lines[start + 1 :]:
        if not line.strip() or line.count("\t") < 2:
            continue
        cells = line.split("\t")
        row: dict[str, str] = {}
        for name, cell in zip(header, cells, strict=False):
            row.setdefault(name, cell.strip())  # "Unidade Monetaria" repeats: the first stands.
        rows.append(row)
    return rows


# Debentures ------------------------------------------------------------------


@dataclass(frozen=True)
class DebentureEntry:
    code: str
    issuer: str
    cnpj: str | None
    isin: str | None
    situation: str | None
    issued_on: date | None
    maturity: date | None
    index: str | None  # DI, IPCA, PRE, IGP-M...
    percent: Decimal | None  # percent of the index (110 = 110% do DI)
    rate: Decimal | None  # interest rate a year over the index
    incentivized: bool
    nominal_value: Decimal | None
    series: str | None = None
    emission: str | None = None

    @property
    def rate_label(self) -> str:
        return rate_label(self.index, self.percent, self.rate)

    @property
    def name(self) -> str:
        return f"{self.code} · {short_name(self.issuer)}"

    def as_metadata(self) -> dict:
        return {
            "code": self.code,
            "issuer": self.issuer,
            "cnpj": self.cnpj,
            "isin": self.isin,
            "situation": self.situation,
            "issued_on": self.issued_on.isoformat() if self.issued_on else None,
            "maturity": self.maturity.isoformat() if self.maturity else None,
            "index": self.index,
            "percent": str(self.percent) if self.percent is not None else None,
            "rate": str(self.rate) if self.rate is not None else None,
            "incentivized": self.incentivized,
            "nominal_value": str(self.nominal_value) if self.nominal_value is not None else None,
            "series": self.series,
            "emission": self.emission,
        }

    @classmethod
    def from_metadata(cls, data: dict) -> DebentureEntry:
        number = lambda key: Decimal(data[key]) if data.get(key) is not None else None  # noqa: E731
        day = lambda key: date.fromisoformat(data[key]) if data.get(key) else None  # noqa: E731
        return cls(
            code=data["code"],
            issuer=data["issuer"],
            cnpj=data.get("cnpj"),
            isin=data.get("isin"),
            situation=data.get("situation"),
            issued_on=day("issued_on"),
            maturity=day("maturity"),
            index=data.get("index"),
            percent=number("percent"),
            rate=number("rate"),
            incentivized=bool(data.get("incentivized")),
            nominal_value=number("nominal_value"),
            series=data.get("series"),
            emission=data.get("emission"),
        )


def _number(value: Decimal) -> str:
    return f"{value.normalize():f}".replace(".", ",")


def rate_label(index: str | None, percent: Decimal | None, rate: Decimal | None) -> str:
    """ "CDI + 0,6%", "110% do CDI", "IPCA + 6,5%", "12,5% a.a."."""
    index = (index or "").upper().replace("Ç", "C")
    spread = rate if rate is not None and rate != 0 else None
    if index in ("DI", "CDI"):
        if percent is not None and percent != 100:
            return f"{_number(percent)}% do CDI" + (f" + {_number(spread)}%" if spread else "")
        return f"CDI + {_number(spread)}%" if spread else "100% do CDI"
    if index in ("", "PRE", "PRÉ", "PREFIXADO", "-"):
        return f"{_number(rate)}% a.a." if rate is not None else "Prefixado"
    name = {"IGP-M": "IGP-M", "IGPM": "IGP-M"}.get(index, index)
    return f"{name} + {_number(spread)}%" if spread else name


COMPANY_WORDS = {"S.A.", "S/A", "SA", "S.A", "LTDA", "LTDA.", "-", "(*)", "(**)", "CIA", "CIA.", "COMPANHIA"}


CONNECTORS = {"DE", "DO", "DA", "DOS", "DAS", "E"}


def short_name(name: str) -> str:
    """ "IPIRANGA PRODUTOS DE PETROLEO S.A." → "Ipiranga Produtos de Petroleo"."""
    words = [word for word in (name or "").split() if word.upper() not in COMPANY_WORDS][:4]
    while words and words[-1].upper() in CONNECTORS:
        words.pop()
    text = " ".join(words) or name
    if not text.isupper():
        return text
    return " ".join(
        word.lower() if word in CONNECTORS else word if len(word) <= 3 else word.title() for word in text.split()
    )


REGISTRY_SCHEMA = pa.schema(
    [
        (name, pa.string())
        for name in (
            "code",
            "issuer",
            "cnpj",
            "isin",
            "situation",
            "issued_on",
            "maturity",
            "index",
            "percent",
            "rate",
            "incentivized",
            "nominal_value",
            "series",
            "emission",
            "search",
        )
    ]
)


def parse_registry(content: bytes) -> pa.Table:
    rows = []
    for row in _tsv(content):
        code = (row.get("Codigo do Ativo") or "").strip().upper()
        if not code:
            continue
        issued, maturity = br_date(row.get("Data de Emissao")), br_date(row.get("Data de Vencimento"))
        new_maturity = br_date(row.get("Data de Saida / Novo Vencimento"))
        percent = br_decimal(row.get("Percentual Multiplicador/Rentabilidade"))
        rate = br_decimal(row.get("Juros Criterio Novo - Taxa"))
        issuer = _text(row.get("Empresa")) or code
        rows.append(
            {
                "code": code,
                "issuer": issuer,
                "cnpj": _text(re.sub(r"\D", "", row.get("CNPJ") or "")),
                "isin": _text(row.get("ISIN")),
                "situation": _text(row.get("Situacao")),
                "issued_on": issued.isoformat() if issued else None,
                "maturity": (new_maturity or maturity).isoformat() if (new_maturity or maturity) else None,
                "index": _text(row.get("indice")),
                "percent": str(percent) if percent is not None else None,
                "rate": str(rate) if rate is not None else None,
                "incentivized": "1" if (row.get("Deb. Incent. (Lei 12.431)") or "").strip().upper() == "S" else "0",
                "nominal_value": str(br_decimal(row.get("Valor Nominal na Emissao")) or "") or None,
                "series": _text(row.get("Serie")),
                "emission": _text(row.get("Emissao")),
                "search": normalize(f"{code} {issuer} {row.get('ISIN') or ''}"),
            }
        )
    return pa.Table.from_pylist(rows, schema=REGISTRY_SCHEMA)


def _entry(row: dict) -> DebentureEntry:
    day = lambda key: date.fromisoformat(row[key]) if row.get(key) else None  # noqa: E731
    number = lambda key: Decimal(row[key]) if row.get(key) else None  # noqa: E731
    return DebentureEntry(
        code=row["code"],
        issuer=row["issuer"],
        cnpj=row.get("cnpj"),
        isin=row.get("isin"),
        situation=row.get("situation"),
        issued_on=day("issued_on"),
        maturity=day("maturity"),
        index=row.get("index"),
        percent=number("percent"),
        rate=number("rate"),
        incentivized=row.get("incentivized") == "1",
        nominal_value=number("nominal_value"),
        series=row.get("series"),
        emission=row.get("emission"),
    )


@dataclass(frozen=True)
class CurvePrice:
    day: date
    nominal: Decimal | None
    interest: Decimal | None
    premium: Decimal | None
    price: Decimal


def parse_pu_history(content: bytes) -> list[CurvePrice]:
    prices = []
    for row in _tsv(content):
        day, price = br_date(row.get("Data do PU")), br_decimal(row.get("Preço Unitário"))
        if day is None or price is None:
            continue
        prices.append(
            CurvePrice(
                day,
                br_decimal(row.get("Valor Nominal")),
                br_decimal(row.get("Juros")),
                br_decimal(row.get("Prêmio")),
                price,
            )
        )
    return sorted(prices, key=lambda item: item.day)


# Event kinds: interest and premium are income; amortization returns part of
# the principal; maturity and early redemption pay what is left and close.
EVENT_KINDS = {
    "juros": "interest",
    "amortizacao": "amortization",
    "amortizacao extraordinaria": "amortization",
    "resgate parcial antecipado": "amortization",
    "premio": "premium",
    "participacao": "premium",
    "vencimento": "maturity",
    "resgate total antecipado": "redemption",
    "incorporacao de juros": "capitalization",
    "evento generico": "other",
}


@dataclass(frozen=True)
class DebtEvent:
    day: date
    kind: str  # interest, amortization, premium, maturity, redemption, capitalization, other
    label: str
    amount: Decimal  # per unit
    settled: bool
    source: str = "snd"

    def as_metadata(self) -> dict:
        return {
            "day": self.day.isoformat(),
            "kind": self.kind,
            "label": self.label,
            "amount": str(self.amount),
            "settled": self.settled,
            "source": self.source,
        }

    @classmethod
    def from_metadata(cls, data: dict) -> DebtEvent:
        return cls(
            date.fromisoformat(data["day"]),
            data["kind"],
            data["label"],
            Decimal(data["amount"]),
            bool(data["settled"]),
            data.get("source", "snd"),
        )


def parse_events(content: bytes) -> list[DebtEvent]:
    events = []
    for row in _tsv(content):
        day = br_date(row.get("Data"))
        amount = br_decimal(row.get("PU   de Evento") or row.get("PU de Evento"))
        label = (row.get("Tipo de Evento") or "").strip()
        if day is None or amount is None or not label:
            continue
        kind = EVENT_KINDS.get(normalize(label), "other")
        settled = normalize(row.get("Liquidação") or row.get("Liquidacao") or "") != "nao liquidado"
        label = {
            "evento generico": "Evento genérico",
            "incorporacao de juros": "Incorporação de juros",
            "amortizacao extraordinaria": "Amortização extraordinária",
        }.get(normalize(label), label)
        events.append(DebtEvent(day, kind, label[:1].upper() + label[1:].lower(), amount, settled))
    return sorted(events, key=lambda item: (item.day, item.kind))


# ANBIMA indicative prices -------------------------------------------------------

ANBIMA_SCHEMA = pa.schema(
    [
        ("code", pa.string()),
        ("day", pa.date32()),
        ("rate", pa.string()),
        ("price", pa.string()),
        ("par", pa.string()),
        ("index", pa.string()),
    ]
)


def parse_anbima(content: bytes, day: date) -> pa.Table:
    rows = []
    for line in content.decode("latin-1").replace("\r", "").split("\n"):
        cells = line.split("@")
        if len(cells) < 12 or cells[0].strip() in ("", "Código"):
            continue
        price = br_decimal(cells[10])
        if price is None:
            continue
        rate, par = br_decimal(cells[6]), br_decimal(cells[11])
        rows.append(
            {
                "code": cells[0].strip().upper(),
                "day": day,
                "rate": str(rate) if rate is not None else None,
                "price": str(price),
                "par": str(par) if par is not None else None,
                "index": _text(cells[3]),
            }
        )
    return pa.Table.from_pylist(rows, schema=ANBIMA_SCHEMA)


@dataclass(frozen=True)
class Indicative:
    day: date
    price: Decimal
    rate: Decimal | None
    par: Decimal | None


# CRI and CRA ------------------------------------------------------------------

SECURITIZED_SCHEMA = pa.schema(
    [
        ("kind", pa.string()),
        ("code", pa.string()),
        ("isin", pa.string()),
        ("month", pa.date32()),
        ("version", pa.int32()),
        ("issuer_cnpj", pa.string()),
        ("issuer", pa.string()),
        ("series", pa.string()),
        ("seniority", pa.string()),
        ("maturity", pa.date32()),
        ("rate", pa.string()),
        ("situation", pa.string()),
        ("quantity", pa.string()),
        ("value", pa.string()),
        ("interest", pa.string()),
        ("amortization", pa.string()),
        ("paid_in", pa.string()),
        ("search", pa.string()),
    ]
)


def _plain_decimal(text: str | None) -> Decimal | None:
    value = (text or "").strip()
    if not value:
        return None
    try:
        return Decimal(value)
    except InvalidOperation:
        return br_decimal(value)


def _iso(text: str | None) -> date | None:
    try:
        return date.fromisoformat((text or "").strip()[:10])
    except ValueError:
        return None


def parse_securitized(content: bytes, kind: str) -> pa.Table:
    """One year's zip: the ``classe`` file (series and the month's figures)
    joined with ``geral`` (the securitizer's name)."""
    lower = kind.lower()
    with zipfile.ZipFile(io.BytesIO(content)) as archive:
        names = archive.namelist()
        classe = next(name for name in names if f"_{lower}_classe_" in name)
        geral = next((name for name in names if f"_{lower}_geral_" in name), None)
        issuers: dict[str, str] = {}
        if geral:
            with archive.open(geral) as handle:
                for row in csv.DictReader(io.TextIOWrapper(handle, encoding="latin-1"), delimiter=";"):
                    if row.get("Companhia_Emissora"):
                        issuers[row.get("CNPJ_Emissora", "")] = row["Companhia_Emissora"].strip()
        rows = []
        with archive.open(classe) as handle:
            for row in csv.DictReader(io.TextIOWrapper(handle, encoding="latin-1"), delimiter=";"):
                code = (row.get("Codigo_CETIP") or "").strip().upper()
                month = _iso(row.get("Data_Referencia"))
                if not code or month is None:
                    continue
                cnpj = row.get("CNPJ_Emissora", "")
                issuer = issuers.get(cnpj) or cnpj
                rows.append(
                    {
                        "kind": kind,
                        "code": code,
                        "isin": _text(row.get("Codigo_ISIN")),
                        "month": month.replace(day=1),
                        "version": int(row.get("Versao") or 1),
                        "issuer_cnpj": re.sub(r"\D", "", cnpj) or None,
                        "issuer": issuer,
                        "series": _text(row.get("Numero_Serie")),
                        "seniority": _text(row.get("Classe")),
                        "maturity": _iso(row.get("Data_Vencimento")),
                        "rate": _text(row.get("Taxa_Juros")),
                        "situation": _text(row.get("Situacao")),
                        "quantity": str(_plain_decimal(row.get("Quantidade_Certificados")) or "") or None,
                        "value": str(_plain_decimal(row.get("Valor_Certificados")) or "") or None,
                        "interest": str(_plain_decimal(row.get("Rendimentos")) or "") or None,
                        "amortization": str(_plain_decimal(row.get("Amortizacoes")) or "") or None,
                        "paid_in": str(_plain_decimal(row.get("Total_Integralizado")) or "") or None,
                        "search": normalize(f"{kind} {code} {row.get('Codigo_ISIN') or ''} {issuer}"),
                    }
                )
    return pa.Table.from_pylist(rows, schema=SECURITIZED_SCHEMA)


RATE_NUMBER = r"(\d+(?:[.,]\d+)?)"


def parse_rate(text: str | None) -> tuple[str, Decimal] | None:
    """The CVM's rate as the curve needs it: ("cdi", 100), ("cdi_spread", 5),
    ("ipca", 9), ("prefixado", 12). None when it cannot be told."""
    if not text:
        return None
    plain = normalize(text).replace("pre ", "").replace("pré", "")
    number = lambda value: Decimal(value.replace(",", "."))  # noqa: E731
    if "igp" in plain or "tr " in f"{plain} " and "ipca" not in plain:
        return None  # IGP-M and TR: no index stored for the curve
    if "ipca" in plain:
        # "IPCA + 6%", "10% a.a. + IPCA", "IPCA 13% a.a": the one rate in the text.
        found = re.findall(RATE_NUMBER + r"\s*%", plain)
        return ("ipca", number(found[0])) if len(found) == 1 else None
    if "cdi" in plain or re.search(r"\bdi\b", plain):
        spread = re.search(r"(?:cdi|di)[^+]*\+\s*" + RATE_NUMBER, plain)
        percent = re.search(RATE_NUMBER + r"\s*%?\s*(?:do\s+)?(?:cdi|di)\b", plain) or re.search(
            r"(?:cdi|di)\s+" + RATE_NUMBER + r"\s*%", plain
        )
        if spread and (not percent or number(percent[1]) == 100):
            return "cdi_spread", number(spread[1])
        if percent and not spread:
            return "cdi", number(percent[1])
        if not percent and not spread:
            return "cdi", Decimal("100")
        return None  # a percent and a spread together: the curve has no such form
    found = re.fullmatch(r"\s*" + RATE_NUMBER + r"\s*%?\s*(?:a\.?a\.?)?\s*", plain)
    return ("prefixado", number(found[1])) if found else None


@dataclass(frozen=True)
class SecuritizedMonth:
    month: date
    quantity: Decimal | None
    value: Decimal | None
    interest: Decimal | None
    amortization: Decimal | None
    paid_in: Decimal | None = None
    # The report's value is already per certificate (see ``read_values``).
    value_is_unit: bool = False

    @property
    def unit_value(self) -> Decimal | None:
        if not self.value or self.value <= 0:
            return None
        if self.value_is_unit:
            return self.value
        return self.value / self.quantity if self.quantity else None

    @property
    def unit_interest(self) -> Decimal:
        return self.interest / self.quantity if self.interest and self.quantity else Decimal(0)

    @property
    def unit_amortization(self) -> Decimal:
        return self.amortization / self.quantity if self.amortization and self.quantity else Decimal(0)

    def as_metadata(self) -> dict:
        text = lambda value: str(value) if value is not None else None  # noqa: E731
        return {
            "month": self.month.isoformat(),
            "quantity": text(self.quantity),
            "value": text(self.value),
            "interest": text(self.interest),
            "amortization": text(self.amortization),
            "paid_in": text(self.paid_in),
            "value_is_unit": self.value_is_unit,
        }

    @classmethod
    def from_metadata(cls, data: dict) -> SecuritizedMonth:
        number = lambda key: Decimal(data[key]) if data.get(key) else None  # noqa: E731
        return cls(
            date.fromisoformat(data["month"]),
            number("quantity"),
            number("value"),
            number("interest"),
            number("amortization"),
            number("paid_in"),
            bool(data.get("value_is_unit")),
        )


# CVM's form (Resolução CVM 60, supplements E and F) names item 3 "valor
# unitário dos certificados" but marks it "[total][valor unitário]": the
# securitizers fill it both ways, the same one with both, and a series may
# change from one month to the next. Interest and amortization are "[total]".
# Each month is read by three clues, the majority deciding:
# - the amount paid in (``Total_Integralizado``, from jul/2022): the value is
#   near it over the quantity, or near it. It may be the whole issue's, not
#   the series': only a value within CLOSE of one and MARGIN from the other counts;
# - the month's interest: a monthly yield in YIELD under one reading only;
# - cents per certificate (under CENTS) is no price: the value is the unit's.
# A month without a majority takes the reading nearest the closest decided
# month's value per certificate; a series without any stays as a total.
CLOSE, MARGIN = Decimal(10), Decimal(3)
YIELD = (Decimal("0.0005"), Decimal("0.25"))
CENTS = Decimal("0.5")


def _apart(a: Decimal, b: Decimal) -> Decimal:
    return max(a / b, b / a)


def _readable(month: SecuritizedMonth) -> bool:
    return bool(month.quantity and month.value and month.quantity > 1 and month.value > 0)


def _unit_clues(month: SecuritizedMonth) -> bool | None:
    """True when the clues say the value is per certificate, False when the
    series' total, None without a majority."""
    if not _readable(month):
        return None
    quantity, value = month.quantity, month.value
    votes: list[bool] = []
    if month.paid_in and month.paid_in > 0:
        as_unit, as_total = _apart(value, month.paid_in / quantity), _apart(value, month.paid_in)
        nearest = min(as_unit, as_total)
        if nearest < CLOSE and max(as_unit, as_total) > nearest * MARGIN:
            votes.append(as_unit < as_total)
    if month.interest and month.interest > 0:
        plausible = lambda rate: YIELD[0] <= rate <= YIELD[1]  # noqa: E731
        as_unit, as_total = plausible(month.interest / (quantity * value)), plausible(month.interest / value)
        if as_unit != as_total:
            votes.append(as_unit)
    if value / quantity < CENTS:
        votes.append(True)
    units, totals = votes.count(True), votes.count(False)
    return None if units == totals else units > totals


def read_values(months: list[SecuritizedMonth]) -> list[SecuritizedMonth]:
    """The series' months (in order), each telling whether its value is per
    certificate or the series' total."""
    clues = [_unit_clues(month) for month in months]
    decided = [index for index, clue in enumerate(clues) if clue is not None]
    result = []
    for index, (month, unit) in enumerate(zip(months, clues, strict=False)):
        if unit is None and decided and _readable(month):
            near = min(decided, key=lambda other: (abs(other - index), other))
            reference = months[near].value if clues[near] else months[near].value / months[near].quantity
            unit = _apart(month.value, reference) < _apart(month.value / month.quantity, reference)
        result.append(replace(month, value_is_unit=bool(unit)))
    return result


@dataclass(frozen=True)
class SecuritizedEntry:
    kind: str  # CRI, CRA
    code: str
    isin: str | None
    issuer: str
    issuer_cnpj: str | None
    series: str | None
    seniority: str | None
    maturity: date | None
    rate_text: str | None
    situation: str | None
    last_month: date | None

    @property
    def name(self) -> str:
        code = self.code if self.code.startswith(self.kind) else f"{self.kind} {self.code}"
        return f"{code} · {short_name(self.issuer)}"

    def as_metadata(self) -> dict:
        return {
            "kind": self.kind,
            "code": self.code,
            "isin": self.isin,
            "issuer": self.issuer,
            "issuer_cnpj": self.issuer_cnpj,
            "series": self.series,
            "seniority": self.seniority,
            "maturity": self.maturity.isoformat() if self.maturity else None,
            "rate_text": self.rate_text,
            "situation": self.situation,
            "last_month": self.last_month.isoformat() if self.last_month else None,
        }

    @classmethod
    def from_metadata(cls, data: dict) -> SecuritizedEntry:
        day = lambda key: date.fromisoformat(data[key]) if data.get(key) else None  # noqa: E731
        return cls(
            kind=data["kind"],
            code=data["code"],
            isin=data.get("isin"),
            issuer=data["issuer"],
            issuer_cnpj=data.get("issuer_cnpj"),
            series=data.get("series"),
            seniority=data.get("seniority"),
            maturity=day("maturity"),
            rate_text=data.get("rate_text"),
            situation=data.get("situation"),
            last_month=day("last_month"),
        )


# The cache ---------------------------------------------------------------------


class CorporateData:
    """Cache under ``directory``: the SND registry, ANBIMA's indicative prices
    by year and CVM's CRI/CRA reports by kind and year."""

    def __init__(
        self, directory: Path, *, client: httpx.Client | None = None, now: Callable[[], datetime] | None = None
    ) -> None:
        self.directory = Path(directory)
        self.client = client
        self.now = now or (lambda: datetime.now(SAO_PAULO))
        self._lock = threading.Lock()
        self._tables: dict[str, tuple[float, pa.Table]] = {}

    # Files ------------------------------------------------------------------
    def path(self, name: str) -> Path:
        return self.directory / f"{name}.parquet"

    def built_at(self, name: str) -> datetime | None:
        path = self.path(name)
        if not path.exists():
            return None
        metadata = pq.read_schema(path).metadata or {}
        if metadata.get(b"format_version", b"").decode() != file_format(name) or b"built_at" not in metadata:
            return None
        return datetime.fromisoformat(metadata[b"built_at"].decode())

    def store(self, name: str, table: pa.Table) -> None:
        self.directory.mkdir(parents=True, exist_ok=True)
        table = table.replace_schema_metadata({"built_at": self.now().isoformat(), "format_version": file_format(name)})
        handle, temporary = tempfile.mkstemp(dir=self.directory, prefix=f"{name}_", suffix=".tmp")
        os.close(handle)
        try:
            pq.write_table(table, temporary, compression="zstd")
            os.replace(temporary, self.path(name))
        finally:
            Path(temporary).unlink(missing_ok=True)
        self._tables.pop(name, None)

    def table(self, name: str) -> pa.Table | None:
        path = self.path(name)
        try:
            stamp = path.stat().st_mtime
        except FileNotFoundError:
            return None
        cached = self._tables.get(name)
        if cached is None or cached[0] != stamp:
            cached = (stamp, pq.read_table(path))
            self._tables[name] = cached
        return cached[1]

    def _get(self, url: str, params: dict | None = None) -> httpx.Response:
        client = self.client or httpx.Client(
            timeout=httpx.Timeout(30, read=300), follow_redirects=False, headers={"User-Agent": USER_AGENT}
        )
        try:
            return client.get(url, params=params)
        finally:
            if self.client is None:
                client.close()

    def _download(self, url: str, params: dict | None = None) -> bytes:
        response = self._get(url, params)
        if response.status_code != 200:
            raise CorporateDataUnavailable(f"{url}: {response.status_code}")
        return response.content

    # Debentures ---------------------------------------------------------------
    @property
    def ready(self) -> bool:
        return self.built_at("snd_registry") is not None

    def ensure_registry(self, refresh: bool = True) -> bool:
        built = self.built_at("snd_registry")
        if built is not None and (not refresh or self.now() - built < REGISTRY_MAX_AGE):
            return True
        with self._lock:
            try:
                table = parse_registry(self._download(REGISTRY_URL, {"op_exc": "False", "ativo": ""}))
            except (httpx.HTTPError, CorporateDataUnavailable, OSError) as error:
                logger.warning("Cadastro do SND indisponível: %s", error)
                return built is not None
            if table.num_rows:
                self.store("snd_registry", table)
        return True

    def _registry_rows(self) -> list[dict]:
        table = self.table("snd_registry")
        return table.to_pylist() if table is not None else []

    def debenture(self, code: str) -> DebentureEntry | None:
        code = code.strip().upper()
        row = next((row for row in self._registry_rows() if row["code"] == code), None)
        return _entry(row) if row else None

    def search_debentures(self, query: str, limit: int = 20) -> list[DebentureEntry]:
        words = normalize(query).split()
        if not words:
            return []
        found = [row for row in self._registry_rows() if all(word in row["search"] for word in words)]
        exact = query.strip().upper()
        found.sort(
            key=lambda row: (
                row["code"] != exact,
                row.get("situation") != "Registrado",
                -(int((row.get("maturity") or "0000")[:4]) if row.get("maturity") else 0),
                row["code"],
            )
        )
        return [_entry(row) for row in found[:limit]]

    def curve_prices(self, code: str, start: date, end: date) -> list[CurvePrice]:
        content = self._download(
            PU_URL, {"op_exc": "False", "ativo": code, "dt_ini": f"{start:%d/%m/%Y}", "dt_fim": f"{end:%d/%m/%Y}"}
        )
        return parse_pu_history(content)

    def events(self, code: str, end: date) -> list[DebtEvent]:
        content = self._download(
            EVENTS_URL, {"op_exc": "False", "ativo": code, "dt_ini": "01/01/1990", "dt_fim": f"{end:%d/%m/%Y}"}
        )
        return parse_events(content)

    def ensure_indicatives(self, today: date | None = None) -> int:
        """ANBIMA's files of the last days not stored yet; the number stored."""
        today = today or self.now().date()
        stored = 0
        with self._lock:
            for offset in range(ANBIMA_LOOKBACK, -1, -1):
                day = today - timedelta(days=offset)
                if day.weekday() >= 5 or self._has_indicative_day(day):
                    continue
                try:
                    response = self._get(ANBIMA_URL.format(day))
                except httpx.HTTPError as error:
                    logger.warning("ANBIMA indisponível (%s): %s", day, error)
                    break
                if response.status_code != 200 or b"@" not in response.content[:2000]:
                    continue  # Not published (holiday, not yet, or already gone).
                table = parse_anbima(response.content, day)
                name = f"anbima_debentures_{day.year}"
                current = self.table(name)
                if current is not None:
                    keep = [row for row in current.to_pylist() if row["day"] != day]
                    table = pa.Table.from_pylist(keep + table.to_pylist(), schema=ANBIMA_SCHEMA)
                self.store(name, table)
                stored += 1
        return stored

    def _has_indicative_day(self, day: date) -> bool:
        table = self.table(f"anbima_debentures_{day.year}")
        return table is not None and day in set(table.column("day").to_pylist())

    def indicatives(self, code: str, start: date) -> list[Indicative]:
        code = code.strip().upper()
        result = []
        for year in range(start.year, self.now().year + 1):
            table = self.table(f"anbima_debentures_{year}")
            if table is None:
                continue
            for row in table.to_pylist():
                if row["code"] == code and row["day"] >= start:
                    result.append(
                        Indicative(
                            row["day"],
                            Decimal(row["price"]),
                            Decimal(row["rate"]) if row.get("rate") else None,
                            Decimal(row["par"]) if row.get("par") else None,
                        )
                    )
        return sorted(result, key=lambda item: item.day)

    # CRI and CRA ---------------------------------------------------------------
    def ensure_securitized(self, refresh: bool = True, years: range | None = None) -> bool:
        """Each kind's yearly reports: the closed years once, the current one
        every twelve hours."""
        today = self.now().date()
        years = years or range(CVM_FIRST_YEAR, today.year + 1)
        ok = False
        for kind in SECURITIZED_KINDS:
            for year in years:
                name = f"cvm_{kind.lower()}_{year}"
                built = self.built_at(name)
                if built is not None and (not refresh or built.year > year or self.now() - built < CVM_MAX_AGE):
                    ok = True
                    continue
                try:
                    content = self._download(CVM_URL.format(kind=kind, lower=kind.lower(), year=year))
                    table = parse_securitized(content, kind)
                except (httpx.HTTPError, CorporateDataUnavailable, OSError, zipfile.BadZipFile, StopIteration) as error:
                    logger.warning("Informe mensal de %s %s indisponível: %s", kind, year, error)
                    ok = ok or built is not None
                    continue
                self.store(name, table)
                ok = True
        return ok

    def _securitized_rows(self, code: str | None = None) -> list[dict]:
        rows = []
        for path in sorted(self.directory.glob("cvm_cr[ia]_*.parquet")) if self.directory.exists() else []:
            table = self.table(path.stem)
            if table is None:
                continue
            for row in table.to_pylist():
                if code is None or row["code"] == code:
                    rows.append(row)
        return rows

    @property
    def securitized_ready(self) -> bool:
        return self.directory.exists() and any(self.directory.glob("cvm_cr[ia]_*.parquet"))

    def search_securitized(self, query: str, limit: int = 20) -> list[SecuritizedEntry]:
        words = normalize(query).split()
        if not words:
            return []
        latest: dict[str, dict] = {}
        for row in self._securitized_rows():
            if all(word in row["search"] for word in words):
                kept = latest.get(row["code"])
                if kept is None or (row["month"], row["version"]) > (kept["month"], kept["version"]):
                    latest[row["code"]] = row
        exact = query.strip().upper()
        found = sorted(latest.values(), key=lambda row: (row["code"] != exact, -row["month"].toordinal(), row["code"]))
        return [self._securitized_entry(row) for row in found[:limit]]

    @staticmethod
    def _securitized_entry(row: dict) -> SecuritizedEntry:
        return SecuritizedEntry(
            kind=row["kind"],
            code=row["code"],
            isin=row.get("isin"),
            issuer=row["issuer"],
            issuer_cnpj=row.get("issuer_cnpj"),
            series=row.get("series"),
            seniority=row.get("seniority"),
            maturity=row.get("maturity"),
            rate_text=row.get("rate"),
            situation=row.get("situation"),
            last_month=row["month"],
        )

    def securitized(self, code: str) -> tuple[SecuritizedEntry, list[SecuritizedMonth]] | None:
        """The series' last description and its months (the last version of each)."""
        code = code.strip().upper()
        rows = self._securitized_rows(code)
        if not rows:
            return None
        by_month: dict[date, dict] = {}
        for row in rows:
            kept = by_month.get(row["month"])
            if kept is None or row["version"] > kept["version"]:
                by_month[row["month"]] = row
        latest = by_month[max(by_month)]
        number = lambda value: Decimal(value) if value else None  # noqa: E731
        months = [
            SecuritizedMonth(
                month,
                number(row["quantity"]),
                number(row["value"]),
                number(row["interest"]),
                number(row["amortization"]),
                number(row.get("paid_in")),
            )
            for month, row in sorted(by_month.items())
        ]
        return self._securitized_entry(latest), read_values(months)


__all__ = [
    "CorporateData",
    "CorporateDataUnavailable",
    "CurvePrice",
    "DebentureEntry",
    "DebtEvent",
    "Indicative",
    "SecuritizedEntry",
    "SecuritizedMonth",
    "parse_rate",
    "rate_label",
    "read_values",
]
