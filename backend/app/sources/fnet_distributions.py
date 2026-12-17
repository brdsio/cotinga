"""Real estate fund income from Fundos.NET's structured notices.

"Aviso aos Cotistas - Estruturado" is an XML in one of two schemas: until
2022, one ``Rendimento`` per notice with the ISIN in ``DadosGerais``; after,
one ``Provento`` per security (``CodISIN``) with its ``Rendimento``. A
corrected notice is a new document; canceled ones have status "IC". For one
security and data-base, the latest active notice wins.
"""

from __future__ import annotations

import base64
import binascii
import re
import xml.etree.ElementTree as ET
from contextlib import suppress
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal

import httpx

from .official_items import OfficialItem, document_number

BASE = "https://fnet.bmfbovespa.com.br/fnet/publico"


@dataclass(frozen=True)
class FundNotice:
    id: int
    status: str
    delivered: datetime
    url: str

    @property
    def key(self) -> str:
        return f"fnet_notice:{self.id}"


def _date(text: str | None) -> date | None:
    text = (text or "").strip()
    try:
        return date.fromisoformat(text[:10])
    except ValueError:
        match = re.match(r"(\d{2})/(\d{2})/(\d{4})", text)
        return date(int(match[3]), int(match[2]), int(match[1])) if match else None


def notices(client: httpx.Client, cnpj: str, since: date, until: date) -> list[FundNotice]:
    """The fund's structured income notices delivered in the period."""
    found, start = [], 0
    while True:
        response = client.get(
            f"{BASE}/pesquisarGerenciadorDocumentosDados",
            params={
                "d": 1,
                "s": start,
                "l": 100,
                "o[0][dataEntrega]": "asc",
                "tipoFundo": 1,
                "idCategoriaDocumento": 14,
                "idTipoDocumento": 41,
                "cnpjFundo": re.sub(r"\D", "", cnpj),
                "dataInicial": since.strftime("%d/%m/%Y"),
                "dataFinal": until.strftime("%d/%m/%Y"),
            },
        )
        response.raise_for_status()
        data = response.json()
        for row in data.get("data", []):
            try:
                delivered = datetime.strptime(row["dataEntrega"], "%d/%m/%Y %H:%M")
                found.append(
                    FundNotice(
                        int(row["id"]),
                        str(row.get("status") or ""),
                        delivered,
                        f"{BASE}/downloadDocumento?id={int(row['id'])}",
                    )
                )
            except (KeyError, TypeError, ValueError):
                continue
        start += 100
        if start >= int(data.get("recordsTotal") or 0):
            return found


def fetch_notice(client: httpx.Client, notice: FundNotice) -> bytes:
    response = client.get(notice.url)
    response.raise_for_status()
    body = response.content.strip()
    if not body.startswith(b"<"):
        with suppress(binascii.Error, ValueError):  # Some documents come base64-encoded.
            body = base64.b64decode(body, validate=True)
    return body


def parse_notice(document: bytes, notice: FundNotice) -> list[OfficialItem]:
    root = ET.fromstring(document)
    old_isin = (root.findtext("DadosGerais/CodISINCota") or "").strip()
    old_code = (root.findtext("DadosGerais/CodNegociacaoCota") or "").strip() or None
    if old_isin:
        units = [(old_isin, old_code, item) for item in root.iter("Rendimento")]
    else:
        units = [
            ((block.findtext("CodISIN") or "").strip(), (block.findtext("CodNegociacao") or "").strip() or None, item)
            for block in root.iter("Provento")
            for item in block.iter("Rendimento")
        ]
    version = int(notice.delivered.strftime("%Y%m%d%H%M"))
    items = []
    for isin, code, item in units:
        gross = document_number(item.findtext("ValorProventoCota") or item.findtext("ValorProvento"))
        com_date = _date(item.findtext("DataBase"))
        if not isin or gross is None or com_date is None:
            continue
        exempt = (item.findtext("RendimentoIsentoIR") or "").strip().lower() in {"true", "sim", "s"}
        items.append(
            OfficialItem(
                source="fnet_notice",
                reference=f"fnet:{isin}:{com_date.isoformat()}",
                isin=isin,
                ticker=code,
                gross=gross,
                kind="income",
                com_date=com_date,
                payment=_date(item.findtext("DataPagamento")),
                approved=_date(item.findtext("DataAprovacao")),
                withholding=Decimal(0) if exempt else None,
                version=version,
            )
        )
    return items
