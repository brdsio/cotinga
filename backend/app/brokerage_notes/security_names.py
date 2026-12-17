"""Suggest tickers for securities that older notes identify only by name.

Brokerage notes from before ~2019 (XP, for example) print the B3 trading name
and share class, like "ITAUSA PN N1", instead of the ticker. The suggestion
combines B3's public registry of listed companies with the share class:
ON -> 3, PN -> 4, UNT -> 11. It is only a suggestion; the investor confirms
every ticker before the import. Only the security's trading name is sent to
B3, never anything about the investor.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass

import httpx

from ..sources import b3
from ..sources.b3_names import CLASS_SUFFIX, FUND_CLASS, ascii_upper, split_specification


@dataclass(frozen=True)
class TickerSuggestion:
    ticker: str
    name: str


def _starts(longer: str, shorter: str) -> bool:
    return bool(shorter) and longer.startswith(shorter)


class B3Registry:
    """Search B3's public registry of listed companies by trading name."""

    def __init__(self, client: httpx.Client | None = None):
        self.client = client

    @staticmethod
    def codes(client: httpx.Client, code_cvm: str) -> list[str]:
        rows = b3.company_detail(client, code_cvm).get("otherCodes") or []
        return [row["code"] for row in rows if isinstance(row, dict) and isinstance(row.get("code"), str)]

    def suggest(self, specification: str) -> list[TickerSuggestion]:
        name, share_class = split_specification(specification)
        if not name or share_class is None:
            return []
        if share_class == FUND_CLASS:
            # ETFs are named after their code, as in "ISHARES BOVA CI"; no name to add.
            words = name.split()
            return [TickerSuggestion(f"{word}11", "") for word in words[1:] if re.fullmatch(r"[A-Z]{4}", word)][:1]
        owned = self.client is None
        client = self.client or b3.new_client(6)
        try:
            companies = b3.companies(client, name) or b3.companies(client, name.split()[0])
            matches = [
                row
                for row in companies
                if _starts(name, ascii_upper(str(row.get("tradingName", ""))))
                or _starts(ascii_upper(str(row.get("companyName", ""))), name)
            ]
            exact = [row for row in matches if ascii_upper(str(row.get("tradingName", ""))) == name]
            suggestions = []
            for row in exact or matches:
                wanted = f"{row.get('issuingCompany', '')}{CLASS_SUFFIX[share_class]}"
                if wanted in self.codes(client, str(row["codeCVM"])):
                    suggestions.append(TickerSuggestion(wanted, str(row.get("companyName") or row.get("tradingName"))))
            return suggestions
        except (httpx.HTTPError, ValueError):
            return []
        finally:
            if owned:
                client.close()


SuggestTickers = Callable[[str], list[TickerSuggestion]]
