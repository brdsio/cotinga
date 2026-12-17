from datetime import date, datetime, timedelta
from decimal import Decimal
from uuid import uuid4

import pytest
from sqlmodel import Session, select

from app.listed.ledger import (
    LedgerError,
    aggregate,
    eligibility,
    normalized_price,
    quantity_factor,
    replay,
    source_amount_per_share,
    units_today,
)
from app.market.data import synchronize_instrument
from app.models import (
    CorporateAction,
    CorporateActionCredit,
    CorporateActionRevision,
    DailyPrice,
    DistributionReceiptRevision,
    MarketDataSync,
    Movement,
)
from app.sources.market_source import MarketEvent, MarketPrice, MarketSeries
from tests.listed.test_investments import headers
from tests.listed.test_trade_corrections import edit_payload, setup_investment

D = Decimal


def trade(day, quantity="100", kind="buy", price="10", fees="0", account=1, portfolio=1, id=1):
    return Movement(
        id=id,
        user_id=1,
        instrument_id=1,
        portfolio_id=portfolio,
        investment_account_id=account,
        submission_id=str(uuid4()),
        movement_date=date.fromisoformat(day),
        quantity=D(quantity),
        unit_price=D(price),
        fees=D(fees),
        movement_type=kind,
    )


def action(kind="cash_distribution", day="2025-01-10", ratio=None, **kwargs):
    return CorporateAction(
        id=1,
        instrument_id=1,
        event_type=kind,
        source="fixture",
        source_event_id="event",
        raw_data="{}",
        ex_date=date.fromisoformat(day) if kind == "cash_distribution" else None,
        effective_date=date.fromisoformat(day) if kind != "cash_distribution" else None,
        ratio_numerator=D(ratio[0]) if ratio else None,
        ratio_denominator=D(ratio[1]) if ratio else None,
        **kwargs,
    )


@pytest.mark.parametrize(
    "purchase,sale,expected",
    [
        ("2025-01-02", None, "100"),  # before date-com
        ("2025-01-09", None, "100"),  # on explicit date-com
        ("2025-01-10", None, "0"),  # ex-date
        ("2025-01-13", None, "0"),  # after cutoff
        ("2025-01-02", "2025-01-08", "60"),
        ("2025-01-02", "2025-01-09", "60"),
        ("2025-01-02", "2025-01-10", "100"),
        ("2025-01-02", "2025-01-13", "100"),
    ],
)
def test_eligibility_replays_the_cutoff_not_current_quantity(purchase, sale, expected):
    rows = [trade(purchase)]
    if sale:
        rows.append(trade(sale, "40", "sell", id=2))
    event = action(eligibility_date=date(2025, 1, 9))
    assert aggregate(eligibility(rows, [], event)).quantity == D(expected)


def test_ex_date_cutoff_crosses_weekends_without_inventing_date_com():
    event = action(day="2025-01-13")  # Monday
    assert event.eligibility_date is None
    assert aggregate(eligibility([trade("2025-01-10"), trade("2025-01-13", "50", id=2)], [], event)).quantity == 100
    event.ex_date = None
    assert eligibility([], [], event) is None


@pytest.mark.parametrize(
    "kind,ratio,quantity,price",
    [
        ("split", ("2", "1"), "200", "50"),
        ("reverse_split", ("1", "10"), "10", "1000"),
        ("stock_bonus", ("11", "10"), "110", "90.909090909090909090909090909090909090909090909091"),
    ],
)
def test_quantity_events_preserve_total_cost_and_price_units(kind, ratio, quantity, price):
    event = action(kind, ratio=ratio)
    rows = [trade("2025-01-02", price="100")]
    holding = aggregate(replay(rows, [event], date(2025, 1, 10)))
    assert holding.quantity == D(quantity) and holding.cost == 10000
    source = DailyPrice(
        instrument_id=1,
        trading_date=date(2025, 1, 2),
        close=D("100"),
        currency="BRL",
        source="fixture",
        adjustment_basis="unadjusted",
    )
    normalized, historical, factor = normalized_price(source, [event], date(2025, 1, 10))
    assert normalized == D(price) and historical == 100
    assert D("100") * historical == holding.quantity * normalized


def test_quantity_events_keep_whole_units_per_account_and_cost():
    # B3 auctions the fractions: 15 x 1.1 = 16.5 -> 16 units; 7 / 2 -> 3 units.
    rows = [trade("2025-01-02", "15", price="10"), trade("2025-01-02", "7", price="10", account=2, id=2)]
    groups = replay(rows, [action("stock_bonus", ratio=("11", "10"))], date(2025, 1, 10))
    assert [groups[(1, a)].quantity for a in (1, 2)] == [16, 7]
    assert aggregate(groups).cost == 220
    groups = replay(rows, [action("reverse_split", ratio=("1", "2"))], date(2025, 1, 10))
    assert [groups[(1, a)].quantity for a in (1, 2)] == [7, 3]


def test_split_already_adjusted_by_yahoo_is_not_applied_twice():
    split = action("split", ratio=("2", "1"))
    source = DailyPrice(
        instrument_id=1,
        trading_date=date(2025, 1, 2),
        close=D("50"),
        currency="BRL",
        source="yahoo",
        adjustment_basis="split_adjusted",
        basis_date=date(2025, 1, 20),
    )
    assert normalized_price(source, [split], date(2025, 1, 20)) == (D("50"), D("100"), D("2"))
    source.basis_date = date(2025, 1, 3)  # cached before split, raw value was 100
    source.close = D("100")
    assert normalized_price(source, [split], date(2025, 1, 20)) == (D("50"), D("100"), D("2"))


def test_unknown_legacy_price_units_are_not_guessed_across_splits():
    source = DailyPrice(
        instrument_id=1,
        trading_date=date(2025, 1, 2),
        close=D("50"),
        currency="BRL",
        source="yahoo",
        adjustment_basis="unknown",
    )
    assert normalized_price(source, [action("split", ratio=("2", "1"))], date(2025, 1, 20))[:2] == (None, None)


def test_sales_remove_average_cost_and_separate_realized_result():
    rows = [trade("2025-01-02", price="60", fees="10"), trade("2025-01-13", "40", "sell", price="70", fees="4", id=2)]
    state = aggregate(replay(rows, [], date(2025, 1, 20)))
    assert (state.quantity, state.cost, state.sales, state.realized) == (D("60"), D("3606"), D("2796"), D("392"))
    rows.append(trade("2025-01-14", "60", "sell", price="70", id=3))
    closed = aggregate(replay(rows, [], date(2025, 1, 20)))
    assert closed.quantity == 0 and closed.cost == 0


def test_ledger_never_consumes_another_accounts_or_portfolios_assets():
    rows = [trade("2025-01-02"), trade("2025-01-13", "1", "sell", account=2, id=2)]
    with pytest.raises(LedgerError):
        replay(rows, [], date(2025, 1, 20))
    rows[-1].investment_account_id = 1
    rows[-1].portfolio_id = 2
    with pytest.raises(LedgerError):
        replay(rows, [], date(2025, 1, 20))


def test_decimal_precision_is_not_rounded_during_replay():
    rows = [trade("2025-01-02", quantity="0.12345678", price="1234567890123456.12345678", fees="0.00000001")]
    state = aggregate(replay(rows, [], date(2025, 1, 20)))
    assert str(state.cost) == "152415776406035.6954732665279684"


def add_distribution(app, saved, **kwargs):
    with Session(app.state.database.engine) as db:
        event = CorporateAction(
            instrument_id=saved["instrument_id"],
            event_type="cash_distribution",
            source="fixture",
            source_event_id=kwargs.pop("source_event_id", "dividend:one"),
            ex_date=date(2025, 1, 10),
            amount_per_share=D("1"),
            currency="BRL",
            raw_data="{}",
            **kwargs,
        )
        db.add(event)
        db.commit()
        db.refresh(event)
        return event.id


def receipt_payload(saved, **kwargs):
    return dict(
        portfolio_id=saved["portfolio_id"],
        investment_account_id=saved["investment_account_id"],
        credited_date="2025-02-01",
        gross_amount="10",
        withholding="1.5",
        **kwargs,
    )


def test_declared_amount_is_booked_automatically_and_unknown_tax_stays_null(client, app, post_headers):
    saved, _, _ = setup_investment(client, post_headers)
    add_distribution(app, saved, distribution_type="jcp", payment_date=date(2025, 2, 1))
    data = client.get(f"/api/listed/{saved['instrument_id']}").json()["history"]
    event = next(e for e in data["events"] if e["type"] == "jcp")
    assert event["status"] == "received" and event["recognition"] == "automatic"
    assert D(event["gross_amount"]) == 10 and event["withholding"] is None and D(event["net_amount"]) == 10
    assert D(data["summary"]["distributions_received"]) == 10
    assert data["cash_series"][0]["date"] == "2025-02-01"
    assert data["summary"]["economic_result_partial"]


def test_jcp_confirmation_records_actual_net_and_audit_not_a_universal_tax_rate(client, app, post_headers):
    saved, _, _ = setup_investment(client, post_headers)
    event_id = add_distribution(app, saved, distribution_type="jcp")
    url = f"/api/corporate-actions/{event_id}/receipts"
    payload = receipt_payload(saved)
    response = client.post(url, headers=headers(client, post_headers), json=payload)
    assert response.status_code == 200, response.text
    data = client.get(f"/api/listed/{saved['instrument_id']}").json()["history"]
    event = next(e for e in data["events"] if e["type"] == "jcp")
    assert (D(event["gross_amount"]), D(event["withholding"]), D(event["net_amount"])) == (10, D("1.5"), D("8.5"))
    assert data["cash_series"] == [{"date": "2025-02-01", "amount": "8.5", "cumulative_distributions": "8.5"}]
    assert client.post(url, headers=headers(client, post_headers), json=payload).status_code == 409
    assert (
        client.post(
            url, headers=headers(client, post_headers), json={**payload, "version": 1, "withholding": "1.75"}
        ).status_code
        == 200
    )
    with Session(app.state.database.engine) as db:
        assert len(db.exec(select(CorporateActionCredit)).all()) == 1
        assert len(db.exec(select(DistributionReceiptRevision)).all()) == 2


@pytest.mark.parametrize("blank_date", ["omitted", "null"])
def test_receipt_blank_date_uses_booking_convention_and_preserves_existing_date(client, app, post_headers, blank_date):
    saved, _, _ = setup_investment(client, post_headers)
    event_id = add_distribution(app, saved)
    url = f"/api/corporate-actions/{event_id}/receipts"
    payload = receipt_payload(saved)
    payload.pop("credited_date")
    if blank_date == "null":
        payload["credited_date"] = None
    response = client.post(url, headers=headers(client, post_headers), json=payload)
    assert response.status_code == 200, response.text
    with Session(app.state.database.engine) as db:
        credit = db.exec(select(CorporateActionCredit)).one()
        assert credit.credited_date == date(2025, 1, 10)
        assert credit.amount == D("8.5")
    response = client.post(
        url, headers=headers(client, post_headers), json={**payload, "credited_date": "2025-02-03", "version": 1}
    )
    assert response.status_code == 200, response.text
    response = client.post(
        url, headers=headers(client, post_headers), json={**payload, "note": "Conferido", "version": 2}
    )
    assert response.status_code == 200, response.text
    with Session(app.state.database.engine) as db:
        credit = db.exec(select(CorporateActionCredit)).one()
        assert credit.credited_date == date(2025, 2, 3)
        assert credit.note == "Conferido" and credit.amount == D("8.5")


def test_payment_after_full_sale_preserves_history_and_monetary_result(client, app, post_headers):
    saved, payload, _ = setup_investment(client, post_headers)
    event_id = add_distribution(app, saved, distribution_type="dividend")
    sale = {
        **payload,
        "submission_id": str(uuid4()),
        "trade_date": "2025-01-13",
        "operation_type": "sell",
        "unit_price": "40",
        "fees": "2",
    }
    assert client.post("/api/listed/movements", headers=headers(client, post_headers), json=sale).status_code == 201
    assert client.get("/api/positions").json() == []
    assert (
        client.post(
            f"/api/corporate-actions/{event_id}/receipts",
            headers=headers(client, post_headers),
            json=receipt_payload(saved),
        ).status_code
        == 200
    )
    data = client.get(f"/api/listed/{saved['instrument_id']}").json()
    summary = data["history"]["summary"]
    assert data["position"] is None and len(data["trades"]) == 2
    assert D(summary["cost"]) == 0 and D(summary["unrealized"]) == 0
    assert D(summary["realized"]) == D("96.5")
    assert D(summary["economic_result"]) == D("105")
    assert data["history"]["cash_series"][-1]["date"] == "2025-02-01"


def test_retroactive_edit_delete_and_dependent_sales_are_atomic(client, app, post_headers):
    saved, payload, _ = setup_investment(client, post_headers)
    event_id = add_distribution(app, saved)
    client.post(
        "/api/listed/movements",
        headers=headers(client, post_headers),
        json={
            **payload,
            "submission_id": str(uuid4()),
            "quantity": "5",
            "trade_date": "2025-01-13",
            "operation_type": "sell",
        },
    )
    path = f"/api/listed/movements/{saved['id']}"
    assert (
        client.patch(
            path, headers=headers(client, post_headers), json=edit_payload(saved, payload, quantity="4")
        ).status_code
        == 422
    )
    assert client.request("DELETE", path, headers=headers(client, post_headers), json={"version": 1}).status_code == 422
    assert (
        client.patch(
            path, headers=headers(client, post_headers), json=edit_payload(saved, payload, quantity="8")
        ).status_code
        == 200
    )
    data = client.get(f"/api/listed/{saved['instrument_id']}").json()
    event = next(e for e in data["history"]["events"] if e.get("action_id") == event_id)
    assert D(event["eligible_quantity"]) == 8 and D(data["position"]["quantity"]) == 3
    sell = next(t for t in data["trades"] if t["operation_type"] == "sell")
    assert (
        client.request(
            "DELETE", f"/api/listed/movements/{sell['id']}", headers=headers(client, post_headers), json={"version": 1}
        ).status_code
        == 200
    )
    assert client.request("DELETE", path, headers=headers(client, post_headers), json={"version": 2}).status_code == 200
    assert not client.get(f"/api/listed/{saved['instrument_id']}").json()["history"]["events"]


def test_contexts_reconcile_without_duplicate_rights_or_payments(client, app, post_headers):
    saved, payload, accounts = setup_investment(client, post_headers)
    other = client.post("/api/portfolios", headers=headers(client, post_headers), json={"name": "Outro"}).json()
    for portfolio, account, quantity in [
        (saved["portfolio_id"], accounts[1]["id"], "5"),
        (other["id"], accounts[0]["id"], "2"),
    ]:
        assert (
            client.post(
                "/api/listed/movements",
                headers=headers(client, post_headers),
                json={
                    **payload,
                    "submission_id": str(uuid4()),
                    "portfolio_id": portfolio,
                    "investment_account_id": account,
                    "quantity": quantity,
                },
            ).status_code
            == 201
        )
    event_id = add_distribution(app, saved)
    client.post(
        f"/api/corporate-actions/{event_id}/receipts",
        headers=headers(client, post_headers),
        json=receipt_payload(saved),
    )
    data = client.get(f"/api/listed/{saved['instrument_id']}").json()
    rights = [e for e in data["history"]["events"] if e.get("action_id") == event_id]
    assert sum(D(e["eligible_quantity"]) for e in rights) == 17
    assert sum(D(c["quantity"]) for c in data["components"]) == 17
    assert sum(D(c["acquisition_cost"]) for c in data["components"]) == D(data["position"]["acquisition_cost"])
    filtered = client.get(f"/api/listed/{saved['instrument_id']}?portfolio_id={other['id']}").json()["history"]
    assert D(filtered["summary"]["distributions_received"]) == 2
    assert len([e for e in filtered["events"] if e.get("status")]) == 1


def test_import_is_idempotent_reproducible_and_preserves_gaps_and_source_prices(client, app, post_headers):
    saved, _, _ = setup_investment(client, post_headers)

    class Source:
        def fetch(self, *args):
            return MarketSeries(
                "BRL",
                "America/Sao_Paulo",
                (
                    MarketPrice(
                        date(2025, 1, 2), D("50"), D("49"), D("51"), D("48"), "split_adjusted", date(2025, 1, 20)
                    ),
                    MarketPrice(
                        date(2025, 1, 10), D("51"), adjustment_basis="split_adjusted", basis_date=date(2025, 1, 20)
                    ),
                ),
                (MarketEvent("split:one", "split", date(2025, 1, 10), None, None, D("2"), D("1"), {}),),
                missing_dates=(date(2025, 1, 3),),
            )

    results = []
    for _ in range(2):
        assert synchronize_instrument(
            app.state.database, saved["instrument_id"], date(2025, 1, 2), date(2025, 1, 20), client=Source()
        )
        data = client.get(f"/api/listed/{saved['instrument_id']}").json()["history"]
        results.append([(p["date"], p["price"], p["quantity"], p["cost"], p["market_value"]) for p in data["points"]])
    assert results[0] == results[1]
    assert results[0][0][1] == "50" and D(results[0][0][4]) == 1000
    assert next(p for p in data["points"] if p["date"] == "2025-01-03")["price"] is None
    with Session(app.state.database.engine) as db:
        assert len(db.exec(select(CorporateAction)).all()) == 1
        assert len(db.exec(select(CorporateActionRevision)).all()) == 1
        price = db.exec(select(DailyPrice).order_by(DailyPrice.trading_date)).first()
        assert price.close == 50 and price.open == 49 and price.raw_data


def test_receipt_authorization_validation_and_csrf(client, app, post_headers):
    saved, _, _ = setup_investment(client, post_headers)
    event_id = add_distribution(app, saved)
    url = f"/api/corporate-actions/{event_id}/receipts"
    assert client.post(url, headers=post_headers, json=receipt_payload(saved)).status_code == 403
    assert (
        client.post(
            url, headers=headers(client, post_headers), json={**receipt_payload(saved), "withholding": "11"}
        ).status_code
        == 422
    )
    assert (
        client.post(
            url, headers=headers(client, post_headers), json={**receipt_payload(saved), "portfolio_id": 99999}
        ).status_code
        == 404
    )


def test_future_payment_is_only_receivable_and_missing_eligibility_is_unavailable(client, app, post_headers):
    saved, _, _ = setup_investment(client, post_headers)
    event_id = add_distribution(app, saved, payment_date=date.today() + timedelta(days=30))
    data = client.get(f"/api/listed/{saved['instrument_id']}").json()["history"]
    event = next(e for e in data["events"] if e.get("action_id") == event_id)
    assert event["status"] == "receivable" and event["net_amount"] is None
    assert D(data["summary"]["distributions_received"]) == 0
    with Session(app.state.database.engine) as db:
        item = db.get(CorporateAction, event_id)
        item.ex_date = None
        db.add(item)
        db.commit()
    data = client.get(f"/api/listed/{saved['instrument_id']}").json()["history"]
    event = next(e for e in data["events"] if e.get("action_id") == event_id)
    assert event["eligible_quantity"] is None and event["gross_amount"] is None
    assert event["eligibility_basis"] == "unknown"


def test_split_around_distribution_uses_quantity_in_event_date_units():
    rows = [trade("2025-01-02")]
    split = action("split", day="2025-01-08", ratio=("2", "1"))
    dividend = action(day="2025-01-10")
    assert aggregate(eligibility(rows, [split], dividend)).quantity == 200
    split.effective_date = date(2025, 1, 10)
    assert aggregate(eligibility(rows, [split], dividend)).quantity == 100
    split.effective_date = date(2025, 1, 13)
    assert aggregate(eligibility(rows, [split], dividend)).quantity == 100


def test_yahoo_dividend_returns_to_the_units_of_its_ex_date():
    # Yahoo divides a dividend by every split after it, up to when it was read.
    dividend = action(amount_per_share=D("0.05"), currency="BRL", updated_at=datetime(2025, 3, 1))
    dividend.source = "yahoo"
    split = CorporateAction(
        id=2,
        instrument_id=1,
        event_type="split",
        source="yahoo",
        source_event_id="split",
        raw_data="{}",
        effective_date=date(2025, 2, 1),
        ratio_numerator=D("10"),
        ratio_denominator=D("1"),
    )
    assert source_amount_per_share(dividend, [dividend, split]) == D("0.5")
    dividend.updated_at = datetime(2025, 1, 20)  # read before the split: still in ex-date units
    assert source_amount_per_share(dividend, [dividend, split]) == D("0.05")
    dividend.updated_at = datetime(2025, 3, 1)
    # Bonuses recorded by other sources are not in Yahoo's adjustment.
    split.source = "fixture"
    assert source_amount_per_share(dividend, [dividend, split]) == D("0.05")
    split.source = "yahoo"
    # B3's event of the same split stands above Yahoo's, still Yahoo's basis.
    split.status = "superseded"
    assert source_amount_per_share(dividend, [dividend, split]) == D("0.5")
    split.status = "retired"  # Yahoo no longer lists it.
    assert source_amount_per_share(dividend, [dividend, split]) == D("0.05")
    split.status = "active"
    # An official document's event is the gross of the day; nothing to undo.
    dividend.source = "b3_notice"
    assert source_amount_per_share(dividend, [dividend, split]) == D("0.05")


def test_history_shows_todays_units_and_keeps_the_original(client, app, post_headers):
    saved, payload, _ = setup_investment(client, post_headers)  # 10 units at 30.00 on 2025-01-02

    class Source:
        def fetch(self, *args):
            # Split-adjusted close of the data-com: 25.00 in that day's units.
            return MarketSeries(
                "BRL",
                "America/Sao_Paulo",
                (MarketPrice(date(2025, 1, 9), D("2.5"), basis_date=date(2025, 1, 20)),),
                (
                    MarketEvent(
                        "dividend:one", "cash_distribution", date(2025, 1, 10), D("0.05"), "BRL", None, None, {}
                    ),
                    MarketEvent("split:one", "split", date(2025, 1, 15), None, None, D("10"), D("1"), {}),
                ),
            )

    assert synchronize_instrument(
        app.state.database, saved["instrument_id"], date(2025, 1, 2), date(2025, 1, 20), client=Source()
    )
    events = client.get(f"/api/listed/{saved['instrument_id']}").json()["history"]["events"]
    dividend = next(e for e in events if e.get("action_id") and e.get("status"))
    assert D(dividend["amount_per_share"]) == D("0.5") and D(dividend["eligible_quantity"]) == 10
    assert D(dividend["gross_amount"]) == 5 and D(dividend["unit_factor"]) == 10
    assert D(dividend["adjusted_quantity"]) == 100 and D(dividend["adjusted_amount_per_share"]) == D("0.05")
    assert D(dividend["yield"]) == D("0.02")  # 0.50 / 25.00, or 0.05 / 2.50
    purchase = next(e for e in events if e.get("trade_id"))
    assert D(purchase["quantity"]) == 10 and D(purchase["unit_price"]) == 30
    assert D(purchase["adjusted_quantity"]) == 100 and D(purchase["adjusted_unit_price"]) == 3
    split_id = next(e["action_id"] for e in events if e["type"] == "split")
    assert purchase["adjustment_action_ids"] == dividend["adjustment_action_ids"] == [split_id]
    sale = {
        **payload,
        "submission_id": str(uuid4()),
        "operation_type": "sell",
        "quantity": "100",
        "unit_price": "3.50",
        "fees": "0",
        "trade_date": "2025-02-03",
    }
    assert client.post("/api/listed/movements", headers=headers(client, post_headers), json=sale).status_code == 201
    [closed] = client.get("/api/positions/closed").json()
    # Both averages in today's units: 301.50 / 100 and 350 / 100.
    assert D(closed["average_purchase_price"]) == D("3.015") and D(closed["average_sale_price"]) == D("3.5")


def test_incremental_import_overlaps_recent_data_and_refetches_known_holes(client, app, post_headers):
    saved, _, _ = setup_investment(client, post_headers)
    calls = []

    class Source:
        def fetch(self, market, ticker, start, end):
            calls.append((start, end))
            return MarketSeries("BRL", "America/Sao_Paulo", (), ())

    assert synchronize_instrument(app.state.database, saved["instrument_id"], end=date(2025, 1, 20), client=Source())
    assert synchronize_instrument(app.state.database, saved["instrument_id"], end=date(2025, 1, 21), client=Source())
    assert calls == [(date(2025, 1, 2), date(2025, 1, 20)), (date(2025, 1, 13), date(2025, 1, 21))]
    with Session(app.state.database.engine) as db:
        sync = db.exec(select(MarketDataSync)).one()
        sync.missing_dates = '["2025-01-03"]'
        db.add(sync)
        db.commit()
    assert synchronize_instrument(app.state.database, saved["instrument_id"], end=date(2025, 1, 22), client=Source())
    assert calls[-1][0] == date(2025, 1, 3)


def test_price_only_edit_keeps_actual_receipt_and_recalculates_economic_cost(client, app, post_headers):
    saved, payload, _ = setup_investment(client, post_headers)
    event_id = add_distribution(app, saved)
    assert (
        client.post(
            f"/api/corporate-actions/{event_id}/receipts",
            headers=headers(client, post_headers),
            json=receipt_payload(saved),
        ).status_code
        == 200
    )
    assert (
        client.patch(
            f"/api/listed/movements/{saved['id']}",
            headers=headers(client, post_headers),
            json=edit_payload(saved, payload, unit_price="40", fees="2"),
        ).status_code
        == 200
    )
    data = client.get(f"/api/listed/{saved['instrument_id']}").json()
    assert D(data["position"]["acquisition_cost"]) == 402
    assert next(e for e in data["history"]["events"] if e.get("status"))["status"] == "received"


def test_daily_price_has_no_artificial_values_when_history_is_missing(client, post_headers):
    saved, _, _ = setup_investment(client, post_headers)
    history = client.get(f"/api/listed/{saved['instrument_id']}").json()["history"]
    assert history["points"][0]["price"] is None and history["points"][0]["market_value"] is None
    assert history["summary"]["market_value"] is None and history["summary"]["economic_result"] is None
    assert history["points"][0]["cost"] is not None


def test_yahoo_json_decimal_tokens_and_ohlc_are_preserved_and_adjclose_ignored():
    import httpx

    from app.sources.yahoo import YahooFinanceClient

    raw = '{"chart":{"result":[{"meta":{"currency":"BRL","exchangeTimezoneName":"America/Sao_Paulo"},"timestamp":[1735822800],"indicators":{"quote":[{"open":[30.1234567890123456789],"high":[31],"low":[29],"close":[30.1234567890123456789]}],"adjclose":[{"adjclose":[1]}]}}]}}'
    with httpx.Client(transport=httpx.MockTransport(lambda request: httpx.Response(200, text=raw))) as http:
        chart = YahooFinanceClient(http).fetch("B3", "PETR4", date(2025, 1, 2), date(2025, 1, 2))
    assert chart.prices[0].close == D("30.1234567890123456789")
    assert chart.prices[0].open == chart.prices[0].close
    assert chart.prices[0].adjustment_basis == "split_adjusted"


def test_corrected_source_event_flags_receipt_without_rewriting_actual_cash(client, app, post_headers):
    saved, _, _ = setup_investment(client, post_headers)

    class Source:
        amount = D("1")

        def fetch(self, *args):
            return MarketSeries(
                "BRL",
                "America/Sao_Paulo",
                (),
                (
                    MarketEvent(
                        "dividend:same-id", "cash_distribution", date(2025, 1, 10), self.amount, "BRL", None, None, {}
                    ),
                ),
            )

    source = Source()
    assert synchronize_instrument(app.state.database, saved["instrument_id"], client=source)
    with Session(app.state.database.engine) as db:
        event_id = db.exec(select(CorporateAction.id)).one()
    assert (
        client.post(
            f"/api/corporate-actions/{event_id}/receipts",
            headers=headers(client, post_headers),
            json={**receipt_payload(saved), "version": 1},
        ).status_code
        == 200
    )
    source.amount = D("1.00")
    assert synchronize_instrument(app.state.database, saved["instrument_id"], client=source)
    data = client.get(f"/api/listed/{saved['instrument_id']}").json()["history"]
    assert next(e for e in data["events"] if e.get("status"))["status"] == "received"
    source.amount = D("2")
    assert synchronize_instrument(app.state.database, saved["instrument_id"], client=source)
    data = client.get(f"/api/listed/{saved['instrument_id']}").json()["history"]
    assert D(data["summary"]["distributions_received"]) == D("8.5")
    assert next(e for e in data["events"] if e.get("status"))["status"] == "needs_review"
    with Session(app.state.database.engine) as db:
        assert len(db.exec(select(CorporateAction)).all()) == 1
        assert len(db.exec(select(CorporateActionRevision)).all()) >= 2


def test_receipt_correction_preserves_global_event_and_replaces_cash_without_duplicates(client, app, post_headers):
    saved, _, accounts = setup_investment(client, post_headers)
    event_id = add_distribution(app, saved, distribution_type="jcp")
    url = f"/api/corporate-actions/{event_id}/receipts"
    with Session(app.state.database.engine) as db:
        original = db.get(CorporateAction, event_id).model_dump()
    first = receipt_payload(saved, net_amount="8.5", note="Original receipt")
    assert client.post(url, headers=headers(client, post_headers), json=first).status_code == 200
    corrected = {
        **first,
        "gross_amount": "12.12345678",
        "withholding": "2.00000001",
        "net_amount": "10.12345677",
        "credited_date": "2025-03-02",
        "version": 1,
        "note": "Corrected statement",
        "receipt_account_id": accounts[1]["id"],
    }
    assert client.post(url, headers=headers(client, post_headers), json=corrected).status_code == 200
    data = client.get(f"/api/listed/{saved['instrument_id']}").json()["history"]
    assert D(data["summary"]["distributions_received"]) == D("10.12345677")
    assert data["cash_series"] == [
        {"date": "2025-03-02", "amount": "10.12345677", "cumulative_distributions": "10.12345677"}
    ]
    event = next(e for e in data["events"] if e.get("action_id") == event_id)
    assert event["note"] == "Corrected statement" and event["receipt_account_id"] == accounts[1]["id"]
    assert event["investment_account_id"] == saved["investment_account_id"]
    assert D(event["calculated_gross_amount"]) == 10
    assert client.post(url, headers=headers(client, post_headers), json=corrected).status_code == 409
    with Session(app.state.database.engine) as db:
        assert db.get(CorporateAction, event_id).model_dump() == original
        assert len(db.exec(select(CorporateActionCredit)).all()) == 1
        revisions = db.exec(select(DistributionReceiptRevision).order_by(DistributionReceiptRevision.id)).all()
        assert len(revisions) == 2
        assert '"source_event"' in revisions[0].after_snapshot
        assert '"calculated_gross_amount": "10"' in revisions[0].after_snapshot
        assert "Original receipt" in revisions[1].before_snapshot


def test_invalid_receipt_net_account_or_date_does_not_modify_flow(client, app, post_headers):
    saved, _, _ = setup_investment(client, post_headers)
    event_id = add_distribution(app, saved)
    url = f"/api/corporate-actions/{event_id}/receipts"
    base = receipt_payload(saved, net_amount="8.5")
    for change, status in [
        ({"net_amount": "-0.1"}, 422),
        ({"credited_date": "2025-01-01"}, 422),
        ({"receipt_account_id": 999999}, 404),
        ({"note": "x" * 1001}, 422),
    ]:
        assert client.post(url, headers=headers(client, post_headers), json={**base, **change}).status_code == status
    with Session(app.state.database.engine) as db:
        assert db.exec(select(CorporateActionCredit)).all() == []


def test_booked_amounts_do_not_mix_with_future_receivables(client, app, post_headers):
    saved, _, _ = setup_investment(client, post_headers)
    add_distribution(app, saved, payment_date=date(2025, 2, 1))
    add_distribution(app, saved, payment_date=date.today() + timedelta(days=30), source_event_id="dividend:two")
    history = client.get(f"/api/listed/{saved['instrument_id']}").json()["history"]
    assert D(history["summary"]["distributions_unconfirmed"]) == 0
    assert D(history["summary"]["distributions_receivable"]) == 10
    assert D(history["summary"]["distributions_received"]) == 10


@pytest.mark.parametrize(
    "payment,tax,status,total",
    [
        (date(2025, 2, 1), D("0.15"), "received", "8.5"),
        (date(2025, 2, 1), D("0"), "received", "10"),
        (date(2025, 2, 1), None, "received", "10"),
        (None, D("0"), "received", "10"),
        (date.today() + timedelta(days=20), D("0"), "receivable", "0"),
        (date.today() + timedelta(days=20), D("0.15"), "receivable", "0"),
        (date(2025, 2, 1), D("2"), "unconfirmed", "0"),
        (date(2025, 1, 5), D("0"), "unconfirmed", "0"),
        (date(2025, 2, 1), D("-0.1"), "unconfirmed", "0"),
    ],
)
def test_automatic_recognition_uses_source_payment_or_ex_date_and_known_tax(
    client, app, post_headers, payment, tax, status, total
):
    saved, _, _ = setup_investment(client, post_headers)
    add_distribution(app, saved, payment_date=payment, withholding_per_share=tax, distribution_type="jcp")
    url = f"/api/listed/{saved['instrument_id']}"
    history = client.get(url).json()["history"]
    event = next(e for e in history["events"] if e.get("status"))
    assert event["status"] == status
    assert D(history["summary"]["distributions_accounted"]) == D(total)
    assert D(history["summary"]["distributions_received"]) == D(total)
    if status == "receivable":
        expected = D("10") - tax * 10
        assert D(event["net_amount"]) == expected
        assert D(history["summary"]["distributions_receivable"]) == expected
    assert client.get(url).json()["history"] == history
    assert sum((D(c["amount"]) for c in history["cash_series"]), D("0")) == D(total)
    with Session(app.state.database.engine) as db:
        credits = db.exec(select(CorporateActionCredit)).all()
        assert len(credits) == (1 if status == "received" else 0)
        if credits:
            assert credits[0].reconciliation_status == "automatic"
            assert credits[0].credited_date == (payment or date(2025, 1, 10))
            assert credits[0].withholding == (None if tax is None else tax * 10)
            assert event["manual_override"] is False
            assert event["recognition"] == "automatic"
            assert event["recognition_basis"] == ("payment_date" if payment else "ex_date_convention")


def test_net_only_correction_and_restore_preserve_audit_and_global_event(client, app, post_headers):
    saved, _, _ = setup_investment(client, post_headers)
    event_id = add_distribution(app, saved, payment_date=date(2025, 2, 1), withholding_per_share=D("0.15"))
    url = f"/api/corporate-actions/{event_id}/receipts"
    details = f"/api/listed/{saved['instrument_id']}"
    payload = dict(
        portfolio_id=saved["portfolio_id"],
        investment_account_id=saved["investment_account_id"],
        credited_date="2025-02-03",
        net_amount="8.12345678",
        version=0,
    )
    assert client.post(url, headers=headers(client, post_headers), json=payload).status_code == 200
    history = client.get(details).json()["history"]
    event = next(e for e in history["events"] if e.get("status"))
    assert event["status"] == "received" and event["withholding"] is None
    assert D(history["summary"]["distributions_accounted"]) == D("8.12345678")
    restored = {**payload, "restore_automatic": True, "version": 1}
    assert client.post(url, headers=headers(client, post_headers), json=restored).status_code == 200
    assert client.post(url, headers=headers(client, post_headers), json=restored).status_code == 409
    history = client.get(details).json()["history"]
    assert D(history["summary"]["distributions_accounted"]) == D("8.5")
    assert D(history["summary"]["distributions_received"]) == D("8.5")
    assert history["cash_series"] == [{"date": "2025-02-01", "amount": "8.50", "cumulative_distributions": "8.50"}]
    with Session(app.state.database.engine) as db:
        original = db.get(CorporateAction, event_id)
        assert original.withholding_per_share == D("0.15") and original.amount_per_share == 1
        assert len(db.exec(select(CorporateActionCredit)).all()) == 1
        assert len(db.exec(select(DistributionReceiptRevision)).all()) == 2


def test_automatic_flow_recalculates_after_retroactive_edit_without_storing_duplicates(client, app, post_headers):
    saved, payload, _ = setup_investment(client, post_headers)
    add_distribution(app, saved, payment_date=date(2025, 2, 1), withholding_per_share=D("0.1"))
    url = f"/api/listed/{saved['instrument_id']}"
    assert D(client.get(url).json()["history"]["summary"]["distributions_accounted"]) == 9
    edited = edit_payload(saved, payload, quantity="20")
    response = client.patch(f"/api/listed/movements/{saved['id']}", headers=headers(client, post_headers), json=edited)
    assert response.status_code == 200, response.text
    assert D(client.get(url).json()["history"]["summary"]["distributions_accounted"]) == 18
    response = client.request(
        "DELETE",
        f"/api/listed/movements/{saved['id']}",
        headers=headers(client, post_headers),
        json={"version": response.json()["version"]},
    )
    assert response.status_code == 200
    with Session(app.state.database.engine) as db:
        credits = db.exec(select(CorporateActionCredit)).all()
        assert len(credits) == 1
        assert credits[0].amount == 0 and credits[0].reconciliation_status == "automatic_pending"


def test_automatic_and_corrected_cash_reconcile_across_portfolios_and_accounts(client, app, post_headers):
    saved, payload, accounts = setup_investment(client, post_headers)
    other = client.post("/api/portfolios", headers=headers(client, post_headers), json={"name": "Other"}).json()
    for portfolio, account, quantity in [
        (saved["portfolio_id"], accounts[1]["id"], "5"),
        (other["id"], accounts[0]["id"], "2"),
    ]:
        assert (
            client.post(
                "/api/listed/movements",
                headers=headers(client, post_headers),
                json={
                    **payload,
                    "submission_id": str(uuid4()),
                    "portfolio_id": portfolio,
                    "investment_account_id": account,
                    "quantity": quantity,
                },
            ).status_code
            == 201
        )
    event_id = add_distribution(app, saved, payment_date=date(2025, 2, 1), withholding_per_share=D("0.1"))
    endpoint = f"/api/listed/{saved['instrument_id']}"
    assert D(client.get(endpoint).json()["history"]["summary"]["distributions_accounted"]) == D("15.3")
    response = client.post(
        f"/api/corporate-actions/{event_id}/receipts",
        headers=headers(client, post_headers),
        json={
            "portfolio_id": saved["portfolio_id"],
            "investment_account_id": saved["investment_account_id"],
            "credited_date": "2025-02-03",
            "net_amount": "8.4",
            "version": 1,
        },
    )
    assert response.status_code == 200, response.text
    summary = client.get(endpoint).json()["history"]["summary"]
    assert D(summary["distributions_accounted"]) == D("14.7")
    assert D(summary["distributions_received"]) == D("14.7")
    scoped = client.get(endpoint + f"?portfolio_id={other['id']}&investment_account_id={accounts[0]['id']}").json()[
        "history"
    ]
    assert D(scoped["summary"]["distributions_accounted"]) == D("1.8")
    assert len([e for e in scoped["events"] if e.get("status")]) == 1


def test_net_correction_does_not_reclassify_other_adjustments_as_tax(client, app, post_headers):
    saved, _, _ = setup_investment(client, post_headers)
    event_id = add_distribution(app, saved)
    payload = receipt_payload(saved, net_amount="8.4")
    assert (
        client.post(
            f"/api/corporate-actions/{event_id}/receipts", headers=headers(client, post_headers), json=payload
        ).status_code
        == 200
    )
    with Session(app.state.database.engine) as db:
        credit = db.exec(select(CorporateActionCredit)).one()
        assert credit.amount == D("8.4") and credit.withholding == D("1.5")
        assert credit.gross_amount == 10


def test_restore_can_remove_a_manual_recognition_after_eligibility_disappears(client, app, post_headers):
    saved, _, _ = setup_investment(client, post_headers)
    event_id = add_distribution(app, saved, payment_date=date(2025, 2, 1), withholding_per_share=D("0"))
    receipt_url = f"/api/corporate-actions/{event_id}/receipts"
    assert (
        client.post(receipt_url, headers=headers(client, post_headers), json=receipt_payload(saved)).status_code == 200
    )
    assert (
        client.request(
            "DELETE",
            f"/api/listed/movements/{saved['id']}",
            headers=headers(client, post_headers),
            json={"version": saved["version"]},
        ).status_code
        == 200
    )
    restore = {
        "portfolio_id": saved["portfolio_id"],
        "investment_account_id": saved["investment_account_id"],
        "credited_date": "2025-02-01",
        "version": 1,
        "restore_automatic": True,
    }
    assert client.post(receipt_url, headers=headers(client, post_headers), json=restore).status_code == 200
    with Session(app.state.database.engine) as db:
        credit = db.exec(select(CorporateActionCredit)).one()
        assert credit.reconciliation_status == "automatic_pending" and credit.amount == 0
        assert len(db.exec(select(DistributionReceiptRevision)).all()) == 2


@pytest.mark.parametrize(
    "quote,sold,expected_unrealized,expected_realized,expected_gain",
    [
        ("40", "0", "98.5", "0", "107"),
        ("20", "0", "-101.5", "0", "-93"),
        ("40", "4", "59.1", "37.4", "105"),
        ("20", "4", "-60.9", "-42.6", "-95"),
        ("40", "10", "0", "96.5", "105"),
        ("20", "10", "0", "-103.5", "-95"),
    ],
)
def test_gain_reconciles_sales_remaining_cost_and_distributions(
    client, app, post_headers, quote, sold, expected_unrealized, expected_realized, expected_gain
):
    saved, payload, _ = setup_investment(client, post_headers)
    add_distribution(app, saved, withholding_per_share=D("0.15"))
    if sold != "0":
        response = client.post(
            "/api/listed/movements",
            headers=headers(client, post_headers),
            json={
                **payload,
                "submission_id": str(uuid4()),
                "trade_date": "2025-01-13",
                "operation_type": "sell",
                "quantity": sold,
                "unit_price": quote,
                "fees": "2",
            },
        )
        assert response.status_code == 201
    with Session(app.state.database.engine) as db:
        db.add(
            DailyPrice(
                instrument_id=saved["instrument_id"],
                trading_date=date(2025, 1, 20),
                close=D(quote),
                currency="BRL",
                source="yahoo",
                adjustment_basis="unadjusted",
            )
        )
        db.commit()
    history = client.get(f"/api/listed/{saved['instrument_id']}").json()["history"]
    summary = history["summary"]
    assert D(summary["unrealized"]) == D(expected_unrealized)
    assert D(summary["realized"]) == D(expected_realized)
    assert D(summary["economic_result"]) == D(expected_gain)
    assert not summary["economic_result_partial"]
    assert D(summary["economic_result"]) == D(summary["market_value"]) + D(summary["net_sales"]) + D("8.5") - D(
        summary["net_purchases"]
    )


def test_yahoo_ex_date_booking_is_persisted_idempotently_and_manual_correction_survives_sync(client, app, post_headers):
    saved, _, _ = setup_investment(client, post_headers)

    class Source:
        amount = D("1")

        def fetch(self, *args):
            return MarketSeries(
                "BRL",
                "America/Sao_Paulo",
                (),
                (
                    MarketEvent(
                        "dividend:automatic",
                        "cash_distribution",
                        date(2025, 1, 10),
                        self.amount,
                        "BRL",
                        None,
                        None,
                        {"amount": str(self.amount)},
                    ),
                ),
            )

    source = Source()
    for _ in range(2):
        assert synchronize_instrument(app.state.database, saved["instrument_id"], client=source)
    endpoint = f"/api/listed/{saved['instrument_id']}"
    history = client.get(endpoint).json()["history"]
    event = next(e for e in history["events"] if e.get("action_id"))
    assert event["status"] == "received" and event["recognition"] == "automatic"
    assert event["payment_date"] is None and event["received_date"] == "2025-01-10"
    assert event["recognition_basis"] == "ex_date_convention" and event["pending_reason"] is None
    assert event["withholding"] is None and D(event["net_amount"]) == 10
    with Session(app.state.database.engine) as db:
        credits = db.exec(select(CorporateActionCredit)).all()
        assert len(credits) == 1 and credits[0].version == 1
    result = client.post(
        f"/api/corporate-actions/{event['action_id']}/receipts",
        headers=headers(client, post_headers),
        json={
            "portfolio_id": saved["portfolio_id"],
            "investment_account_id": saved["investment_account_id"],
            "credited_date": "2025-02-03",
            "net_amount": "8.4",
            "note": "Extrato corrigido",
            "version": event["receipt_version"],
        },
    )
    assert result.status_code == 200
    source.amount = D("2")
    for _ in range(2):
        assert synchronize_instrument(app.state.database, saved["instrument_id"], client=source)
    history = client.get(endpoint).json()["history"]
    assert D(history["summary"]["distributions_accounted"]) == D("8.4")
    assert history["cash_series"] == [{"date": "2025-02-03", "amount": "8.4", "cumulative_distributions": "8.4"}]
    with Session(app.state.database.engine) as db:
        credit = db.exec(select(CorporateActionCredit)).one()
        assert credit.amount == D("8.4") and credit.note == "Extrato corrigido"
        assert credit.reconciliation_status == "needs_review"


def test_zero_net_is_a_recognized_payment_not_a_missing_credit(client, app, post_headers):
    saved, _, _ = setup_investment(client, post_headers)
    add_distribution(app, saved, withholding_per_share=D("1"))
    history = client.get(f"/api/listed/{saved['instrument_id']}").json()["history"]
    event = next(e for e in history["events"] if e.get("action_id"))
    assert event["status"] == "received" and event["recognition"] == "automatic"
    assert D(event["net_amount"]) == 0
    assert event["pending_reason"] is None


def test_reprocessing_does_not_overwrite_a_manual_correction_saved_during_calculation(
    client, app, post_headers, monkeypatch
):
    from sqlalchemy import update

    from app.listed import analytics as investment_analytics

    saved, _, _ = setup_investment(client, post_headers)
    action_id = add_distribution(app, saved, withholding_per_share=D("0.1"))
    endpoint = f"/api/listed/{saved['instrument_id']}"
    client.get(endpoint)
    calculate = investment_analytics.recognition_values
    corrected = False

    def concurrent_correction(action, quantity, today, amount=None):
        nonlocal corrected
        if not corrected:
            corrected = True
            with Session(app.state.database.engine) as other:
                other.exec(
                    update(CorporateActionCredit)
                    .where(CorporateActionCredit.corporate_action_id == action_id)
                    .values(amount=D("8.4"), note="Correção concorrente", reconciliation_status="confirmed", version=2)
                )
                other.commit()
        values, reason = calculate(action, quantity, today, amount)
        return (values[0], values[1], D("20")), reason

    monkeypatch.setattr(investment_analytics, "recognition_values", concurrent_correction)
    history = client.get(endpoint).json()["history"]
    assert D(history["summary"]["distributions_accounted"]) == D("8.4")
    with Session(app.state.database.engine) as db:
        credit = db.exec(select(CorporateActionCredit)).one()
        assert credit.amount == D("8.4") and credit.note == "Correção concorrente"
        assert credit.reconciliation_status == "confirmed" and credit.version == 2


def test_closure_tracks_sales_in_order_across_accounts_and_reopening():
    from app.listed.ledger import replay_dates

    rows = [
        trade("2025-01-02", "10", id=1),
        trade("2025-01-02", "5", account=2, id=2),
        trade("2025-01-10", "20", "sell", id=3),
        trade("2025-01-10", "10", "sell", account=2, id=4),
        trade("2025-01-10", "3", id=5),
        trade("2025-01-13", "1", "sell", id=6),
        trade("2025-01-14", "2", "sell", id=7),
    ]
    closed = set()
    _, snapshots = replay_dates(
        rows, [action("split", ratio=("2", "1"))], [date(2025, 1, 10), date(2025, 1, 14)], closed_trade_ids=closed
    )
    assert closed == {4, 7}
    assert snapshots[date(2025, 1, 10)].quantity == 3
    scoped = set()
    replay_dates(
        [t for t in rows if t.investment_account_id == 1],
        [action("split", ratio=("2", "1"))],
        [date(2025, 1, 14)],
        closed_trade_ids=scoped,
    )
    assert scoped == {3, 7}


def test_history_marks_closing_trade_and_recalculates_after_edit(client, post_headers):
    saved, payload, _ = setup_investment(client, post_headers)
    sale = client.post(
        "/api/listed/movements",
        headers=headers(client, post_headers),
        json={**payload, "submission_id": str(uuid4()), "trade_date": "2025-01-13", "operation_type": "sell"},
    ).json()
    endpoint = f"/api/listed/{saved['instrument_id']}"
    events = client.get(endpoint).json()["history"]["events"]
    assert [e["trade_id"] for e in events if e.get("position_closed")] == [sale["id"]]
    response = client.patch(
        f"/api/listed/movements/{sale['id']}",
        headers=headers(client, post_headers),
        json=edit_payload(sale, payload, operation_type="sell", trade_date="2025-01-13", quantity="5"),
    )
    assert response.status_code == 200
    assert not any(e.get("position_closed") for e in client.get(endpoint).json()["history"]["events"])


def test_bonuses_leave_whole_units_in_todays_quantity():
    # Fractions are dropped at each bonus, as custody does, never at the end.
    first = action("split", day="2025-02-01", ratio=("11", "10"))
    second = action("split", day="2025-03-01", ratio=("105", "100"))
    second.id = 2
    actions = [first, second]
    assert units_today(D("300"), actions, date(2025, 1, 2), date(2025, 4, 1)) == 346  # 330, then 346.5
    assert quantity_factor(actions, date(2025, 1, 2), date(2025, 4, 1)) * 300 == D("346.5")
    assert aggregate(replay([trade("2025-01-02", quantity="300")], actions, date(2025, 4, 1))).quantity == 346
    assert units_today(D("300"), actions, date(2025, 2, 1), date(2025, 4, 1)) == 315  # bought on the first event's day


def test_events_after_the_position_closed_are_chart_context_only(client, app, post_headers):
    saved, payload, _ = setup_investment(client, post_headers)  # 10 units on 2025-01-02
    sale = {**payload, "submission_id": str(uuid4()), "operation_type": "sell", "trade_date": "2025-01-06"}
    assert client.post("/api/listed/movements", headers=headers(client, post_headers), json=sale).status_code == 201

    class Source:
        def fetch(self, *args):
            return MarketSeries(
                "BRL",
                "America/Sao_Paulo",
                (MarketPrice(date(2025, 1, 9), D("25"), basis_date=date(2025, 1, 20)),),
                (
                    MarketEvent(
                        "dividend:after", "cash_distribution", date(2025, 1, 10), D("0.5"), "BRL", None, None, {}
                    ),
                    MarketEvent("split:after", "split", date(2025, 1, 15), None, None, D("2"), D("1"), {}),
                ),
            )

    assert synchronize_instrument(
        app.state.database, saved["instrument_id"], date(2025, 1, 2), date(2025, 1, 20), client=Source()
    )
    events = client.get(f"/api/listed/{saved['instrument_id']}").json()["history"]["events"]
    market = [e for e in events if e.get("market_only")]
    assert {e["type"] for e in market} == {"cash_distribution", "split"}
    dividend = next(e for e in market if e["type"] == "cash_distribution")
    assert "status" not in dividend and D(dividend["yield"]) == D("0.02")
    assert not any(e.get("status") for e in events)  # nothing owed to the investor
