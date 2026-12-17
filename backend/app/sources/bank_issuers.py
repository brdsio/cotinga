"""Banking issuers and their economic groups, from Banco Central's IF.data.

IF.data's registry (``IfDataCadastro``, Olinda OData service ``IFDATA``) lists,
each quarter (``AnoMes`` 202603, 202606...), every institution the Central
Bank supervises: about 5,000 rows, 2 MB of JSON. Fields kept:

- ``CodInst``: the root of the CNPJ (8 digits), the issuer's key.
- ``NomeInstituicao``, ``SegmentoTb`` (Banco Múltiplo, Cooperativa de
  Crédito, Sociedade de Crédito Imobiliário...), ``Sr`` (prudential segment
  S1 to S5), ``Situacao`` (A active, I inactive, LE/LO in liquidation...).
- ``CodConglomeradoFinanceiro`` and ``CodConglomeradoPrudencial`` (C0080099)
  and ``CnpjInstituicaoLider``: the group. Itaú's financial conglomerate has
  15 institutions (Itaucard, Itaú Consignado, Luizacred, Redecard SCD...).

FGC guarantees up to R$ 250 mil per CPF and conglomerate: the group here is
the financial conglomerate, else the prudential one, else the institution
itself. A liquidated institution leaves its conglomerate (Banco Master in
jun/2026: ``LE`` and no conglomerate; in set/2025 Master S/A, Master Múltiplo
and Master de Investimento shared C0050201): each quarter is kept, and an
issuer's group on a day is the one of the last quarter before it.
Cooperatives (and the cooperative banks) are guaranteed by FGCoop.

The service answers 500 ("Erro desconhecido") for long stretches, for any
quarter: each request is retried, and a quarter missing stays for the next
refresh. A quarter is published about two months after it ends; it is
downloaded again weekly for half a year (late corrections), then kept.
"""

from __future__ import annotations

import logging
import os
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import httpx
import pyarrow as pa
import pyarrow.parquet as pq

from .cvm_funds import digits, normalize

logger = logging.getLogger(__name__)

SAO_PAULO = ZoneInfo("America/Sao_Paulo")
URL = "https://olinda.bcb.gov.br/olinda/servico/IFDATA/versao/v1/odata/IfDataCadastro(AnoMes=@AnoMes)"
FOLDER = "bcb_ifdata"
FORMAT_VERSION = "1"
# IF.data's first quarter.
FIRST_PERIOD = "200003"
ATTEMPTS = 3
OPEN_MAX_AGE = timedelta(days=7)
# A quarter rebuilt after this long is final.
CLOSED_AFTER = timedelta(days=183)
ABSENT_RETRY = timedelta(hours=12)

SCHEMA = pa.schema(
    [
        ("code", pa.string()),
        ("name", pa.string()),
        ("segment", pa.string()),
        ("tcb", pa.string()),
        ("sr", pa.string()),
        ("financial_conglomerate", pa.string()),
        ("prudential_conglomerate", pa.string()),
        ("leader", pa.string()),
        ("status", pa.string()),
        ("uf", pa.string()),
        ("city", pa.string()),
        ("started", pa.int32()),
    ]
)
FIELDS = {
    "code": "CodInst",
    "name": "NomeInstituicao",
    "segment": "SegmentoTb",
    "tcb": "Tcb",
    "sr": "Sr",
    "financial_conglomerate": "CodConglomeradoFinanceiro",
    "prudential_conglomerate": "CodConglomeradoPrudencial",
    "leader": "CnpjInstituicaoLider",
    "status": "Situacao",
    "uf": "Uf",
    "city": "Municipio",
    "started": "DataInicioAtividade",
}

# Segments that issue CDB, RDB, LC, LCI, LCA or LCD to investors.
ISSUING_SEGMENTS = {
    "Banco Múltiplo",
    "Banco Comercial",
    "Banco de Investimento",
    "Banco de Desenvolvimento",
    "Banco de Câmbio",
    "Banco Comercial Estrangeiro - Filial no país",
    "Banco do Brasil - Banco Múltiplo",
    "Caixa Econômica Federal",
    "Caixa Econômica Estadual",
    "BNDES",
    "Banco Múltiplo Cooperativo",
    "Cooperativa de Crédito",
    "Sociedade de Crédito, Financiamento e Investimento",
    "Sociedade de Crédito Imobiliário",
    "Sociedade de Crédito Imobiliário - Repassadora",
    "Companhia Hipotecária",
    "Associação de Poupança e Empréstimo",
    "Agência de Fomento",
}
COOPERATIVE_SEGMENTS = {"Cooperativa de Crédito", "Banco Múltiplo Cooperativo", "Confederação de Serviços"}
STATUS_NAMES = {
    "A": "Em funcionamento",
    "I": "Inativa",
    "F": "Em falência",
    "LE": "Em liquidação extrajudicial",
    "LO": "Em liquidação ordinária",
}


class IssuerDataUnavailable(RuntimeError):
    pass


@dataclass(frozen=True)
class Issuer:
    """An institution as a quarter of IF.data describes it."""

    code: str
    name: str
    segment: str | None
    sr: str | None
    status: str | None
    financial_conglomerate: str | None
    prudential_conglomerate: str | None
    leader: str | None
    period: str
    leader_name: str | None = None

    @property
    def group(self) -> str:
        """The FGC's unit: the conglomerate, or the institution alone."""
        return self.financial_conglomerate or self.prudential_conglomerate or self.code

    @property
    def guarantor(self) -> str:
        return "FGCoop" if self.segment in COOPERATIVE_SEGMENTS else "FGC"

    @property
    def group_name(self) -> str:
        return self.leader_name or self.name

    def as_metadata(self) -> dict:
        return {
            "code": self.code,
            "name": self.name,
            "segment": self.segment,
            "sr": self.sr,
            "status": self.status,
            "financial_conglomerate": self.financial_conglomerate,
            "prudential_conglomerate": self.prudential_conglomerate,
            "leader": self.leader,
            "period": self.period,
            "leader_name": self.leader_name,
        }

    @classmethod
    def from_metadata(cls, data: dict) -> Issuer:
        return cls(
            **{
                key: data.get(key)
                for key in (
                    "code",
                    "name",
                    "segment",
                    "sr",
                    "status",
                    "financial_conglomerate",
                    "prudential_conglomerate",
                    "leader",
                    "period",
                    "leader_name",
                )
            }
        )


def quarter_of(day: date) -> str:
    """The quarter whose registry describes ``day``: the last ended on or before it."""
    month = (day.month - 1) // 3 * 3
    if month == 0:
        return f"{day.year - 1}12"
    return f"{day.year}{month:02d}"


def quarters(first: str, last: str) -> list[str]:
    result, year, month = [], int(first[:4]), int(first[4:])
    while f"{year}{month:02d}" <= last:
        result.append(f"{year}{month:02d}")
        month += 3
        if month > 12:
            year, month = year + 1, 3
    return result


def quarter_end(period: str) -> date:
    year, month = int(period[:4]), int(period[4:])
    following = date(year + (month == 12), month % 12 + 1, 1)
    return following - timedelta(days=1)


def _text(value) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    return text or None


def parse_rows(rows: list[dict]) -> pa.Table:
    """IF.data's JSON rows reduced to the kept fields, sorted by code."""
    columns: dict[str, list] = {name: [] for name in FIELDS}
    for row in sorted(rows, key=lambda item: str(item.get("CodInst") or "")):
        code = digits(str(row.get("CodInst") or ""))
        if not code:
            continue  # A conglomerate's own row (C0080099), when IF.data has one.
        for name, source in FIELDS.items():
            value = row.get(source)
            if name == "code":
                value = code.zfill(8)
            elif name == "leader":
                value = digits(str(value)).zfill(8) if value else None
            elif name == "started":
                value = (
                    int(value)
                    if isinstance(value, (int, float)) or (isinstance(value, str) and value.isdigit())
                    else None
                )
            else:
                value = _text(value)
            columns[name].append(value)
    return pa.table(columns, schema=SCHEMA)


def _metadata(path: Path) -> dict[str, str]:
    try:
        raw = pq.read_schema(path).metadata or {}
    except (OSError, pa.ArrowInvalid):
        return {}
    return {key.decode(): value.decode() for key, value in raw.items()}


def closed(period: str, built_at: datetime) -> bool:
    return built_at.date() - quarter_end(period) > CLOSED_AFTER


class BankIssuers:
    """Cache of IF.data's quarterly registry under ``directory``, one Parquet
    file per quarter (``ifdata_cadastro_AAAAMM.parquet``)."""

    def __init__(
        self,
        directory: Path,
        *,
        client: httpx.Client | None = None,
        now: Callable[[], datetime] | None = None,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self.directory = Path(directory)
        self.client = client
        self.now = now or (lambda: datetime.now(SAO_PAULO))
        self.sleep = sleep
        self._guard = threading.Lock()
        self._tables: dict[str, tuple[float, pa.Table]] = {}
        self._absent: dict[str, datetime] = {}

    def path(self, period: str) -> Path:
        return self.directory / f"ifdata_cadastro_{period}.parquet"

    def periods(self) -> list[str]:
        """Quarters cached, oldest first."""
        if not self.directory.exists():
            return []
        found = [file.stem.rsplit("_", 1)[1] for file in self.directory.glob("ifdata_cadastro_*.parquet")]
        return sorted(period for period in found if len(period) == 6 and period.isdigit())

    def _fresh(self, period: str) -> bool:
        metadata = _metadata(self.path(period))
        if metadata.get("format") != FORMAT_VERSION or not metadata.get("built_at"):
            return False
        built = datetime.fromisoformat(metadata["built_at"])
        return closed(period, built) or self.now() - built < OPEN_MAX_AGE

    def _fetch(self, period: str) -> list[dict] | None:
        """The quarter's rows; None when it is not published yet."""
        client = self.client or httpx.Client(timeout=httpx.Timeout(30, read=180), headers={"User-Agent": "Cotinga/0.1"})
        try:
            error: Exception | None = None
            for attempt in range(ATTEMPTS):
                try:
                    response = client.get(URL, params={"@AnoMes": period, "$format": "json"})
                    response.raise_for_status()
                    rows = response.json().get("value") or []
                    return rows or None
                except (httpx.HTTPError, ValueError) as exc:
                    error = exc
                    if attempt + 1 < ATTEMPTS:
                        self.sleep(2 * (attempt + 1))
            raise IssuerDataUnavailable(f"IF.data do Banco Central indisponível ({period}).") from error
        finally:
            if self.client is None:
                client.close()

    def store(self, period: str, table: pa.Table) -> None:
        self.directory.mkdir(parents=True, exist_ok=True)
        metadata = {"format": FORMAT_VERSION, "period": period, "built_at": self.now().isoformat()}
        output = self.path(period).with_suffix(".tmp")
        pq.write_table(table.replace_schema_metadata(metadata), output, compression="zstd", compression_level=19)
        os.replace(output, self.path(period))
        with self._guard:
            self._tables.pop(period, None)

    def ensure_period(self, period: str) -> bool:
        """Cache a quarter; False when IF.data has not published it."""
        if self.path(period).exists() and self._fresh(period):
            return True
        absent = self._absent.get(period)
        if absent is not None and self.now() - absent < ABSENT_RETRY:
            return False
        try:
            rows = self._fetch(period)
        except IssuerDataUnavailable:
            if self.path(period).exists():
                logger.warning("Cadastro do IF.data de %s não atualizado", period)
                return True
            raise
        if rows is None:
            self._absent[period] = self.now()
            return self.path(period).exists()
        self.store(period, parse_rows(rows))
        logger.info("Cadastro do IF.data de %s: %s instituições", period, len(rows))
        return True

    def refresh(self, first: str = FIRST_PERIOD) -> int:
        """Every quarter from the last ended back to ``first``: the missing
        ones and the recent ones, newest first (what the screens use). Three
        failures in a row (the service is down) end the round; the next
        refresh goes on. The number of quarters cached."""
        today = self.now().date()
        stored = failures = 0
        for period in reversed(quarters(first, quarter_of(today))):
            try:
                if self.ensure_period(period):
                    stored += 1
                failures = 0
            except IssuerDataUnavailable:
                failures += 1
                if failures >= 3:
                    logger.warning("IF.data indisponível (%s); nova tentativa na próxima atualização", period)
                    break
        return stored

    def table(self, period: str) -> pa.Table | None:
        path = self.path(period)
        try:
            stamp = path.stat().st_mtime
        except FileNotFoundError:
            return None
        with self._guard:
            cached = self._tables.get(period)
            if cached is not None and cached[0] == stamp:
                return cached[1]
        table = pq.read_table(path)
        with self._guard:
            self._tables[period] = (stamp, table)
        return table

    def _issuer(self, row: dict, period: str, names: dict[str, str]) -> Issuer:
        leader = row.get("leader")
        return Issuer(
            code=row["code"],
            name=row["name"],
            segment=row.get("segment"),
            sr=row.get("sr"),
            status=row.get("status"),
            financial_conglomerate=row.get("financial_conglomerate"),
            prudential_conglomerate=row.get("prudential_conglomerate"),
            leader=leader,
            period=period,
            leader_name=names.get(leader) if leader else None,
        )

    def _rows(self, period: str) -> tuple[list[dict], dict[str, str]]:
        table = self.table(period)
        if table is None:
            return [], {}
        rows = table.to_pylist()
        return rows, {row["code"]: row["name"] for row in rows}

    def latest(self) -> str | None:
        periods = self.periods()
        return periods[-1] if periods else None

    def search(self, query: str, limit: int = 20) -> list[Issuer]:
        """Institutions of the last quarter that issue to investors, by name
        or CNPJ: active ones first."""
        period = self.latest()
        if period is None:
            return []
        rows, names = self._rows(period)
        words = normalize(query).split()
        number = digits(query)
        found = []
        for row in rows:
            if row.get("segment") not in ISSUING_SEGMENTS:
                continue
            if number and len(number) >= 3 and row["code"].startswith(number[:8]):
                found.append(row)
                continue
            # Each word typed starts a word of the name: "xp" finds Banco XP, not "Expansão".
            tokens = normalize(row["name"]).replace("-", " ").replace(".", " ").split()
            if words and all(any(token.startswith(word) for token in tokens) for word in words):
                found.append(row)
        found.sort(
            key=lambda row: (
                row.get("status") != "A",
                row.get("segment") == "Cooperativa de Crédito",
                len(row["name"]),
                row["name"],
            )
        )
        return [self._issuer(row, period, names) for row in found[:limit]]

    def issuer(self, code: str, on: date | None = None) -> Issuer | None:
        """The institution in the quarter that describes ``on`` (the last
        before it; the first after it when it is older than every quarter),
        or in the last quarter."""
        code = digits(code)[:8].zfill(8)
        periods = self.periods()
        if not periods:
            return None
        wanted = quarter_of(on) if on else periods[-1]
        before = [p for p in periods if p <= wanted]
        order = list(reversed(before)) + [p for p in periods if p > wanted]
        for period in order:
            rows, names = self._rows(period)
            row = next((item for item in rows if item["code"] == code), None)
            if row is not None:
                return self._issuer(row, period, names)
        return None

    def history(self, code: str) -> list[Issuer]:
        """The institution in every quarter cached, oldest first."""
        code = digits(code)[:8].zfill(8)
        result = []
        for period in self.periods():
            rows, names = self._rows(period)
            row = next((item for item in rows if item["code"] == code), None)
            if row is not None:
                result.append(self._issuer(row, period, names))
        return result

    def members(self, group: str, period: str | None = None) -> list[Issuer]:
        """The institutions of a conglomerate in a quarter (the last by default)."""
        period = period or self.latest()
        if period is None:
            return []
        rows, names = self._rows(period)
        return [
            self._issuer(row, period, names)
            for row in rows
            if group in (row.get("financial_conglomerate"), row.get("prudential_conglomerate"), row["code"])
        ]


__all__ = ["BankIssuers", "Issuer", "IssuerDataUnavailable", "STATUS_NAMES", "quarter_of", "quarters"]
