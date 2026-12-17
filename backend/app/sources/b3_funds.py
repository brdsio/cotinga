"""B3's lists of listed funds (``fundsListedProxy``): the pages under
https://sistemaswebb3-listados.b3.com.br/fundsListedPage/, one per type of
fund ("ETF", "ETF-RF"...). Like the companies' service, it takes its
parameters as base64-encoded JSON in the path."""

from __future__ import annotations

import base64
import json
from dataclasses import dataclass

import httpx

BASE_URL = "https://sistemaswebb3-listados.b3.com.br/fundsListedProxy/Search"
USER_AGENT = "Cotinga/0.1"
PAGE_SIZE = 120
# Every list of ETFs B3 publishes (``assets/funds.json`` of the pages):
# shares and indexes, fixed income, real estate funds, crypto, foreign
# fixed income and currencies.
ETF_TYPES = ("ETF", "ETF-RF", "ETF-FII", "ETF-CRIPTO", "ETF-INT-RF", "ETF-MOEDA")


@dataclass(frozen=True)
class ListedFund:
    acronym: str
    fund_type: str
    fund_name: str
    trading_name: str | None


def url(params: dict) -> str:
    encoded = base64.b64encode(json.dumps(params, separators=(",", ":")).encode()).decode()
    return f"{BASE_URL}/GetListFunds/{encoded}"


def listed_funds(client: httpx.Client, fund_type: str) -> list[ListedFund]:
    """Every fund of one list, page by page."""
    funds: list[ListedFund] = []
    page = 1
    while True:
        params = {"language": "pt-br", "typeFund": fund_type, "pageNumber": page, "pageSize": PAGE_SIZE, "keyword": ""}
        response = client.get(url(params))
        response.raise_for_status()
        body = response.json()
        if not isinstance(body, dict):
            raise ValueError(f"Lista {fund_type} da B3 indisponível.")
        for row in body.get("results") or []:
            acronym = str(row.get("acronym") or "").strip().upper()
            if acronym:
                funds.append(
                    ListedFund(
                        acronym=acronym,
                        fund_type=fund_type,
                        fund_name=str(row.get("fundName") or "").strip(),
                        trading_name=(str(row.get("tradingName") or "").strip() or None),
                    )
                )
        pages = (body.get("page") or {}).get("totalPages") or 0
        if page >= pages:
            return funds
        page += 1


def new_client(timeout: float = 30) -> httpx.Client:
    return httpx.Client(timeout=timeout, headers={"User-Agent": USER_AGENT})
