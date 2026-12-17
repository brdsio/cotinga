"""Cash distributions of listed companies from B3's company pages.

B3 keeps, per company, every cash distribution since the 1990s: share class,
type (dividend, JCP, income...), value per share in the units of that day
(the close it shows before the ex-date is COTAHIST's close of that session),
approval date and last day with the right (data-com). The history has no
ISIN nor payment date; the company's recent distributions, on another call,
have both and fill them in where they match.

Each company is one stored document (the JSON B3 returned), refreshed once a
day while someone holds its shares. It covers the years before CVM's
standardized reports (October 2022) and Yahoo's gaps.
"""

from __future__ import annotations

import json
from collections import Counter
from decimal import Decimal

import httpx

from .b3 import DISTRIBUTION_KINDS, call, parse_day, parse_number
from .b3_names import CLASS_SUFFIX
from .official_items import OfficialItem, jcp_withholding

PAGE_SIZE = 120


def page_url(issuer: str) -> str:
    """B3's public page of the company's distributions, for "Ver na fonte"."""
    return f"https://sistemaswebb3-listados.b3.com.br/listedCompaniesPage/main/{issuer}/?language=pt-br"


def fetch_company(client: httpx.Client, issuer: str) -> bytes | None:
    """The company's history and recent distributions, as one JSON document.
    None when B3 does not list the company (delisted, or not a company)."""
    supplement = call(client, "GetListedSupplementCompany", {"issuingCompany": issuer, "language": "pt-br"})
    supplement = supplement[0] if isinstance(supplement, list) and supplement else supplement
    if not isinstance(supplement, dict) or not supplement.get("tradingName"):
        return None
    name = str(supplement["tradingName"]).strip()
    history, page = [], 1
    while True:
        data = call(
            client,
            "GetListedCashDividends",
            {"language": "pt-br", "pageNumber": page, "pageSize": PAGE_SIZE, "tradingName": name},
        )
        history += [row for row in data.get("results") or [] if isinstance(row, dict)]
        if page >= int((data.get("page") or {}).get("totalPages") or 1):
            break
        page += 1
    document = {
        "issuer": issuer,
        "trading_name": name,
        "history": history,
        "recent": [row for row in supplement.get("cashDividends") or [] if isinstance(row, dict)],
        "stock": [row for row in supplement.get("stockDividends") or [] if isinstance(row, dict)],
    }
    return json.dumps(document, ensure_ascii=False, sort_keys=True).encode()


ISIN_CLASS = {"ACNOR": "ON", "ACNPR": "PN", "ACNPA": "PNA", "ACNPB": "PNB", "ACNPC": "PNC", "ACNPD": "PND"}


def _isin_class(isin: str) -> str | None:
    """Shares' ISINs name the class ("BRITSAACNPR7": PN); units do not."""
    return ISIN_CLASS.get(isin[6:11]) if isin.startswith("BR") and len(isin) == 12 else None


def company_items(content: bytes) -> list[OfficialItem]:
    document = json.loads(content.decode("utf-8"))
    issuer = document["issuer"]
    # Recent rows carry the ISIN and payment date of a distribution.
    recent: dict[tuple, list[dict]] = {}
    for row in document.get("recent") or []:
        key = (parse_day(row.get("lastDatePrior")), str(row.get("label", "")).strip(), parse_number(row.get("rate")))
        recent.setdefault(key, []).append(row)
    seen: Counter = Counter()
    items = []
    for row in document.get("history") or []:
        share_class = str(row.get("typeStock") or "").strip()
        label = str(row.get("corporateAction") or "").strip()
        com_date = parse_day(row.get("lastDatePriorEx"))
        value, quoted = parse_number(row.get("valueCash")), parse_number(row.get("quotedPerShares")) or Decimal(1)
        if share_class not in CLASS_SUFFIX or com_date is None or value is None or value <= 0:
            continue
        gross = value / quoted
        ticker = f"{issuer}{CLASS_SUFFIX[share_class]}"
        isin, payment = "", None
        for match in recent.get((com_date, label, value), []):
            code = str(match.get("isinCode") or "")
            if _isin_class(code) in {share_class, None}:
                isin, payment = code, parse_day(match.get("paymentDate"))
                break
        kind = DISTRIBUTION_KINDS.get(label)
        approved = parse_day(row.get("dateApproval"))
        base = f"b3cash:{issuer}:{share_class}:{com_date}:{label}:{format(gross.normalize(), 'f')}"
        seen[base] += 1
        items.append(
            OfficialItem(
                source="b3_cash",
                reference=base if seen[base] == 1 else f"{base}:{seen[base]}",
                isin=isin,
                ticker=ticker,
                gross=gross,
                kind=kind,
                com_date=com_date,
                payment=payment,
                approved=approved,
                withholding=jcp_withholding(kind, gross, approved, payment),
            )
        )
    return items
