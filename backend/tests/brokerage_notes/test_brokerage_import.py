from __future__ import annotations

import base64
from decimal import Decimal

from sqlmodel import Session, select

from app.brokerage_notes.importer import allocate, plan_note
from app.brokerage_notes.parser import parse_pdf
from app.models import BrokerageNote, Movement
from tests.conftest import ORIGIN, register
from tests.listed.test_investments import headers
from tests.sinacor_factory import Deal, Note, note_pdf

D = Decimal
BASE = {"Origin": ORIGIN, "Content-Type": "application/json"}


def plan(note: Note):
    [parsed] = parse_pdf(note_pdf(note))
    return parsed, plan_note(parsed)


def test_allocation_is_proportional_and_adds_up_to_the_cent():
    assert allocate(D("10.00"), [D("1"), D("1"), D("1")]) == [D("3.34"), D("3.33"), D("3.33")]
    assert allocate(D("8.01"), [D("1510"), D("950")]) == [D("4.92"), D("3.09")]
    assert allocate(D("0"), [D("5")]) == [D("0")]
    assert allocate(D("1"), []) == []


def test_note_reads_header_deals_and_totals():
    parsed, result = plan(Note([Deal("C", "ABCD3 ON", 100, "10.00"), Deal("C", "ABCD3 ON", 50, "10.20")]))
    assert (parsed.note_number, str(parsed.trading_date), str(parsed.settlement_date)) == (
        "900001",
        "2025-03-10",
        "2025-03-12",
    )
    assert parsed.broker_tax_id == "11222333000181" and parsed.broker_name == "CORRETORA FICTICIA DE VALORES S.A."
    assert result.issues == []
    [buy] = result.movements
    # 2.30 settlement + 0.25 custody + 0.50 exchange + 4.50 brokerage + 0.46 ISS
    assert (buy.ticker, buy.movement_type, buy.quantity, buy.gross_value, buy.fees) == (
        "ABCD3",
        "buy",
        150,
        D("1510.00"),
        D("8.01"),
    )
    assert not buy.day_trade


def test_withholding_goes_to_sales_only_whether_or_not_deducted_from_net():
    deals = [
        Deal("C", "ABCD3 ON", 100, "10.00"),
        Deal("V", "EFGH4 PN", 300, "20.00"),
        Deal("V", "IJKL11", 100, "30.00"),
    ]
    for in_net in (False, True):
        _, result = plan(Note(deals, withholding=D("0.45"), withholding_in_net=in_net))
        assert result.issues == []
        assert result.costs == D("8.01")
        by_ticker = {m.ticker: m for m in result.movements}
        assert by_ticker["ABCD3"].withholding_tax == 0
        assert by_ticker["EFGH4"].withholding_tax + by_ticker["IJKL11"].withholding_tax == D("0.45")
        assert sum(m.fees for m in result.movements) == D("8.01")
        assert [m.movement_type for m in result.movements] == ["buy", "sell", "sell"]


def test_day_trade_comes_from_both_sides_or_the_observation_column():
    _, both_sides = plan(Note([Deal("C", "ABCD3 ON", 100, "10.00"), Deal("V", "ABCD3 ON", 100, "10.50")]))
    assert [m.day_trade for m in both_sides.movements] == [True, True]
    _, flagged = plan(Note([Deal("V", "WXYZ11 CI", 10, "95.00", observations="D")]))
    assert flagged.movements[0].day_trade and flagged.movements[0].ticker == "WXYZ11"
    _, plain = plan(Note([Deal("V", "WXYZ11 CI", 10, "95.00")]))
    assert not plain.movements[0].day_trade


def test_fractional_ticker_drops_the_suffix():
    _, result = plan(Note([Deal("C", "ABCD3F ON", 7, "10.00", market="FRACIONARIO")]))
    assert result.issues == [] and result.movements[0].ticker == "ABCD3"
    # Some brokers print the odd-lot code under the "VISTA" market.
    _, spot = plan(Note([Deal("V", "ABCD4F PN", 87, "10.00")]))
    assert spot.movements[0].ticker == "ABCD4"


def test_index_number_in_the_name_is_not_a_ticker():
    _, result = plan(Note([Deal("C", "ISHARE SP500 CI", 30, "124.21")]))
    assert result.movements[0].ticker is None


def test_note_that_does_not_add_up_is_flagged():
    _, wrong_total = plan(Note([Deal("C", "ABCD3 ON", 100, "10.00")], overrides={"operations": D("1100.00")}))
    assert any("valor das operações" in issue for issue in wrong_total.issues)
    _, wrong_costs = plan(Note([Deal("C", "ABCD3 ON", 100, "10.00")], overrides={"net": D("-1020.00")}))
    assert any("Os custos" in issue for issue in wrong_costs.issues)
    assert all(m.fees == 0 for m in wrong_costs.movements)


def test_b3_layout_reads_listed_deals_and_section_totals():
    deals = [Deal("C", "ABCD3 ON", 100, "10.00"), Deal("V", "EFGH4 PN", 30, "20.00", market="FRACIONARIO")]
    parsed, result = plan(Note(deals, b3=True, withholding=D("0.03"), withholding_in_net=True))
    assert result.issues == [] and len(parsed.lines) == 2
    assert (parsed.clearing_total, parsed.exchange_fees, parsed.brokerage_fees) == (D("-402.55"), D("0.50"), D("4.96"))
    assert parsed.withholding_tax == D("0.03") and result.costs == D("8.01")


def test_unsupported_market_is_flagged():
    _, result = plan(Note([Deal("C", "ABCDA12 PN", 100, "1.00", market="OPCAO DE COMPRA")]))
    assert any("não é suportado" in issue for issue in result.issues)


def test_pdf_with_two_notes_returns_both():
    notes = parse_pdf(
        note_pdf(
            Note([Deal("C", "ABCD3 ON", 100, "10.00")], number="900001"),
            Note([Deal("V", "ABCD3 ON", 100, "11.00")], number="900002", day="11/03/2025"),
        )
    )
    assert [n.note_number for n in notes] == ["900001", "900002"]


# The catalog CNPJ of BTG Pactual is public; client data stays invented.
BTG = "43.815.158/0001-22"


def _files(*documents: bytes):
    return [{"name": f"nota-{i}.pdf", "document": base64.b64encode(d).decode()} for i, d in enumerate(documents)]


def _setup(client):
    registered = register(client).json()
    return registered["portfolio"]["id"], client.get("/api/portfolio").json()["accounts"]


def _account_at(accounts, institution_id):
    return next(a["id"] for a in accounts if a["institution"] and a["institution"]["id"] == institution_id)


def test_several_files_import_into_the_identified_broker_once(client, app):
    portfolio_id, accounts = _setup(client)
    btg_account = _account_at(accounts, "btg-pactual")
    buys = note_pdf(
        Note(
            [Deal("C", "ABCD3 ON", 100, "10.00"), Deal("C", "ABCD3 ON", 50, "10.20")],
            number="900001",
            broker_tax_id=BTG,
        )
    )
    sale = note_pdf(
        Note(
            [Deal("V", "ABCD3 ON", 50, "12.00")],
            number="900002",
            day="11/03/2025",
            settlement="13/03/2025",
            withholding=D("0.03"),
            broker_tax_id=BTG,
        )
    )
    send = headers(client, BASE)

    preview = client.post("/api/brokerage-notes/preview", headers=send, json={"files": _files(sale, buys, buys)})
    assert preview.status_code == 200, preview.text
    files = preview.json()["files"]
    assert [[n["note_number"] for n in f["notes"]] for f in files] == [["900002"], ["900001"], ["900001"]]
    note = files[0]["notes"][0]
    assert (note["institution_name"], note["account_status"], note["investment_account_id"]) == (
        "BTG Pactual",
        "existing",
        btg_account,
    )
    assert [f["notes"][0]["already_imported"] for f in files] == [False, False, True]

    # The sale comes first in the batch but replays after the earlier purchase.
    body = {"files": _files(sale, buys, buys), "portfolio_id": portfolio_id}
    imported = client.post("/api/brokerage-notes", headers=send, json=body)
    assert imported.status_code == 201, imported.text
    assert imported.json() == {
        "imported": ["900001", "900002"],
        "skipped": [],
        "created_accounts": [],
        "closed_positions": 0,
    }
    [position] = client.get("/api/positions").json()
    assert position["ticker"] == "ABCD3" and D(position["quantity"]) == 100

    again = client.post("/api/brokerage-notes", headers=send, json=body)
    assert again.status_code == 200 and again.json()["skipped"] == ["900001", "900002"]
    with Session(app.state.database.engine) as db:
        assert {n.investment_account_id for n in db.exec(select(BrokerageNote)).all()} == {btg_account}
        sale_row = db.exec(select(Movement).where(Movement.movement_type == "sell")).one()
        assert sale_row.withholding_tax == D("0.03") and sale_row.brokerage_note_id is not None


def test_unknown_broker_needs_a_choice_and_registered_cnpj_identifies_it(client):
    portfolio_id, accounts = _setup(client)
    send = headers(client, BASE)
    document = note_pdf(Note([Deal("C", "ABCD3 ON", 10, "10.00")]))  # invented broker 11.222.333/0001-81
    [note] = client.post("/api/brokerage-notes/preview", headers=send, json={"files": _files(document)}).json()[
        "files"
    ][0]["notes"]
    assert note["account_status"] == "choose" and note["institution_name"] is None
    refused = client.post(
        "/api/brokerage-notes", headers=send, json={"files": _files(document), "portfolio_id": portfolio_id}
    )
    assert refused.status_code == 422 and "Escolha a corretora" in refused.json()["detail"]

    created = client.post(
        "/api/accounts",
        headers=send,
        json={
            "institution_name": "Corretora Ficticia",
            "default_currency": "BRL",
            "institution_tax_id": "11.222.333/0001-81",
        },
    )
    assert created.status_code == 201, created.text
    assert created.json()["institution"]["tax_id"] == "11222333000181"
    [note] = client.post("/api/brokerage-notes/preview", headers=send, json={"files": _files(document)}).json()[
        "files"
    ][0]["notes"]
    assert (note["account_status"], note["investment_account_id"]) == ("existing", created.json()["id"])

    imported = client.post(
        "/api/brokerage-notes",
        headers=send,
        json={
            "files": _files(document),
            "portfolio_id": portfolio_id,
            "account_choices": {note["key"]: accounts[0]["id"]},
        },
    )
    assert imported.status_code == 201


def test_missing_account_at_identified_broker_is_created(client, app):
    from app.models import InvestmentAccount

    portfolio_id, accounts = _setup(client)
    with Session(app.state.database.engine) as db:
        db.delete(db.get(InvestmentAccount, _account_at(accounts, "btg-pactual")))
        db.commit()
    document = note_pdf(Note([Deal("C", "ABCD3 ON", 10, "10.00")], broker_tax_id=BTG))
    response = client.post(
        "/api/brokerage-notes",
        headers=headers(client, BASE),
        json={"files": _files(document), "portfolio_id": portfolio_id},
    )
    assert response.status_code == 201 and response.json()["created_accounts"] == ["BTG Pactual"]
    assert any(a["institution"]["id"] == "btg-pactual" for a in client.get("/api/portfolio").json()["accounts"])


def test_file_errors_are_reported_per_file(client):
    portfolio_id, _ = _setup(client)
    send = headers(client, BASE)
    files = _files(note_pdf(Note([Deal("C", "ABCD3 ON", 10, "10.00")], broker_tax_id=BTG)), b"hello")
    preview = client.post("/api/brokerage-notes/preview", headers=send, json={"files": files}).json()["files"]
    assert preview[0]["error"] is None and len(preview[0]["notes"]) == 1
    assert preview[1]["error"] == "O arquivo não é um PDF." and preview[1]["notes"] == []
    refused = client.post("/api/brokerage-notes", headers=send, json={"files": files, "portfolio_id": portfolio_id})
    assert refused.status_code == 422 and refused.json()["detail"].startswith("nota-1.pdf")


def test_excluded_note_leaves_the_batch_but_not_the_rest_of_its_pdf(client):
    portfolio_id, _ = _setup(client)
    send = headers(client, BASE)
    files = _files(
        note_pdf(
            Note([Deal("C", "ABCD3 ON", 100, "10.00")], number="900001", broker_tax_id=BTG),
            Note(
                [Deal("C", "ABCD3 ON", 100, "10.00")],
                number="900002",
                day="11/03/2025",
                broker_tax_id=BTG,
                overrides={"net": D("-1.00")},
            ),
        )
    )
    [file] = client.post("/api/brokerage-notes/preview", headers=send, json={"files": files}).json()["files"]
    broken = next(n for n in file["notes"] if n["issues"])
    assert broken["note_number"] == "900002"

    body = {"files": files, "excluded_notes": [broken["key"]]}
    [file] = client.post("/api/brokerage-notes/preview", headers=send, json=body).json()["files"]
    assert [n["note_number"] for n in file["notes"]] == ["900001"]
    imported = client.post("/api/brokerage-notes", headers=send, json={**body, "portfolio_id": portfolio_id})
    assert imported.status_code == 201, imported.text
    assert imported.json()["imported"] == ["900001"] and imported.json()["skipped"] == []


def test_import_rejects_unbalanced_notes(client):
    portfolio_id, _ = _setup(client)
    broken = note_pdf(Note([Deal("C", "ABCD3 ON", 100, "10.00")], broker_tax_id=BTG, overrides={"net": D("-1020.00")}))
    response = client.post(
        "/api/brokerage-notes",
        headers=headers(client, BASE),
        json={"files": _files(broken), "portfolio_id": portfolio_id},
    )
    assert response.status_code == 422 and "não fecha" in response.json()["detail"]
    assert client.get("/api/positions").json() == []


def test_sale_beyond_holdings_is_rejected(client):
    portfolio_id, _ = _setup(client)
    response = client.post(
        "/api/brokerage-notes",
        headers=headers(client, BASE),
        json={
            "files": _files(note_pdf(Note([Deal("V", "ABCD3 ON", 100, "10.00")], broker_tax_id=BTG))),
            "portfolio_id": portfolio_id,
        },
    )
    assert response.status_code == 422 and "abre uma posição vendida" in response.json()["detail"]["message"]
    assert client.get("/api/positions").json() == []


def test_catalog_cnpj_is_fixed_and_invalid_cnpj_is_refused(client):
    _, accounts = _setup(client)
    send = headers(client, BASE)
    btg = next(a for a in accounts if a["institution"]["id"] == "btg-pactual")
    assert btg["institution"]["tax_id"] == "43815158000122"
    changed = client.patch(
        f"/api/accounts/{btg['id']}", headers=send, json={"institution_tax_id": "11.222.333/0001-81"}
    )
    assert changed.status_code == 422 and "catálogo" in changed.json()["detail"]
    invalid = client.post(
        "/api/accounts",
        headers=send,
        json={"institution_name": "Outra", "default_currency": "BRL", "institution_tax_id": "11.222.333/0001-82"},
    )
    assert invalid.status_code == 422


def test_import_reports_positions_it_closed(client):
    portfolio_id, _ = _setup(client)
    document = note_pdf(
        Note(
            [
                Deal("C", "ABCD3 ON", 100, "10.00"),
                Deal("V", "ABCD3 ON", 100, "11.00"),
                Deal("C", "EFGH4 PN", 10, "5.00"),
            ],
            broker_tax_id=BTG,
        )
    )
    response = client.post(
        "/api/brokerage-notes",
        headers=headers(client, BASE),
        json={"files": _files(document), "portfolio_id": portfolio_id},
    )
    assert response.status_code == 201 and response.json()["closed_positions"] == 1
    closed = client.get("/api/positions/closed").json()
    assert [item["ticker"] for item in closed] == ["ABCD3"]
    # Both sides on one note: the history says it was a day trade.
    events = client.get(f"/api/listed/{closed[0]['instrument_id']}").json()["history"]["events"]
    assert sorted((e["type"], e["day_trade"]) for e in events if e.get("trade_id")) == [("buy", True), ("sell", True)]
