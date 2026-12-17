"""Read cash distributions from B3's daily ex-date notices."""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from html.parser import HTMLParser

import httpx

from .b3 import DISTRIBUTION_KINDS
from .official_items import OfficialItem, jcp_withholding

logger = logging.getLogger(__name__)
BASE_URL = "https://sistemasweb.b3.com.br/PlantaoNoticias/Noticias"
TITLE = 'PROVENTOS DOS EMISSORES DEPOSITADOS NA FORMA "EX":'
ROW = re.compile(
    r"^[ \t]*(BR[A-Z0-9]{10})[ \t]+([A-Z0-9]+)[ \t]+\S+[ \t]+([^\n]+)",
    re.MULTILINE,
)


@dataclass(frozen=True)
class Distribution:
    isin: str
    ticker: str
    kind: str
    gross: Decimal
    approved: date | None
    payment: date | None
    url: str

    @property
    def withholding(self) -> Decimal | None:
        return jcp_withholding(self.kind, self.gross, self.approved, self.payment)


class NoticeContent(HTMLParser):
    def __init__(self):
        super().__init__()
        self.inside = False
        self.parts: list[str] = []

    def handle_starttag(self, tag, attrs):
        if tag == "pre" and dict(attrs).get("id") == "conteudoDetalhe":
            self.inside = True
        elif tag == "br" and self.inside:
            self.parts.append("\n")

    def handle_endtag(self, tag):
        if tag == "pre":
            self.inside = False

    def handle_data(self, data):
        if self.inside:
            self.parts.append(data)


def field_date(text: str, label: str) -> date | None:
    match = re.search(re.escape(label) + r"\s*(\d{2})/(\d{2})/(\d{4})", text)
    if match:
        day, month, year = map(int, match.groups())
        try:
            return date(year, month, day)
        except ValueError:
            pass
    return None


def parse_notice(html: str, day: date, url: str) -> list[Distribution]:
    parser = NoticeContent()
    parser.feed(html)
    text = "".join(parser.parts).replace("\r\n", "\n").replace("\xa0", " ")
    if not text.strip().startswith(f"{TITLE} {day:%d/%m/%Y}"):
        return []
    rows = list(ROW.finditer(text))
    result = []
    for index, row in enumerate(rows):
        isin, ticker, _ = row.groups()
        end = rows[index + 1].start() if index + 1 < len(rows) else len(text)
        block = text[row.start(3) : end].split("EMPRESA:", 1)[0]
        # B3 can omit the security columns on additional rows for the same ticker.
        entries = re.split(r"(?m)^[ \t]+(?=[A-Z][A-Z /]+[ \t]+APROVADO:)", block)
        for entry in entries:
            first_line = entry.partition("\n")[0]
            label = " ".join(first_line.partition("APROVADO:")[0].split())
            kind = DISTRIBUTION_KINDS.get(label)
            amount = re.search(r"VLR PROV:\s*(\d+,\d+)", entry)
            if not kind or not amount:
                continue
            payment = field_date(entry, "PREV PAG:")
            result.append(
                Distribution(
                    isin,
                    ticker,
                    kind,
                    Decimal(amount[1].replace(",", ".")),
                    field_date(entry, "APROVADO:"),
                    payment if payment and payment >= day else None,
                    url,
                )
            )
    return result


class B3DistributionClient:
    """B3's daily notice of the distributions going "ex" that day.

    B3 keeps the notices for about a year; callers store a copy.
    """

    def __init__(self, client: httpx.Client | None = None):
        self.client = client

    def notice(self, day: date) -> tuple[str, str] | None:
        """(url, html) of the day's notice, or None when there is none."""
        client = self.client or httpx.Client(timeout=5)
        try:
            response = client.get(
                f"{BASE_URL}/ListarTitulosNoticias",
                params={
                    "agencia": 18,
                    "palavra": "proventos",
                    "dataInicial": day.isoformat(),
                    "dataFinal": day.isoformat(),
                },
            )
            response.raise_for_status()
            results = response.json()
            if not isinstance(results, list):
                return None
            for result in results:
                notice = result.get("NwsMsg") if isinstance(result, dict) else None
                if not isinstance(notice, dict) or notice.get("headline") != f"{TITLE} {day:%d/%m/%Y}":
                    continue
                if not isinstance(notice.get("id"), int) or not isinstance(notice.get("dateTime"), str):
                    continue
                detail = client.get(
                    f"{BASE_URL}/Detail",
                    params={
                        "idNoticia": notice["id"],
                        "agencia": 18,
                        "dataNoticia": notice["dateTime"],
                    },
                )
                detail.raise_for_status()
                return str(detail.url), detail.text
            return None
        finally:
            if self.client is None:
                client.close()


def notice_items(html: str, day: date, url: str):
    """Official items of a notice: every security, numbered per security."""
    items, seen = [], {}
    for row in parse_notice(html, day, url):
        index = seen.get(row.isin, 0)
        seen[row.isin] = index + 1
        items.append(
            OfficialItem(
                source="b3_notice",
                reference=f"b3:{day.isoformat()}:{row.isin}:{index}",
                isin=row.isin,
                ticker=row.ticker,
                gross=row.gross,
                kind=row.kind,
                ex_date=day,
                payment=row.payment,
                approved=row.approved,
                withholding=row.withholding,
            )
        )
    return items
