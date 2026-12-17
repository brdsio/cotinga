"""CVM's "Relatório de Proventos" (October 2022 on) and the open data that
locates it.

dados.cvm.gov.br publishes, per year, the index of every periodic filing (IPE)
and the companies' registration forms (FCA, which map trading codes to the
company's CNPJ). The reports themselves are PDFs on RAD, CVM's filing system,
whose firewall turns away clients that do not look like a browser
(``rad_client``). The queue downloads one every 2 seconds and stops for a
while at the first refusal.
"""

from __future__ import annotations

import csv
import io
import logging
import re
import threading
import zipfile
from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import httpx
from curl_cffi import requests as curl_requests
from curl_cffi.requests.exceptions import RequestException as CurlRequestException

from .official_items import OfficialItem, document_number

logger = logging.getLogger(__name__)
OPEN_DATA = "https://dados.cvm.gov.br/dados"
FIRST_REPORT = date(2022, 10, 1)
CATEGORY = "Relatório Proventos"
USER_AGENT = "Cotinga/0.1"


class Blocked(Exception):
    """RAD answered with a page instead of the document (rate limit)."""


@dataclass(frozen=True)
class ReportEntry:
    cnpj: str
    company: str
    reference_date: date
    delivered: str
    version: int
    url: str

    @property
    def protocol(self) -> str:
        return parse_qs(urlparse(self.url).query).get("numProtocolo", [""])[0]

    @property
    def key(self) -> str:
        return f"cvm_report:{self.protocol}"


def _iso(text: str) -> date | None:
    """dd/mm/aaaa, or m/d/aaaa [h:mm:ss AM] as in late-2022 reports."""
    text = (text or "").strip()
    match = re.match(r"(\d{1,2})/(\d{1,2})/(\d{4})", text)
    if not match:
        return None
    first, second, year = (int(value) for value in match.groups())
    american = bool(re.search(r"\b[AP]M\b", text, re.I)) or second > 12
    try:
        return date(year, first, second) if american else date(year, second, first)
    except ValueError:
        return None


def parse_report(document: bytes) -> list[OfficialItem]:
    """Items of one report: one per ISIN listed, all sharing its header."""
    import pdfplumber

    with pdfplumber.open(io.BytesIO(document)) as pdf:
        rows = [
            [re.sub(r"\s+", " ", cell or "").strip() for cell in row]
            for page in pdf.pages
            for table in page.extract_tables()
            for row in table
        ]
    header: dict = {}
    items = []
    for index, row in enumerate(rows):
        following = rows[index + 1] if index + 1 < len(rows) else []
        label = row[0] if row else ""
        if label.startswith("Data Aprova") and len(following) >= 2:
            header["approved"], header["com_date"] = _iso(following[0]), _iso(following[1])
        elif label.startswith("Protocolo Provento") and len(following) >= 2:
            header["protocol"] = re.sub(r"\D", "", following[0])
            header["version"] = int(re.sub(r"\D", "", following[1]) or 1)
        isin = re.sub(r"\s+", "", label)
        if re.fullmatch(r"BR[A-Z0-9]{10}", isin) and len(row) >= 2:
            gross = document_number(row[1])
            payment = _iso(row[6]) if len(row) > 6 else None
            if gross is not None:
                items.append((isin, gross, payment))
    if not header.get("protocol") or not header.get("com_date"):
        raise ValueError("Relatório sem protocolo ou data-com reconhecíveis.")
    # One report may list several distributions of a security (dividends and
    # JCP approved together): numbered per security, in the report's order.
    numbered, seen = [], {}
    for isin, gross, payment in items:
        index = seen.get(isin, 0)
        seen[isin] = index + 1
        numbered.append(
            OfficialItem(
                source="cvm_report",
                reference=f"cvm:{header['protocol']}:{isin}:{index}",
                isin=isin,
                gross=gross,
                com_date=header["com_date"],
                payment=payment,
                approved=header.get("approved"),
                version=header.get("version", 1),
            )
        )
    return numbered


class CvmOpenData:
    """Yearly IPE indexes and FCA forms, cached on disk (public, market-wide)."""

    def __init__(self, directory: Path, client: httpx.Client | None = None, now=None):
        self.directory = Path(directory)
        self.client = client
        self.now = now or (lambda: datetime.now(UTC))
        self._lock = threading.Lock()
        self._memory: dict[str, tuple[float, object]] = {}

    def _http(self) -> httpx.Client:
        if self.client is None:
            self.client = httpx.Client(timeout=120, follow_redirects=True, headers={"User-Agent": USER_AGENT})
        return self.client

    def _file(self, url: str, name: str, max_age: timedelta) -> Path | None:
        path = self.directory / name
        with self._lock:
            if path.exists() and self.now() - datetime.fromtimestamp(path.stat().st_mtime, UTC) < max_age:
                return path
            self.directory.mkdir(parents=True, exist_ok=True)
            try:
                response = self._http().get(url)
            except httpx.HTTPError as error:
                logger.warning("Dados abertos da CVM indisponíveis (%s): %s", name, error)
                return path if path.exists() else None
            if response.status_code == 404:
                return None
            if response.status_code != 200 or not response.content.startswith(b"PK"):
                logger.warning("Resposta inesperada da CVM para %s: %s", name, response.status_code)
                return path if path.exists() else None
            temporary = path.with_suffix(".part")
            temporary.write_bytes(response.content)
            temporary.replace(path)
            return path

    def _rows(self, path: Path, member_pattern: str) -> list[dict]:
        stamp = path.stat().st_mtime
        cached = self._memory.get(f"{path}:{member_pattern}")
        if cached and cached[0] == stamp:
            return cached[1]  # type: ignore[return-value]
        rows: list[dict] = []
        with zipfile.ZipFile(path) as archive:
            for member in archive.namelist():
                if re.fullmatch(member_pattern, member):
                    with archive.open(member) as handle:
                        rows += list(
                            csv.DictReader(io.TextIOWrapper(handle, encoding="latin-1", newline=""), delimiter=";")
                        )
        self._memory[f"{path}:{member_pattern}"] = (stamp, rows)
        return rows

    def _age(self, year: int) -> timedelta:
        # Late filings land in last year's index too.
        return timedelta(hours=20) if year >= self.now().year - 1 else timedelta(days=30)

    def reports(self, cnpjs: set[str], since: date) -> list[ReportEntry]:
        entries = []
        for year in range(max(since.year, FIRST_REPORT.year), self.now().year + 1):
            path = self._file(
                f"{OPEN_DATA}/CIA_ABERTA/DOC/IPE/DADOS/ipe_cia_aberta_{year}.zip",
                f"ipe_cia_aberta_{year}.zip",
                self._age(year),
            )
            if path is None:
                continue
            for row in self._rows(path, rf"ipe_cia_aberta_{year}\.csv"):
                if row.get("CNPJ_Companhia") not in cnpjs or not row.get("Categoria", "").startswith(CATEGORY):
                    continue
                try:
                    reference = date.fromisoformat(row["Data_Referencia"][:10])
                except (KeyError, ValueError):
                    continue
                if reference < since or not row.get("Link_Download"):
                    continue
                entries.append(
                    ReportEntry(
                        row["CNPJ_Companhia"],
                        row.get("Nome_Companhia", ""),
                        reference,
                        row.get("Data_Entrega", ""),
                        int(row.get("Versao") or 1),
                        row["Link_Download"],
                    )
                )
        return sorted(entries, key=lambda entry: (entry.reference_date, entry.protocol))

    def companies(self, tickers: set[str]) -> dict[str, str]:
        """Trading code -> company CNPJ, from the registration forms since 2022
        (codes no longer traded stay in the forms of their years)."""
        found: dict[str, str] = {}
        for year in range(self.now().year, FIRST_REPORT.year - 1, -1):
            if tickers <= set(found):
                break
            path = self._file(
                f"{OPEN_DATA}/CIA_ABERTA/DOC/FCA/DADOS/fca_cia_aberta_{year}.zip",
                f"fca_cia_aberta_{year}.zip",
                self._age(year),
            )
            if path is None:
                continue
            for row in self._rows(path, rf"fca_cia_aberta_valor_mobiliario_{year}\.csv"):
                code = (row.get("Codigo_Negociacao") or "").strip().upper()
                if code in tickers and code not in found:
                    found[code] = row["CNPJ_Companhia"]
        return found

    def funds(self, isins: set[str], since_year: int) -> dict[str, str]:
        """Real estate fund ISIN -> fund CNPJ, from CVM's monthly reports.

        A report may carry another fund's ISIN (in 2026 a fund reported
        XPML11's): the CNPJ that reports the ISIN most often wins, every
        year since the first trade counted."""
        counts: dict[str, Counter] = defaultdict(Counter)
        for year in range(self.now().year, since_year - 1, -1):
            path = self._file(
                f"{OPEN_DATA}/FII/DOC/INF_MENSAL/DADOS/inf_mensal_fii_{year}.zip",
                f"inf_mensal_fii_{year}.zip",
                self._age(year),
            )
            if path is None:
                continue
            for row in self._rows(path, rf"inf_mensal_fii_geral_{year}\.csv"):
                isin = (row.get("Codigo_ISIN") or "").strip()
                cnpj = row.get("CNPJ_Fundo_Classe") or row.get("CNPJ_Fundo") or ""
                if isin in isins and cnpj:
                    counts[isin][cnpj] += 1
        return {isin: found.most_common(1)[0][0] for isin, found in counts.items()}


def rad_client() -> curl_requests.Session:
    """RAD's firewall turns away clients that do not look like a browser (HTML
    in place of the PDF, then dropped connections): a Chrome TLS fingerprint
    downloads one PDF after another."""
    return curl_requests.Session(impersonate="chrome", timeout=90)


def fetch_report(client: httpx.Client | curl_requests.Session, entry: ReportEntry) -> bytes:
    try:
        response = client.get(entry.url)
    except CurlRequestException as error:  # The same handling as httpx's errors.
        raise httpx.TransportError(str(error)) from error
    if response.status_code != 200 or not response.content.startswith(b"%PDF"):
        raise Blocked(f"RAD respondeu {response.status_code} sem o documento.")
    return response.content
