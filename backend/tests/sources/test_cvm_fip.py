from __future__ import annotations

import io
from datetime import date, datetime
from decimal import Decimal

import httpx

from app.sources.cvm_fip import FipData, carried, class_code, read_report
from app.sources.cvm_funds import FundData

MASTER = "12345678000190"
SINGLE = "98765432000110"
HEADER = (
    "TP_FUNDO_CLASSE;CNPJ_FUNDO_CLASSE;DENOM_SOCIAL;DT_COMPTC;VL_PATRIM_LIQ;PUBLICO_ALVO;CLASSE_COTA;VL_QUOTA_CLASSE"
)
OLD_HEADER = "CNPJ_FUNDO;DENOM_SOCIAL;DT_COMPTC;VL_PATRIM_LIQ;PUBLICO_ALVO;CLASSE_COTA;VL_QUOTA_CLASSE"
MASTER_NAME = "ALFA MASTER FUNDO DE INVESTIMENTO EM PARTICIPAÇÕES MULTIESTRATÉGIA"
SINGLE_NAME = "BETA FUNDO DE INVESTIMENTO EM PARTICIPAÇÕES"


def report(*rows: str, header: str = HEADER) -> bytes:
    return ("\r\n".join([header, *rows]) + "\r\n").encode("latin-1")


def four_month_2026() -> bytes:
    return report(
        f"CLASSES - FIP;12.345.678/0001-90;{MASTER_NAME};2026-04-30;100;Investidores qualificados;1;1000.00000000",
        f"CLASSES - FIP;12.345.678/0001-90;{MASTER_NAME};2026-08-31;100;Investidores qualificados;1;969.58616770",
        f"CLASSES - FIP;12.345.678/0001-90;{MASTER_NAME};2026-08-31;100;Investidores qualificados;2;977.59986140",
        # Filed again: the last row stays.
        f"CLASSES - FIP;12.345.678/0001-90;{MASTER_NAME};2026-08-31;100;Investidores qualificados;2;977.60000000",
        f"FIP;98.765.432/0001-10;{SINGLE_NAME};2026-04-30;100;Investidores profissionais;Única;5.5",
        # Negative equity, a quota of zero: nothing to value.
        f"FIP;98.765.432/0001-10;{SINGLE_NAME};2026-08-31;-100;Investidores profissionais;Única;-2.1",
        "FIP;11.111.111/0001-11;GAMA FIP;2026-08-31;0;Investidores profissionais;1;0",
    )


def offline() -> httpx.Client:
    """CVM without the years not stored here."""
    return httpx.Client(transport=httpx.MockTransport(lambda request: httpx.Response(404)))


def stored(tmp_path) -> FipData:
    fip = FipData(tmp_path / "fip", client=offline(), now=lambda: datetime(2026, 12, 10, 12))
    fip.store_year(2026, read_report(io.BytesIO(four_month_2026())))
    fip.store_year(
        2025,
        read_report(
            io.BytesIO(
                report(f"FIP;98.765.432/0001-10;{SINGLE_NAME};2025-12-31;100;Investidores profissionais;CLASSE UNICA;5")
            )
        ),
    )
    return fip


def test_class_codes_keep_letters_and_digits():
    assert [class_code(label) for label in ("1", "A", "Classe A", "CLASSE B", "1ª CLASSE", "Única", "", None)] == [
        "1",
        "A",
        "A",
        "B",
        "1",
        "UNICA",
        "UNICA",
        "UNICA",
    ]
    assert class_code("VOX IS2B COINVESTIMENTO II FIP") == "VOXIS2BCOINVEST"


def test_the_report_reads_both_layouts_one_row_per_fund_class_and_date():
    table = read_report(io.BytesIO(four_month_2026()))
    rows = table.to_pylist()
    assert [(row["cnpj"], row["share_class"], row["date"], row["quota"]) for row in rows] == [
        (12345678000190, "1", date(2026, 4, 30), "1000"),
        (12345678000190, "1", date(2026, 8, 31), "969.5861677"),
        (12345678000190, "2", date(2026, 8, 31), "977.6"),
        (98765432000110, "UNICA", date(2026, 4, 30), "5.5"),
    ]
    # Before 2024, the quarterly report: the fund's CNPJ under another name.
    old = read_report(
        io.BytesIO(report(f"98.765.432/0001-10;{SINGLE_NAME};2023-12-31;1;Investidores;1;4.2", header=OLD_HEADER))
    )
    assert old.to_pylist()[0]["quota"] == "4.2"


def test_a_fund_with_several_classes_is_a_series_per_class(tmp_path):
    data = FundData(tmp_path / "funds", fip=stored(tmp_path))
    found = data.search("alfa master")
    assert [entry.key for entry in found] == [f"{MASTER}-1", f"{MASTER}-2"]
    assert found[1].short_name == "Alfa Master FIP Multiestratégia · Classe de cotas 2"
    assert (found[0].fund_type, found[0].come_cotas, found[0].pension) == ("FIP", False, False)
    # A single class is the fund's CNPJ; a FIP is never a pension fund.
    assert [entry.key for entry in data.search("beta")] == [SINGLE]
    assert data.search("beta", pension=True) == []
    assert [entry.key for entry in data.search("98.765.432")] == [SINGLE]
    # The CNPJ alone still names the first class.
    assert data.entry(MASTER) is not None and data.is_fip(MASTER)
    assert data.quotes(MASTER, None, date(2026, 1, 1), date(2026, 12, 10)) == [
        (date(2026, 4, 30), Decimal("1000")),
        (date(2026, 8, 31), Decimal("969.5861677")),
    ]
    assert data.quotes(MASTER, "2", date(2026, 1, 1), date(2026, 12, 10)) == [(date(2026, 8, 31), Decimal("977.6"))]


def test_a_days_quota_is_the_last_reports_and_the_series_repeats_it(tmp_path):
    data = FundData(tmp_path / "funds", fip=stored(tmp_path))
    # Months after the report, and across the year: the last one holds.
    assert data.quote_on(MASTER, None, date(2026, 7, 15)) == (date(2026, 4, 30), Decimal("1000"))
    assert data.quote_on(SINGLE, None, date(2026, 3, 2)) == (date(2025, 12, 31), Decimal("5"))
    assert data.quote_on(MASTER, None, date(2026, 4, 29)) is None
    days = [date(2026, 4, 29), date(2026, 4, 30), date(2026, 5, 4), date(2026, 9, 1)]
    assert carried(data.quotes(MASTER, None, date(2026, 1, 1), date(2026, 12, 10)), days) == [
        (date(2026, 4, 30), Decimal("1000")),
        (date(2026, 5, 4), Decimal("1000")),
        (date(2026, 9, 1), Decimal("969.5861677")),
    ]


def test_each_year_is_asked_again_after_a_day_and_unchanged_costs_a_304(tmp_path):
    calls: list[tuple[str, str | None]] = []

    def answer(request: httpx.Request) -> httpx.Response:
        calls.append((request.url.path, request.headers.get("if-none-match")))
        if "2026" not in request.url.path:
            return httpx.Response(404)
        if request.headers.get("if-none-match") == '"v1"':
            return httpx.Response(304)
        return httpx.Response(200, content=four_month_2026(), headers={"etag": '"v1"'})

    clock = {"now": datetime(2026, 12, 10, 12)}
    fip = FipData(tmp_path, client=httpx.Client(transport=httpx.MockTransport(answer)), now=lambda: clock["now"])
    assert fip.ensure() and fip.ready()
    assert [path.rsplit("/", 1)[1] for path, _ in calls] == [
        "inf_quadrimestral_fip_2024.csv",
        "inf_quadrimestral_fip_2025.csv",
        "inf_quadrimestral_fip_2026.csv",
    ]
    calls.clear()
    fip.ensure()
    # 2024 and 2025 are not there for now; 2026 is fresh.
    assert calls == []
    clock["now"] = datetime(2026, 12, 11, 13)
    fip.ensure()
    # A day later, the years CVM lacked are asked again with the stale one.
    assert [(path.rsplit("/", 1)[1], etag) for path, etag in calls] == [
        ("inf_quadrimestral_fip_2024.csv", None),
        ("inf_quadrimestral_fip_2025.csv", None),
        ("inf_quadrimestral_fip_2026.csv", '"v1"'),
    ]
    assert fip.entry(SINGLE) is not None
    # Before 2024, the quarterly report, only when a quota of then is asked.
    calls.clear()
    fip.quotes(SINGLE, None, date(2023, 6, 1), date(2023, 12, 31))
    assert calls == [("/dados/FIP/DOC/INF_TRIMESTRAL/DADOS/inf_trimestral_fip_2023.csv", None)]


def test_a_year_cvm_had_not_published_is_asked_again_once_it_may_be_there(tmp_path):
    published = {"2026": False}
    calls: list[str] = []

    def answer(request: httpx.Request) -> httpx.Response:
        calls.append(request.url.path.rsplit("/", 1)[1])
        if "2026" in request.url.path and published["2026"]:
            return httpx.Response(200, content=four_month_2026())
        return httpx.Response(404)

    clock = {"now": datetime(2026, 1, 5, 12)}
    fip = FipData(tmp_path, client=httpx.Client(transport=httpx.MockTransport(answer)), now=lambda: clock["now"])
    assert not fip.ensure_year(2026)
    # Within the hour, the 404 holds.
    clock["now"] = datetime(2026, 1, 5, 12, 30)
    calls.clear()
    assert not fip.ensure_year(2026) and calls == []
    # Published later: the same running app gets it.
    published["2026"] = True
    clock["now"] = datetime(2026, 1, 5, 13, 1)
    assert fip.ensure_year(2026) and calls == ["inf_quadrimestral_fip_2026.csv"]
    assert fip.entry(MASTER) is not None
