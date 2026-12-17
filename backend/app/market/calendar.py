"""Exchange calendars: weekends, holiday rules and one-off closures.

Each exchange is an ``ExchangeCalendar`` keyed by the market code the
instruments use ("B3"). Another country's exchange (the NYSE, for US trades)
is one more entry in ``CALENDARS``, with its own rules, closures and time
zone; rules that move a date off a weekend use ``observance``.

The rules are the fallback: where B3's own quotes are cached (COTAHIST), the
sessions in them are the calendar (``closed_weekdays``).

B3's rules start from quantopian/trading_calendars, exchange_calendar_bvmf.py
(Apache License 2.0), corrected where B3's sessions in COTAHIST disagree. They
match every session from 1995 to 2026: São Paulo's holidays stopped closing
the exchange in 2022, Consciência Negra is national from 2024, and in the
1990s B3 also closed on Maundy Thursday and Ash Wednesday.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date, timedelta
from functools import cache

from ..sources.b3_history import B3History

SATURDAY, SUNDAY = 5, 6


def easter(year: int) -> date:
    """Gregorian Easter Sunday (anonymous algorithm)."""
    a, b, c = year % 19, year // 100, year % 100
    d, e = b // 4, b % 4
    f = (b + 8) // 25
    g = (b - f + 1) // 3
    h = (19 * a + b - d - g + 15) % 30
    i, k = c // 4, c % 4
    l = (32 + 2 * e + 2 * i - h - k) % 7  # noqa: E741
    m = (a + 11 * h + 22 * l) // 451
    month = (h + l - 7 * m + 114) // 31
    day = (h + l - 7 * m + 114) % 31 + 1
    return date(year, month, day)


def previous_friday(day: date) -> date:
    """A Saturday or Sunday moves to the Friday before."""
    return day - timedelta(days=day.weekday() - 4) if day.weekday() >= SATURDAY else day


@dataclass(frozen=True)
class Holiday:
    """A yearly closure: a fixed day, or a number of days from Easter."""

    name: str
    month: int = 0
    day: int = 0
    easter_offset: int | None = None
    first_year: int | None = None
    last_year: int | None = None
    skip_years: frozenset[int] = frozenset()
    observance: Callable[[date], date] | None = None

    def on(self, year: int) -> date | None:
        if (
            (self.first_year is not None and year < self.first_year)
            or (self.last_year is not None and year > self.last_year)
            or year in self.skip_years
        ):
            return None
        day = (
            easter(year) + timedelta(days=self.easter_offset)
            if self.easter_offset is not None
            else date(year, self.month, self.day)
        )
        return self.observance(day) if self.observance else day


@dataclass(frozen=True)
class ExchangeCalendar:
    market: str
    name: str
    timezone: str
    holidays: tuple[Holiday, ...]
    # One-off closures (elections, a World Cup match), with their reason.
    closures: tuple[tuple[date, str], ...] = ()
    weekend: frozenset[int] = field(default=frozenset({SATURDAY, SUNDAY}))

    @cache  # noqa: B019 -- one frozen calendar per market, built at import.
    def closed_days(self, year: int) -> dict[date, str]:
        """Holidays and closures of the year, weekends included, with names."""
        days = {day: holiday.name for holiday in self.holidays if (day := holiday.on(year)) is not None}
        days.update((day, name) for day, name in self.closures if day.year == year)
        return days

    def is_session(self, day: date) -> bool:
        return day.weekday() not in self.weekend and day not in self.closed_days(day.year)

    def next_session(self, day: date) -> date:
        """The first session after the day."""
        following = day + timedelta(days=1)
        while not self.is_session(following):
            following += timedelta(days=1)
        return following


B3 = ExchangeCalendar(
    market="B3",
    name="B3 (BVMF)",
    timezone="America/Sao_Paulo",
    holidays=(
        Holiday("Confraternização Universal", 1, 1),
        Holiday("Aniversário de São Paulo", 1, 25, last_year=2021),
        Holiday("Carnaval", easter_offset=-48),
        Holiday("Carnaval", easter_offset=-47),
        Holiday("Quarta-feira de Cinzas", easter_offset=-46, last_year=1996),
        Holiday("Quinta-feira Santa", easter_offset=-3, last_year=1999),
        Holiday("Sexta-feira Santa", easter_offset=-2),
        Holiday("Tiradentes", 4, 21),
        Holiday("Dia do Trabalho", 5, 1),
        Holiday("Corpus Christi", easter_offset=60),
        # São Paulo's holidays: moved to other dates in 2020 (pandemic).
        Holiday("Revolução Constitucionalista", 7, 9, first_year=1997, last_year=2021, skip_years=frozenset({2020})),
        Holiday("Independência do Brasil", 9, 7),
        Holiday("Nossa Senhora Aparecida", 10, 12),
        Holiday("Finados", 11, 2),
        Holiday("Proclamação da República", 11, 15),
        Holiday("Dia da Consciência Negra", 11, 20, first_year=2004, last_year=2021, skip_years=frozenset({2020})),
        Holiday("Dia Nacional de Zumbi e da Consciência Negra", 11, 20, first_year=2024),  # Lei 14.759/2023
        Holiday("Véspera de Natal", 12, 24),
        Holiday("Natal", 12, 25),
        Holiday("Último dia útil do ano", 12, 31, observance=previous_friday),
    ),
    closures=((date(1996, 10, 3), "Eleições municipais"), (date(2014, 6, 12), "Copa do Mundo: abertura no Brasil")),
)

# National banking days (ANBIMA's calendar): the business days of CDI, of
# fixed income's 252-day year and of payments due. Only national holidays:
# B3's São Paulo holidays, Christmas Eve and the year's last day are not on it.
NATIONAL = ExchangeCalendar(
    market="ANBIMA",
    name="Dias úteis nacionais (ANBIMA)",
    timezone="America/Sao_Paulo",
    holidays=(
        Holiday("Confraternização Universal", 1, 1),
        Holiday("Carnaval", easter_offset=-48),
        Holiday("Carnaval", easter_offset=-47),
        Holiday("Sexta-feira Santa", easter_offset=-2),
        Holiday("Tiradentes", 4, 21),
        Holiday("Dia do Trabalho", 5, 1),
        Holiday("Corpus Christi", easter_offset=60),
        Holiday("Independência do Brasil", 9, 7),
        Holiday("Nossa Senhora Aparecida", 10, 12),
        Holiday("Finados", 11, 2),
        Holiday("Proclamação da República", 11, 15),
        Holiday("Dia Nacional de Zumbi e da Consciência Negra", 11, 20, first_year=2024),
        Holiday("Natal", 12, 25),
    ),
)

CALENDARS = {calendar.market: calendar for calendar in (B3, NATIONAL)}


def calendar_for(market: str) -> ExchangeCalendar:
    try:
        return CALENDARS[market]
    except KeyError:
        raise ValueError(f"Sem calendário de pregões para o mercado {market}.") from None


def _weekdays(year: int) -> list[date]:
    days = [
        date(year, 1, 1) + timedelta(days=offset) for offset in range((date(year + 1, 1, 1) - date(year, 1, 1)).days)
    ]
    return [day for day in days if day.weekday() < SATURDAY]


def national_closed_weekdays(year: int) -> tuple[str, list[date]]:
    """Weekdays that are not national banking days: banks and CETIP settle on
    the year's last day and on B3's local holidays."""
    holidays = NATIONAL.closed_days(year)
    return "rules", [day for day in _weekdays(year) if day in holidays]


def closed_weekdays(year: int, history: B3History | None) -> tuple[str, list[date]]:
    """Weekdays without a B3 session: from B3's own file when the year is cached."""
    weekdays = _weekdays(year)
    rules = B3.closed_days(year)
    if history is not None and history.cached(year):
        sessions = set(history.trading_days(year))
        last = max(sessions) if sessions else None
        if last is not None:
            # A closed year's file covers it all; the current one, up to its last session.
            closed_year = year < history.now().year
            return "b3", [
                day
                for day in weekdays
                if (day not in sessions and (closed_year or day <= last))
                or (not closed_year and day > last and day in rules)
            ]
    return "rules", [day for day in weekdays if day in rules]
