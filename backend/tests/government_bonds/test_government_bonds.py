from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal
from types import SimpleNamespace

import pyarrow as pa
import pytest
from sqlmodel import Session, select

from app.government_bonds.ledger import (
    BondLedgerError,
    available,
    custody_rate,
    figures,
    replay,
    sale_estimate,
    semiannual_charge_days,
)
from app.government_bonds.sync import synchronize_bond
from app.market.calendar import B3
from app.models import Instrument, Movement
from app.security import CSRF_COOKIE_NAME
from app.sources.tesouro_direto import (
    PAYMENT_SCHEMA,
    PRICE_SCHEMA,
    BondEntry,
    Payments,
    TesouroData,
    coupon_dates,
    installment_dates,
    parse_code,
    parse_payments,
    parse_prices,
)
from tests.conftest import register

IPCA_JS = "Tesouro IPCA+ com Juros Semestrais"
PRE = "Tesouro Prefixado"
PRE_JS = "Tesouro Prefixado com Juros Semestrais"
SELIC = "Tesouro Selic"
EDUCA = "Tesouro Educa+"


def sessions(start: date, end: date) -> list[date]:
    days, day = [], start
    while day <= end:
        if B3.is_session(day):
            days.append(day)
        day += timedelta(days=1)
    return days


def movement(
    day: date,
    quantity: str,
    price: str,
    kind: str = "bond_purchase",
    *,
    id: int,
    portfolio: int = 1,
    account: int = 1,
    fees: str = "0",
    tax: str = "0",
    iof: str = "0",
) -> Movement:
    return Movement(
        id=id,
        user_id=1,
        instrument_id=1,
        portfolio_id=portfolio,
        investment_account_id=account,
        submission_id=str(id),
        movement_date=day,
        movement_type=kind,
        quantity=Decimal(quantity),
        unit_price=Decimal(price),
        fees=Decimal(fees),
        withholding_tax=Decimal(tax),
        iof=Decimal(iof),
    )


def flat(start: date, end: date, price: str = "1000") -> dict[date, Decimal]:
    return {day: Decimal(price) for day in sessions(start, end)}


# Files and catalog ----------------------------------------------------------------


def csv_bytes(*rows: str) -> bytes:
    return ("\r\n".join(rows) + "\r\n").encode("latin-1")


def test_files_are_read_with_decimal_comma_and_bonds_named_by_year():
    prices = parse_prices(
        csv_bytes(
            "Tipo Titulo;Data Vencimento;Data Base;Taxa Compra Manha;Taxa Venda Manha;PU Compra Manha;PU Venda Manha;PU Base Manha",
            "Tesouro Selic;07/03/2013;02/01/2012;0,05;0,06;5000,10;4999,90;4999,90",
            "Tesouro Selic;08/03/2013;02/01/2012;0,05;0,06;5000,10;4999,90;4999,90",
            "Tesouro IPCA+ com Juros Semestrais;15/05/2045;03/01/2012;5,90;6,00;0,00;1.950,25;1950,25",
            # The same day twice: the last row stands.
            "Tesouro IPCA+ com Juros Semestrais;15/05/2045;03/01/2012;5,90;6,00;0,00;1950,30;1950,30",
        )
    )
    assert prices.num_rows == 3
    payments = parse_payments(
        csv_bytes(
            "Tipo Titulo;Vencimento do Titulo;Data Resgate;PU;Quantidade;Valor",
            "Tesouro Educa+;15/12/2030;15/01/2026;76,419292;10,00;764,19",
            "Tesouro Educa+;15/12/2030;15/12/2030;80,000000;10,00;800,00",
        )
    )
    assert prices.column("sell_price").to_pylist() == ["1950.3", "4999.9", "4999.9"]
    # Thousands separators are dropped; a zero buy price is kept (read as "not offered").
    assert prices.column("buy_price").to_pylist()[0] == "0"
    assert payments.column("amount").to_pylist() == ["76.419292", "80"]


def test_catalog_search_quotes_and_payments(tmp_path):
    data = TesouroData(tmp_path)
    rows = [
        {
            "bond_type": SELIC,
            "maturity": date(2013, 3, 7),
            "day": date(2012, 1, 2),
            "buy_rate": "0.05",
            "sell_rate": "0.06",
            "buy_price": "5000.1",
            "sell_price": "4999.9",
            "base_price": "4999.9",
        },
        {
            "bond_type": SELIC,
            "maturity": date(2013, 3, 8),
            "day": date(2012, 1, 2),
            "buy_rate": "0.05",
            "sell_rate": "0.06",
            "buy_price": "5000.1",
            "sell_price": "4999.9",
            "base_price": "4999.9",
        },
        {
            "bond_type": IPCA_JS,
            "maturity": date(2045, 5, 15),
            "day": date(2012, 1, 3),
            "buy_rate": "5.9",
            "sell_rate": "6",
            "buy_price": "0",
            "sell_price": "1950.3",
            "base_price": "1950.3",
        },
    ]
    data.store("prices", pa.Table.from_pylist(rows, schema=PRICE_SCHEMA))
    data.store(
        "maturities",
        pa.Table.from_pylist(
            [
                {"bond_type": EDUCA, "maturity": date(2030, 12, 15), "day": date(2026, 1, 15), "amount": "76.419292"},
                {"bond_type": EDUCA, "maturity": date(2030, 12, 15), "day": date(2030, 12, 16), "amount": "80"},
            ],
            schema=PAYMENT_SCHEMA,
        ),
    )
    data.store("coupons", pa.Table.from_pylist([], schema=PAYMENT_SCHEMA))
    assert data.ready and data.through() == date(2012, 1, 3)
    names = {entry.code: entry.name for entry in data.bonds()}
    # Two Selic bonds of 2013: the full date tells them apart.
    assert names == {
        "LFT-20130307": "Tesouro Selic 07/03/2013",
        "LFT-20130308": "Tesouro Selic 08/03/2013",
        "NTNB-20450515": "Tesouro IPCA+ com Juros Semestrais 2045",
    }
    assert [entry.code for entry in data.search("ntn-b 2045")] == ["NTNB-20450515"]
    assert [entry.code for entry in data.search("ipca+ juros")] == ["NTNB-20450515"]
    assert len(data.search("selic 2013")) == 2
    quote = data.quote_on(data.entry("NTNB-20450515"), date(2012, 1, 6))
    # A zero buy price is a day the bond was not offered.
    assert (quote.day, quote.buy_price, quote.sell_price) == (date(2012, 1, 3), None, Decimal("1950.3"))
    educa = BondEntry(EDUCA, date(2030, 12, 15))
    paid = data.payments(educa)
    assert paid.installments == ((date(2026, 1, 15), Decimal("76.419292")),)
    assert paid.redemption == (date(2030, 12, 16), Decimal("80"))
    assert parse_code("ntnb-20450515") == ("NTNB", date(2045, 5, 15))
    with pytest.raises(ValueError):
        parse_code("NTNB-2045")


def test_payment_schedules():
    ntnb = BondEntry(IPCA_JS, date(2045, 5, 15))
    assert coupon_dates(ntnb, date(2024, 1, 1), date(2025, 1, 1)) == [date(2024, 5, 15), date(2024, 11, 15)]
    assert coupon_dates(BondEntry(PRE, date(2027, 1, 1)), date(2024, 1, 1), date(2025, 1, 1)) == []
    educa = BondEntry(EDUCA, date(2030, 12, 15))
    # Named by the year the income starts, as the Treasury sells them.
    assert (educa.name, educa.income_year) == ("Tesouro Educa+ 2026", 2026)
    assert (
        BondEntry("Tesouro Renda+ Aposentadoria Extra", date(2084, 12, 15)).name
        == "Tesouro Renda+ Aposentadoria Extra 2065"
    )
    assert ntnb.name == "Tesouro IPCA+ com Juros Semestrais 2045" and ntnb.income_year is None
    days = installment_dates(educa, date(2000, 1, 1), date(2031, 1, 1))
    assert (len(days), days[0], days[-1]) == (60, date(2026, 1, 15), date(2030, 12, 15))


# Ledger ---------------------------------------------------------------------------


def test_a_coupon_goes_to_the_bonds_held_the_session_before():
    entry = BondEntry(IPCA_JS, date(2045, 5, 15))
    prices = flat(date(2024, 5, 2), date(2024, 12, 31), "4000")
    payments = Payments(coupons=((date(2024, 5, 15), Decimal("100")), (date(2024, 11, 18), Decimal("102"))))
    items = [
        movement(date(2024, 5, 10), "2", "4000", id=1),
        # The session before the payment: bought ex-coupon.
        movement(date(2024, 5, 14), "1", "4000", id=2),
    ]
    state = replay(items, prices, payments, entry, date(2024, 12, 31))
    may, november = [event for event in state.events if event.kind == "coupon"]
    assert (may.quantity, may.gross) == (Decimal("2"), Decimal("200"))
    # Five days held: 22,5% on the coupon; the custody fee only goes with coupons from 31/12/2024.
    assert (may.tax, may.custody) == (Decimal("45.000"), 0)
    assert (november.day, november.quantity, november.gross) == (date(2024, 11, 18), Decimal("3"), Decimal("306"))
    assert state.income == Decimal("506") and state.realized == Decimal("506")
    flows = state.flows[date(2024, 5, 15)]
    assert (flows.distributions, flows.kept) == (Decimal("200"), Decimal("45.000"))


def test_custody_fee_accrues_daily_and_is_charged_in_january_and_july_until_2024():
    entry = BondEntry(PRE, date(2027, 1, 1))
    prices = flat(date(2023, 1, 2), date(2025, 3, 31))
    state = replay([movement(date(2023, 1, 2), "100", "1000", id=1)], prices, Payments(), entry, date(2025, 3, 31))
    charges = [event for event in state.events if event.kind == "custody"]
    assert [event.day for event in charges] == [date(2023, 7, 3), date(2024, 1, 2), date(2024, 7, 1)]
    # 182 days at 0,20% a year on R$ 100.000.
    assert abs(charges[0].custody - Decimal("100000") * Decimal("0.002") * 182 / 365) < Decimal("0.000001")
    # No charge in January 2025: from then on it waits for a sale, coupon or maturity.
    assert semiannual_charge_days(date(2023, 1, 2), date(2025, 3, 31))[-1] == date(2024, 7, 1)
    assert state.accrued > 0 and abs(state.custody_paid - sum(event.custody for event in charges)) < Decimal("1e-20")
    assert (custody_rate(date(2018, 12, 31)), custody_rate(date(2019, 1, 1)), custody_rate(date(2022, 1, 1))) == (
        Decimal("0.003"),
        Decimal("0.0025"),
        Decimal("0.002"),
    )


def test_selic_pays_custody_only_above_ten_thousand():
    entry = BondEntry(SELIC, date(2029, 3, 1))
    prices = flat(date(2024, 1, 2), date(2024, 6, 28), "14000")
    items = [movement(date(2024, 1, 2), "1", "14000", id=1)]
    exempt = replay(
        items, prices, Payments(), entry, date(2024, 6, 28), taxable_share=lambda portfolio, day: Decimal("0")
    )
    assert exempt.accrued == 0
    part = replay(
        items,
        prices,
        Payments(),
        entry,
        date(2024, 6, 28),
        taxable_share=lambda portfolio, day: Decimal("4000") / Decimal("14000"),
    )
    full = replay(items, prices, Payments(), entry, date(2024, 6, 28))
    assert abs(part.accrued - full.accrued * 4 / 14) < Decimal("0.000001")


def test_prefixado_coupons_before_the_file_are_computed_and_others_typed():
    ntnf = BondEntry(PRE_JS, date(2017, 1, 1))
    state = replay(
        [movement(date(2010, 3, 1), "1", "900", id=1)],
        flat(date(2010, 3, 1), date(2011, 3, 1), "950"),
        Payments(),
        ntnf,
        date(2011, 3, 1),
    )
    coupons = [event for event in state.events if event.kind == "coupon"]
    assert [(event.day, event.gross, event.source) for event in coupons] == [
        (date(2010, 7, 1), Decimal("48.808850"), "computed"),
        (date(2011, 1, 3), Decimal("48.808850"), "computed"),
    ]
    ntnb = BondEntry(IPCA_JS, date(2045, 5, 15))
    items = [movement(date(2010, 3, 1), "1", "1800", id=1)]
    state = replay(
        items,
        flat(date(2010, 3, 1), date(2010, 12, 31), "1800"),
        Payments(),
        ntnb,
        date(2010, 12, 31),
        published_through=date(2026, 11, 19),
    )
    assert [(item.kind, item.day, item.quantity) for item in state.missing] == [
        ("coupon", date(2010, 5, 17), Decimal("1")),
        ("coupon", date(2010, 11, 16), Decimal("1")),
    ]
    typed = items + [movement(date(2010, 5, 17), "1", "55.5", "bond_coupon", id=2, tax="11")]
    state = replay(
        typed,
        flat(date(2010, 3, 1), date(2010, 12, 31), "1800"),
        Payments(),
        ntnb,
        date(2010, 12, 31),
        published_through=date(2026, 11, 19),
    )
    assert [item.day for item in state.missing] == [date(2010, 11, 16)]
    # The IR the statement shows prevails over the estimate.
    assert [(event.gross, event.source, event.movement_id, event.tax) for event in state.events] == [
        (Decimal("55.5"), "user", 2, Decimal("11"))
    ]


def test_installments_return_part_of_the_cost_and_maturity_redeems_the_rest():
    entry = BondEntry(EDUCA, date(2026, 12, 15))
    prices = flat(date(2025, 1, 2), date(2026, 12, 31), "3000")
    installments = tuple(
        (day if B3.is_session(day) else B3.next_session(day), Decimal("60"))
        for day in installment_dates(entry, date(2026, 1, 1), date(2026, 11, 30))
    )
    payments = Payments(installments=installments, redemption=(date(2026, 12, 15), Decimal("60")))
    state = replay([movement(date(2025, 1, 2), "10", "3000", id=1)], prices, payments, entry, date(2026, 12, 31))
    first = next(event for event in state.events if event.kind == "installment")
    # 60 of a bond priced at 3.000: 2% of the cost each month.
    assert (first.gross, first.cost) == (Decimal("600"), Decimal("600"))
    assert first.custody == 0  # R$ 600 a month is under four minimum wages.
    assert state.quantity == 0 and state.matured_on == date(2026, 12, 15)
    assert state.income == Decimal("600") * 11
    maturity = next(event for event in state.events if event.kind == "maturity")
    assert maturity.custody == 0  # Educa+ held to maturity pays no fee.
    assert abs(state.realized - (state.proceeds + state.income - state.purchases)) < Decimal("0.000001")


def test_a_sale_takes_the_oldest_lots_with_iof_and_regressive_tax():
    entry = BondEntry(PRE, date(2030, 1, 1))
    prices = flat(date(2025, 3, 3), date(2025, 3, 31), "800")
    items = [movement(date(2025, 3, 3), "2", "700", id=1), movement(date(2025, 3, 6), "2", "750", id=2)]
    state = replay(items, prices, Payments(), entry, date(2025, 3, 13))
    tax, iof, custody = sale_estimate(state, 1, 1, Decimal("3"), Decimal("800"), date(2025, 3, 13), entry)
    lot = state.open_lots()[0]
    first = figures(lot, Decimal("2"), lot.cost, Decimal("800"), date(2025, 3, 13), entry)
    # Ten days: IOF takes 66% of the gain; IR 22,5% on what is left after the fee.
    assert first.iof == Decimal("0.66") * 200
    assert first.tax == Decimal("0.225") * (200 - first.iof - first.custody)
    assert tax > first.tax and custody > 0
    sold = items + [movement(date(2025, 3, 13), "3", "800", "bond_sale", id=3, tax="20", iof="140", fees="0.10")]
    state = replay(sold, prices, Payments(), entry, date(2025, 3, 31))
    assert available(state, 1, 1) == Decimal("1")
    assert state.realized == Decimal("2400") - Decimal("1400") - Decimal("750")
    # What the statement withheld is what counts.
    assert (state.taxes, state.custody_paid) == (Decimal("160"), Decimal("0.10"))
    with pytest.raises(BondLedgerError, match="excede"):
        replay(
            sold + [movement(date(2025, 3, 20), "2", "800", "bond_sale", id=4)],
            prices,
            Payments(),
            entry,
            date(2025, 3, 31),
            exact={4},
        )


def test_nothing_trades_after_maturity():
    entry = BondEntry(PRE, date(2024, 1, 1))
    items = [movement(date(2023, 6, 1), "1", "900", id=1), movement(date(2024, 2, 1), "1", "1000", "bond_sale", id=2)]
    with pytest.raises(BondLedgerError, match="venceu"):
        replay(items, flat(date(2023, 6, 1), date(2023, 12, 29), "990"), Payments(), entry, date(2024, 3, 1), exact={2})
    state = replay(items[:1], flat(date(2023, 6, 1), date(2023, 12, 29), "990"), Payments(), entry, date(2024, 3, 1))
    # Without the Treasury's amount yet, a Prefixado pays R$ 1.000.
    (maturity,) = [event for event in state.events if event.kind == "maturity"]
    assert (maturity.day, maturity.gross, maturity.source) == (date(2024, 1, 2), Decimal("1000"), "estimated")


# API -------------------------------------------------------------------------------


def headers(client, post_headers):
    return post_headers | {"X-CSRF-Token": client.cookies.get(CSRF_COOKIE_NAME)}


@pytest.fixture
def bonds(app):
    data: TesouroData = app.state.runtime.tesouro_data
    days = sessions(date(2024, 1, 2), date(2025, 6, 30))
    growth = {
        day: (Decimal("4000") * Decimal("1.0003") ** index).quantize(Decimal("0.01")) for index, day in enumerate(days)
    }
    rows = []
    for day in days:
        price = growth[day]
        rows.append(
            {
                "bond_type": IPCA_JS,
                "maturity": date(2045, 5, 15),
                "day": day,
                "buy_rate": "6.1",
                "sell_rate": "6.2",
                "buy_price": format(price + 10, "f"),
                "sell_price": format(price, "f"),
                "base_price": format(price, "f"),
            }
        )
        rows.append(
            {
                "bond_type": PRE,
                "maturity": date(2025, 1, 1),
                "day": day,
                "buy_rate": "10",
                "sell_rate": "10.1",
                "buy_price": "960",
                "sell_price": "950",
                "base_price": "950",
            }
        )
    data.store("prices", pa.Table.from_pylist(rows, schema=PRICE_SCHEMA))
    data.store(
        "coupons",
        pa.Table.from_pylist(
            [
                {"bond_type": IPCA_JS, "maturity": date(2045, 5, 15), "day": date(2024, 5, 15), "amount": "120"},
                {"bond_type": IPCA_JS, "maturity": date(2045, 5, 15), "day": date(2024, 11, 18), "amount": "122"},
            ],
            schema=PAYMENT_SCHEMA,
        ),
    )
    data.store(
        "maturities",
        pa.Table.from_pylist(
            [{"bond_type": PRE, "maturity": date(2025, 1, 1), "day": date(2025, 1, 2), "amount": "1000"}],
            schema=PAYMENT_SCHEMA,
        ),
    )
    return SimpleNamespace(data=data, growth=growth)


def payload(portfolio, account, **values):
    base = {
        "portfolio_id": portfolio,
        "investment_account_id": account,
        "code": "NTNB-20450515",
        "movement_type": "purchase",
        "movement_date": "2024-01-02",
        "unit_price": "4010.00",
        "quantity": "2.5",
        "submission_id": "11111111-1111-4111-8111-111111111111",
    }
    return base | values


def test_bond_purchase_position_sale_and_closing(client, app, post_headers, bonds):
    portfolio = register(client).json()["portfolio"]["id"]
    account = client.get("/api/portfolio").json()["accounts"][0]["id"]
    send = headers(client, post_headers)

    found = client.get("/api/government-bonds/search", params={"q": "ipca 2045"}).json()
    assert found["ready"] and [item["code"] for item in found["items"]] == ["NTNB-20450515"]
    assert found["items"][0]["coupons"] and found["items"][0]["active"]
    quote = client.get("/api/government-bonds/quote", params={"code": "NTNB-20450515", "date": "2024-01-06"}).json()
    assert (quote["quote_date"], Decimal(quote["suggested_price"])) == (
        "2024-01-05",
        bonds.growth[date(2024, 1, 5)] + 10,
    )
    sell = client.get(
        "/api/government-bonds/quote", params={"code": "NTNB-20450515", "date": "2024-01-05", "side": "sell"}
    )
    assert Decimal(sell.json()["suggested_price"]) == bonds.growth[date(2024, 1, 5)]

    created = client.post("/api/government-bonds/movements", headers=send, json=payload(portfolio, account))
    assert created.status_code == 201, created.text
    body = created.json()
    assert (body["quantity"], body["amount"], body["movement_type"]) == ("2.5", "10025.00", "purchase")
    assert (
        client.post("/api/government-bonds/movements", headers=send, json=payload(portfolio, account)).status_code
        == 200
    )
    # The amount typed becomes hundredths of a bond.
    by_amount = client.post(
        "/api/government-bonds/movements",
        headers=send,
        json=payload(
            portfolio,
            account,
            code="LTN-20250101",
            movement_date="2024-03-01",
            unit_price="960",
            quantity=None,
            amount="1000.00",
            submission_id="22222222-2222-4222-8222-222222222222",
        ),
    )
    assert by_amount.status_code == 201 and by_amount.json()["quantity"] == "1.04"
    after = client.post(
        "/api/government-bonds/movements",
        headers=send,
        json=payload(
            portfolio,
            account,
            code="LTN-20250101",
            movement_date="2025-01-03",
            submission_id="33333333-3333-4333-8333-333333333333",
        ),
    )
    assert after.status_code == 422 and "vence" in after.json()["detail"]

    with Session(app.state.database.engine) as db:
        ids = {i.ticker: i.id for i in db.exec(select(Instrument).where(Instrument.market == "TESOURO")).all()}
        assert db.get(Instrument, ids["NTNB-20450515"]).asset_class == "government_bond"
    for instrument_id in ids.values():
        assert synchronize_bond(app.state.database, instrument_id, bonds.data, download=False)

    positions = {item["ticker"]: item for item in client.get("/api/positions").json()}
    position = positions["Tesouro IPCA+ com Juros Semestrais 2045"]
    last = max(bonds.growth)
    assert (position["asset_class"], position["last_trading_date"]) == ("government_bond", last.isoformat())
    assert Decimal(position["last_close"]) == bonds.growth[last]
    # Coupons of May and November count in the result, before income tax.
    assert Decimal(position["distributions_accounted"]) == Decimal("2.5") * (120 + 122)
    value = Decimal("2.5") * bonds.growth[last]
    assert Decimal(position["economic_result"]) == Decimal(position["realized_result"]) + value - Decimal("10025")
    # The LTN matured on 02/01/2025: it is closed, not held.
    assert "Tesouro Prefixado 2025" not in positions

    details = client.get(f"/api/government-bonds/{ids['NTNB-20450515']}").json()
    assert (details["name"], details["coupons"], details["installments"]) == (
        "Tesouro IPCA+ com Juros Semestrais 2045",
        True,
        False,
    )
    (lot,) = details["lots"]
    assert Decimal(lot["quantity"]) == Decimal("2.5") and Decimal(lot["custody"]) > 0
    # A lot's account closes: invested + gain = gross; net = gross - IR - IOF - custody fee.
    assert Decimal(lot["cost"]) + Decimal(lot["gain"]) == Decimal(lot["market_value"])
    assert abs(
        Decimal(lot["net_value"])
        - (Decimal(lot["market_value"]) - Decimal(lot["tax"]) - Decimal(lot["iof"]) - Decimal(lot["custody"]))
    ) < Decimal("1e-9")
    assert [(event["kind"], event["date"]) for event in details["events"] if event["kind"] == "coupon"] == [
        ("coupon", "2024-11-18"),
        ("coupon", "2024-05-15"),
    ]
    summary = details["summary"]
    assert Decimal(summary["result"]) == Decimal(position["economic_result"])
    assert Decimal(summary["income"]) == Decimal("605")
    history = details["history"]
    assert {event["type"] for event in history["events"]} == {"buy", "coupon"}
    assert Decimal(history["cash_series"][-1]["cumulative_distributions"]) == Decimal("605")
    assert history["points"][-1]["price"] == format(bonds.growth[last], "f").rstrip("0").rstrip(".")
    # The synthetic file has no coupon of May 2025: missing, with the bonds held then.
    assert [(item["kind"], item["date"], Decimal(item["quantity"])) for item in details["missing"]] == [
        ("coupon", "2025-05-15", Decimal("2.5"))
    ]
    assert details["matured_on"] is None
    ltn = client.get(f"/api/government-bonds/{ids['LTN-20250101']}").json()
    assert ltn["matured_on"] == "2025-01-02" and ltn["lots"] == [] and ltn["position"] is None
    # The July 2024 charge was under R$ 10: carried to the maturity.
    (maturity,) = ltn["events"]
    assert maturity["kind"] == "maturity" and Decimal(maturity["custody"]) > 0
    no_coupon = client.post(
        "/api/government-bonds/movements",
        headers=send,
        json=payload(
            portfolio,
            account,
            code="LTN-20250101",
            movement_type="coupon",
            movement_date="2024-07-01",
            unit_price="10",
            quantity="1",
            submission_id="66666666-6666-4666-8666-666666666666",
        ),
    )
    assert no_coupon.status_code == 422 and "cupom" in no_coupon.json()["detail"]
    assert client.get("/api/government-bonds/999999").status_code == 404
    closed = {item["ticker"]: item for item in client.get("/api/positions/closed").json()}
    ltn = closed["Tesouro Prefixado 2025"]
    assert (ltn["asset_class"], ltn["closed_on"], Decimal(ltn["sales"])) == (
        "government_bond",
        "2025-01-02",
        Decimal("1040"),
    )
    assert Decimal(ltn["taxes"]) > 0
    assert abs(Decimal(ltn["result"]) - (Decimal("1040") - Decimal("998.40") - Decimal(ltn["taxes"]))) < Decimal("1e-9")

    held = client.get("/api/government-bonds/search", params={"held": True}).json()["items"]
    assert [item["code"] for item in held] == ["NTNB-20450515"]
    assert held[0]["holdings"] == [{"portfolio_id": portfolio, "investment_account_id": account}]
    price = format(bonds.growth[date(2025, 6, 2)], "f")
    estimate = client.get(
        "/api/government-bonds/available",
        params={
            "code": "NTNB-20450515",
            "portfolio_id": portfolio,
            "investment_account_id": account,
            "date": "2025-06-02",
            "price": price,
            "sell_all": True,
        },
    ).json()
    assert Decimal(estimate["quantity"]) == Decimal("2.5")
    assert Decimal(estimate["tax"]) > 0 and Decimal(estimate["custody"]) > 0 and estimate["iof"] == "0.00"
    too_much = client.post(
        "/api/government-bonds/movements",
        headers=send,
        json=payload(
            portfolio,
            account,
            movement_type="sale",
            movement_date="2025-06-02",
            unit_price=price,
            quantity="3",
            submission_id="44444444-4444-4444-8444-444444444444",
        ),
    )
    assert too_much.status_code == 422 and "excede" in too_much.json()["detail"]
    sold = client.post(
        "/api/government-bonds/movements",
        headers=send,
        json=payload(
            portfolio,
            account,
            movement_type="sale",
            movement_date="2025-06-02",
            unit_price=price,
            quantity=None,
            sell_all=True,
            withholding_tax=estimate["tax"],
            fees=estimate["custody"],
            submission_id="55555555-5555-4555-8555-555555555555",
        ),
    )
    assert sold.status_code == 201, sold.text
    assert not any(item["asset_class"] == "government_bond" for item in client.get("/api/positions").json())
    closed = {item["ticker"]: item for item in client.get("/api/positions/closed").json()}
    ntnb = closed["Tesouro IPCA+ com Juros Semestrais 2045"]
    assert Decimal(ntnb["distributions"]) == Decimal("605")
    # Bonds are no B3 trades: "Resumo" in the menu, no stock tax menu.
    assert client.get("/api/movements/exists", params={"listed": True}).json() == {"exists": False}

    # The evolution's result adds up with Encerrados.
    evolution = client.get("/api/portfolio/evolution").json()["points"]
    total = sum(Decimal(item["result"]) for item in closed.values())
    assert abs(Decimal(evolution[-1]["result"]) - total) < Decimal("0.000001")
    assert Decimal(evolution[-1]["market_value"]) == 0
    by_day = {point["day"]: point for point in evolution}
    assert Decimal(by_day["2024-05-15"]["distributions"]) == Decimal("300")

    deleting = client.request(
        "DELETE", f"/api/government-bonds/movements/{body['id']}", headers=send, json={"version": 1}
    )
    assert deleting.status_code == 422
    removed = client.request(
        "DELETE", f"/api/government-bonds/movements/{sold.json()['id']}", headers=send, json={"version": 1}
    )
    assert removed.status_code == 200
    edited = client.patch(
        f"/api/government-bonds/movements/{body['id']}",
        headers=send,
        json=payload(portfolio, account, quantity="3", version=1) | {"submission_id": None},
    )
    assert edited.status_code == 200, edited.text
    assert (edited.json()["quantity"], edited.json()["version"]) == ("3", 2)


def test_prices_without_the_rounds_day_are_downloaded_again_after_an_hour(tmp_path, monkeypatch):
    from datetime import datetime
    from zoneinfo import ZoneInfo

    clock = {"now": datetime(2026, 12, 1, 18, 35, tzinfo=ZoneInfo("America/Sao_Paulo"))}
    data = TesouroData(tmp_path, now=lambda: clock["now"])
    header = "Tipo Titulo;Data Vencimento;Data Base;Taxa Compra Manha;Taxa Venda Manha;PU Compra Manha;PU Venda Manha;PU Base Manha"
    published = {"day": "30/11/2026"}
    downloads: list[str] = []

    def download(url):
        downloads.append(url)
        if "precotaxa" in url:
            return csv_bytes(
                header, f"Tesouro Selic;01/03/2031;{published['day']};0,05;0,06;17000,10;16999,90;16999,90"
            )
        return csv_bytes("Tipo Titulo;Vencimento do Titulo;Data Resgate;PU;Quantidade;Valor")

    monkeypatch.setattr(data, "_download", download)
    assert data.ensure(wanted=date(2026, 11, 30)) and len(downloads) == 3
    downloads.clear()
    # The round of 01/12, six hours after the copy: the day is missing, so
    # the prices go again (the payments keep their twelve hours)...
    clock["now"] += timedelta(hours=6)
    data.ensure(wanted=date(2026, 12, 1))
    assert len(downloads) == 1 and data.through() == date(2026, 11, 30)
    # ...but not again within the hour.
    clock["now"] += timedelta(minutes=15)
    data.ensure(wanted=date(2026, 12, 1))
    assert len(downloads) == 1
    published["day"] = "01/12/2026"
    clock["now"] += timedelta(hours=1)
    data.ensure(wanted=date(2026, 12, 1))
    assert len(downloads) == 2 and data.through() == date(2026, 12, 1)
    # Without a wanted day, twelve hours as before.
    data.ensure()
    assert len(downloads) == 2
