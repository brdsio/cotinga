from datetime import date
from decimal import Decimal
from uuid import uuid4

from sqlmodel import Session

from app.models import CorporateAction, CorporateActionCredit, Instrument, InvestmentAccount, Movement, Portfolio, User
from app.reports.income_tax import darf_due_date, run_instrument
from tests.conftest import register

D = Decimal


def move(day, kind, quantity, price, fees="0", account=1, withholding="0", id=None):
    return Movement(
        id=id,
        user_id=1,
        instrument_id=1,
        portfolio_id=1,
        investment_account_id=account,
        submission_id=str(uuid4()),
        movement_date=date.fromisoformat(day),
        movement_type=kind,
        quantity=D(quantity),
        unit_price=D(price),
        fees=D(fees),
        withholding_tax=D(withholding),
    )


def test_average_cost_is_the_cpfs_across_platforms():
    run = run_instrument(
        1,
        [
            move("2025-01-02", "buy", "100", "10", account=1),
            move("2025-01-03", "buy", "100", "20", account=2),
            move("2025-02-03", "sell", "50", "18", account=1),
        ],
        [],
        2025,
    )
    # 15 average on both platforms together, not 10 on the platform that sold.
    [sale] = run.realizations
    assert (sale.cost, sale.sale_value, sale.result) == (750, 900, 150)
    assert run.snapshots[2025] == (150, 2250)


def test_day_trade_is_matched_on_the_platform_and_kept_out_of_the_average():
    run = run_instrument(
        1,
        [
            move("2025-01-02", "buy", "100", "10"),
            move("2025-03-10", "buy", "300", "20", fees="3"),
            move("2025-03-10", "sell", "200", "21", fees="2"),
        ],
        [],
        2025,
    )
    day_trade = next(item for item in run.realizations if item.day_trade)
    assert day_trade.quantity == 200 and day_trade.sale_value == 4198 and day_trade.cost == 4002
    # The 100 left of the purchase join the average: (1000 + 2001) / 200.
    assert not [item for item in run.realizations if not item.day_trade]
    assert run.snapshots[2025] == (200, 3001)
    assert run.gross_sales == {}


def test_same_day_trades_on_different_platforms_are_not_day_trade():
    run = run_instrument(
        1,
        [
            move("2025-01-02", "buy", "100", "10", account=1),
            move("2025-03-10", "buy", "100", "20", account=2),
            move("2025-03-10", "sell", "100", "21", account=1),
        ],
        [],
        2025,
    )
    [sale] = run.realizations
    assert not sale.day_trade and sale.cost == 1500 and run.gross_sales[date(2025, 3, 1)] == 2100


def test_bonus_shares_enter_at_zero_cost_and_are_reported():
    bonus = CorporateAction(
        id=1,
        instrument_id=1,
        event_type="stock_bonus",
        source="fixture",
        source_event_id="b",
        raw_data="{}",
        effective_date=date(2025, 2, 3),
        ratio_numerator=D("1.1"),
        ratio_denominator=D("1"),
    )
    run = run_instrument(1, [move("2025-01-02", "buy", "105", "10")], [bonus], 2025)
    assert run.snapshots[2025] == (115, 1050) and run.bonuses == [date(2025, 2, 3)]


def test_a_short_sale_realizes_when_bought_back():
    run = run_instrument(1, [move("2025-01-02", "sell", "100", "10"), move("2025-02-03", "buy", "100", "8")], [], 2025)
    [cover] = run.realizations
    assert cover.day == date(2025, 2, 3) and cover.result == 200


def test_darf_is_due_on_the_last_session_of_the_next_month():
    assert darf_due_date(date(2026, 6, 1)) == date(2026, 7, 31)
    assert darf_due_date(date(2025, 11, 1)) == date(2025, 12, 30)  # 31/12 has no session


def _setup(client, app):
    portfolio = register(client).json()["portfolio"]["id"]
    with Session(app.state.database.engine) as db:
        user_id = client.get("/api/auth/me").json()["id"]
        stock = Instrument(market="B3", ticker="ABCD3", instrument_type="STOCK")
        fund = Instrument(market="B3", ticker="FUND11", instrument_type="FII")
        unknown = Instrument(market="B3", ticker="WXYZ3")
        accounts = [
            InvestmentAccount(user_id=user_id, default_currency="BRL"),
            InvestmentAccount(user_id=user_id, default_currency="BRL"),
        ]
        db.add_all([stock, fund, unknown, *accounts])
        db.commit()
        ids = stock.id, fund.id, unknown.id, accounts[0].id, accounts[1].id
    return user_id, portfolio, ids


def _trade(user_id, portfolio, account, instrument, day, kind, quantity, price, withholding="0"):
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
        withholding_tax=D(withholding),
    )


def test_monthly_assessment_exemption_losses_withholding_and_darf(client, app):
    user_id, portfolio, (stock, fund, unknown, first, second) = _setup(client, app)
    t = lambda *args, **kw: _trade(user_id, portfolio, *args, **kw)  # noqa: E731
    with Session(app.state.database.engine) as db:
        db.add_all(
            [
                t(first, stock, "2025-01-02", "buy", "3000", "10"),
                t(second, stock, "2025-01-02", "buy", "1000", "10"),
                # February: R$ 15 mil sold, a R$ 5 mil gain, exempt.
                t(first, stock, "2025-02-10", "sell", "1000", "15"),
                # March: a R$ 2 mil loss under R$ 20 mil still counts.
                t(second, stock, "2025-03-10", "sell", "1000", "8"),
                # April: R$ 24 mil sold, R$ 14 mil gain, minus the R$ 2 mil loss: 12.000 x 15% = 1.800, minus IRRF 1,20.
                t(first, stock, "2025-04-10", "sell", "1000", "24", withholding="1.20"),
                # FII: its own pool at 20%, swing or day trade.
                t(first, fund, "2025-05-05", "buy", "10", "100"),
                t(first, fund, "2025-06-05", "sell", "5", "110"),
                t(first, fund, "2025-07-07", "sell", "5", "120"),
                t(first, unknown, "2025-08-01", "buy", "1", "10"),
            ]
        )
        action = CorporateAction(
            instrument_id=stock,
            event_type="cash_distribution",
            distribution_type="jcp",
            source="fixture",
            source_event_id="jcp",
            raw_data="{}",
            ex_date=date(2025, 9, 1),
            payment_date=date(2025, 9, 20),
            amount_per_share=D("1"),
            withholding_per_share=D("0.15"),
            currency="BRL",
        )
        db.add(action)
        db.commit()
        db.add(
            CorporateActionCredit(
                corporate_action_id=action.id,
                portfolio_id=portfolio,
                investment_account_id=first,
                credited_date=date(2025, 9, 20),
                amount=D("850"),
                gross_amount=D("1000"),
                withholding=D("150"),
                eligible_quantity=D("1000"),
                currency="BRL",
                reconciliation_status="confirmed",
            )
        )
        db.commit()
    report = client.get("/api/taxes", params={"year": 2025}).json()
    months = {item["month"][:7]: item for item in report["months"]}
    february, march, april = months["2025-02"], months["2025-03"], months["2025-04"]
    assert february["exempt"] and D(february["exempt_gain"]) == 5000 and D(february["darf"]) == 0
    assert march["exempt"] and D(march["loss_after"]) == 2000
    assert not april["exempt"] and D(april["tax"]) == 1800 and D(april["darf"]) == D("1798.80")
    assert april["due_date"] == "2025-05-30" and D(april["loss_after"]) == 0
    # Each return sheet gets its own carried loss and IRRF.
    [common] = april["pools"]
    assert common["pool"] == "common" and D(common["loss_before"]) == 2000 and D(common["loss_used"]) == 2000
    assert D(common["withholding"]) == D("1.20")
    # June: 50 x 20% = 10, paid; July: 100 x 20% = 20.
    assert D(months["2025-06"]["darf"]) == 10 and D(months["2025-07"]["darf"]) == 20
    assert [item["pool"] for item in months["2025-06"]["pools"]] == ["fii"]
    assert D(report["exempt_stock_gains"]) == 5000
    [holding] = report["holdings"]
    assert holding["ticker"] == "ABCD3" and D(holding["quantity"]) == 1000 and D(holding["cost"]) == 10000
    assert D(holding["previous_quantity"]) == 0
    [jcp] = report["incomes"]
    assert jcp["kind"] == "jcp" and D(jcp["gross"]) == 1000 and D(jcp["withholding"]) == 150 and D(jcp["net"]) == 850
    assert [item["ticker"] for item in report["unclassified"]] == ["WXYZ3"]


def test_a_darf_under_ten_reais_waits_for_the_next_month(client, app):
    user_id, portfolio, (stock, fund, *_rest, first, _second) = _setup(client, app)
    t = lambda *args, **kw: _trade(user_id, portfolio, *args, **kw)  # noqa: E731
    with Session(app.state.database.engine) as db:
        db.add_all(
            [
                t(first, fund, "2025-01-02", "buy", "10", "100"),
                t(first, fund, "2025-02-03", "sell", "4", "105"),
                t(first, fund, "2025-03-03", "sell", "6", "110"),
            ]
        )
        db.commit()
    months = {item["month"][:7]: item for item in client.get("/api/taxes", params={"year": 2025}).json()["months"]}
    assert D(months["2025-02"]["darf"]) == 0 and D(months["2025-02"]["carried"]) == 4
    assert D(months["2025-03"]["previous_darf"]) == 4 and D(months["2025-03"]["darf"]) == 16


def test_movements_exist_only_after_the_first_one(client, app):
    user_id, portfolio, (_stock, fund, *_rest, first, _second) = _setup(client, app)
    assert client.get("/api/movements/exists").json() == {"exists": False}
    with Session(app.state.database.engine) as db:
        db.add(_trade(user_id, portfolio, first, fund, "2025-01-02", "buy", "10", "100"))
        db.commit()
    assert client.get("/api/movements/exists").json() == {"exists": True}


def test_a_future_year_is_refused(client):
    register(client)
    assert client.get("/api/taxes", params={"year": date.today().year + 1}).status_code == 422


def test_each_portfolio_is_its_own_taxpayer(client, app):
    user_id, first_portfolio, (stock, *_rest, first, _second) = _setup(client, app)
    with Session(app.state.database.engine) as db:
        second_portfolio = Portfolio(user_id=user_id, name="Cônjuge", normalized_name="cônjuge")
        db.add(second_portfolio)
        db.commit()
        second_portfolio_id = second_portfolio.id
        db.add_all(
            [
                # R$ 15 mil sold in each portfolio: R$ 30 mil for the user, but each
                # person stays under the R$ 20 mil exemption.
                _trade(user_id, first_portfolio, first, stock, "2025-01-02", "buy", "1000", "10"),
                _trade(user_id, first_portfolio, first, stock, "2025-02-10", "sell", "1000", "15"),
                _trade(user_id, second_portfolio_id, first, stock, "2025-01-02", "buy", "1000", "20"),
                _trade(user_id, second_portfolio_id, first, stock, "2025-02-10", "sell", "1000", "15"),
            ]
        )
        db.commit()
    mine = client.get("/api/taxes", params={"year": 2025}).json()
    theirs = client.get("/api/taxes", params={"year": 2025, "portfolio_id": second_portfolio_id}).json()
    assert mine["portfolio_id"] == first_portfolio and theirs["portfolio_id"] == second_portfolio_id
    feb_mine = next(m for m in mine["months"] if m["month"].startswith("2025-02"))
    feb_theirs = next(m for m in theirs["months"] if m["month"].startswith("2025-02"))
    # The average cost is each person's: R$ 10 and R$ 20, not R$ 15.
    assert feb_mine["exempt"] and D(feb_mine["exempt_gain"]) == 5000 and D(feb_mine["darf"]) == 0
    assert D(feb_theirs["result"]) == -5000 and D(feb_theirs["loss_after"]) == 5000
    assert mine["losses"] == [] and [item["pool"] for item in theirs["losses"]] == ["common"]


def test_another_users_portfolio_is_not_found(client, app):
    register(client)
    with Session(app.state.database.engine) as db:
        other = User(name="Bia", email="bia@example.com", password_hash="x")
        db.add(other)
        db.commit()
        portfolio = Portfolio(user_id=other.id, name="Bia", normalized_name="bia")
        db.add(portfolio)
        db.commit()
        portfolio_id = portfolio.id
    assert client.get("/api/taxes", params={"portfolio_id": portfolio_id}).status_code == 404
