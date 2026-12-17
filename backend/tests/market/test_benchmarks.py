from __future__ import annotations

import base64
import io
import json
from datetime import date, datetime
from decimal import Decimal

import httpx
import pytest

from app.database import Database
from app.market import benchmarks
from app.models import BenchmarkQuote
from tests.conftest import register


def _ibov_year(payload_year: int) -> dict:
    """B3's day × month table: 2 and 3 January, 31 January, a null and an impossible 30 February."""
    if payload_year != 2025:
        return {"results": []}
    return {
        "min": {"day": 0},
        "results": [
            {"day": 2, "rateValue1": "120.125,39", "rateValue2": None},
            {"day": 3, "rateValue1": "118.532,68"},
            {"day": 30, "rateValue1": "126.912,78", "rateValue2": "999,00"},
        ],
    }


def _transport(calls: list[str], fail_b3: int = 0):
    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(str(request.url))
        if request.url.host == "api.bcb.gov.br":
            start = request.url.params["dataInicial"]
            if start.endswith("/2025"):
                return httpx.Response(
                    200,
                    json=[
                        {"data": "02/01/2025", "valor": "0.041957"},
                        {"data": "03/01/2025", "valor": "0.041957"},
                        {"data": "06/01/2025", "valor": "0.050000"},
                    ],
                )
            return httpx.Response(404, json={"erro": {"statusCode": 404, "detail": "Value(s) not found"}})
        params = json.loads(base64.b64decode(request.url.path.rsplit("/", 1)[1]))
        if len([c for c in calls if "indexStatisticsProxy" in c]) <= fail_b3:
            return httpx.Response(200, content=b"")
        return httpx.Response(200, json=_ibov_year(int(params["year"])))

    return httpx.MockTransport(handler)


@pytest.fixture
def database(settings):
    database = Database(settings)
    database.initialize()
    yield database
    database.dispose()


def test_parse_ibov_year_reads_the_day_by_month_table():
    closes = benchmarks.parse_b3_index_year(2025, _ibov_year(2025))
    assert closes == {
        date(2025, 1, 2): Decimal("120125.39"),
        date(2025, 1, 3): Decimal("118532.68"),
        date(2025, 1, 30): Decimal("126912.78"),
    }


def test_cdi_windows_take_at_most_ten_years_and_404_is_empty():
    calls: list[str] = []
    with httpx.Client(transport=_transport(calls)) as client:
        windows = list(benchmarks.fetch_cdi(client, date(1995, 1, 1), date(2026, 11, 21), sleep=lambda _: None))
    starts = [httpx.URL(url).params["dataInicial"] for url in calls]
    ends = [httpx.URL(url).params["dataFinal"] for url in calls]
    assert starts == ["01/01/1995", "01/01/2005", "01/01/2015", "01/01/2025"]
    assert ends == ["31/12/2004", "31/12/2014", "31/12/2024", "21/11/2026"]
    assert [len(window) for window in windows] == [0, 0, 0, 3]


def test_an_unconditional_304_is_retried_under_another_url():
    calls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(str(request.url))
        if "_" not in request.url.params:
            return httpx.Response(304)
        return httpx.Response(200, json=[{"data": "01/10/2026", "valor": "0.14"}])

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        windows = list(benchmarks.fetch_sgs(433, client, date(2026, 10, 1), date(2026, 11, 25), sleep=lambda _: None))
    assert windows == [{date(2026, 10, 1): Decimal("0.14")}]
    assert len(calls) == 2
    assert httpx.URL(calls[1]).params["dataFinal"] == "25/11/2026"


def test_refresh_stores_both_and_resumes_from_the_last_day(database):
    calls: list[str] = []
    with httpx.Client(transport=_transport(calls, fail_b3=1)) as client:
        written = benchmarks.refresh(
            database,
            client,
            today=date(2025, 1, 31),
            fetchers={
                code: lambda c, s, e, f=fetch: f(c, s, e, sleep=lambda _: None)
                for code, fetch in benchmarks.FETCHERS.items()
                if code in ("cdi", "ibov")
            },
        )
    # 1995 is retried once after an empty answer.
    assert written == {"cdi": 3, "ibov": 3}
    with database.session() as db:
        rows = db.exec(benchmarks.select(BenchmarkQuote).order_by(BenchmarkQuote.benchmark, BenchmarkQuote.day)).all()
        assert [(r.benchmark, r.day.isoformat(), str(r.value), r.source) for r in rows][:2] == [
            ("cdi", "2025-01-02", "0.041957", "bcb_sgs_12"),
            ("cdi", "2025-01-03", "0.041957", "bcb_sgs_12"),
        ]
    calls.clear()
    with httpx.Client(transport=_transport(calls)) as client:
        assert benchmarks.refresh(
            database,
            client,
            today=date(2025, 1, 31),
            fetchers={code: benchmarks.FETCHERS[code] for code in ("cdi", "ibov")},
        ) == {"cdi": 0, "ibov": 0}
    # From a week before the last stored day, not from 1995 again.
    assert httpx.URL(calls[0]).params["dataInicial"] == "30/12/2024"
    assert len(calls) == 2  # One CDI window and Ibovespa's 2025.


def test_a_failing_source_keeps_the_other(database):
    def broken(client, start, end):
        raise benchmarks.BenchmarkUnavailable("fora do ar")
        yield {}

    def ibov(client, start, end):
        yield {date(2025, 1, 2): Decimal("120125.39")}

    assert benchmarks.refresh(database, httpx.Client(), fetchers={"cdi": broken, "ibov": ibov}) == {"cdi": 0, "ibov": 1}


def test_cdi_accrues_each_rate_on_the_next_session():
    points = benchmarks.accumulated_cdi(
        [(date(2025, 1, 2), Decimal("1")), (date(2025, 1, 3), Decimal("2")), (date(2025, 1, 6), Decimal("3"))]
    )
    assert points == [
        (date(2025, 1, 2), Decimal("1")),
        (date(2025, 1, 3), Decimal("1.01")),
        (date(2025, 1, 6), Decimal("1.0302")),
    ]


def test_benchmarks_route(client, app):
    assert client.get("/api/benchmarks?start=2025-01-01").status_code == 401
    register(client)
    with app.state.database.session() as db:
        benchmarks.store(
            db,
            "cdi",
            {
                date(2025, 1, 2): Decimal("0.041957"),
                date(2025, 1, 3): Decimal("0.041957"),
                date(2025, 1, 6): Decimal("0.041957"),
            },
        )
        benchmarks.store(db, "ibov", {date(2025, 1, 2): Decimal("120125.39"), date(2025, 1, 3): Decimal("118532.68")})
    response = client.get("/api/benchmarks?start=2025-01-03&end=2025-01-31&codes=cdi,ibov")
    assert response.status_code == 200
    body = response.json()
    cdi, ibov = body["series"]
    assert cdi["code"] == "cdi" and cdi["through"] == "2025-01-06"
    # The range starts the factor at 1: the rate of 2 January is not in it.
    assert [(p["day"], p["value"]) for p in cdi["points"]] == [
        ("2025-01-03", "1.000000000000"),
        ("2025-01-06", "1.000419570000"),
    ]
    assert [(p["day"], p["value"]) for p in ibov["points"]] == [("2025-01-03", "118532.68")]
    assert client.get("/api/benchmarks?start=2025-02-01&end=2025-01-01").status_code == 422


def _anbima_workbook(rows) -> bytes:
    from openpyxl import Workbook

    workbook = Workbook()
    sheet = workbook.active
    sheet.append(["Índice", "Data de Referência", "Número Índice", "Variação Diária (%)"])
    for row in rows:
        sheet.append(row)
    content = io.BytesIO()
    workbook.save(content)
    return content.getvalue()


def test_anbima_reads_the_history_spreadsheet_and_keeps_the_range():
    content = _anbima_workbook(
        [
            ("IMA-B 5", datetime(2025, 1, 2), 9876.543211, None),
            ("IMA-B 5", datetime(2025, 1, 3), 9880.1, 0.0361),
            ("IMA-B 5", "sem data", 1.0, None),
        ]
    )
    calls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(str(request.url))
        return httpx.Response(200, content=content)

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        windows = list(benchmarks.FETCHERS["imab5"](client, date(2025, 1, 3), date(2025, 1, 31)))
    assert calls == [
        "https://s3-data-prd-use1-precos.s3.us-east-1.amazonaws.com/arquivos/indices-historico/IMAB5-HISTORICO.xls"
    ]
    assert windows == [{date(2025, 1, 3): Decimal("9880.1")}]
    with pytest.raises(benchmarks.BenchmarkUnavailable):
        benchmarks.parse_anbima(b"<html>not found</html>")


def test_yahoo_keeps_only_finished_sessions():
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path.endswith("/%5ESP500TR") or request.url.path.endswith("/^SP500TR")
        # 2 and 3 January 2025 at 9:30 in New York; the second has no close.
        return httpx.Response(
            200,
            json={
                "chart": {
                    "result": [
                        {
                            "meta": {"currency": "USD", "exchangeTimezoneName": "America/New_York"},
                            "timestamp": [1735828200, 1735914600],
                            "indicators": {"quote": [{"close": [12345.67, None]}]},
                        }
                    ],
                    "error": None,
                }
            },
        )

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        windows = list(benchmarks.FETCHERS["spx"](client, date(2025, 1, 1), date(2025, 1, 31)))
    assert windows == [{date(2025, 1, 2): Decimal("12345.67")}]


def test_ipca_compounds_each_month_over_its_days():
    months = [(date(2025, 1, 1), Decimal("1")), (date(2025, 2, 1), Decimal("2"))]
    points = dict(benchmarks.daily_ipca(months, date(2025, 1, 31), date(2025, 3, 15)))
    assert min(points) == date(2025, 1, 31) and points[date(2025, 1, 31)] == 1
    # The whole of February, and nothing after the last month published.
    assert points[date(2025, 2, 28)] == Decimal("1.020000000000")
    assert max(points) == date(2025, 2, 28)
    january = dict(benchmarks.daily_ipca(months[:1], date(2025, 1, 1), date(2025, 1, 31)))
    assert january[date(2025, 1, 31)] == (Decimal("1.01") ** (Decimal(30) / 31)).quantize(Decimal("1e-12"))


def test_route_filters_and_derives_ipca_and_sp500_in_reais(client, app):
    register(client)
    with app.state.database.session() as db:
        benchmarks.store(db, "ipca", {date(2024, 12, 1): Decimal("0.52"), date(2025, 1, 1): Decimal("0.16")})
        # The S&P on 2 and 3 January; no PTAX on 3 January (a made-up holiday).
        benchmarks.store(
            db,
            "spx",
            {date(2025, 1, 2): Decimal("100"), date(2025, 1, 3): Decimal("110"), date(2025, 1, 6): Decimal("120")},
        )
        benchmarks.store(
            db,
            "usd",
            {date(2024, 12, 31): Decimal("6.19"), date(2025, 1, 2): Decimal("6.2"), date(2025, 1, 6): Decimal("6.1")},
        )
    body = client.get("/api/benchmarks?start=2025-01-02&end=2025-01-10&codes=ipca,spx_brl").json()
    ipca, spx_brl = body["series"]
    assert ipca["code"] == "ipca" and ipca["through"] == "2025-01-31"
    assert ipca["points"][0] == {"day": "2025-01-02", "value": "1.000000000000"}
    assert ipca["points"][-1]["day"] == "2025-01-10"
    assert spx_brl["through"] == "2025-01-06"
    assert [(p["day"], p["value"]) for p in spx_brl["points"]] == [
        ("2025-01-02", "620.000000"),
        ("2025-01-03", "682.000000"),
        ("2025-01-06", "732.000000"),
    ]
    assert client.get("/api/benchmarks?start=2025-01-02&codes=cdi,xyz").status_code == 422
    assert len(client.get("/api/benchmarks?start=2025-01-02").json()["series"]) == len(benchmarks.BENCHMARKS)


def test_a_year_before_the_index_began_is_empty():
    assert benchmarks.parse_b3_index_year(1995, {"min": None, "max": None, "results": None}) == {}
    with pytest.raises(benchmarks.BenchmarkUnavailable):
        benchmarks.parse_b3_index_year(1995, {"erro": "x"})
