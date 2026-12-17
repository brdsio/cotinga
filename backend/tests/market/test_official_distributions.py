"""Official documents behind distributions: CVM reports, Fundos.NET notices,
B3 notices, and the DISMES gaps no source explains."""

import json
from datetime import UTC, date, datetime
from decimal import Decimal as D
from uuid import uuid4

import httpx
from sqlmodel import Session, select

from app.market.official_distributions import apply_documents, store_document
from app.market.official_worker import OfficialDocumentsWorker
from app.models import (
    CorporateAction,
    CorporateActionCredit,
    DailyPrice,
    Instrument,
    ListedSecurity,
    SourceDocument,
)
from app.sources.official_items import OfficialItem
from tests.conftest import register
from tests.listed.test_investments import headers, trade_payload
from tests.official_factory import FakeCvm, Report, fund_notice_xml, rad_link, report_pdf


def hold(client, app, post_headers, ticker: str, isin: str, kind: str = "STOCK", day: str = "2025-11-03") -> int:
    portfolio = register(client).json()["portfolio"]
    account = client.get("/api/portfolio").json()["accounts"][0]
    payload = {**trade_payload(portfolio["id"], account["id"], str(uuid4()), "100", day), "ticker": ticker}
    response = client.post("/api/listed/movements", headers=headers(client, post_headers), json=payload)
    assert response.status_code == 201, response.text
    instrument_id = response.json()["instrument_id"]
    with Session(app.state.database.engine) as db:
        instrument = db.get(Instrument, instrument_id)
        instrument.instrument_type = kind
        db.add(instrument)
        db.add(
            ListedSecurity(
                market="B3",
                ticker=ticker,
                isin=isin,
                name="FICTICIA",
                specification="PN",
                bdi="02",
                first_trade_date=date(2020, 1, 2),
                last_trade_date=date(2026, 11, 12),
                first_close=D("10"),
                last_close=D("10"),
            )
        )
        db.commit()
    return instrument_id


def yahoo_event(app, instrument_id: int, ex_date: date, amount: str) -> int:
    with Session(app.state.database.engine) as db:
        event = CorporateAction(
            instrument_id=instrument_id,
            event_type="cash_distribution",
            source="yahoo",
            source_event_id=f"yahoo:{ex_date}",
            ex_date=ex_date,
            amount_per_share=D(amount),
            currency="BRL",
            raw_data="{}",
        )
        db.add(event)
        db.commit()
        return event.id


def worker(app, tmp_path, cvm: FakeCvm) -> OfficialDocumentsWorker:
    return OfficialDocumentsWorker(
        app.state.database, tmp_path / "cvm", client=cvm.client(), cvm_pace=0, fnet_pace=0, blocked_pause=600
    )


def drain(queue: OfficialDocumentsWorker, steps: int = 20) -> None:
    for _ in range(steps):
        queue.step()
        if all(name in queue._idle for name in ("cvm", "fnet")):
            return
    raise AssertionError("A fila não terminou.")


def details(client, instrument_id):
    data = client.get(f"/api/listed/{instrument_id}").json()
    return data, [e for e in data["history"]["events"] if e.get("action_id") or e["type"] == "distribution_gap"]


def test_reports_replace_a_yahoo_sum_which_the_origin_no_longer_shows(client, app, post_headers, tmp_path):
    instrument_id = hold(client, app, post_headers, "FICT4", "BRFICTACNPR1")
    yahoo_id = yahoo_event(app, instrument_id, date(2025, 12, 19), "0.30")
    cvm = FakeCvm(
        reports={
            "111": (
                "2025-12-10",
                report_pdf(
                    Report(
                        "9001",
                        "18/12/2025",
                        [
                            ("BRFICTACNPR1", "0,1000000000", "30/01/2026"),
                            ("BRFICTACNOR4", "0,1000000000", "30/01/2026"),
                        ],
                    )
                ),
            ),
            "222": (
                "2025-12-10",
                report_pdf(Report("9002", "12/18/2025 12:00:00 AM", [("BRFICTACNPR1", "0.2000000000", "27/02/2026")])),
            ),
            # Before the first trade's lookback window: never downloaded.
            "100": ("2024-01-10", report_pdf(Report("9000", "18/01/2024", [("BRFICTACNPR1", "0,5", "30/01/2024")]))),
        }
    )
    drain(worker(app, tmp_path, cvm))
    assert not any("numProtocolo=100&" in url for url in cvm.requests)

    data, events = details(client, instrument_id)
    official = sorted(events, key=lambda e: e["amount_per_share"])
    assert [(e["source"], e["ex_date"], e["eligibility_date"], D(e["amount_per_share"])) for e in official] == [
        ("cvm_report", "2025-12-19", "2025-12-18", D("0.1")),
        ("cvm_report", "2025-12-19", "2025-12-18", D("0.2")),
    ]
    assert [e["payment_date"] for e in official] == ["2026-01-30", "2026-02-27"]
    assert D(data["history"]["summary"]["distributions_received"]) == D("30")
    origin = official[0]["origin"]
    # The official documents replace Yahoo's value: the origin shows them alone.
    assert [source["source"] for source in origin["sources"]] == ["cvm_report"]
    # The report does not say whether it is a dividend or JCP.
    assert not origin["type_confirmed"] and official[0]["type"] == "cash_distribution"
    document = client.get(f"/api/source-documents/{origin['sources'][0]['document_id']}")
    assert document.status_code == 200 and document.headers["content-type"] == "application/pdf"
    assert document.content.startswith(b"%PDF")
    with Session(app.state.database.engine) as db:
        assert db.get(CorporateAction, yahoo_id).status == "superseded"

    # A corrected version of the second distribution (same provento protocol).
    cvm.reports["333"] = (
        "2025-12-12",
        report_pdf(Report("9002", "18/12/2025", [("BRFICTACNPR1", "0,2500000000", "27/02/2026")], version=2)),
    )
    drain(worker(app, tmp_path / "next-day", cvm))  # A later index lists the new filing.
    data, events = details(client, instrument_id)
    corrected = max(events, key=lambda e: D(e["amount_per_share"]))
    assert corrected["action_id"] == official[1]["action_id"] and D(corrected["amount_per_share"]) == D("0.25")
    assert corrected["origin"]["sources"][0]["detail"].endswith("(versão 2)")
    assert D(data["history"]["summary"]["distributions_received"]) == D("35")


def test_a_refused_download_pauses_the_queue_and_stores_nothing(client, app, post_headers, tmp_path):
    hold(client, app, post_headers, "FICT4", "BRFICTACNPR1")
    cvm = FakeCvm(
        blocked=True,
        reports={"111": ("2025-12-10", report_pdf(Report("9001", "18/12/2025", [("BRFICTACNPR1", "0,1", "")])))},
    )
    clock = [1000.0]
    queue = OfficialDocumentsWorker(
        app.state.database,
        tmp_path / "cvm",
        client=cvm.client(),
        cvm_pace=20,
        fnet_pace=2,
        blocked_pause=600,
        clock=lambda: clock[0],
    )
    queue.step()
    assert queue.ready_at["cvm"] == 1600
    queue.wake()  # New trades do not lift the pause.
    assert queue.ready_at["cvm"] == 1600
    with Session(app.state.database.engine) as db:
        assert db.exec(select(SourceDocument)).all() == []


def test_fund_notices_become_income_events_and_the_latest_notice_wins(client, app, post_headers, tmp_path):
    instrument_id = hold(client, app, post_headers, "FICT11", "BRFICTCTF000", kind="FII")
    yahoo_id = yahoo_event(app, instrument_id, date(2025, 11, 28), "1.00")
    cvm = FakeCvm(
        funds={"BRFICTCTF000": "22.222.222/0001-22"},
        fund_notices=[
            {"id": 1, "status": "IC", "dataEntrega": "29/12/2025 18:00"},
            {"id": 2, "status": "AC", "dataEntrega": "30/12/2025 18:00"},
            {"id": 3, "status": "AC", "dataEntrega": "02/01/2026 09:00"},
        ],
        fund_documents={
            1: fund_notice_xml("BRFICTCTF000", "FICT11", date(2025, 11, 27), "0.90", date(2026, 1, 14)),
            2: fund_notice_xml(
                "BRFICTCTF000", "FICT11", date(2025, 11, 27), "1.00", date(2026, 1, 14), old_schema=True
            ),
            3: fund_notice_xml("BRFICTCTF000", "FICT11", date(2025, 11, 27), "1.10", date(2026, 1, 15)),
        },
    )
    drain(worker(app, tmp_path, cvm))
    _, events = details(client, instrument_id)
    assert [(e["type"], e["source"], e["ex_date"], D(e["amount_per_share"]), e["payment_date"]) for e in events] == [
        ("income", "fnet_notice", "2025-11-28", D("1.10"), "2026-01-15")
    ]
    assert D(events[0]["withholding"]) == 0 and events[0]["tax_treatment"] == "known"
    assert events[0]["origin"]["type_confirmed"]
    with Session(app.state.database.engine) as db:
        assert sorted(d.document_key for d in db.exec(select(SourceDocument)).all()) == [
            "fnet_notice:2",
            "fnet_notice:3",
        ]
        assert db.get(CorporateAction, yahoo_id).status == "superseded"


def test_a_fund_no_source_typed_is_found_in_the_cvm_reports_and_becomes_a_fii(client, app, post_headers, tmp_path):
    instrument_id = hold(client, app, post_headers, "FICT11", "BRFICTCTF000", kind=None)
    cvm = FakeCvm(
        funds={"BRFICTCTF000": "22.222.222/0001-22"},
        fund_notices=[{"id": 2, "status": "AC", "dataEntrega": "30/12/2025 18:00"}],
        fund_documents={2: fund_notice_xml("BRFICTCTF000", "FICT11", date(2025, 12, 30), "1.00", date(2026, 1, 14))},
    )
    drain(worker(app, tmp_path, cvm))
    _, events = details(client, instrument_id)
    assert [(e["type"], e["source"], D(e["amount_per_share"])) for e in events] == [
        ("income", "fnet_notice", D("1.00"))
    ]
    with Session(app.state.database.engine) as db:
        fund = db.get(Instrument, instrument_id)
        assert (fund.instrument_type, fund.classification_source) == ("FII", "cvm")


def b3_item(
    isin: str, day: date, gross: str, index: int, kind: str = "jcp", payment: date | None = None
) -> OfficialItem:
    return OfficialItem(
        source="b3_notice",
        reference=f"b3:{day}:{isin}:{index}",
        isin=isin,
        ticker="FICT4",
        gross=D(gross),
        kind=kind,
        ex_date=day,
        payment=payment,
        approved=date(2025, 12, 1),
        withholding=D(gross) * D("0.15") if kind == "jcp" else None,
    )


def test_a_notice_joins_the_report_of_the_same_distribution(client, app, post_headers, tmp_path):
    instrument_id = hold(client, app, post_headers, "FICT4", "BRFICTACNPR1")
    day = date(2025, 12, 19)
    with Session(app.state.database.engine) as db:
        instrument = db.get(Instrument, instrument_id)
        store_document(
            db,
            key="cvm_report:1",
            source="cvm_report",
            url=rad_link("1"),
            content=b"%PDF",
            content_type="application/pdf",
            items=[
                OfficialItem(
                    source="cvm_report",
                    reference="cvm:9:BRFICTACNPR1",
                    isin="BRFICTACNPR1",
                    gross=D("0.2"),
                    com_date=date(2025, 12, 18),
                    payment=date(2026, 2, 27),
                )
            ],
        )
        store_document(
            db,
            key=f"b3_notice:{day}",
            source="b3_notice",
            url="https://b3/notice",
            content=b"<pre>",
            content_type="text/html",
            items=[
                b3_item("BRFICTACNPR1", day, "0.20000000000", 0, payment=date(2026, 2, 27)),
                b3_item("BRFICTACNPR1", day, "0.10", 1, kind="dividend", payment=date(2026, 1, 30)),
            ],
        )
        apply_documents(db, instrument)
        db.commit()
    _, events = details(client, instrument_id)
    by_value = {D(e["amount_per_share"]): e for e in events}
    jcp = by_value[D("0.2")]
    assert (jcp["type"], jcp["eligibility_date"], jcp["tax_treatment"]) == ("jcp", "2025-12-18", "estimated")
    assert [s["source"] for s in jcp["origin"]["sources"]] == ["cvm_report", "b3_notice"]
    assert (
        by_value[D("0.1")]["type"] == "dividend" and by_value[D("0.1")]["origin"]["sources"][0]["source"] == "b3_notice"
    )


def test_a_manual_correction_of_a_superseded_event_stands(client, app, post_headers):
    instrument_id = hold(client, app, post_headers, "FICT4", "BRFICTACNPR1")
    day = date(2025, 12, 19)
    yahoo_id = yahoo_event(app, instrument_id, day, "0.30")
    client.get(f"/api/listed/{instrument_id}")  # Books the Yahoo event automatically.
    with Session(app.state.database.engine) as db:
        credit = db.exec(
            select(CorporateActionCredit).where(CorporateActionCredit.corporate_action_id == yahoo_id)
        ).one()
        credit.reconciliation_status, credit.amount, credit.note = "confirmed", D("27.50"), "Conferido no extrato"
        db.add(credit)
        store_document(
            db,
            key=f"b3_notice:{day}",
            source="b3_notice",
            url="https://b3/notice",
            content=b"<pre>",
            content_type="text/html",
            items=[b3_item("BRFICTACNPR1", day, "0.30", 0)],
        )
        apply_documents(db, db.get(Instrument, instrument_id))
        db.commit()
    data, events = details(client, instrument_id)
    assert [(e["source"], e["superseded"], e["status"]) for e in events] == [("yahoo", True, "needs_review")]
    assert D(data["history"]["summary"]["distributions_received"]) == D("27.50")


def test_a_new_distribution_period_without_any_event_is_flagged(client, app, post_headers):
    instrument_id = hold(client, app, post_headers, "FICT4", "BRFICTACNPR1")
    yahoo_event(app, instrument_id, date(2025, 12, 19), "0.30")
    with Session(app.state.database.engine) as db:
        for day, number in (
            (date(2025, 11, 28), 100),
            (date(2025, 12, 1), 101),
            (date(2025, 12, 18), 101),
            (date(2025, 12, 19), 102),
        ):
            raw = json.dumps({"ticker": "FICT4", "isin": "BRFICTACNPR1", "distribution": number})
            db.add(
                DailyPrice(
                    instrument_id=instrument_id,
                    trading_date=day,
                    close=D("10"),
                    currency="BRL",
                    source="b3_cotahist",
                    adjustment_basis="unadjusted",
                    raw_data=raw,
                )
            )
        db.commit()
    _, events = details(client, instrument_id)
    gaps = [e for e in events if e["type"] == "distribution_gap"]
    # 19/12 is Yahoo's ex-date; 01/12 has no event in any source.
    assert [e["date"] for e in gaps] == ["2025-12-01"]


def test_a_period_b3_marks_as_an_update_is_not_a_gap(client, app, post_headers):
    instrument_id = hold(client, app, post_headers, "FICT11", "BRFICTCTF001", kind="ETF")
    with Session(app.state.database.engine) as db:
        # B3 opens a new period for an "atualização" (CI ATZ) and ends it
        # without another number; a later one with "CI ER" is a payment.
        for day, number, spec in (
            (date(2025, 11, 28), 100, "CI"),
            (date(2025, 12, 1), 101, "CI ATZ"),
            (date(2025, 12, 12), 101, "CI"),
            (date(2025, 12, 19), 102, "CI ERA"),
        ):
            raw = json.dumps(
                {"ticker": "FICT11", "isin": "BRFICTCTF001", "distribution": number, "specification": spec}
            )
            db.add(
                DailyPrice(
                    instrument_id=instrument_id,
                    trading_date=day,
                    close=D("10"),
                    currency="BRL",
                    source="b3_cotahist",
                    adjustment_basis="unadjusted",
                    raw_data=raw,
                )
            )
        db.commit()
    _, events = details(client, instrument_id)
    assert [e["date"] for e in events if e["type"] == "distribution_gap"] == ["2025-12-19"]


def test_an_update_is_recognized_after_the_listing_segment_and_as_ex_update():
    from app.market.quantity_events import update_only

    assert update_only("CI ATZ") and update_only("ON ATZ NM") and update_only("PN ATZ N2") and update_only("CI EA")
    assert (
        not update_only("CI ERA") and not update_only("ON ED NM") and not update_only("ON NM") and not update_only(None)
    )


def test_several_rows_of_one_security_add_up_and_a_refiled_report_counts_once(client, app, post_headers):
    from app.sources.cvm_distributions import parse_report

    instrument_id = hold(client, app, post_headers, "FICT4", "BRFICTACNPR1")
    yahoo_event(app, instrument_id, date(2025, 12, 19), "0.60")  # Yahoo sums the day.
    together = report_pdf(
        Report(
            "9001",
            "18/12/2025",
            [
                ("BRFICTACNPR1", "0,3", "30/01/2026"),
                ("BRFICTACNPR1", "0,2", "30/01/2026"),
                ("BRFICTACNPR1", "0,1", "27/02/2026"),
            ],
        )
    )
    # The second distribution of the day, filed twice under different protocols.
    once = report_pdf(Report("9100", "18/12/2025", [("BRFICTACNPR1", "0,05", "")]))
    again = report_pdf(Report("9101", "18/12/2025", [("BRFICTACNPR1", "0,05", "30/06/2026")], version=2))
    with Session(app.state.database.engine) as db:
        for key, document in (("1", together), ("2", once), ("3", again)):
            store_document(
                db,
                key=f"cvm_report:{key}",
                source="cvm_report",
                url=rad_link(key),
                content=document,
                content_type="application/pdf",
                items=parse_report(document),
            )
        apply_documents(db, db.get(Instrument, instrument_id))
        db.commit()
    _, events = details(client, instrument_id)
    assert sorted(D(e["amount_per_share"]) for e in events) == [D("0.05"), D("0.1"), D("0.2"), D("0.3")]
    assert next(e for e in events if D(e["amount_per_share"]) == D("0.05"))["payment_date"] == "2026-06-30"
    assert all(s["source"] == "cvm_report" for e in events for s in e["origin"]["sources"])


def test_jcp_approved_in_2025_and_paid_in_2026_is_15_percent_with_a_warning(client, app, post_headers):
    instrument_id = hold(client, app, post_headers, "FICT4", "BRFICTACNPR1")
    day = date(2025, 12, 23)
    item = OfficialItem(
        source="b3_notice",
        reference=f"b3:{day}:BRFICTACNPR1:0",
        isin="BRFICTACNPR1",
        ticker="FICT4",
        gross=D("1"),
        kind="jcp",
        ex_date=day,
        payment=date(2026, 3, 20),
        approved=date(2025, 12, 11),
        withholding=D("0.15"),
    )
    with Session(app.state.database.engine) as db:
        store_document(
            db,
            key=f"b3_notice:{day}",
            source="b3_notice",
            url="https://b3/notice",
            content=b"<pre>",
            content_type="text/html",
            items=[item],
        )
        apply_documents(db, db.get(Instrument, instrument_id))
        db.commit()
    _, events = details(client, instrument_id)
    assert D(events[0]["withholding"]) == 15 and "15% ou 17,5%" in events[0]["tax_warning"]


def b3_company_pages(cvm: FakeCvm, history: list[dict], recent: list[dict], requests: list[str]) -> httpx.Client:
    """B3's company pages for FICT; everything else is the fake CVM."""
    import base64

    def handler(request: httpx.Request) -> httpx.Response:
        if "listedCompaniesProxy" not in request.url.path:
            return cvm.handler(request)
        method, encoded = request.url.path.rsplit("/", 2)[-2:]
        params = json.loads(base64.b64decode(encoded))
        requests.append(method)
        if method == "GetListedSupplementCompany":
            if params["issuingCompany"] != "FICT":
                return httpx.Response(200, json=[])
            return httpx.Response(200, json=[{"tradingName": "FICTICIA", "cashDividends": recent}])
        page = params["pageNumber"]
        rows = history[(page - 1) * 1 : page * 1]  # One row per page: paging is followed.
        return httpx.Response(200, json={"page": {"pageNumber": page, "totalPages": len(history)}, "results": rows})

    return httpx.Client(transport=httpx.MockTransport(handler))


def cash_row(share_class: str, com_date: str, value: str, label: str, approved: str = "01/12/2025") -> dict:
    return {
        "typeStock": share_class,
        "dateApproval": approved,
        "valueCash": value,
        "ratio": "1",
        "corporateAction": label,
        "lastDatePriorEx": com_date,
        "closingPricePriorExDate": "10,00",
        "quotedPerShares": "1",
    }


def test_b3_company_pages_replace_yahoo_with_each_distribution_of_the_class(client, app, post_headers, tmp_path):
    instrument_id = hold(client, app, post_headers, "FICT4", "BRFICTACNPR1")
    yahoo_id = yahoo_event(app, instrument_id, date(2025, 12, 19), "0.30")
    history = [
        cash_row("PN", "18/12/2025", "0,2", "JRS CAP PROPRIO"),
        cash_row("PN", "18/12/2025", "0,1", "DIVIDENDO"),
        cash_row("ON", "18/12/2025", "0,5", "DIVIDENDO"),
    ]
    recent = [
        {
            "isinCode": "BRFICTACNOR4",
            "label": "JRS CAP PROPRIO",
            "rate": "0,2",
            "lastDatePrior": "18/12/2025",
            "paymentDate": "30/01/2026",
        },
        {
            "isinCode": "BRFICTACNPR1",
            "label": "JRS CAP PROPRIO",
            "rate": "0,2",
            "lastDatePrior": "18/12/2025",
            "paymentDate": "27/02/2026",
        },
    ]
    requests: list[str] = []
    queue = OfficialDocumentsWorker(
        app.state.database,
        tmp_path / "cvm",
        client=b3_company_pages(FakeCvm(), history, recent, requests),
        cvm_pace=0,
        fnet_pace=0,
        cash_pace=0,
    )
    for _ in range(10):
        queue.step()
    assert requests.count("GetListedCashDividends") == 3  # Once a day: later steps fetch nothing.
    _, events = details(client, instrument_id)
    found = sorted((e["type"], e["source"], e["ex_date"], D(e["amount_per_share"]), e["payment_date"]) for e in events)
    assert found == [
        ("dividend", "b3_cash", "2025-12-19", D("0.1"), None),
        ("jcp", "b3_cash", "2025-12-19", D("0.2"), "2026-02-27"),
    ]
    jcp = next(e for e in events if e["type"] == "jcp")
    assert D(jcp["withholding"]) == D("3") and jcp["tax_treatment"] == "estimated"
    assert [s["label"] for s in jcp["origin"]["sources"]] == ["Proventos em dinheiro (B3)"]
    with Session(app.state.database.engine) as db:
        assert db.get(CorporateAction, yahoo_id).status == "superseded"


def test_a_failing_step_is_tried_again_in_a_minute(app, tmp_path):
    from app.market.official_worker import RETRY

    clock = [1000.0]
    queue = OfficialDocumentsWorker(
        app.state.database, tmp_path / "cvm", client=FakeCvm().client(), clock=lambda: clock[0]
    )

    def fail():
        raise RuntimeError("database is locked")

    queue._fnet_step = fail
    queue.step()
    assert queue.ready_at["fnet"] == 1000 + RETRY


def test_a_company_page_on_its_way_counts_as_a_document_in_the_queue(client, app, post_headers, tmp_path):
    instrument_id = hold(client, app, post_headers, "FICT4", "BRFICTACNPR1")
    down = OfficialDocumentsWorker(
        app.state.database, tmp_path / "cvm", client=FakeCvm().client(), cvm_pace=0, fnet_pace=0, cash_pace=0
    )
    down._cash_step()  # B3 unavailable (the fake answers 404): still to fetch.
    assert down.pending == {instrument_id: 1}
    up = OfficialDocumentsWorker(
        app.state.database,
        tmp_path / "cvm",
        cvm_pace=0,
        fnet_pace=0,
        cash_pace=0,
        client=b3_company_pages(FakeCvm(), [cash_row("PN", "18/12/2025", "0,1", "DIVIDENDO")], [], []),
    )
    up._cash_step()
    assert up.pending == {}


def test_a_scheduled_sync_reads_as_queued_until_it_starts(client, app, post_headers):
    from app.market.data import queue_sync
    from app.models import MarketDataSync

    instrument_id = hold(client, app, post_headers, "FICT4", "BRFICTACNPR1")
    with Session(app.state.database.engine) as db:
        db.add(MarketDataSync(instrument_id=instrument_id, status="ready", stage="notices"))
        db.commit()
        queue_sync(db, instrument_id)  # More notes of the same security were imported.
    status = next(s for s in client.get("/api/market-data/status").json() if s["instrument_id"] == instrument_id)
    assert (status["status"], status["stage"]) == ("pending", None)
    with Session(app.state.database.engine) as db:
        sync = db.exec(select(MarketDataSync).where(MarketDataSync.instrument_id == instrument_id)).one()
        sync.status = "syncing"
        db.add(sync)
        db.commit()
        queue_sync(db, instrument_id)  # Running: left as it is.
        db.refresh(sync)
        assert sync.status == "syncing"


def test_a_fund_cnpj_is_the_one_that_reports_the_isin_most_often(tmp_path):
    from app.sources.cvm_distributions import CvmOpenData
    from tests.official_factory import _zip

    right, wrong = "28.757.546/0001-00", "07.583.627/0001-61"

    def handler(request: httpx.Request) -> httpx.Response:
        year = int(request.url.path.rsplit("_", 1)[1][:4])
        # Every month the fund reports its ISIN; in 2026 another fund also did, twice.
        rows = [[right, "BRXPMLCTF000"]] * 12 + ([[wrong, "BRXPMLCTF000"]] * 2 if year == 2026 else [])
        return httpx.Response(
            200, content=_zip(f"inf_mensal_fii_geral_{year}.csv", ["CNPJ_Fundo_Classe", "Codigo_ISIN"], rows)
        )

    data = CvmOpenData(
        tmp_path,
        httpx.Client(transport=httpx.MockTransport(handler)),
        now=lambda: datetime(2026, 11, 14, tzinfo=UTC),
    )
    assert data.funds({"BRXPMLCTF000"}, 2025) == {"BRXPMLCTF000": right}


def test_new_trades_are_checked_without_counting_documents_until_each_source_looks(client, app, post_headers, tmp_path):
    instrument_id = hold(client, app, post_headers, "FICT11", "BRFICTCTF000", kind="FII")
    stock_id = instrument_id + 1  # Some other security of the same import.
    cvm = FakeCvm(
        funds={"BRFICTCTF000": "22.222.222/0001-22"},
        fund_notices=[{"id": 2, "status": "AC", "dataEntrega": "30/12/2025 18:00"}],
        fund_documents={2: fund_notice_xml("BRFICTCTF000", "FICT11", date(2025, 12, 30), "1.00", date(2026, 1, 14))},
    )
    queue = worker(app, tmp_path, cvm)
    woken: list[bool] = []
    queue.on_wake = lambda: woken.append(True)
    queue.wake([instrument_id, stock_id])  # An import: the sync ended, the documents follow.
    assert woken == [True]  # The app's loop leaves its idle pause.
    assert (queue.checking, queue.pending) == ({instrument_id, stock_id}, {})
    queue._fnet_step()  # Fetches the fund's list: a fund has no CVM report; the other is no fund.
    assert queue.checking == {instrument_id, stock_id} and queue._expected["fnet"] == {instrument_id}
    assert queue._expected["cvm"] == {stock_id}
    queue._fnet_step()  # Reads the list: one notice to download.
    assert queue.checking == {stock_id} and queue.pending == {instrument_id: 1}
    queue._cvm_step()  # The companies looked at.
    assert queue.checking == set()
    drain(queue)
    assert queue.pending == {}
    status = next(s for s in client.get("/api/market-data/status").json() if s["instrument_id"] == instrument_id)
    assert (status["documents_pending"], status["documents_checking"]) == (0, False)


def test_a_dropped_rad_connection_is_handled_like_any_network_failure():
    from curl_cffi.requests.exceptions import RequestException

    from app.sources.cvm_distributions import ReportEntry, fetch_report

    class Dropped:
        def get(self, url):
            raise RequestException("Connection closed abruptly")

    entry = ReportEntry("11.111.111/0001-11", "FICTICIA", date(2025, 12, 10), "2025-12-10", 1, rad_link("111"))
    try:
        fetch_report(Dropped(), entry)
    except httpx.HTTPError as error:
        assert "closed" in str(error)
    else:
        raise AssertionError("A falha da conexão sumiu.")


def test_stored_copies_are_read_again_only_when_the_readers_changed(client, app, monkeypatch):
    from sqlmodel import Session, select

    from app.market import official_distributions
    from app.models import SourceDocument

    day = date(2025, 1, 10)
    read = []
    monkeypatch.setattr(official_distributions, "PARSERS_VERSION", 7)
    with Session(app.state.database.engine) as db:
        store_document(
            db,
            key=f"b3_notice:{day}",
            source="b3_notice",
            url="https://b3/notice",
            content=b"<pre>",
            content_type="text/html",
            reference_date=day,
        )
        db.commit()
        assert db.exec(select(SourceDocument.parsers_version)).one() == 7
    import app.sources.b3_distributions as notices

    monkeypatch.setattr(notices, "notice_items", lambda html, day, url: read.append(day) or [])
    with Session(app.state.database.engine) as db:
        assert official_distributions.reparse_documents(db) == set()
    assert read == []  # Read by the current readers: left alone.
    monkeypatch.setattr(official_distributions, "PARSERS_VERSION", 8)
    with Session(app.state.database.engine) as db:
        official_distributions.reparse_documents(db)
        db.commit()
        assert db.exec(select(SourceDocument.parsers_version)).one() == 8
    assert read == [day]
