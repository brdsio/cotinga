"""B3's listed-companies service (``listedCompaniesProxy``): one client for
the registry lookups, the ticker suggestions of brokerage notes and the
companies' distribution pages."""

from __future__ import annotations

import base64
import json
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal, InvalidOperation

import httpx

BASE_URL = "https://sistemaswebb3-listados.b3.com.br/listedCompaniesProxy/CompanyCall"
USER_AGENT = "Cotinga/0.1"
# How B3 names a cash distribution, on its company pages and in its daily notices.
DISTRIBUTION_KINDS = {"DIVIDENDO": "dividend", "JRS CAP PROPRIO": "jcp", "RENDIMENTO": "income"}


def url(method: str, params: dict) -> str:
    """The service takes its parameters as base64-encoded JSON in the path."""
    encoded = base64.b64encode(json.dumps(params, separators=(",", ":")).encode()).decode()
    return f"{BASE_URL}/{method}/{encoded}"


def call(client: httpx.Client, method: str, params: dict):
    """One call to the service: the JSON it returns, as returned."""
    response = client.get(url(method, params))
    response.raise_for_status()
    return response.json()


def parse_day(value) -> date | None:
    """A date as the company pages print it ("28/11/2025")."""
    try:
        return datetime.strptime(str(value).strip(), "%d/%m/%Y").date()
    except ValueError:
        return None


def parse_number(value) -> Decimal | None:
    """A number as the company pages print it ("1.234,56")."""
    try:
        return Decimal(str(value).strip().replace(".", "").replace(",", "."))
    except (InvalidOperation, AttributeError):
        return None


def new_client(timeout: float) -> httpx.Client:
    return httpx.Client(timeout=timeout, headers={"User-Agent": USER_AGENT})


def companies(client: httpx.Client, query: str, method: str = "GetInitialCompanies") -> list[dict]:
    """Companies whose name or code starts with the query (``GetCompaniesBDR`` for BDRs)."""
    result = call(client, method, {"company": query, "pageNumber": 1, "pageSize": 20, "language": "pt-br"})
    if not isinstance(result, dict):
        raise ValueError("Resposta cadastral da B3 indisponível.")
    rows = result.get("results") or []
    if not isinstance(rows, list):
        raise ValueError("Cadastro da B3 com formato inesperado.")
    return [row for row in rows if isinstance(row, dict) and row.get("codeCVM")]


def company_detail(client: httpx.Client, code_cvm) -> dict:
    """A company's registry entry, with its trading codes (``otherCodes``)."""
    detail = call(client, "GetDetail", {"codeCVM": code_cvm, "language": "pt-br"})
    if not isinstance(detail, dict):
        raise ValueError("Resposta cadastral da B3 indisponível.")
    return detail


@dataclass(frozen=True)
class B3Instrument:
    instrument_type: str
    isin: str
    external_id: str
    name: str
    raw: dict


def parse_company(ticker: str, detail: dict) -> B3Instrument | None:
    # Issuer names/prefixes are search hints only. A security must match exactly.
    securities = detail.get("otherCodes") or []
    if not isinstance(securities, list):
        return None
    security = next((row for row in securities if isinstance(row, dict) and row.get("code") == ticker), None)
    if not security:
        return None
    isin = security.get("isin", "")
    if len(isin) != 12 or not isin.startswith("BR"):
        return None
    category = isin[6:9]
    kind = (
        "BDR"
        if category == "BDR" and detail.get("hasBDR") is True
        else "STOCK"
        if category == "ACN" and detail.get("hasBDR") is False
        else None
    )
    if not kind:
        return None  # Funds, units and debt securities are not shares by default.
    return B3Instrument(kind, isin, str(detail.get("codeCVM", "")), detail.get("companyName", ""), detail)


class B3Client:
    """The registry entry of one trading code, for its classification."""

    def __init__(self, client: httpx.Client | None = None):
        self.client = client

    def lookup(self, ticker: str) -> B3Instrument | None:
        client = self.client or new_client(8)
        try:
            root = ticker[:4]
            for method in ("GetInitialCompanies", "GetCompaniesBDR"):
                for company in companies(client, root, method):
                    if company.get("issuingCompany") != root:
                        continue
                    candidate = parse_company(ticker, company_detail(client, company["codeCVM"]))
                    if candidate:
                        return candidate
            return None
        finally:
            if self.client is None:
                client.close()
