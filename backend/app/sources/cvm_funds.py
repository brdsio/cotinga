"""CVM's open data on investment funds: the registry and the daily quotas.

Registry (dataset "fi-cad"):

- ``registro_fundo_classe.zip`` (RCVM 175) holds ``registro_fundo.csv``,
  ``registro_classe.csv`` and ``registro_subclasse.csv``. An investor holds
  quotas of a class, or of a subclass. The files link fund, class and
  subclass by ``ID_Registro_Fundo`` and ``ID_Registro_Classe``: ids of one
  snapshot (the files even repeat whole rows), used here only to join the
  three files of the same download, never kept.
- ``cad_fi.csv`` (ICVM 555): the funds before the adaptation, most of them
  cancelled by now.
- A fund adapted and then cancelled is in neither list: CVM drops its class
  and keeps only its row in ``registro_fundo.csv``, which fills the gap.

The key kept is the one the daily report uses: the CNPJ of the class
(``CNPJ_FUNDO_CLASSE``; before RCVM 175, ``CNPJ_FUNDO``) and ``ID_SUBCLASSE``
when the quota is a subclass's. In nov/2026, 36,986 of the 37,137 classes
had kept the CNPJ of their fund, so a quota series runs across the
adaptation. A class split into subclasses reports its last quota and each
subclass starts its own, never on the same day; ``FundData.quotes`` gives a
subclass the class's quotas before its first one. The levels may not
continue (one class closed at 4,3589 on 16/12/2024 and its subclasses
opened at 3,2045 the next day).

Pension funds: the subclass says it (``Previdenciario`` or
``Exclusivo_Previdencia_Complementar``); a class or a legacy fund by its
ANBIMA classification ("Previdência Multimercado Livre"...).

Daily quotas (dataset "fi-doc-inf_diario"): one zip per month from 2021
(``inf_diario_fi_AAAAMM.zip``, about 11 MB) and one per year before
(``HIST/inf_diario_fi_AAAA.zip``). CVM rebuilds the last twelve months every
day; older files do not change. Each file is reduced to (CNPJ, subclass,
day, quota) and kept as Parquet sorted by CNPJ, about 2 MB a month.
"""

from __future__ import annotations

import calendar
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
from contextlib import contextmanager
from dataclasses import dataclass, replace
from datetime import date, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from zoneinfo import ZoneInfo

import httpx
import pyarrow as pa
import pyarrow.compute as pc
import pyarrow.csv as pacsv
import pyarrow.parquet as pq

from ..background import cpu_lane
from .b3_history import _try_lock, _unlock
from .fund_names import display_name, subclass_name

logger = logging.getLogger(__name__)

SAO_PAULO = ZoneInfo("America/Sao_Paulo")
BASE_URL = "https://dados.cvm.gov.br/dados/FI"
REGISTRY_URL = f"{BASE_URL}/CAD/DADOS/registro_fundo_classe.zip"
LEGACY_REGISTRY_URL = f"{BASE_URL}/CAD/DADOS/cad_fi.csv"
MONTH_URL = BASE_URL + "/DOC/INF_DIARIO/DADOS/inf_diario_fi_{period}.zip"
YEAR_URL = BASE_URL + "/DOC/INF_DIARIO/DADOS/HIST/inf_diario_fi_{period}.zip"
# Annual statement ("extrato de informações"): a fund's redemption terms.
STATEMENT_URL = BASE_URL + "/DOC/EXTRATO/DADOS/extrato_fi_{year}.csv"
FORMAT_VERSION = "1"
# Monthly files from January 2021; one file per year before.
FIRST_MONTHLY_YEAR = 2021
FIRST_YEAR = 2000
REGISTRY_MAX_AGE = timedelta(hours=12)
# Statements arrive once a year per fund: a weekly copy is enough.
TERMS_MAX_AGE = timedelta(days=7)
# This year's statements and last year's: a fund files one a year.
STATEMENT_YEARS = 2
# CVM rebuilds the last twelve months every day: late reports, corrections.
OPEN_MONTHS = 12
RECENT_MAX_AGE = timedelta(hours=12)
# A month without the day the daily round wants: asked again after this.
MISSING_DAY_RETRY = timedelta(hours=1)
OPEN_MAX_AGE = timedelta(days=7)
QUOTES_FOLDER = "cvm_funds"
ACTIVE = "Em Funcionamento Normal"
# Private equity funds: no daily report, their quotas come every four
# months from another file (``cvm_fip``).
FIP_TYPE = "FIP"
# Legacy types that never file a daily report (receivables, private equity,
# real estate...): they cannot be valued by quota.
NOT_REPORTED = {
    "FIDC",
    "FIDC-NP",
    "FIC FIDC",
    "FIP",
    "FII",
    "FIIM",
    "FIAGRO",
    "FMIEE",
    "FUNCINE",
    "FICART",
    "FI-FGTS",
    "FMAI",
    "FPCE",
    "FCCE",
    "FCCE-AI",
    "FPDS",
}

QUOTE_SCHEMA = pa.schema(
    [
        ("cnpj", pa.int64()),
        ("subclass", pa.string()),
        ("date", pa.date32()),
        # The quota as CVM prints it, without trailing zeros: exact, no float.
        ("quota", pa.string()),
    ]
)
REGISTRY_FIELDS = (
    "cnpj",
    "subclass",
    "name",
    "fund_name",
    "fund_type",
    "classification",
    "anbima_classification",
    "long_term",
    "condominium",
    "exclusive",
    "target_public",
    "pension",
    "status",
    "started_on",
    "cancelled_on",
    "source",
    "search",
)
REGISTRY_SCHEMA = pa.schema(
    [
        ("cnpj", pa.string()),
        ("subclass", pa.string()),
        ("name", pa.string()),
        ("fund_name", pa.string()),
        ("fund_type", pa.string()),
        ("classification", pa.string()),
        ("anbima_classification", pa.string()),
        ("long_term", pa.string()),
        ("condominium", pa.string()),
        ("exclusive", pa.bool_()),
        ("target_public", pa.string()),
        ("pension", pa.bool_()),
        ("status", pa.string()),
        ("started_on", pa.date32()),
        ("cancelled_on", pa.date32()),
        ("source", pa.string()),
        ("search", pa.string()),
    ]
)

TERMS_SCHEMA = pa.schema(
    [
        ("cnpj", pa.string()),
        ("conversion_days", pa.int32()),
        ("payment_days", pa.int32()),
        ("business_days", pa.bool_()),
        ("reported_on", pa.date32()),
    ]
)
# Beyond ten years a term is a typo in the statement.
MAX_TERM_DAYS = 3650

# Tax tables of a pension plan: the investor's choice. A fund's comes from
# its registry (``FundEntry.tax_regime``).
PENSION_REGIMES = ("regressive", "progressive")
PENSION_PLANS = ("PGBL", "VGBL")


class FundDataUnavailable(RuntimeError):
    pass


def normalize(text: str) -> str:
    """Lower case without accents, single spaces: what searches compare."""
    plain = unicodedata.normalize("NFKD", text)
    plain = "".join(char for char in plain if not unicodedata.combining(char))
    return " ".join(plain.lower().split())


def digits(text: str) -> str:
    return re.sub(r"\D", "", text or "")


def format_cnpj(cnpj: str) -> str:
    value = digits(cnpj).zfill(14)
    return f"{value[:2]}.{value[2:5]}.{value[5:8]}/{value[8:12]}-{value[12:]}"


def fund_key(cnpj: str, subclass: str | None) -> str:
    """The instrument code of a quota series: the CNPJ, plus the subclass."""
    return f"{digits(cnpj).zfill(14)}-{subclass}" if subclass else digits(cnpj).zfill(14)


def parse_key(key: str) -> tuple[str, str | None]:
    cnpj, _, subclass = key.strip().partition("-")
    cnpj = digits(cnpj)
    if len(cnpj) != 14 or (subclass and not re.fullmatch(r"[A-Za-z0-9]{1,15}", subclass)):
        raise ValueError("Fundo não encontrado. Escolha o fundo pela busca.")
    return cnpj, subclass.upper() or None


def short_name(name: str) -> str:
    """The name to show, in place of CVM's capitals: ``fund_names``."""
    return display_name(name)


@dataclass(frozen=True, slots=True)
class FundEntry:
    """A quota series in CVM's registry: a class (or legacy fund), or a subclass."""

    cnpj: str
    subclass: str | None
    name: str
    fund_name: str | None
    fund_type: str | None
    classification: str | None
    anbima_classification: str | None
    long_term: str | None
    condominium: str | None
    exclusive: bool | None
    target_public: str | None
    pension: bool
    status: str | None
    started_on: date | None
    cancelled_on: date | None
    source: str

    @property
    def key(self) -> str:
        return fund_key(self.cnpj, self.subclass)

    @property
    def short_name(self) -> str:
        """A subclass reads after its class: "Aurora Valor FIF · Subclasse A";
        a FIP's class of quotas too: "Serra Azul Infra FIP · Classe de cotas 2"."""
        if self.subclass and self.fund_type == FIP_TYPE:
            label = "única" if self.subclass == "UNICA" else self.subclass
            return f"{display_name(self.fund_name or self.name)} · Classe de cotas {label}"
        if self.subclass and self.fund_name:
            return subclass_name(self.name, self.fund_name)
        return display_name(self.name)

    @property
    def come_cotas(self) -> bool:
        """Open-ended funds pay come-cotas in May and November (equity funds
        never: their table decides). Closed ones only on redemption."""
        return (self.condominium or "").lower() != "fechado"

    @property
    def tax_regime(self) -> str:
        """The fund's income tax table: equity or long term, the only two
        Cotinga handles (short term counts as long term). CVM's class
        (``Classificacao``) or ANBIMA's decides; without either, the name
        ("FIA", "... EM AÇÕES"). ``Tributacao_Longo_Prazo`` does not help:
        it is "N/A" for most classes in nov/2026."""
        classification = normalize(self.classification or "")
        anbima = normalize(self.anbima_classification or "")
        if classification.startswith("acoes") or anbima.startswith("acoes"):
            return "equity"
        if classification or anbima:
            return "long_term"
        names = normalize(" ".join(filter(None, (self.name, self.fund_name))))
        return "equity" if _EQUITY_NAME.search(names) else "long_term"

    def as_metadata(self) -> dict:
        return {
            "cnpj": self.cnpj,
            "subclass": self.subclass,
            "name": self.name,
            "fund_name": self.fund_name,
            "fund_type": self.fund_type,
            "classification": self.classification,
            "anbima_classification": self.anbima_classification,
            "long_term": self.long_term,
            "condominium": self.condominium,
            "exclusive": self.exclusive,
            "target_public": self.target_public,
            "pension": self.pension,
            "status": self.status,
            "started_on": self.started_on.isoformat() if self.started_on else None,
            "cancelled_on": self.cancelled_on.isoformat() if self.cancelled_on else None,
            "source": self.source,
        }

    @classmethod
    def from_metadata(cls, data: dict) -> FundEntry:
        def day(value):
            return date.fromisoformat(value) if value else None

        return cls(
            cnpj=data["cnpj"],
            subclass=data.get("subclass"),
            name=data.get("name") or data["cnpj"],
            fund_name=data.get("fund_name"),
            fund_type=data.get("fund_type"),
            classification=data.get("classification"),
            anbima_classification=data.get("anbima_classification"),
            long_term=data.get("long_term"),
            condominium=data.get("condominium"),
            exclusive=data.get("exclusive"),
            target_public=data.get("target_public"),
            pension=bool(data.get("pension")),
            status=data.get("status"),
            started_on=day(data.get("started_on")),
            cancelled_on=day(data.get("cancelled_on")),
            source=data.get("source") or "cvm",
        )


def _day(value: str | None) -> date | None:
    try:
        parsed = date.fromisoformat((value or "").strip())
    except ValueError:
        return None
    # CVM's files carry impossible dates ("2925-11-06").
    return parsed if date(1900, 1, 1) <= parsed <= date(2100, 12, 31) else None


def _text(value: str | None) -> str | None:
    cleaned = " ".join((value or "").split())
    return cleaned or None


# "Fundo de investimento em ações" spelled out or abbreviated.
_EQUITY_NAME = re.compile(r"\b(?:acoes|fia)\b")
_PENSION_NAME = re.compile(r"\b(?:prev|previd\w*|fie|fiec|vgbl|pgbl)\b|especialmente constituid")


def _previdencia(anbima: str | None, name: str | None = None) -> bool:
    """ANBIMA's classification, or a name that says so: some FIEs (funds
    built for PGBL and VGBL plans) come without the classification."""
    return normalize(anbima or "").startswith("previdencia") or bool(_PENSION_NAME.search(normalize(name or "")))


def _legacy_status(value: str | None) -> str | None:
    """The legacy file writes situations in capitals ("CANCELADA")."""
    text = normalize(value or "")
    return {
        "cancelada": "Cancelado",
        "em funcionamento normal": ACTIVE,
        "liquidacao": "Em Liquidação",
        "fase pre-operacional": "Fase Pré-Operacional",
        "incorporacao": "Incorporação",
        "em analise": "Em Análise",
        "em situacao especial": "Em Situação Especial",
    }.get(text, _text(value))


def _csv_rows(stream) -> list[dict[str, str]]:
    reader = csv.DictReader(io.TextIOWrapper(stream, encoding="latin-1", newline=""), delimiter=";")
    return [{(key or "").strip(): (value or "").strip() for key, value in row.items()} for row in reader]


def build_registry(registry_zip: Path | None, legacy_csv: Path | None) -> list[FundEntry]:
    """Every quota series CVM registers, from the two files of the dataset."""
    entries: dict[tuple[str, str], FundEntry] = {}
    funds: dict[str, dict[str, str]] = {}
    if registry_zip is not None:
        with zipfile.ZipFile(registry_zip) as archive:
            names = {Path(name).name.lower(): name for name in archive.namelist()}
            missing = {"registro_fundo.csv", "registro_classe.csv", "registro_subclasse.csv"} - set(names)
            if missing:
                raise FundDataUnavailable("Cadastro de fundos da CVM em formato inesperado.")
            with archive.open(names["registro_fundo.csv"]) as stream:
                funds = {row["ID_Registro_Fundo"]: row for row in _csv_rows(stream)}
            with archive.open(names["registro_classe.csv"]) as stream:
                classes = _csv_rows(stream)
            with archive.open(names["registro_subclasse.csv"]) as stream:
                subclasses = _csv_rows(stream)
        by_class_id: dict[str, FundEntry] = {}
        # A CNPJ registered twice (re-registration): the one running, then the latest.
        for row in sorted(classes, key=lambda r: (r.get("Situacao") != "Cancelado", r.get("Data_Registro") or "")):
            if not (row.get("Tipo_Classe") or "").startswith("Classes de Cotas de Fundos FIF"):
                continue
            cnpj = digits(row.get("CNPJ_Classe", ""))
            if len(cnpj) != 14:
                continue
            fund = funds.get(row.get("ID_Registro_Fundo", ""), {})
            fund_name = _text(fund.get("Denominacao_Social"))
            name = _text(row.get("Denominacao_Social")) or fund_name or format_cnpj(cnpj)
            anbima = _text(row.get("Classificacao_Anbima"))
            entry = FundEntry(
                cnpj=cnpj,
                subclass=None,
                name=name,
                fund_name=fund_name if fund_name != name else None,
                fund_type=_text(fund.get("Tipo_Fundo")) or "FIF",
                classification=_text(row.get("Classificacao")),
                anbima_classification=anbima,
                long_term=_text(row.get("Tributacao_Longo_Prazo")),
                condominium=_text(row.get("Forma_Condominio")),
                exclusive=row.get("Exclusivo") == "S" if row.get("Exclusivo") else None,
                target_public=_text(row.get("Publico_Alvo")),
                pension=_previdencia(anbima, name) or _previdencia(None, fund_name),
                status=_text(row.get("Situacao")),
                started_on=_day(row.get("Data_Inicio")),
                cancelled_on=_day(fund.get("Data_Cancelamento")),
                source="rcvm175",
            )
            entries[(cnpj, "")] = entry
            by_class_id[row.get("ID_Registro_Classe", "")] = entry
        for row in subclasses:
            parent = by_class_id.get(row.get("ID_Registro_Classe", ""))
            code = (row.get("ID_Subclasse") or "").upper()
            if parent is None or not re.fullmatch(r"[A-Z0-9]{1,15}", code):
                continue
            entries[(parent.cnpj, code)] = replace(
                parent,
                subclass=code,
                name=_text(row.get("Denominacao_Social")) or parent.name,
                fund_name=parent.name,
                condominium=_text(row.get("Forma_Condominio")) or parent.condominium,
                exclusive=row.get("Exclusivo") == "S" if row.get("Exclusivo") else parent.exclusive,
                target_public=_text(row.get("Publico_Alvo")) or parent.target_public,
                pension=(
                    parent.pension
                    or row.get("Previdenciario") == "S"
                    or row.get("Exclusivo_Previdencia_Complementar") == "S"
                    or _previdencia(None, row.get("Denominacao_Social"))
                ),
                status=_text(row.get("Situacao")) or parent.status,
                started_on=_day(row.get("Data_Inicio")),
            )
    if legacy_csv is not None:
        with open(legacy_csv, "rb") as stream:
            legacy = _csv_rows(stream)
        # A CNPJ registered again under another type keeps its latest row.
        for row in sorted(legacy, key=lambda r: r.get("DT_REG") or ""):
            cnpj = digits(row.get("CNPJ_FUNDO", ""))
            kind = _text(row.get("TP_FUNDO"))
            if (
                len(cnpj) != 14
                or kind in NOT_REPORTED
                or (cnpj, "") in entries
                and entries[(cnpj, "")].source == "rcvm175"
            ):
                continue
            cancelled = _day(row.get("DT_CANCEL"))
            if cancelled is not None and cancelled.year < FIRST_YEAR:
                continue
            anbima = _text(row.get("CLASSE_ANBIMA"))
            entries[(cnpj, "")] = FundEntry(
                cnpj=cnpj,
                subclass=None,
                name=_text(row.get("DENOM_SOCIAL")) or format_cnpj(cnpj),
                fund_name=None,
                fund_type=kind,
                classification=_text(row.get("CLASSE")),
                anbima_classification=anbima,
                long_term=_text(row.get("TRIB_LPRAZO")),
                condominium=_text(row.get("CONDOM")),
                exclusive=row.get("FUNDO_EXCLUSIVO") == "S" if row.get("FUNDO_EXCLUSIVO") else None,
                target_public=_text(row.get("PUBLICO_ALVO")),
                pension=_previdencia(anbima, row.get("DENOM_SOCIAL")),
                status=_legacy_status(row.get("SIT")),
                started_on=_day(row.get("DT_INI_ATIV")) or _day(row.get("DT_CONST")),
                cancelled_on=cancelled,
                source="icvm555",
            )
    # Cancelled after the adaptation: no class row, only the fund's. It has no
    # classification: the name says the tax table and whether it is pension.
    for row in sorted(funds.values(), key=lambda r: r.get("Data_Registro") or ""):
        cnpj = digits(row.get("CNPJ_Fundo", ""))
        kind = _text(row.get("Tipo_Fundo"))
        cancelled = _day(row.get("Data_Cancelamento"))
        known = entries.get((cnpj, ""))
        if (
            len(cnpj) != 14
            or kind in NOT_REPORTED
            or cancelled is None
            or cancelled.year < FIRST_YEAR
            or (known is not None and known.source != "rcvm175_fund")
        ):
            continue
        name = _text(row.get("Denominacao_Social"))
        entries[(cnpj, "")] = FundEntry(
            cnpj=cnpj,
            subclass=None,
            name=name or format_cnpj(cnpj),
            fund_name=None,
            fund_type=kind,
            classification=None,
            anbima_classification=None,
            long_term=None,
            condominium=None,
            exclusive=None,
            target_public=None,
            pension=_previdencia(None, name),
            status=_text(row.get("Situacao")),
            started_on=_day(row.get("Data_Constituicao")),
            cancelled_on=cancelled,
            source="rcvm175_fund",
        )
    return sorted(entries.values(), key=lambda entry: (entry.cnpj, entry.subclass or ""))


@dataclass(frozen=True, slots=True)
class RedemptionTerms:
    """How long a redemption takes, both counted from the request: the quota
    is fixed after ``conversion_days`` (D+30) and the money is paid after
    ``payment_days`` (D+32), in business or calendar days."""

    conversion_days: int
    payment_days: int
    business_days: bool
    # The statement the terms came from; None when the investor typed them.
    reported_on: date | None = None

    def as_metadata(self) -> dict:
        return {
            "conversion_days": self.conversion_days,
            "payment_days": self.payment_days,
            "business_days": self.business_days,
            "reported_on": self.reported_on.isoformat() if self.reported_on else None,
        }

    @classmethod
    def from_metadata(cls, data: dict | None) -> RedemptionTerms | None:
        if not data:
            return None
        return cls(
            conversion_days=int(data["conversion_days"]),
            payment_days=int(data["payment_days"]),
            business_days=bool(data["business_days"]),
            reported_on=_day(data.get("reported_on")),
        )


def _days(value: str | None) -> int | None:
    text = (value or "").strip()
    if not text.isdigit():
        return None
    number = int(text)
    return number if number <= MAX_TERM_DAYS else None


def statement_terms(rows) -> dict[str, RedemptionTerms]:
    """Each fund's redemption terms from its latest annual statement.

    ``QT_DIA_CONVERSAO_COTA`` is the conversion after the request and
    ``QT_DIA_PAGTO_RESGATE`` the payment after the request; when the latter
    comes below the former (about one statement in ten, nov/2026), the
    payment after the conversion (``QT_DIA_PAGTO_COTA``) is added to it."""
    terms: dict[str, RedemptionTerms] = {}
    for row in rows:
        cnpj = digits(row.get("CNPJ_FUNDO_CLASSE") or row.get("CNPJ_FUNDO") or "")
        conversion = _days(row.get("QT_DIA_CONVERSAO_COTA"))
        payment = _days(row.get("QT_DIA_PAGTO_RESGATE"))
        after = _days(row.get("QT_DIA_PAGTO_COTA"))
        if len(cnpj) != 14 or conversion is None or (payment is None and after is None):
            continue
        if payment is None or payment < conversion:
            payment = conversion + (after or 0)
        reported = _day(row.get("DT_COMPTC"))
        current = terms.get(cnpj)
        if current is not None and (reported is None or (current.reported_on or date.min) > reported):
            continue
        terms[cnpj] = RedemptionTerms(
            conversion_days=conversion,
            payment_days=payment,
            business_days=not normalize(row.get("TP_DIA_PAGTO_RESGATE") or "").endswith("corridos"),
            reported_on=reported,
        )
    return terms


def registry_table(entries: list[FundEntry], metadata: dict[str, str]) -> pa.Table:
    columns: dict[str, list] = {name: [] for name in REGISTRY_FIELDS}
    for entry in entries:
        for name in REGISTRY_FIELDS:
            if name == "search":
                value = normalize(" ".join(filter(None, (entry.name, entry.fund_name, entry.cnpj, entry.subclass))))
            elif name == "subclass":
                value = entry.subclass or ""
            else:
                value = getattr(entry, name)
            columns[name].append(value)
    return pa.table(columns, schema=REGISTRY_SCHEMA).replace_schema_metadata(metadata)


def read_daily_report(path: Path) -> pa.Table:
    """(CNPJ, subclass, day, quota) of every row, both layouts, sorted, once."""
    tables = []
    with zipfile.ZipFile(path) as archive:
        for name in archive.namelist():
            if not name.lower().endswith(".csv"):
                continue
            with archive.open(name) as stream:
                header = stream.readline().decode("latin-1").strip().split(";")
            columns = [item.strip().upper() for item in header]
            cnpj_column = "CNPJ_FUNDO_CLASSE" if "CNPJ_FUNDO_CLASSE" in columns else "CNPJ_FUNDO"
            if cnpj_column not in columns or "DT_COMPTC" not in columns or "VL_QUOTA" not in columns:
                raise FundDataUnavailable("Informe diário da CVM em formato inesperado.")
            wanted = [cnpj_column, "DT_COMPTC", "VL_QUOTA"] + (["ID_SUBCLASSE"] if "ID_SUBCLASSE" in columns else [])
            with archive.open(name) as stream:
                table = pacsv.read_csv(
                    stream,
                    read_options=pacsv.ReadOptions(
                        encoding="latin-1", column_names=columns, skip_rows=1, block_size=1 << 24
                    ),
                    parse_options=pacsv.ParseOptions(delimiter=";", invalid_row_handler=lambda _: "skip"),
                    convert_options=pacsv.ConvertOptions(
                        include_columns=wanted, column_types={column: pa.string() for column in wanted}
                    ),
                )
            cnpj = pc.replace_substring_regex(table[cnpj_column], pattern=r"\D", replacement="")
            quota = pc.utf8_trim_whitespace(table["VL_QUOTA"])
            quota = pc.replace_substring_regex(quota, pattern=r"(\.\d*?)0+$", replacement=r"\1")
            quota = pc.replace_substring_regex(quota, pattern=r"\.$", replacement="")
            day = pc.strptime(
                pc.utf8_trim_whitespace(table["DT_COMPTC"]), format="%Y-%m-%d", unit="s", error_is_null=True
            )
            subclass = (
                pc.utf8_upper(pc.utf8_trim_whitespace(table["ID_SUBCLASSE"]))
                if "ID_SUBCLASSE" in wanted
                else pa.nulls(table.num_rows, pa.string())
            )
            subclass = pc.if_else(pc.equal(subclass, ""), pa.scalar(None, pa.string()), subclass)
            # A quota of zero (or not a number) values nothing.
            valid = pc.and_(
                pc.and_(pc.equal(pc.utf8_length(cnpj), 14), pc.is_valid(day)),
                pc.match_substring_regex(quota, r"^\d+(\.\d+)?$"),
            )
            valid = pc.and_(valid, pc.invert(pc.match_substring_regex(quota, r"^0+(\.0+)?$")))
            valid = pc.fill_null(valid, False)
            tables.append(
                pa.table(
                    {
                        "cnpj": pc.cast(pc.filter(cnpj, valid), pa.int64()),
                        "subclass": pc.filter(subclass, valid),
                        "date": pc.cast(pc.filter(day, valid), pa.date32()),
                        "quota": pc.filter(quota, valid),
                    },
                    schema=QUOTE_SCHEMA,
                )
            )
    if not tables:
        raise FundDataUnavailable("Informe diário da CVM sem arquivo de dados.")
    table = pa.concat_tables(tables).sort_by([("cnpj", "ascending"), ("subclass", "ascending"), ("date", "ascending")])
    if table.num_rows < 2:
        return table
    # CVM repeats some lines word for word: one per series and day.
    previous = table.slice(0, table.num_rows - 1)
    current = table.slice(1)
    same = pc.and_(
        pc.and_(pc.equal(current["cnpj"], previous["cnpj"]), pc.equal(current["date"], previous["date"])),
        pc.equal(pc.fill_null(current["subclass"], ""), pc.fill_null(previous["subclass"], "")),
    )
    keep = pa.concat_arrays([pa.array([True]), pc.invert(pc.fill_null(same, False)).combine_chunks()])
    return table.filter(keep)


def periods(start: date, end: date) -> list[str]:
    """The source files covering two dates: "AAAA" before 2021, "AAAAMM" after."""
    result = []
    for year in range(max(start.year, FIRST_YEAR), end.year + 1):
        if year < FIRST_MONTHLY_YEAR:
            result.append(str(year))
            continue
        first = start.month if year == start.year else 1
        last = end.month if year == end.year else 12
        result += [f"{year}{month:02d}" for month in range(first, last + 1)]
    return result


def months_ago(period: str, today: date) -> int:
    year, month = int(period[:4]), int(period[4:6]) if len(period) == 6 else 12
    return today.year * 12 + today.month - (year * 12 + month)


def closed_period(period: str, today: date) -> bool:
    """A file CVM no longer rebuilds: a year before 2021, or a month more
    than twelve months back."""
    return len(period) == 4 or months_ago(period, today) > OPEN_MONTHS


def _file_metadata(path: Path) -> dict[str, str]:
    try:
        raw = pq.read_schema(path).metadata or {}
    except (OSError, pa.ArrowInvalid):
        return {}
    return {key.decode(): value.decode() for key, value in raw.items()}


class FundData:
    """Cache of CVM's fund registry and daily quotas under ``directory``."""

    def __init__(
        self,
        directory: Path,
        *,
        client: httpx.Client | None = None,
        now: Callable[[], datetime] | None = None,
        fip=None,
    ) -> None:
        self.directory = Path(directory)
        self.client = client
        self.now = now or (lambda: datetime.now(SAO_PAULO))
        # The FIPs' reports (``cvm_fip.FipData``): searched, and read for
        # their quotas, next to the funds of the daily report.
        self.fip = fip
        self._locks: dict[str, threading.Lock] = {}
        self._guard = threading.Lock()
        self._registry: tuple[float, pa.Table, dict[tuple[str, str], int]] | None = None
        self._terms: tuple[float, dict[str, RedemptionTerms]] | None = None
        # Periods CVM has no file for (a month not started): nothing to wait
        # for; the daily round asks once more (``ensure_recent``).
        self._absent: set[str] = set()
        # The first quota of each subclass found so far: it does not move.
        self._first_quotes: dict[tuple[int, str], date] = {}

    # Files and locks ---------------------------------------------------------
    @property
    def registry_path(self) -> Path:
        return self.directory / "registry.parquet"

    def quotes_path(self, period: str) -> Path:
        return self.directory / f"inf_diario_fi_{period}.parquet"

    def _lock(self, name: str) -> threading.Lock:
        with self._guard:
            return self._locks.setdefault(name, threading.Lock())

    @contextmanager
    def _file_lock(self, name: str):
        """One builder per file across processes, as the B3 history does."""
        self.directory.mkdir(parents=True, exist_ok=True)
        with open(self.directory / f"{name}.lock", "a+b") as handle:
            waited = 0.0
            while not _try_lock(handle):
                if waited > 900:
                    raise FundDataUnavailable("Outro processo está atualizando os dados de fundos da CVM.")
                threading.Event().wait(0.5)
                waited += 0.5
            try:
                yield
            finally:
                _unlock(handle)

    def _download(self, url: str, suffix: str, etag: str | None = None) -> tuple[Path | None, str | None]:
        """The file at ``url`` in a temporary path; None when unchanged (304)."""
        self.directory.mkdir(parents=True, exist_ok=True)
        client = self.client or httpx.Client(
            timeout=httpx.Timeout(30, read=300), headers={"User-Agent": "Cotinga/0.1"}, follow_redirects=True
        )
        handle, temporary = tempfile.mkstemp(dir=self.directory, prefix="download_", suffix=suffix)
        os.close(handle)
        try:
            with client.stream("GET", url, headers={"If-None-Match": etag} if etag else None) as response:
                if response.status_code == 304:
                    Path(temporary).unlink(missing_ok=True)
                    return None, etag
                response.raise_for_status()
                with open(temporary, "wb") as output:
                    for chunk in response.iter_bytes():
                        output.write(chunk)
                return Path(temporary), response.headers.get("etag")
        except BaseException:
            Path(temporary).unlink(missing_ok=True)
            raise
        finally:
            if self.client is None:
                client.close()

    @staticmethod
    def _write(table: pa.Table, path: Path) -> None:
        output = path.with_suffix(".tmp")
        pq.write_table(
            table,
            output,
            compression="zstd",
            compression_level=19,
            use_dictionary=["subclass"],
            column_encoding={"cnpj": "DELTA_BINARY_PACKED", "date": "DELTA_BINARY_PACKED"}
            if "date" in table.column_names
            else None,
            row_group_size=100_000,
        )
        os.replace(output, path)

    # Registry ----------------------------------------------------------------
    def registry_built_at(self) -> datetime | None:
        value = _file_metadata(self.registry_path).get("built_at")
        return datetime.fromisoformat(value) if value else None

    def ensure_registry(self, refresh: bool = True) -> bool:
        """Download the registry when missing or older than a day's half.
        False when there is no copy and CVM cannot be reached."""
        built = self.registry_built_at()
        if built is not None and (not refresh or self.now() - built < REGISTRY_MAX_AGE):
            return True
        with self._lock("registry"), self._file_lock("registry"):
            built = self.registry_built_at()
            if built is not None and self.now() - built < REGISTRY_MAX_AGE:
                return True
            try:
                self._build_registry()
            except (httpx.HTTPError, zipfile.BadZipFile, OSError, csv.Error, FundDataUnavailable) as error:
                if self.registry_path.exists():
                    logger.warning("Cadastro de fundos da CVM não atualizado: %s", error)
                    return True
                logger.warning("Cadastro de fundos da CVM indisponível: %s", error)
                return False
        return True

    def _build_registry(self) -> None:
        registry, _ = self._download(REGISTRY_URL, ".zip")
        try:
            legacy, _ = self._download(LEGACY_REGISTRY_URL, ".csv")
        except httpx.HTTPError as error:
            # The legacy file only adds funds closed before RCVM 175.
            logger.warning("Cadastro ICVM 555 da CVM indisponível: %s", error)
            legacy = None
        try:
            with cpu_lane("leitura do cadastro de fundos da CVM"):
                entries = build_registry(registry, legacy)
        finally:
            for path in (registry, legacy):
                if path is not None:
                    path.unlink(missing_ok=True)
        self.store_registry(entries)
        logger.info("Cadastro de fundos da CVM: %s séries", len(entries))

    def store_registry(self, entries: list[FundEntry]) -> None:
        self.directory.mkdir(parents=True, exist_ok=True)
        table = registry_table(entries, {"format": FORMAT_VERSION, "built_at": self.now().isoformat()})
        output = self.registry_path.with_suffix(".tmp")
        pq.write_table(table, output, compression="zstd")
        os.replace(output, self.registry_path)
        with self._guard:
            self._registry = None

    def _registry_table(self) -> tuple[pa.Table, dict[tuple[str, str], int]] | None:
        path = self.registry_path
        try:
            stamp = path.stat().st_mtime
        except OSError:
            return None
        with self._guard:
            if self._registry and self._registry[0] == stamp:
                return self._registry[1], self._registry[2]
        table = pq.read_table(path)
        keys = zip(table["cnpj"].to_pylist(), table["subclass"].to_pylist(), strict=True)
        index = {(cnpj, subclass): row for row, (cnpj, subclass) in enumerate(keys)}
        with self._guard:
            self._registry = (stamp, table, index)
        return table, index

    @staticmethod
    def _entry(row: dict) -> FundEntry:
        return FundEntry(
            **{name: row[name] for name in REGISTRY_FIELDS if name != "search"} | {"subclass": row["subclass"] or None}
        )

    def _daily_entry(self, cnpj: str, subclass: str | None) -> FundEntry | None:
        loaded = self._registry_table()
        if loaded is None:
            return None
        table, index = loaded
        row = index.get((digits(cnpj).zfill(14), subclass or ""))
        return None if row is None else self._entry(table.slice(row, 1).to_pylist()[0])

    def entry(self, cnpj: str, subclass: str | None = None) -> FundEntry | None:
        """The series in the registry, or among the FIPs' reports."""
        found = self._daily_entry(cnpj, subclass)
        if found is None and self.fip is not None:
            found = self.fip.entry(cnpj, subclass)
        return found

    def is_fip(self, cnpj: str, subclass: str | None = None) -> bool:
        """A series whose quotas come from the FIPs' reports, not the daily one."""
        return (
            self.fip is not None
            and self._daily_entry(cnpj, subclass) is None
            and self.fip.entry(cnpj, subclass) is not None
        )

    def ensure_fip(self) -> bool:
        """The FIPs' reports of the recent years (``cvm_fip``)."""
        return self.fip.ensure() if self.fip is not None else False

    def search(self, query: str, *, pension: bool | None = None, limit: int = 20) -> list[FundEntry]:
        """Funds whose name or CNPJ has every word of the query; running ones
        first. FIPs too, never in a pension search."""
        loaded = self._registry_table()
        tables = [loaded[0]] if loaded is not None else []
        if self.fip is not None and pension is not True:
            fip = self.fip.search_table()
            if fip is not None:
                tables.append(fip)
        words = normalize(query).replace(".", " ").replace("/", " ").split()
        number = digits(query)
        if not words or not tables:
            return []
        rows = []
        for table in tables:
            mask = None
            if len(number) >= 8 and len(number) == len("".join(words).replace("-", "")):
                # A CNPJ, whole or its first digits.
                mask = pc.starts_with(table["cnpj"], number[:14])
            else:
                for word in words:
                    found = pc.match_substring(table["search"], word)
                    mask = found if mask is None else pc.and_(mask, found)
            if pension is not None:
                mask = pc.and_(mask, pc.equal(table["pension"], pension))
            rows += table.filter(mask).to_pylist()
        # Running first; a class before the subclasses, which repeat its name.
        rows.sort(
            key=lambda row: (
                row["status"] != ACTIVE,
                row["cancelled_on"] is not None,
                bool(row["subclass"]),
                len(row["name"]),
                row["name"],
            )
        )
        return [self._entry(row) for row in rows[:limit]]

    # Redemption terms --------------------------------------------------------
    @property
    def terms_path(self) -> Path:
        return self.directory / "redemption_terms.parquet"

    def terms_built_at(self) -> datetime | None:
        value = _file_metadata(self.terms_path).get("built_at")
        return datetime.fromisoformat(value) if value else None

    def ensure_redemption_terms(self, refresh: bool = True) -> bool:
        """The annual statements' terms, downloaded when missing or a week
        old. False when there is no copy and CVM cannot be reached."""
        built = self.terms_built_at()
        if built is not None and (not refresh or self.now() - built < TERMS_MAX_AGE):
            return True
        with self._lock("terms"), self._file_lock("terms"):
            built = self.terms_built_at()
            if built is not None and self.now() - built < TERMS_MAX_AGE:
                return True
            try:
                self._build_terms()
            except (httpx.HTTPError, OSError, csv.Error, FundDataUnavailable) as error:
                logger.warning("Prazos de resgate da CVM não atualizados: %s", error)
                return self.terms_path.exists()
        return True

    def _build_terms(self) -> None:
        year = self.now().year
        rows = []
        for statement_year in range(year - STATEMENT_YEARS + 1, year + 1):
            try:
                path, _ = self._download(STATEMENT_URL.format(year=statement_year), ".csv")
            except httpx.HTTPStatusError as error:
                # January: this year's file may not exist yet.
                if error.response.status_code == 404:
                    continue
                raise
            try:
                with open(path, "rb") as stream, cpu_lane(f"leitura dos extratos de fundos de {statement_year}"):
                    rows += _csv_rows(stream)
            finally:
                path.unlink(missing_ok=True)
        if not rows:
            raise FundDataUnavailable("Extratos de fundos da CVM sem dados.")
        self.store_redemption_terms(statement_terms(rows))

    def store_redemption_terms(self, terms: dict[str, RedemptionTerms]) -> None:
        self.directory.mkdir(parents=True, exist_ok=True)
        items = sorted(terms.items())
        table = pa.table(
            {
                "cnpj": [cnpj for cnpj, _ in items],
                "conversion_days": [item.conversion_days for _, item in items],
                "payment_days": [item.payment_days for _, item in items],
                "business_days": [item.business_days for _, item in items],
                "reported_on": [item.reported_on for _, item in items],
            },
            schema=TERMS_SCHEMA,
        ).replace_schema_metadata({"format": FORMAT_VERSION, "built_at": self.now().isoformat()})
        output = self.terms_path.with_suffix(".tmp")
        pq.write_table(table, output, compression="zstd")
        os.replace(output, self.terms_path)
        with self._guard:
            self._terms = None
        logger.info("Prazos de resgate da CVM: %s fundos", len(items))

    def redemption_terms(self, cnpj: str) -> RedemptionTerms | None:
        """The class's terms (a subclass shares its class's statement)."""
        try:
            stamp = self.terms_path.stat().st_mtime
        except OSError:
            return None
        with self._guard:
            loaded = self._terms[1] if self._terms and self._terms[0] == stamp else None
        if loaded is None:
            loaded = {
                row["cnpj"]: RedemptionTerms(
                    conversion_days=row["conversion_days"],
                    payment_days=row["payment_days"],
                    business_days=row["business_days"],
                    reported_on=row["reported_on"],
                )
                for row in pq.read_table(self.terms_path).to_pylist()
            }
            with self._guard:
                self._terms = (stamp, loaded)
        return loaded.get(digits(cnpj).zfill(14))

    # Quotes ------------------------------------------------------------------
    def cached(self, period: str) -> bool:
        return self.quotes_path(period).exists()

    def _fresh(self, period: str, wanted: date | None = None) -> bool:
        metadata = _file_metadata(self.quotes_path(period))
        if metadata.get("format") != FORMAT_VERSION or not metadata.get("built_at"):
            return False
        now = self.now()
        if wanted is not None and f"{wanted:%Y%m}" == period and (self.through(period) or date.min) < wanted:
            # The round's day is not in yet: CVM is asked again within the hour.
            return now - datetime.fromisoformat(metadata["built_at"]) < MISSING_DAY_RETRY
        if closed_period(period, now.date()):
            built = datetime.fromisoformat(metadata["built_at"])
            # A copy made while CVM still rebuilt the month is checked once more.
            return closed_period(period, built.date()) or metadata.get("seed") == "1"
        age = now - datetime.fromisoformat(metadata["built_at"])
        return age < (RECENT_MAX_AGE if months_ago(period, now.date()) <= 1 else OPEN_MAX_AGE)

    def _incomplete(self, period: str) -> bool:
        """A month that may lack days: not cached, or copied before it
        ended. Once copied after its end, what CVM changes in it is a
        correction, revised after the new prices (``revise_open_months``)."""
        if len(period) != 6:
            return not self.cached(period)
        built = _file_metadata(self.quotes_path(period)).get("built_at") if self.cached(period) else None
        if not built:
            return True
        year, month = int(period[:4]), int(period[4:])
        last_day = date(year, month, calendar.monthrange(year, month)[1])
        return datetime.fromisoformat(built).date() <= last_day

    def _ready(self, period: str, revise: bool, wanted: date | None = None) -> bool:
        """The cached copy serves: fresh, or (``revise`` off) an older month
        CVM may still correct, revised later by ``revise_open_months``."""
        return self.cached(period) and (self._fresh(period, wanted) or (not revise and not self._incomplete(period)))

    def ensure_period(
        self, period: str, *, download: bool = True, revise: bool = True, wanted: date | None = None
    ) -> bool:
        """Cache the file of a month (or year). False when there is none to
        read; a stale copy serves while CVM cannot be reached. Without
        ``revise``, an older month already cached is not downloaded again:
        the new quotas first, the corrections after."""
        if not download:
            return self.cached(period)
        if self._ready(period, revise, wanted):
            return True
        if period in self._absent and not self.cached(period):
            return False
        with self._lock(period), self._file_lock(f"quotes_{period}"):
            if self._ready(period, revise, wanted):
                return True
            try:
                self._build_period(period)
            except (httpx.HTTPError, zipfile.BadZipFile, OSError, pa.ArrowInvalid, FundDataUnavailable) as error:
                if self.cached(period):
                    logger.warning("Cotas de fundos de %s não atualizadas: %s", period, error)
                    return True
                if isinstance(error, httpx.HTTPStatusError) and error.response.status_code == 404:
                    self._absent.add(period)
                    return False
                raise FundDataUnavailable("Não foi possível obter as cotas de fundos da CVM.") from error
        return True

    def ensure_recent(self, wanted: date | None = None) -> None:
        """The months that may lack days, from the latest one cached to
        today (only the current one when nothing is), before any fund is
        synced: five days away, only this month; a month away, the last
        one too if its copy is from before it ended. The month of the
        ``wanted`` day too, while that day is not in it. A month CVM had no
        file for is asked once more on each call.

        At the turn of the month, while the new month's file has no quotas
        (CVM publishes it empty, or not at all, in its first days), the
        previous month is checked too: its last days still come in."""
        today = self.now().date()
        monthly = [period for period in self.cached_periods() if len(period) == 6]
        start = date(int(monthly[-1][:4]), int(monthly[-1][4:]), 1) if monthly else today.replace(day=1)
        wanted_period = f"{wanted:%Y%m}" if wanted is not None else None
        recent = periods(start, today)
        if wanted_period is not None and wanted_period not in recent:
            recent.insert(0, wanted_period)
        for period in recent:
            self._absent.discard(period)
            if self._incomplete(period) or period == wanted_period:
                self.ensure_period(period, wanted=wanted)
        previous = f"{today.replace(day=1) - timedelta(days=1):%Y%m}"
        if not self.has_quotes(f"{today:%Y%m}") and previous != wanted_period and self.cached(previous):
            self._recheck(previous)

    def has_quotes(self, period: str) -> bool:
        """CVM's file of the period is in with quotas (a new month's file
        starts empty)."""
        try:
            return pq.read_metadata(self.quotes_path(period)).num_rows > 0
        except (OSError, pa.ArrowInvalid):
            return False

    def _recheck(self, period: str) -> bool:
        """The cached month asked again (unchanged files cost a 304);
        True when its quotas changed."""
        with self._lock(period), self._file_lock(f"quotes_{period}"):
            try:
                return self._build_period(period)
            except (httpx.HTTPError, zipfile.BadZipFile, OSError, pa.ArrowInvalid, FundDataUnavailable) as error:
                logger.warning("Cotas de fundos de %s não atualizadas: %s", period, error)
                return False

    def revise_open_months(self) -> list[str]:
        """The older months CVM still rebuilds, downloaded again once stale
        (after the round's new prices): the ones whose quotas changed."""
        today = self.now().date()
        changed = []
        for period in self.cached_periods():
            if len(period) != 6 or closed_period(period, today) or self._incomplete(period) or self._fresh(period):
                continue
            with self._lock(period), self._file_lock(f"quotes_{period}"):
                if self._fresh(period):
                    continue
                try:
                    if self._build_period(period):
                        changed.append(period)
                except (httpx.HTTPError, zipfile.BadZipFile, OSError, pa.ArrowInvalid, FundDataUnavailable) as error:
                    logger.warning("Cotas de fundos de %s não revisadas: %s", period, error)
        return changed

    def cached_periods(self) -> list[str]:
        return sorted(path.stem.rsplit("_", 1)[1] for path in self.directory.glob("inf_diario_fi_*.parquet"))

    def _build_period(self, period: str) -> bool:
        """Download and store a month (or year); True when its quotas differ
        from the copy it replaces (or there was none)."""
        url = (YEAR_URL if len(period) == 4 else MONTH_URL).format(period=period)
        cached = self.cached(period)
        etag = _file_metadata(self.quotes_path(period)).get("etag") if cached else None
        downloaded, new_etag = self._download(url, ".zip", etag)
        previous = pq.read_table(self.quotes_path(period)) if cached else None
        if downloaded is None:
            # Unchanged since the copy: only its age moves.
            table = previous
        else:
            try:
                with cpu_lane(f"leitura das cotas de fundos de {period}"):
                    table = read_daily_report(downloaded)
            finally:
                downloaded.unlink(missing_ok=True)
        changed = previous is None or not table.equals(previous)
        through = pc.max(table["date"]).as_py() if table.num_rows else None
        metadata = {
            "format": FORMAT_VERSION,
            "period": period,
            "built_at": self.now().isoformat(),
            "through": through.isoformat() if through else "",
            "etag": new_etag or "",
        }
        self._write(table.replace_schema_metadata(metadata), self.quotes_path(period))
        logger.info("Cotas de fundos de %s: %s linhas até %s", period, table.num_rows, through)
        return changed

    def through(self, period: str) -> date | None:
        value = _file_metadata(self.quotes_path(period)).get("through")
        return date.fromisoformat(value) if value else None

    def quotes(
        self,
        cnpj: str,
        subclass: str | None,
        start: date,
        end: date,
        *,
        download: bool = True,
        revise: bool = True,
        on_period: Callable[[str, int, int], None] | None = None,
    ) -> list[tuple[date, Decimal]]:
        """The series' quotas between two dates, oldest first. A FIP's are
        its reports' (``cvm_fip``), a few a year.

        A subclass carved out of a class that had none carries the class's
        quotas before its own first one: CVM stops the class's series the day
        the subclasses start theirs (they never report on the same day)."""
        if self.is_fip(cnpj, subclass):
            return self.fip.quotes(cnpj, subclass, start, end, download=download)
        number = int(digits(cnpj))
        wanted = periods(start, end)
        own: dict[date, Decimal] = {}
        parent: dict[date, Decimal] = {}
        for index, period in enumerate(wanted):
            if on_period is not None and not self._ready(period, revise):
                on_period(period, index, len(wanted))
            if not self.ensure_period(period, download=download, revise=revise):
                continue
            table = pq.read_table(
                self.quotes_path(period),
                columns=["subclass", "date", "quota"],
                filters=[("cnpj", "=", number), ("date", ">=", start), ("date", "<=", end)],
            )
            for row in table.to_pylist():
                if row["subclass"] == subclass or (not subclass and row["subclass"] is None):
                    own[row["date"]] = Decimal(row["quota"])
                elif subclass and row["subclass"] is None:
                    parent[row["date"]] = Decimal(row["quota"])
        if subclass and parent:
            first = min(own) if own else self._first_quote(number, subclass, end, download=download)
            own = {day: quota for day, quota in parent.items() if first is None or day < first} | own
        return sorted(own.items())

    def _first_quote(self, number: int, subclass: str, after: date, *, download: bool) -> date | None:
        """The subclass's first quota, searched from its start in the registry
        (or, without one, from the day after ``after``); None when CVM has
        none yet."""
        key = (number, subclass)
        if key in self._first_quotes:
            return self._first_quotes[key]
        entry = self.entry(str(number), subclass)
        registered = entry.started_on if entry is not None else None
        start = registered or after + timedelta(days=1)
        today = self.now().date()
        for period in periods(start, today) if start <= today else []:
            if not self.ensure_period(period, download=download):
                continue
            table = pq.read_table(
                self.quotes_path(period),
                columns=["subclass", "date"],
                filters=[("cnpj", "=", number), ("subclass", "=", subclass), ("date", ">=", start)],
            )
            if table.num_rows:
                first = pc.min(table["date"]).as_py()
                if registered is not None:
                    with self._guard:
                        self._first_quotes[key] = first
                return first
        return None

    def quote_on(
        self, cnpj: str, subclass: str | None, day: date, *, download: bool = True
    ) -> tuple[date, Decimal] | None:
        """The quota of a day, or the last one before it within a week; a
        FIP's, the last report's (it holds until the next one)."""
        if self.is_fip(cnpj, subclass):
            return self.fip.quote_on(cnpj, subclass, day, download=download)
        found = self.quotes(cnpj, subclass, day - timedelta(days=7), day, download=download)
        return found[-1] if found else None
