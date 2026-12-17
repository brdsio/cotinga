from __future__ import annotations

import struct
import time
from datetime import date, datetime, timedelta
from datetime import time as day_time
from decimal import Decimal
from email.utils import parsedate_to_datetime
from typing import Any
from zoneinfo import ZoneInfo

import httpx

from .market_source import MarketEvent, MarketPrice, MarketSeries


class YahooError(RuntimeError):
    pass


class YahooSymbolNotFound(YahooError):
    pass


def quote_number(value) -> Decimal:
    """Yahoo sends quotes as 32-bit floats: 17.36 arrives as 17.360000610351562.

    Keep the shortest decimal that is the same 32-bit float. A value that is
    not a 32-bit float is kept exactly as sent.
    """
    number = float(value)
    packed = struct.pack("<f", number)
    if struct.unpack("<f", packed)[0] != number:
        return Decimal(str(value))
    for digits in range(1, 10):
        text = f"{number:.{digits}g}"
        if struct.pack("<f", float(text)) == packed:
            result = Decimal(text)
            return result.quantize(Decimal(1)) if result.as_tuple().exponent > 0 else result
    return Decimal(str(value))


def yahoo_symbol(market: str, ticker: str) -> str:
    if market != "B3":
        raise YahooError(f"Mercado sem conversão para o Yahoo: {market}")
    return f"{ticker}.SA"


def _timestamp(local_date: date, timezone_name: str = "America/Sao_Paulo") -> int:
    return int(datetime.combine(local_date, day_time.min, ZoneInfo(timezone_name)).timestamp())


def _retry_delay(response: httpx.Response | None, attempt: int) -> float:
    if response is not None:
        value = response.headers.get("Retry-After")
        if value:
            try:
                return min(float(value), 30.0)
            except ValueError:
                try:
                    return max(
                        0.0, min((parsedate_to_datetime(value) - datetime.now().astimezone()).total_seconds(), 30.0)
                    )
                except (TypeError, ValueError):
                    pass
    return float(2**attempt)


class YahooFinanceClient:
    base_url = "https://query1.finance.yahoo.com/v8/finance/chart"

    def __init__(self, client: httpx.Client | None = None, *, attempts: int = 3) -> None:
        self._client = client
        self.attempts = attempts

    def fetch_metadata(self, market: str, ticker: str) -> dict[str, Any]:
        today = date.today()
        return self.fetch(market, ticker, today - timedelta(days=7), today).metadata

    def fetch(self, market: str, ticker: str, start: date, end: date) -> MarketSeries:
        symbol = yahoo_symbol(market, ticker)
        params = {
            "interval": "1d",
            "period1": _timestamp(start),
            # period2 is exclusive; the next local midnight includes end.
            # Split-adjusted bars use current units even for old requested ranges.
            # Include events through today so their unit basis can be reconstructed.
            "period2": _timestamp(max(end, datetime.now(ZoneInfo("America/Sao_Paulo")).date()) + timedelta(days=1)),
            "events": "div,splits",
        }
        owned = self._client is None
        client = self._client or httpx.Client(timeout=httpx.Timeout(15.0), headers={"User-Agent": "Cotinga/0.1"})
        try:
            response: httpx.Response | None = None
            for attempt in range(self.attempts):
                try:
                    response = client.get(f"{self.base_url}/{symbol}", params=params)
                    if response.status_code == 404:
                        raise YahooSymbolNotFound(f"Símbolo {symbol} não encontrado no Yahoo Finance.")
                    if response.status_code != 429 and response.status_code < 500:
                        response.raise_for_status()
                        # Preserve decimal tokens before Python can coerce them to float.
                        import json

                        return parse_chart(json.loads(response.text, parse_float=Decimal))
                except (httpx.TimeoutException, httpx.NetworkError) as exc:
                    if attempt + 1 == self.attempts:
                        raise YahooError("Tempo esgotado ao consultar o Yahoo Finance.") from exc
                if attempt + 1 < self.attempts:
                    time.sleep(_retry_delay(response, attempt))
            assert response is not None
            raise YahooError(f"Yahoo Finance indisponível (HTTP {response.status_code}).")
        except httpx.HTTPError as exc:
            raise YahooError("Falha ao consultar o Yahoo Finance.") from exc
        finally:
            if owned:
                client.close()


def parse_chart(payload: dict[str, Any], *, now: datetime | None = None) -> MarketSeries:
    chart = payload.get("chart") or {}
    error = chart.get("error")
    results = chart.get("result")
    if error or not results:
        code = (error or {}).get("code", "Not Found")
        description = (error or {}).get("description", "Símbolo sem dados")
        if code in {"Not Found", "Bad Request"}:
            raise YahooSymbolNotFound(description)
        raise YahooError(description)
    result = results[0]
    meta = result.get("meta") or {}
    timezone_name = meta.get("exchangeTimezoneName") or "America/Sao_Paulo"
    zone = ZoneInfo(timezone_name)
    current = (now or datetime.now(zone)).astimezone(zone)
    currency = str(meta.get("currency") or "BRL")
    timestamps = result.get("timestamp") or []
    quotes = ((result.get("indicators") or {}).get("quote") or [{}])[0]
    closes = quotes.get("close") or []
    prices: list[MarketPrice] = []
    missing_dates: list[date] = []
    # Index alignment is intentional: a null close does not shift later bars.
    for index, timestamp in enumerate(timestamps):
        close = closes[index] if index < len(closes) else None
        trading_date = datetime.fromtimestamp(timestamp, zone).date()
        completed = trading_date < current.date() or (
            trading_date == current.date() and current.time() >= day_time(18, 0)
        )
        if completed:
            if close is None:
                missing_dates.append(trading_date)
                continue

            def value(name, index=index):
                values = quotes.get(name) or []
                return quote_number(values[index]) if index < len(values) and values[index] is not None else None

            prices.append(
                MarketPrice(
                    trading_date,
                    quote_number(close),
                    value("open"),
                    value("high"),
                    value("low"),
                    "split_adjusted",
                    current.date(),
                )
            )
    parsed_events: list[MarketEvent] = []
    events = result.get("events") or {}
    for event_id, item in (events.get("dividends") or {}).items():
        timestamp = int(item.get("date") or event_id)
        parsed_events.append(
            MarketEvent(
                f"dividend:{event_id}",
                "cash_distribution",
                datetime.fromtimestamp(timestamp, zone).date(),
                Decimal(str(item["amount"])),
                currency,
                None,
                None,
                dict(item),
            )
        )
    for event_id, item in (events.get("splits") or {}).items():
        timestamp = int(item.get("date") or event_id)
        numerator = item.get("numerator")
        denominator = item.get("denominator")
        if numerator is None or denominator is None:
            split = str(item.get("splitRatio") or "").split(":", 1)
            if len(split) != 2:
                continue
            numerator, denominator = split
        num, den = Decimal(str(numerator)), Decimal(str(denominator))
        parsed_events.append(
            MarketEvent(
                f"split:{event_id}",
                "split" if num >= den else "reverse_split",
                datetime.fromtimestamp(timestamp, zone).date(),
                None,
                None,
                num,
                den,
                dict(item),
            )
        )
    market_price = meta.get("regularMarketPrice")
    market_time_value = meta.get("regularMarketTime")
    market_time = datetime.fromtimestamp(int(market_time_value), zone) if market_time_value else None
    return MarketSeries(
        currency,
        timezone_name,
        tuple(prices),
        tuple(parsed_events),
        quote_number(market_price) if market_price is not None else None,
        market_time,
        tuple(missing_dates),
        dict(meta),
    )
