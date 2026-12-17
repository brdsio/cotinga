"""The income tax and IOF tables every fixed-income class and fund shares.

The regressive table by the days a lot was held (long and short term),
the rate of equity funds, the pension plans' regressive table by years and
the progressive withholding, the come-cotas rates and the IOF on the gain
of a redemption in the first 29 days. Funds, Tesouro Direto, bank-issued
securities and corporate debt all read their rates here.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal

ZERO = Decimal("0")


class TaxRegimeError(ValueError):
    pass


LONG_TERM = ((180, Decimal("0.225")), (360, Decimal("0.20")), (720, Decimal("0.175")), (None, Decimal("0.15")))
SHORT_TERM = ((180, Decimal("0.225")), (None, Decimal("0.20")))
EQUITY_RATE = Decimal("0.15")
COME_COTAS = {"long_term": Decimal("0.15"), "short_term": Decimal("0.20")}
# Years of accumulation of a contribution (up to) and the rate.
REGRESSIVE = (
    (2, Decimal("0.35")),
    (4, Decimal("0.30")),
    (6, Decimal("0.25")),
    (8, Decimal("0.20")),
    (10, Decimal("0.15")),
    (None, Decimal("0.10")),
)
PROGRESSIVE_WITHHOLDING = Decimal("0.15")
# IOF on the gain of a redemption 1 to 29 days after the application (Decreto 6.306/2007, anexo).
IOF = (96, 93, 90, 86, 83, 80, 76, 73, 70, 66, 63, 60, 56, 53, 50, 46, 43, 40, 36, 33, 30, 26, 23, 20, 16, 13, 10, 6, 3)

REGIME_NAMES = {
    "long_term": "Longo prazo",
    "short_term": "Curto prazo",
    "equity": "Ações",
    "regressive": "Regressiva",
    "progressive": "Progressiva",
}


def percent(rate: Decimal) -> str:
    return f"{(rate * 100).normalize():f}".replace(".", ",") + "%"


def add_years(day: date, years: int) -> date:
    try:
        return day.replace(year=day.year + years)
    except ValueError:  # 29/02
        return day.replace(year=day.year + years, day=28)


def tax_rate(regime: str, start: date, day: date) -> tuple[Decimal, str]:
    """The rate of a lot on a day and the bracket it falls in."""
    held = (day - start).days
    if regime == "equity":
        return EQUITY_RATE, "fundo de ações"
    if regime in ("long_term", "short_term"):
        table = LONG_TERM if regime == "long_term" else SHORT_TERM
        previous = 0
        for limit, rate in table:
            if limit is None or held <= limit:
                return rate, (
                    f"até {limit} dias"
                    if limit is not None and previous == 0
                    else f"de {previous + 1} a {limit} dias"
                    if limit is not None
                    else f"acima de {previous} dias"
                )
            previous = limit
    if regime == "regressive":
        previous = 0
        for limit, rate in REGRESSIVE:
            if limit is None or day <= add_years(start, limit):
                return rate, (
                    f"até {limit} anos"
                    if limit is not None and previous == 0
                    else f"de {previous} a {limit} anos"
                    if limit is not None
                    else f"acima de {previous} anos"
                )
            previous = limit
    if regime == "progressive":
        return PROGRESSIVE_WITHHOLDING, "retido na fonte, ajuste na declaração"
    raise TaxRegimeError("Tabela de imposto desconhecida.")


def iof_rate(regime: str, start: date, day: date) -> Decimal:
    if regime not in ("long_term", "short_term"):
        return ZERO
    held = (day - start).days
    if held >= 30:
        return ZERO
    return Decimal(IOF[max(held, 1) - 1]) / 100
