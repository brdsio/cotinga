from datetime import date

import pytest

from app.market.calendar import B3, calendar_for
from app.market.official_distributions import next_session


@pytest.mark.parametrize(
    ("day", "session"),
    [
        (date(2019, 11, 20), False),
        (date(2020, 11, 20), True),
        (date(2023, 11, 20), True),
        (date(2024, 11, 20), False),
        (date(2021, 1, 25), False),
        (date(2022, 1, 25), True),
        (date(2019, 7, 9), False),
        (date(2020, 7, 9), True),
        (date(2024, 7, 9), True),
        (date(2022, 12, 30), False),
        (date(2023, 12, 29), False),
        (date(2024, 12, 31), False),
        (date(1998, 4, 9), False),
        (date(2000, 4, 20), True),
        (date(1996, 2, 21), False),
        (date(2026, 2, 18), True),
        (date(1996, 10, 3), False),
        (date(2014, 6, 12), False),
    ],
)
def test_b3_rules_follow_the_sessions_b3_held(day, session):
    # São Paulo's holidays stopped closing B3 in 2022 (and moved in 2020);
    # Consciência Negra is national from 2024; the last weekday of the year
    # closes; the 1990s also closed on Maundy Thursday and Ash Wednesday.
    assert B3.is_session(day) is session


def test_the_ex_date_without_official_sessions_skips_holidays():
    assert B3.next_session(date(2026, 12, 23)) == date(2026, 12, 28)
    assert B3.next_session(date(2026, 12, 30)) == date(2027, 1, 4)
    # Carnival (8 and 9 February 2027); Ash Wednesday opens late, but opens.
    assert next_session(date(2027, 2, 5), None) == date(2027, 2, 10)


def test_a_market_without_a_calendar_is_refused():
    assert calendar_for("B3") is B3
    with pytest.raises(ValueError):
        calendar_for("XNYS")
