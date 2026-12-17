"""What names an investment before it is recorded: the searches of the
registries and the price of a day, from the files the app downloaded."""

from __future__ import annotations

from collections.abc import Callable
from datetime import date
from typing import Annotated, Literal

from mcp.server.mcpserver.exceptions import ToolError
from pydantic import Field

from ..bank_securities import services as bank
from ..corporate_debt import services as corporate
from ..database import Database
from ..funds import services as funds
from ..government_bonds import services as bonds
from ..schemas import (
    BankIssuerItem,
    BondSearchItem,
    CorporateSearchItem,
    FundSearchItem,
    McpReferencePrice,
)
from .failures import tool_errors
from .sources import Sources

NOT_READY = "O app ainda não baixou este cadastro: abra o Cotinga e espere a atualização dos dados."

Query = Annotated[str, Field(min_length=2, max_length=120)]


def add_catalog_tools(tool: Callable, database: Database, sources: Sources) -> None:
    @tool(
        "Busca fundos de investimento, ou só os de previdência com `pension`, por nome ou CNPJ. `key` é o `fund_key`."
    )
    def search_funds(query: Query, pension: bool = False) -> list[FundSearchItem]:
        data = sources.funds
        fip = data is not None and not pension and data.fip is not None and data.fip.ready()
        if data is None or not (data.registry_path.exists() or fip):
            raise ToolError(NOT_READY)
        return [funds.search_item(item) for item in data.search(query, pension=pension)]

    @tool(
        "Busca títulos do Tesouro Direto, debêntures, CRI e CRA (por nome, código, emissor ou ano), e as instituições "
        "que emitem CDB, LCI e LCA (por nome ou CNPJ)."
    )
    def search_fixed_income(
        kind: Literal["government_bond", "debenture", "securitized", "bank_issuer"], query: Query
    ) -> list[BondSearchItem | CorporateSearchItem | BankIssuerItem]:
        match kind:
            case "government_bond" if sources.bonds is not None and sources.bonds.ready:
                latest = sources.bonds.through()
                return [bonds.search_item(item, latest) for item in sources.bonds.search(query)]
            case "debenture" if sources.corporate is not None and sources.corporate.ready:
                return [corporate.debenture_item(item) for item in sources.corporate.search_debentures(query)]
            case "securitized" if sources.corporate is not None and sources.corporate.securitized_ready:
                return [corporate.securitized_item(item) for item in sources.corporate.search_securitized(query)]
            case "bank_issuer" if sources.issuers is not None and sources.issuers.latest() is not None:
                return [bank.issuer_item(item) for item in sources.issuers.search(query)]
        raise ToolError(NOT_READY)

    @tool(
        "A cota ou o preço oficial de um dia, para conferir ou completar uma operação: o fechamento na bolsa, a cota "
        "do fundo na CVM, o preço do Tesouro (de compra ou de venda, conforme `side`), da debênture, do CRI ou do CRA. "
        "Sem preço nesse dia, o último antes dele, com a data em `day`. O preço da operação é o da nota ou do extrato."
    )
    def reference_price(
        kind: Literal["listed", "fund", "government_bond", "debenture", "securitized"],
        key: Annotated[str, Field(description="O ticker, o `fund_key` ou o `code` do título.")],
        day: date,
        side: Literal["buy", "sell"] = "buy",
    ) -> McpReferencePrice:
        with tool_errors(), database.session() as db:
            match kind:
                case "listed":
                    code = key.strip().upper()
                    if sources.b3 is None or not sources.b3.cached(day.year):
                        raise ToolError(f"O app ainda não tem as cotações da B3 de {day.year}.")
                    sessions = list(sources.b3.sessions([code], day, day, download=False))
                    if not sessions:
                        raise ToolError(f"{code} não teve negócios na B3 em {day:%d/%m/%Y}.")
                    return McpReferencePrice(key=code, day=day, price=sessions[0].close)
                case "fund":
                    quote = funds.fund_quote(db, sources.funds, key, day, download=False)
                    return McpReferencePrice(key=quote.key, day=quote.quote_date, price=quote.quota)
                case "government_bond":
                    bond = bonds.bond_quote(db, sources.bonds, key, day, side)
                    if not bond.suggested_price:
                        raise ToolError("O Tesouro não publicou este preço no dia.")
                    return McpReferencePrice(key=bond.code, day=bond.quote_date, price=bond.suggested_price)
                case _:
                    # A debenture's comes from what the app stored: asking the SND is a download.
                    data = sources.corporate if kind == "securitized" else None
                    price = corporate.corporate_quote(db, data, kind, key, day)
                    return McpReferencePrice(key=price.code, day=price.quote_date, price=price.price)
