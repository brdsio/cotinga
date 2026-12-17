"""Synthetic COTAHIST files in B3's fixed-width layout, with fictitious codes."""

from __future__ import annotations

import io
import zipfile
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

import httpx


@dataclass(frozen=True)
class Quote:
    day: date
    ticker: str
    close: str
    name: str = "FICTICIA"
    specification: str = "ON NM"
    isin: str = "BRFICTACNOR0"
    distribution: int = 100
    bdi: str = "02"
    market: str = "010"
    low: str | None = None
    high: str | None = None
    factor: int = 1


def _price(value: str) -> str:
    return f"{int(Decimal(value) * 100):013d}"


def every_weekday(year: int, closed: set[date] = frozenset()) -> list[Quote]:
    """A code traded on every weekday: gives a synthetic year its calendar."""
    from datetime import timedelta

    day, quotes = date(year, 1, 1), []
    while day.year == year:
        if day.weekday() < 5 and day not in closed:
            quotes.append(Quote(day, "CALE3", "1", name="CALENDARIO", isin="BRCALEACNOR0"))
        day += timedelta(days=1)
    return quotes


def line(quote: Quote) -> str:
    chars = [" "] * 245

    def put(start: int, text: str) -> None:  # 1-based start, as in B3's layout
        chars[start - 1 : start - 1 + len(text)] = text

    put(1, "01")
    put(3, quote.day.strftime("%Y%m%d"))
    put(11, quote.bdi)
    put(13, f"{quote.ticker:<12}")
    put(25, quote.market)
    put(28, f"{quote.name:<12}"[:12])
    put(40, f"{quote.specification:<10}"[:10])
    put(53, "R$  ")
    low, high = quote.low or quote.close, quote.high or quote.close
    for start, value in ((57, quote.close), (70, high), (83, low), (96, quote.close), (109, quote.close)):
        put(start, _price(value))
    put(148, "00010")
    put(153, f"{1000:018d}")
    put(171, f"{int(Decimal(quote.close) * 100 * 1000):018d}")
    put(211, f"{quote.factor:07d}")
    put(231, quote.isin)
    put(243, f"{quote.distribution:03d}")
    return "".join(chars)


def cotahist_zip(year: int, quotes: list[Quote]) -> bytes:
    text = f"00COTAHIST.{year}BOVESPA {year}1231".ljust(245) + "\r\n"
    text += "".join(line(quote) + "\r\n" for quote in quotes)
    text += "99COTAHIST.".ljust(245) + "\r\n"
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr(f"COTAHIST_A{year}.TXT", text.encode("latin-1"))
    return buffer.getvalue()


class FakeB3:
    """Serves synthetic yearly files and counts downloads per year."""

    def __init__(self, years: dict[int, list[Quote]]):
        self.years = years
        self.downloads: dict[int, int] = {}

    def handler(self, request: httpx.Request) -> httpx.Response:
        year = int(request.url.path.rsplit("_A", 1)[1][:4])
        if year not in self.years:
            return httpx.Response(404)
        self.downloads[year] = self.downloads.get(year, 0) + 1
        return httpx.Response(200, content=cotahist_zip(year, self.years[year]))

    def client(self) -> httpx.Client:
        return httpx.Client(transport=httpx.MockTransport(self.handler))
