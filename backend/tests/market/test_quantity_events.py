"""Bonus shares and (reverse) splits from B3: the company page and the ex
codes of the daily quotes, below Yahoo's own events."""

import json
from datetime import date
from decimal import Decimal as D

from sqlmodel import Session, select

from app.market.official_distributions import store_document
from app.market.quantity_events import (
    apply_company_stock_events,
    infer_from_quotes,
    marker_label,
    ratio_from_price,
    settle,
)
from app.models import CorporateAction, DailyPrice, Instrument
from tests.market.test_official_distributions import details, hold

ISIN = "BRFICTACNPR1"


def quotes(app, instrument_id: int, rows) -> None:
    """B3 sessions: (day, distribution number, specification, close, open)."""
    with Session(app.state.database.engine) as db:
        for day, number, spec, close, opening in rows:
            raw = json.dumps(
                {
                    "ticker": "FICT4",
                    "isin": ISIN,
                    "distribution": number,
                    "specification": spec,
                    "close": close,
                    "open": opening,
                }
            )
            db.add(
                DailyPrice(
                    instrument_id=instrument_id,
                    trading_date=day,
                    close=D(close),
                    currency="BRL",
                    source="b3_cotahist",
                    adjustment_basis="unadjusted",
                    raw_data=raw,
                )
            )
        db.commit()


def infer(app, instrument_id: int) -> None:
    with Session(app.state.database.engine) as db:
        infer_from_quotes(db, db.get(Instrument, instrument_id), date(2025, 1, 1), date(2026, 11, 13))
        db.commit()


def test_ex_codes_read_as_b3_layout_names_them():
    assert marker_label("EB") == "Possível bonificação não encontrada"
    assert marker_label("EDJ") == "Possíveis dividendo e JCP não encontrados"
    assert marker_label("ERA") == "Possível rendimento não encontrado"  # "A" is an update, not an event
    assert marker_label("EX") is None and marker_label(None) is None
    # 68.86 before, 22.39 after: a bonus of 2 new shares for 1.
    assert ratio_from_price("EB", "68.86", "22.39") == 3
    assert ratio_from_price("EG", "0.50", "5.10") == D("0.1")
    assert ratio_from_price("EG", "1.00", "9.40") == D("0.1")  # 10 into 1 on a falling day, not 9
    assert ratio_from_price("EB", "10.00", "9.10") is None  # 10%: not told apart from the day's move
    assert ratio_from_price("EB", "60.00", "24.00") is None  # 2.5: not a whole ratio
    assert ratio_from_price("ED", "68.86", "22.39") is None  # a dividend never becomes a split


def test_a_bonus_only_the_quotes_show_multiplies_the_position(client, app, post_headers):
    instrument_id = hold(client, app, post_headers, "FICT4", ISIN)  # 100 units on 03/11/2025
    quotes(
        app,
        instrument_id,
        [
            (date(2025, 11, 28), 100, "PN N2", "68.86", "68.00"),
            (date(2025, 12, 1), 101, "PN EB N2", "22.10", "22.39"),
            (date(2025, 12, 2), 101, "PN N2", "22.50", "22.20"),
            (date(2025, 12, 19), 102, "PN EDJ N2", "22.00", "22.00"),
        ],
    )
    infer(app, instrument_id)
    data, events = details(client, instrument_id)
    bonus = next(e for e in events if e["type"] == "stock_bonus")
    assert (bonus["date"], bonus["source"], D(bonus["ratio_numerator"]), D(bonus["ratio_denominator"])) == (
        "2025-12-01",
        "b3_cotahist",
        3,
        1,
    )
    # What the bonus did to the position: 100 units became 300.
    assert (D(bonus["quantity_before"]), D(bonus["quantity_after"])) == (100, 300)
    gap = next(e for e in events if e["type"] == "distribution_gap")
    assert (gap["date"], gap["label"], gap["quantity_gap"]) == (
        "2025-12-19",
        "Possíveis dividendo e JCP não encontrados",
        False,
    )
    assert D(data["position"]["quantity"]) == 300


def test_a_bonus_the_price_cannot_tell_stays_a_named_gap(client, app, post_headers):
    instrument_id = hold(client, app, post_headers, "FICT4", ISIN)
    quotes(
        app,
        instrument_id,
        [(date(2025, 11, 28), 100, "PN N2", "10.00", "10.00"), (date(2025, 12, 1), 101, "PN EB N2", "9.10", "9.10")],
    )
    infer(app, instrument_id)
    _, events = details(client, instrument_id)
    assert [(e["type"], e["label"], e["quantity_gap"]) for e in events if e["type"] == "distribution_gap"] == [
        ("distribution_gap", "Possível bonificação não encontrada", True)
    ]


def test_b3_company_page_events_stand_above_yahoo_and_yahoo_above_the_estimate(client, app, post_headers):
    instrument_id = hold(client, app, post_headers, "FICT4", ISIN)
    quotes(
        app,
        instrument_id,
        [(date(2025, 11, 28), 100, "PN N2", "68.86", "68.00"), (date(2025, 12, 1), 101, "PN EB N2", "22.10", "22.39")],
    )
    infer(app, instrument_id)
    content = json.dumps(
        {
            "issuer": "FICT",
            "history": [],
            "recent": [],
            "stock": [
                {
                    "isinCode": ISIN,
                    "label": "DESDOBRAMENTO",
                    "factor": "200,00000000000",
                    "lastDatePrior": "28/11/2025",
                },
                {
                    "isinCode": "BRFICTACNOR4",
                    "label": "GRUPAMENTO",
                    "factor": "0,10000000000",
                    "lastDatePrior": "28/11/2025",
                },
            ],
        }
    ).encode()
    with Session(app.state.database.engine) as db:
        store_document(
            db,
            key="b3_cash:FICT",
            source="b3_cash",
            url="https://b3",
            content=content,
            content_type="application/json",
            items=[],
            issuer="FICT",
        )
        db.commit()
        instrument = db.get(Instrument, instrument_id)
        assert apply_company_stock_events(db, instrument, {ISIN, "@FICT4"})
        db.commit()
        by_source = {
            a.source: a
            for a in db.exec(select(CorporateAction).where(CorporateAction.instrument_id == instrument_id)).all()
        }
    assert (by_source["b3_cash"].event_type, by_source["b3_cash"].status, by_source["b3_cash"].ratio_numerator) == (
        "split",
        "active",
        3,
    )
    assert by_source["b3_cotahist"].status == "superseded"  # One event, from the better source.
    with Session(app.state.database.engine) as db:
        db.add(
            CorporateAction(
                instrument_id=instrument_id,
                event_type="split",
                source="yahoo",
                source_event_id="split:1",
                effective_date=date(2025, 12, 1),
                ratio_numerator=D(3),
                ratio_denominator=D(1),
                raw_data="{}",
            )
        )
        db.commit()
        assert apply_company_stock_events(db, db.get(Instrument, instrument_id), {ISIN, "@FICT4"})
        db.commit()
        statuses = {
            a.source: a.status
            for a in db.exec(select(CorporateAction).where(CorporateAction.instrument_id == instrument_id)).all()
        }
    # B3 states the event; Yahoo's copy of it steps aside (one event, counted once).
    assert statuses == {"yahoo": "superseded", "b3_cash": "active", "b3_cotahist": "superseded"}
    data, _ = details(client, instrument_id)
    assert D(data["position"]["quantity"]) == 300, events_of(app, instrument_id)
    with Session(app.state.database.engine) as db:
        db.delete(db.exec(select(CorporateAction).where(CorporateAction.source == "b3_cash")).one())
        settle(db, instrument_id)
        db.commit()
        statuses = {
            a.source: a.status
            for a in db.exec(select(CorporateAction).where(CorporateAction.instrument_id == instrument_id)).all()
        }
    # Without B3's page, Yahoo's exact ratio stands above the quotes' estimate.
    assert statuses == {"yahoo": "active", "b3_cotahist": "superseded"}
    data, _ = details(client, instrument_id)
    assert D(data["position"]["quantity"]) == 300, events_of(app, instrument_id)


def events_of(app, instrument_id):
    with Session(app.state.database.engine) as db:
        return [
            (a.source, a.status, a.event_type, a.effective_date, a.ratio_numerator, a.ratio_denominator)
            for a in db.exec(select(CorporateAction).where(CorporateAction.instrument_id == instrument_id)).all()
        ]


def test_an_import_reads_b3_quotes_already_cached_without_downloading(client, app, post_headers, tmp_path):
    from app.market.quantity_events import refresh_for_import
    from app.sources.b3_history import B3History
    from tests.cotahist_factory import FakeB3, Quote

    instrument_id = hold(client, app, post_headers, "FICT4", ISIN)  # 100 units on 03/11/2025
    b3 = FakeB3(
        {
            2025: [
                Quote(date(2025, 11, 28), "FICT4", "68.86", specification="PN N2", isin=ISIN, distribution=100),
                Quote(date(2025, 12, 1), "FICT4", "22.10", specification="PN EB N2", isin=ISIN, distribution=101),
            ]
        }
    )
    history = B3History(tmp_path, client=b3.client())
    assert history.ensure_year(2025)
    with Session(app.state.database.engine) as db:
        assert refresh_for_import(db, db.get(Instrument, instrument_id), history=history)
        db.commit()
    assert b3.downloads == {2025: 1}  # 2026 is not cached: left to the sync, not fetched here.
    [bonus] = [e for e in events_of(app, instrument_id) if e[2] == "stock_bonus"]
    assert bonus == ("b3_cotahist", "active", "stock_bonus", date(2025, 12, 1), 3, 1)


def test_an_import_takes_b3_company_page_above_yahoo_and_asks_b3_once_a_day(client, app, post_headers):
    from app.market.quantity_events import refresh_for_import
    from app.sources.market_source import MarketEvent

    instrument_id = hold(client, app, post_headers, "FICT4", ISIN)
    pages = []

    def company_page(issuer):
        pages.append(issuer)
        return json.dumps(
            {
                "issuer": issuer,
                "history": [],
                "recent": [],
                "stock": [
                    {
                        "isinCode": ISIN,
                        "label": "DESDOBRAMENTO",
                        "factor": "200,00000000000",
                        "lastDatePrior": "28/11/2025",
                    }
                ],
            }
        ).encode()

    def yahoo(market, ticker, since):
        return [
            MarketEvent("split:1764590400", "split", date(2025, 12, 1), None, None, D(3), D(1), {"splitRatio": "3:1"})
        ]

    with Session(app.state.database.engine) as db:
        instrument = db.get(Instrument, instrument_id)
        assert refresh_for_import(db, instrument, company_page=company_page, yahoo=yahoo)
        assert not refresh_for_import(db, instrument, company_page=company_page, yahoo=yahoo)
        db.commit()
    assert pages == ["FICT"]  # The page kept from the first call serves the second.
    statuses = {(source, status, kind, day) for source, status, kind, day, _, _ in events_of(app, instrument_id)}
    # Data-com 28/11 (Friday): ex on the next session, 01/12. One event, from B3's page.
    assert statuses == {
        ("b3_cash", "active", "split", date(2025, 12, 1)),
        ("yahoo", "superseded", "split", date(2025, 12, 1)),
    }
