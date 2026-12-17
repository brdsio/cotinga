from datetime import date
from decimal import Decimal
from uuid import uuid4

from sqlmodel import Session, select

from app.investments.evolution import (
    evolution_for,
    forget_evolution,
    instrument_returns,
    period_start,
    portfolio_evolution,
)
from app.models import (
    CorporateAction,
    CorporateActionCredit,
    DailyPrice,
    Instrument,
    InvestmentAccount,
    Movement,
    Portfolio,
)
from tests.conftest import register

D = Decimal


def same(value, expected):
    return abs(value - expected) < D("1e-12")


def _setup(client, app):
    portfolio = register(client).json()["portfolio"]["id"]
    with Session(app.state.database.engine) as db:
        user_id = client.get("/api/auth/me").json()["id"]
        stock = Instrument(market="B3", ticker="ABCD3", instrument_type="STOCK")
        account = InvestmentAccount(user_id=user_id, default_currency="BRL")
        db.add_all([stock, account])
        db.commit()
        return user_id, portfolio, stock.id, account.id


def _trade(user_id, portfolio, account, instrument, day, kind, quantity, price, fees="0"):
    return Movement(
        user_id=user_id,
        instrument_id=instrument,
        portfolio_id=portfolio,
        investment_account_id=account,
        submission_id=str(uuid4()),
        movement_date=date.fromisoformat(day),
        movement_type=kind,
        quantity=D(quantity),
        unit_price=D(price),
        fees=D(fees),
    )


def _close(instrument, day, close):
    return DailyPrice(
        instrument_id=instrument,
        trading_date=date.fromisoformat(day),
        close=D(close),
        currency="BRL",
        source="fixture",
        adjustment_basis="unadjusted",
    )


def _points(app, user_id, portfolio=None, today=date(2025, 1, 8)):
    with Session(app.state.database.engine) as db:
        report = portfolio_evolution(db, user_id, portfolio, today=today)
    return {point.day.isoformat(): point for point in report.points}, report


def test_a_contribution_moves_the_value_but_not_the_quota(client, app):
    user_id, portfolio, stock, account = _setup(client, app)
    with Session(app.state.database.engine) as db:
        db.add_all(
            [
                # d0: R$ 100 mil in; d1: worth R$ 101 mil; d2: R$ 100 mil more, all worth R$ 202 mil.
                _trade(user_id, portfolio, account, stock, "2025-01-02", "buy", "1000", "100"),
                _trade(user_id, portfolio, account, stock, "2025-01-06", "buy", "1000", "100"),
                _close(stock, "2025-01-02", "100"),
                _close(stock, "2025-01-03", "101"),
                _close(stock, "2025-01-06", "101"),
            ]
        )
        db.commit()
    points, _ = _points(app, user_id, today=date(2025, 1, 6))
    d0, d1, d2 = points["2025-01-02"], points["2025-01-03"], points["2025-01-06"]
    assert (d0.invested, d0.market_value, d0.quota) == (100000, 100000, 1)
    assert (d1.invested, d1.market_value, d1.quota) == (100000, 101000, D("1.01"))
    assert d2.invested == 200000 and d2.market_value == 202000 and d2.purchases == 100000
    assert (d1.result, d2.result) == (1000, 2000)
    # R$ 1 mil gained on R$ 201 mil at work: the new money from its purchase price.
    assert same(d2.quota, D("1.01") * (1 + D(1000) / D(201000)))


def test_sales_and_splits_do_not_move_the_quota_and_distributions_count_on_the_ex_date(client, app):
    user_id, portfolio, stock, account = _setup(client, app)
    with Session(app.state.database.engine) as db:
        split = CorporateAction(
            instrument_id=stock,
            event_type="split",
            source="fixture",
            source_event_id="split",
            raw_data="{}",
            effective_date=date(2025, 1, 6),
            ex_date=date(2025, 1, 6),
            ratio_numerator=D("2"),
            ratio_denominator=D("1"),
            currency="BRL",
        )
        db.add_all(
            [
                split,
                _trade(user_id, portfolio, account, stock, "2025-01-02", "buy", "100", "10"),
                _close(stock, "2025-01-02", "10"),
                # No close on 03/01: the 02/01 one is carried.
                _close(stock, "2025-01-06", "5"),
                # Sold at the close: the cost leaves "invested", the quota stays.
                _trade(user_id, portfolio, account, stock, "2025-01-07", "sell", "200", "5"),
                _close(stock, "2025-01-07", "5"),
                _close(stock, "2025-01-08", "5"),  # The payment day has a price: it is on the series.
            ]
        )
        db.commit()
        action = CorporateAction(
            instrument_id=stock,
            event_type="cash_distribution",
            distribution_type="dividend",
            source="fixture",
            source_event_id="div",
            raw_data="{}",
            ex_date=date(2025, 1, 7),
            payment_date=date(2025, 1, 8),
            amount_per_share=D("0.10"),
            currency="BRL",
        )
        db.add(action)
        db.commit()
        db.add(
            CorporateActionCredit(
                corporate_action_id=action.id,
                portfolio_id=portfolio,
                investment_account_id=account,
                credited_date=date(2025, 1, 8),
                amount=D("20"),
                gross_amount=D("20"),
                withholding=D("0"),
                eligible_quantity=D("200"),
                currency="BRL",
                reconciliation_status="confirmed",
            )
        )
        db.commit()
    points, _ = _points(app, user_id)
    assert points["2025-01-03"].market_value == 1000 and points["2025-01-03"].quota == 1
    split_day = points["2025-01-06"]
    assert split_day.market_value == 1000 and split_day.invested == 1000 and split_day.quota == 1
    sold = points["2025-01-07"]
    assert sold.market_value == 0 and sold.invested == 0 and sold.sales == 1000
    # Ex-date on the day of the sale: owed for the units held before it, so it
    # counts that day, not on the payment after selling out. The close did not
    # drop by it: R$ 20 gained on the R$ 980 left in the stock.
    assert sold.distributions == 20 and same(sold.quota, 1 + D(20) / D(980))
    assert points["2025-01-08"].distributions == 0 and points["2025-01-08"].quota == sold.quota
    # R$ 1.000 in, R$ 1.000 and R$ 20 out: R$ 20 more than was put in.
    assert sold.applied == -20 and sold.result == 20


def test_a_distribution_while_holding_is_a_gain(client, app):
    user_id, portfolio, stock, account = _setup(client, app)
    with Session(app.state.database.engine) as db:
        db.add_all(
            [
                _trade(user_id, portfolio, account, stock, "2025-01-02", "buy", "100", "10"),
                _close(stock, "2025-01-02", "10"),
                _close(stock, "2025-01-03", "10"),
            ]
        )
        action = CorporateAction(
            instrument_id=stock,
            event_type="cash_distribution",
            distribution_type="dividend",
            source="fixture",
            source_event_id="div",
            raw_data="{}",
            ex_date=date(2025, 1, 3),
            payment_date=date(2025, 1, 3),
            amount_per_share=D("0.10"),
            currency="BRL",
        )
        db.add(action)
        db.commit()
        db.add(
            CorporateActionCredit(
                corporate_action_id=action.id,
                portfolio_id=portfolio,
                investment_account_id=account,
                credited_date=date(2025, 1, 3),
                amount=D("10"),
                gross_amount=D("10"),
                withholding=D("0"),
                eligible_quantity=D("100"),
                currency="BRL",
                reconciliation_status="confirmed",
            )
        )
        db.commit()
    points, _ = _points(app, user_id, today=date(2025, 1, 3))
    # The close did not drop by the R$ 0,10: R$ 10 on the R$ 990 left in the stock.
    assert same(points["2025-01-03"].quota, 1 + D(10) / D(990))


def test_fees_are_a_loss_and_each_portfolio_has_its_own_quota(client, app):
    user_id, portfolio, stock, account = _setup(client, app)
    with Session(app.state.database.engine) as db:
        other = Portfolio(user_id=user_id, name="Cônjuge", normalized_name="cônjuge")
        db.add(other)
        db.commit()
        other_id = other.id
        db.add_all(
            [
                _trade(user_id, portfolio, account, stock, "2025-01-02", "buy", "100", "10", fees="10"),
                _trade(user_id, other_id, account, stock, "2025-01-02", "buy", "100", "5"),
                _close(stock, "2025-01-02", "10"),
            ]
        )
        db.commit()
    mine, _ = _points(app, user_id, portfolio, today=date(2025, 1, 2))
    theirs, _ = _points(app, user_id, other_id, today=date(2025, 1, 2))
    everyone, _ = _points(app, user_id, today=date(2025, 1, 2))
    assert mine["2025-01-02"].invested == 1010 and same(mine["2025-01-02"].quota, 1 - D(10) / D(1010))
    assert theirs["2025-01-02"].quota == 2
    # All portfolios: the flows summed, not an average of the quotas.
    assert same(everyone["2025-01-02"].quota, 1 + D(490) / D(1510))


def test_the_route_refuses_another_users_portfolio(client, app):
    register(client)
    assert client.get("/api/portfolio/evolution").json()["points"] == []
    assert client.get("/api/portfolio/evolution", params={"portfolio_id": 9999}).status_code == 404


def test_the_ex_date_drop_is_offset_by_the_distribution_still_to_be_paid(client, app):
    user_id, portfolio, stock, account = _setup(client, app)
    with Session(app.state.database.engine) as db:
        db.add_all(
            [
                _trade(user_id, portfolio, account, stock, "2025-01-02", "buy", "100", "10"),
                # A R$ 1 dividend: the price drops from 10 to 9 on the ex-date.
                _close(stock, "2025-01-02", "10"),
                _close(stock, "2025-01-03", "9"),
                _close(stock, "2025-01-06", "9"),
                CorporateAction(
                    instrument_id=stock,
                    event_type="cash_distribution",
                    distribution_type="dividend",
                    source="fixture",
                    source_event_id="div",
                    raw_data="{}",
                    ex_date=date(2025, 1, 3),
                    payment_date=date(2025, 1, 20),
                    amount_per_share=D("1"),
                    currency="BRL",
                ),
            ]
        )
        db.commit()
    points, _ = _points(app, user_id, today=date(2025, 1, 6))
    assert points["2025-01-03"].distributions == 100
    assert points["2025-01-03"].quota == 1 and points["2025-01-06"].quota == 1
    assert points["2025-01-03"].result == 0
    # Both lines of the chart drop by the distribution: no loss between them.
    assert (points["2025-01-02"].applied, points["2025-01-02"].market_value) == (1000, 1000)
    assert (points["2025-01-03"].applied, points["2025-01-03"].market_value) == (900, 900)


def test_the_quota_of_a_single_stock_is_its_adjusted_price_return(client, app):
    """A large distribution with the stock moving on the ex-date: the quota
    follows close ex / (close cum − distribution), as Economática adjusts."""
    user_id, portfolio, stock, account = _setup(client, app)
    with Session(app.state.database.engine) as db:
        db.add_all(
            [
                _trade(user_id, portfolio, account, stock, "2025-01-02", "buy", "100", "8.31"),
                _close(stock, "2025-01-02", "8.31"),
                _close(stock, "2025-01-03", "6.09"),
                _close(stock, "2025-01-06", "6.30"),
                CorporateAction(
                    instrument_id=stock,
                    event_type="cash_distribution",
                    distribution_type="dividend",
                    source="fixture",
                    source_event_id="div",
                    raw_data="{}",
                    ex_date=date(2025, 1, 3),
                    payment_date=date(2025, 1, 20),
                    amount_per_share=D("2.42"),
                    currency="BRL",
                ),
            ]
        )
        db.commit()
    points, _ = _points(app, user_id, today=date(2025, 1, 6))
    ex, after = points["2025-01-03"], points["2025-01-06"]
    adjusted = D("6.09") / (D("8.31") - D("2.42"))
    assert same(ex.quota, adjusted)
    assert same(after.quota, adjusted * D("6.30") / D("6.09"))
    # R$ 831 in, R$ 242 out on the ex-date: the distance to the market value
    # is the result of the day, the stock above its theoretical ex price.
    assert ex.applied == 589 and ex.market_value == 609 and ex.result == 20


def test_a_distribution_reinvested_is_not_new_money(client, app):
    user_id, portfolio, stock, account = _setup(client, app)
    with Session(app.state.database.engine) as db:
        db.add_all(
            [
                _trade(user_id, portfolio, account, stock, "2025-01-02", "buy", "100", "10"),
                # The R$ 100 received buys 10 more units at 10.
                _trade(user_id, portfolio, account, stock, "2025-01-06", "buy", "10", "10"),
                _close(stock, "2025-01-02", "11"),
                _close(stock, "2025-01-03", "10"),
                _close(stock, "2025-01-06", "10"),
                CorporateAction(
                    instrument_id=stock,
                    event_type="cash_distribution",
                    distribution_type="dividend",
                    source="fixture",
                    source_event_id="div",
                    raw_data="{}",
                    ex_date=date(2025, 1, 3),
                    payment_date=date(2025, 1, 6),
                    amount_per_share=D("1"),
                    currency="BRL",
                ),
            ]
        )
        db.commit()
    points, _ = _points(app, user_id, today=date(2025, 1, 6))
    # Back to the R$ 1.000 first put in; the R$ 100 gained on the first day stays.
    assert points["2025-01-06"].applied == 1000 and points["2025-01-06"].market_value == 1100
    assert points["2025-01-06"].result == 100


def test_a_distribution_paid_but_not_credited_yet_counts_from_the_events_and_nothing_is_written(client, app):
    """The page reads: a payment the syncs have not credited yet is valued
    from the units held at the ex-date, and no credit appears afterwards."""
    user_id, portfolio, stock, account = _setup(client, app)
    with Session(app.state.database.engine) as db:
        db.add_all(
            [
                _trade(user_id, portfolio, account, stock, "2025-01-02", "buy", "100", "10"),
                _close(stock, "2025-01-02", "10"),
                _close(stock, "2025-01-03", "9"),
                _close(stock, "2025-01-06", "9"),
                CorporateAction(
                    instrument_id=stock,
                    event_type="cash_distribution",
                    distribution_type="dividend",
                    source="fixture",
                    source_event_id="div",
                    raw_data="{}",
                    ex_date=date(2025, 1, 3),
                    payment_date=date(2025, 1, 6),
                    amount_per_share=D("1"),
                    currency="BRL",
                ),
            ]
        )
        db.commit()
    points, _ = _points(app, user_id, today=date(2025, 1, 6))
    assert points["2025-01-03"].distributions == 100 and points["2025-01-06"].quota == 1
    with Session(app.state.database.engine) as db:
        assert db.exec(select(CorporateActionCredit)).all() == []


def test_a_manual_receipt_on_a_superseded_event_stands_alone(client, app):
    user_id, portfolio, stock, account = _setup(client, app)
    with Session(app.state.database.engine) as db:
        db.add_all(
            [
                _trade(user_id, portfolio, account, stock, "2025-01-02", "buy", "100", "10"),
                _close(stock, "2025-01-02", "10"),
                _close(stock, "2025-01-03", "9"),
            ]
        )
        old = CorporateAction(
            instrument_id=stock,
            event_type="cash_distribution",
            distribution_type="dividend",
            source="yahoo",
            source_event_id="old",
            raw_data="{}",
            ex_date=date(2025, 1, 3),
            payment_date=date(2025, 1, 10),
            amount_per_share=D("0.9"),
            currency="BRL",
            status="superseded",
        )
        official = CorporateAction(
            instrument_id=stock,
            event_type="cash_distribution",
            distribution_type="dividend",
            source="b3_notice",
            source_event_id="new",
            raw_data="{}",
            ex_date=date(2025, 1, 3),
            payment_date=date(2025, 1, 10),
            amount_per_share=D("1"),
            currency="BRL",
        )
        db.add_all([old, official])
        db.commit()
        db.add(
            CorporateActionCredit(
                corporate_action_id=old.id,
                portfolio_id=portfolio,
                investment_account_id=account,
                credited_date=date(2025, 1, 10),
                amount=D("95"),
                gross_amount=D("95"),
                withholding=D("0"),
                eligible_quantity=D("100"),
                currency="BRL",
                reconciliation_status="confirmed",
            )
        )
        db.commit()
    points, _ = _points(app, user_id, today=date(2025, 1, 3))
    # The corrected receipt (R$ 95), not the official event on top of it.
    assert points["2025-01-03"].distributions == 95


def test_period_start_follows_the_screen_rule():
    assert period_start(date(2026, 11, 20), "1m") == date(2026, 10, 21)
    assert period_start(date(2026, 11, 20), "12m") == date(2025, 11, 21)
    assert period_start(date(2026, 3, 31), "1m") == date(2026, 3, 1)
    assert period_start(date(2026, 11, 20), "ytd") == date(2026, 1, 1)
    assert period_start(date(2026, 11, 20), "all") is None


def test_a_period_brings_its_points_and_the_one_before_them(client, app):
    user_id, portfolio, stock, account = _setup(client, app)
    with Session(app.state.database.engine) as db:
        db.add_all(
            [
                _trade(user_id, portfolio, account, stock, "2024-11-04", "buy", "100", "10"),
                _close(stock, "2024-11-04", "10"),
                _close(stock, "2025-01-02", "11"),
                _close(stock, "2025-01-08", "12"),
            ]
        )
        db.commit()
    whole = client.get("/api/portfolio/evolution").json()
    assert whole["since"] is None and whole["points"][0]["day"] == "2024-11-04"
    month = client.get("/api/portfolio/evolution", params={"period": "1m"}).json()
    last = whole["points"][-1]["day"]
    start = period_start(date.fromisoformat(last), "1m").isoformat()
    assert month["since"] == start
    first_in = next(i for i, point in enumerate(whole["points"]) if point["day"] >= start)
    assert month["points"] == whole["points"][first_in - 1 :]
    assert client.get("/api/portfolio/evolution", params={"period": "2w"}).status_code == 422


def test_the_cache_serves_the_same_result_and_a_new_trade_refreshes_it(client, app):
    user_id, portfolio, stock, account = _setup(client, app)
    forget_evolution()
    with Session(app.state.database.engine) as db:
        db.add_all(
            [
                _trade(user_id, portfolio, account, stock, "2025-01-02", "buy", "100", "10"),
                _close(stock, "2025-01-02", "10"),
            ]
        )
        db.commit()
    with Session(app.state.database.engine) as db:
        first = evolution_for(db, user_id, today=date(2025, 1, 2))
        again = evolution_for(db, user_id, today=date(2025, 1, 2))
    assert again is first  # The same object: nothing was computed again.
    with Session(app.state.database.engine) as db:
        db.add(_trade(user_id, portfolio, account, stock, "2025-01-02", "buy", "100", "10"))
        db.commit()
    with Session(app.state.database.engine) as db:
        fresh = evolution_for(db, user_id, today=date(2025, 1, 2))
    assert fresh is not first and fresh.points[0].invested == 2000


def test_an_investments_return_is_its_quota_alone_and_closed_positions_show_it(client, app):
    user_id, portfolio, stock, account = _setup(client, app)
    with Session(app.state.database.engine) as db:
        other = Instrument(market="B3", ticker="WXYZ3", instrument_type="STOCK")
        db.add(other)
        db.commit()
        db.add_all(
            [
                # R$ 1 mil gains 10%, then R$ 9 mil more gain nothing and all is sold.
                _trade(user_id, portfolio, account, stock, "2025-01-02", "buy", "10", "100"),
                _trade(user_id, portfolio, account, stock, "2025-01-06", "buy", "90", "110"),
                _trade(user_id, portfolio, account, stock, "2025-01-07", "sell", "100", "110"),
                _close(stock, "2025-01-02", "100"),
                _close(stock, "2025-01-03", "110"),
                _close(stock, "2025-01-06", "110"),
                _close(stock, "2025-01-07", "110"),
                # Another stock in the same portfolio halves: not this investment's.
                _trade(user_id, portfolio, account, other.id, "2025-01-02", "buy", "100", "10"),
                _close(other.id, "2025-01-02", "10"),
                _close(other.id, "2025-01-07", "5"),
            ]
        )
        db.commit()
        gross, net = instrument_returns(db, user_id, stock, portfolio, account, today=date(2025, 1, 8))
    # 10%, whatever came in later; the result over what was bought is 1%.
    assert same(gross, D("0.1")) and gross == net
    closed = {item["ticker"]: item for item in client.get("/api/positions/closed").json()}
    assert D(closed["ABCD3"]["result"]) == 100 and same(D(closed["ABCD3"]["result_percentage"]), D("0.1"))
    # The page of the investment says the same.
    details = client.get(f"/api/listed/{stock}").json()
    assert same(D(details["history"]["summary"]["result_percentage"]), D("0.1"))


def test_a_strip_measures_its_investments_together(client, app):
    user_id, portfolio, stock, account = _setup(client, app)
    with Session(app.state.database.engine) as db:
        other = Instrument(market="B3", ticker="WXYZ3", instrument_type="STOCK")
        db.add(other)
        db.commit()
        db.add_all(
            [
                # ABCD3: R$ 1 mil, up 10% on 06/01; WXYZ3: R$ 1 mil more, flat.
                _trade(user_id, portfolio, account, stock, "2025-01-02", "buy", "10", "100"),
                _close(stock, "2025-01-02", "100"),
                _close(stock, "2025-01-03", "100"),
                _close(stock, "2025-01-06", "110"),
                _trade(user_id, portfolio, account, other.id, "2025-01-03", "buy", "100", "10"),
                _close(other.id, "2025-01-03", "10"),
                _close(other.id, "2025-01-06", "10"),
            ]
        )
        db.commit()
        other_id = other.id
    both = client.get("/api/portfolio/returns", params={"instrument_id": [stock, other_id]}).json()
    one = client.get("/api/portfolio/returns", params={"instrument_id": [stock]}).json()
    # Alone, ABCD3 returned 10%; together, its R$ 100 were earned on R$ 2 mil.
    assert same(D(one["result_percentage"]), D("0.1")) and same(D(both["result_percentage"]), D("0.05"))
    assert client.get("/api/portfolio/returns").json() == {"result_percentage": None, "net_result_percentage": None}


def test_the_series_ends_on_the_latest_price_not_on_the_calendar(client, app):
    user_id, portfolio, stock, account = _setup(client, app)
    with Session(app.state.database.engine) as db:
        db.add_all(
            [
                _trade(user_id, portfolio, account, stock, "2025-01-02", "buy", "100", "10"),
                _close(stock, "2025-01-02", "10"),
                _close(stock, "2025-01-03", "11"),
            ]
        )
        db.commit()
    # A week without prices: the Resumo says 03/01 until a round brings more.
    points, report = _points(app, user_id, today=date(2025, 1, 10))
    assert max(points) == "2025-01-03" and report.through == date(2025, 1, 3)
    assert points["2025-01-03"].market_value == 1100
