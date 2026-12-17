from __future__ import annotations

import io
import zipfile
from dataclasses import replace
from datetime import date, datetime, timedelta
from decimal import Decimal
from types import SimpleNamespace

import httpx
import pyarrow as pa
import pytest
from sqlmodel import Session, select

from app.core.taxation import tax_rate
from app.funds.ledger import FundLedgerError, available, estimate, redemption_estimate, replay
from app.funds.services import FIP_MOVEMENT_SOURCE, FIP_SOURCE
from app.funds.sync import synchronize_fund
from app.market.calendar import B3
from app.models import BenchmarkQuote, DailyPrice, Instrument, Movement
from app.security import CSRF_COOKIE_NAME
from app.sources.cvm_fip import FipData
from app.sources.cvm_fip import read_report as read_fip_report
from app.sources.cvm_funds import (
    QUOTE_SCHEMA,
    FundData,
    FundEntry,
    RedemptionTerms,
    build_registry,
    closed_period,
    fund_key,
    parse_key,
    periods,
    read_daily_report,
    short_name,
    statement_terms,
)
from app.sources.fund_names import display_name, subclass_name
from tests.conftest import register

FUND = "11111111000111"
PENSION = "22222222000122"
EQUITY = "33333333000133"


def csv_bytes(header: str, *rows: str) -> bytes:
    return ("\r\n".join([header, *rows]) + "\r\n").encode("latin-1")


# Registry ---------------------------------------------------------------------


def registry_files(tmp_path):
    archive = tmp_path / "registro_fundo_classe.zip"
    with zipfile.ZipFile(archive, "w") as output:
        output.writestr(
            "registro_fundo.csv",
            csv_bytes(
                "ID_Registro_Fundo;CNPJ_Fundo;Codigo_CVM;Tipo_Fundo;Denominacao_Social;Data_Cancelamento;Situacao",
                "10;11111111000111;1;FIF;ALFA FUNDO DE INVESTIMENTO FINANCEIRO RENDA FIXA RESPONSABILIDADE LIMITADA;;Em Funcionamento Normal",
                # CVM's file repeats whole rows.
                "10;11111111000111;1;FIF;ALFA FUNDO DE INVESTIMENTO FINANCEIRO RENDA FIXA RESPONSABILIDADE LIMITADA;;Em Funcionamento Normal",
                "20;22222222000122;2;FIF;BETA PREV FIF;;Em Funcionamento Normal",
                "30;44444444000144;3;FIDC;GAMA FIDC;;Em Funcionamento Normal",
            ),
        )
        output.writestr(
            "registro_classe.csv",
            csv_bytes(
                "ID_Registro_Fundo;ID_Registro_Classe;CNPJ_Classe;Tipo_Classe;Denominacao_Social;Situacao;Data_Inicio;"
                "Classificacao;Classificacao_Anbima;Tributacao_Longo_Prazo;Forma_Condominio;Exclusivo;Publico_Alvo;Data_Registro",
                "10;100;11111111000111;Classes de Cotas de Fundos FIF;ALFA FIF RENDA FIXA RESP LIMITADA;Em Funcionamento Normal;2020-01-02;"
                "Renda Fixa;Renda Fixa Duração Livre Grau de Invest.;N/A;Aberto;N;Público Geral;2025-01-02",
                "20;200;22222222000122;Classes de Cotas de Fundos FIF;BETA CLASSE;Em Funcionamento Normal;2020-01-02;"
                "Multimercado;Multimercados Livre;N/A;Aberto;S;Profissional;2025-01-02",
                "30;300;44444444000144;Classes de Cotas de Fundos FIDC;GAMA CLASSE;Em Funcionamento Normal;2020-01-02;;;;Fechado;N;Qualificado;2025-01-02",
            ),
        )
        output.writestr(
            "registro_subclasse.csv",
            csv_bytes(
                "ID_Registro_Classe;ID_Subclasse;Codigo_CVM;Data_Inicio;Denominacao_Social;Situacao;Forma_Condominio;Exclusivo;"
                "Publico_Alvo;Previdenciario;Exclusivo_INR;Exclusivo_Previdencia_Complementar",
                "100;ABCDE1734469682;9;2024-12-17;SUBCLASSE VAREJO DO ALFA;Em Funcionamento Normal;Aberto;N;Público Geral;N;N;N",
                "200;FGHIJ1734469682;9;2024-12-17;SUBCLASSE A DA BETA;Em Funcionamento Normal;Aberto;N;Profissional;S;N;N",
            ),
        )
    legacy = tmp_path / "cad_fi.csv"
    legacy.write_bytes(
        csv_bytes(
            "TP_FUNDO;CNPJ_FUNDO;DENOM_SOCIAL;DT_REG;DT_CONST;DT_CANCEL;SIT;CLASSE;CONDOM;FUNDO_EXCLUSIVO;TRIB_LPRAZO;PUBLICO_ALVO;CLASSE_ANBIMA",
            # Adapted: the RCVM 175 class stands.
            "FI;11.111.111/0001-11;ALFA FI RF;2005-01-01;2005-01-01;2025-06-01;CANCELADA;Renda Fixa;Aberto;N;S;;",
            "FI;55.555.555/0001-55;DELTA FIC FIA;2010-01-01;2010-01-01;2019-03-01;CANCELADA;Ações;Aberto;N;N/A;;Ações Livre",
            "FI;66.666.666/0001-66;EPSILON PREVIDENCIA FI;2012-01-01;2012-01-01;2020-01-01;CANCELADA;Multimercado;Aberto;N;S;;",
            "FIDC;77.777.777/0001-77;ZETA FIDC;2012-01-01;2012-01-01;;EM FUNCIONAMENTO NORMAL;FIDC;Fechado;N;;;",
        )
    )
    return archive, legacy


def test_registry_keys_classes_and_subclasses_by_cnpj_not_by_cvm_ids(tmp_path):
    entries = {entry.key: entry for entry in build_registry(*registry_files(tmp_path))}
    assert set(entries) == {
        FUND,
        f"{FUND}-ABCDE1734469682",
        PENSION,
        f"{PENSION}-FGHIJ1734469682",
        "55555555000155",
        "66666666000166",
    }
    alfa = entries[FUND]
    assert (alfa.source, alfa.fund_type, alfa.pension, alfa.come_cotas) == ("rcvm175", "FIF", False, True)
    # Fixed income: long term.
    assert alfa.tax_regime == "long_term"
    assert entries[f"{FUND}-ABCDE1734469682"].fund_name == alfa.name
    # Pension: by name (PREV) for the class, by the flag for the subclass.
    assert entries[PENSION].pension and entries[f"{PENSION}-FGHIJ1734469682"].pension
    legacy = entries["55555555000155"]
    assert (legacy.source, legacy.status, legacy.tax_regime) == ("icvm555", "Cancelado", "equity")
    assert entries["66666666000166"].pension


def test_registry_keeps_a_fund_cancelled_after_the_adaptation(tmp_path):
    """CVM drops the class of a fund adapted to RCVM 175 and then cancelled:
    only its row in registro_fundo.csv is left."""
    archive, legacy = registry_files(tmp_path)
    cancelled = tmp_path / "cancelled.zip"
    with zipfile.ZipFile(archive) as source, zipfile.ZipFile(cancelled, "w") as output:
        for name in source.namelist():
            content = source.read(name)
            if name == "registro_fundo.csv":
                content += csv_bytes(
                    "40;88888888000188;4;FI;ETA FIF EM COTAS DE FI MULTIMERCADO;2025-06-10;Cancelado",
                    "41;99999999000199;5;FI;TETA FI EM ACOES;2025-06-10;Cancelado",
                    "42;12121212000112;6;FIDC;IOTA FIDC;2025-06-10;Cancelado",
                    "43;13131313000113;7;FI;CAPA FI;1999-06-10;Cancelado",
                    "44;14141414000114;8;FI;LAMBDA FI;;Fase Pré-Operacional",
                    # In cad_fi.csv, which tells more.
                    "45;55555555000155;9;FI;DELTA FIC;2019-03-01;Cancelado",
                )
            output.writestr(name, content)
    before = {entry.key: entry for entry in build_registry(archive, legacy)}
    after = {entry.key: entry for entry in build_registry(cancelled, legacy)}
    assert set(after) - set(before) == {"88888888000188", "99999999000199"}
    assert all(after[key] == entry for key, entry in before.items())
    eta = after["88888888000188"]
    assert (eta.status, eta.cancelled_on, eta.tax_regime, eta.come_cotas, eta.pension) == (
        "Cancelado",
        date(2025, 6, 10),
        "long_term",
        True,
        False,
    )
    assert after["99999999000199"].tax_regime == "equity"


def test_search_by_name_or_cnpj_and_by_product(tmp_path):
    data = FundData(tmp_path / "funds")
    data.store_registry(build_registry(*registry_files(tmp_path)))
    assert [item.key for item in data.search("alfa", pension=False)] == [FUND, f"{FUND}-ABCDE1734469682"]
    assert data.search("alfa", pension=True) == []
    assert [item.key for item in data.search("beta", pension=True)][0] == PENSION
    assert [item.key for item in data.search("11.111.111/0001")] == [FUND, f"{FUND}-ABCDE1734469682"]
    assert data.entry(FUND, "ABCDE1734469682").name == "SUBCLASSE VAREJO DO ALFA"


def test_key_and_short_name():
    assert fund_key("11.111.111/0001-11", None) == FUND
    assert parse_key(f"{FUND}-abcde1734469682") == (FUND, "ABCDE1734469682")
    with pytest.raises(ValueError):
        parse_key("123")
    assert (
        short_name("GTI DIMONA BRASIL FUNDO DE INVESTIMENTO FINANCEIRO EM AÇÕES - RESPONSABILIDADE LIMITADA")
        == "Gti Dimona Brasil FIFA RL"
    )
    assert (
        short_name("XP CORPORATE TOP CRÉDITO PRIVADO FI RF LONGO PRAZO - RESP LIMITADA")
        == "XP Corporate Top CP FI RF LP RL"
    )


@pytest.mark.parametrize(
    "name, shown",
    [
        (
            "GUEPARDO C FUNDO DE INVESTIMENTO FINANCEIRO EM COTAS DE FUNDOS DE INVESTIMENTO EM AÇÕES",
            "Guepardo C FIFC FIA",
        ),
        ("WPA V FUNDO DE INVESTIMENTO FINANCEIRO EM COTAS DE FUNDOS DE INVESTIMENTO MULTIMERCADO", "WPA V FIFC FIM"),
        (
            "BTG PACTUAL NTN-B 2055 YIELD PREVIDÊNCIA FUNDO DE INVESTIMENTO FINANCEIRO RENDA FIXA",
            "BTG Pactual NTN-B 2055 Yield Prev FIF RF",
        ),
        ("DBMA FIF - CLASSE DE INVESTIMENTO EM AÇÕES - RESPONSABILIDADE LIMITADA", "Dbma FIF CIA RL"),
        ("FJRC EQUITY FIF - CLASSE DE INVESTIMENTO MULT CRED PRIV", "FJRC Equity FIF CIM CP"),
        ("SUNFLOWER FUNDO DE INVESTIMENTO FINANCEIRO MULTIMERCADO", "Sunflower FIM"),
        # Said twice, once is enough; RL at the end, also cut by the field's 100
        # characters or followed by a dot.
        (
            "SAFRA PREV NTN-B 2055 FIF PREVIDENCIÁRIO CIC RENDA FIXA PREVIDENCIÁRIO RESPONSABILIDADE LIMITADA",
            "Safra Prev NTN-B 2055 FIF CIC RF RL",
        ),
        (
            "IMARI III FUNDO DE INVESTIMENTO FINANCEIRO MULTIMERCADO CRÉDITO PRIVADO RESPONSABILIDADE LIMITA",
            "Imari III FIM CP RL",
        ),
        (
            "CLASSE I DO MAG INVEST COTAS FUNDO DE INVESTIMENTO FINANCEIRO RESPONSABILIDADE LIMITADA.",
            "MAG Invest Cotas FIF RL · Classe I",
        ),
        (
            "FIF - CIC PREVIDENCIÁRIO MULTIMERCADO AES BRASIL CRÉDITO PRIVADO - RESP LIMITADA",
            "FIF CIC Prev FIM AES Brasil CP RL",
        ),
        (
            "SUNSET C CDI FIF- FUNDO INCENTIVADO EM INVESTIMENTO EM DEB DE INFRA RF CRÉD PRIV- RESP LIMITADA",
            "Sunset C CDI FIF Incentivado Infra RF CP RL",
        ),
        (
            "CAIXA FOCO ÍNDICE DE PREÇOS FIC DE CLASSE DE FIF RENDA FIXA LONGO PRAZO",
            "Caixa Foco Índice de Preços FIC FIF RF LP",
        ),
        (
            "EOS FMD FI FINANCEIRO MULTIMERCADO INVESTIMENTO NO EXTERIOR CREDITO PRIVADO LONGO PRAZO",
            "EOS FMD FIM IE CP LP",
        ),
        # Names spelled their own way.
        ("SULAMÉRICA CRÉDITO ATIVO FIF CIC RENDA FIXA", "SulAmérica Crédito Ativo FIF CIC RF"),
        ("AZ QUEST SMALL MID CAPS FIF CIC AÇÕES", "AZ Quest Small Mid Caps FIF CIC Ações"),
        ("MAPFRE CONFIANZA FIF RENDA FIXA", "MAPFRE Confianza FIF RF"),
    ],
)
def test_display_names_abbreviate_the_structure_and_case_the_words(name, shown):
    assert display_name(name) == shown


@pytest.mark.parametrize(
    "name, class_name, shown",
    [
        (
            "SUBCLASSE A",
            "BTG PACTUAL HEDGE FUNDO DE INVESTIMENTO FINANCEIRO RENDA FIXA",
            "BTG Pactual Hedge FIF RF · Subclasse A",
        ),
        (
            "SUBCLASSE I DO ITAÚ INSTITUCIONAL RENDA FIXA REFERENCIADO DI FIF RESP LIMITADA",
            "ITAÚ INSTITUCIONAL RENDA FIXA REFERENCIADO DI FIF RESP LIMITADA",
            "Itaú Institucional RF Ref DI FIF RL · Subclasse I",
        ),
        ("HEDGE II S FIF SUB A", "HEDGE II S FUNDO DE INVESTIMENTO FINANCEIRO", "Hedge II S FIF · Subclasse A"),
        (
            "HERITAGE LINE IPCA FEEDER FIF SUB A",
            "HERITAGE LINE IPCA FEEDER FIF EM COTAS DE FUNDO DE INVESTIMENTO FINANCEIRO RF INFRA",
            "Heritage Line IPCA Feeder FIFC FIF RF Infra · Subclasse A",
        ),
        (
            "SUBCLASSE A SAFRA PREV BUILDING BLOCK MACRO MASTER CIC MULTIMERCADO PREVIDENCIÁRIO",
            "SAFRA PREV BUILDING BLOCK MACRO MASTER FIF CIC MULTIMERCADO PREVIDENCIÁRIO",
            "Safra Prev Building Block Macro Master FIF CIC FIM · Subclasse A",
        ),
        # A name of its own stays.
        ("ZBN RUBI I", "ZBN FUNDO DE INVESTIMENTO FINANCEIRO", "ZBN Rubi I"),
    ],
)
def test_a_subclass_reads_after_its_class(name, class_name, shown):
    assert subclass_name(name, class_name) == shown


# Daily reports ----------------------------------------------------------------


def test_daily_report_reads_both_layouts_once_per_day(tmp_path):
    new = tmp_path / "new.zip"
    with zipfile.ZipFile(new, "w") as output:
        output.writestr(
            "inf_diario_fi_202410.csv",
            csv_bytes(
                "TP_FUNDO_CLASSE;CNPJ_FUNDO_CLASSE;ID_SUBCLASSE;DT_COMPTC;VL_TOTAL;VL_QUOTA;VL_PATRIM_LIQ;CAPTC_DIA;RESG_DIA;NR_COTST",
                "CLASSES - FIF;11.111.111/0001-11;;2024-10-01;1;1.100000000000;1;0;0;1",
                "CLASSES - FIF;11.111.111/0001-11;;2024-10-01;1;1.100000000000;1;0;0;1",
                "CLASSES - FIF;11.111.111/0001-11;ABCDE1734469682;2024-10-01;1;3.204461700000;1;0;0;1",
                "CLASSES - FIF;22.222.222/0001-22;;2024-10-01;1;0.000000000000;1;0;0;1",
                "CLASSES - FIF;22.222.222/0001-22;;data;1;2.0;1;0;0;1",
            ),
        )
    table = read_daily_report(new)
    assert table.to_pylist() == [
        {"cnpj": int(FUND), "subclass": "ABCDE1734469682", "date": date(2024, 10, 1), "quota": "3.2044617"},
        {"cnpj": int(FUND), "subclass": None, "date": date(2024, 10, 1), "quota": "1.1"},
    ]
    old = tmp_path / "old.zip"
    with zipfile.ZipFile(old, "w") as output:
        output.writestr(
            "inf_diario_fi_2003.csv",
            csv_bytes(
                "TP_FUNDO;CNPJ_FUNDO;DT_COMPTC;VL_TOTAL;VL_QUOTA;VL_PATRIM_LIQ;CAPTC_DIA;RESG_DIA;NR_COTST",
                "FIC-FITVM;00.000.746/0001-03;2003-01-02;;102.676500000000;4442000.00;21000.00;0.00;",
            ),
        )
    assert read_daily_report(old).to_pylist() == [
        {"cnpj": 746000103, "subclass": None, "date": date(2003, 1, 2), "quota": "102.6765"}
    ]


def test_periods_and_which_months_cvm_still_rebuilds():
    assert periods(date(2019, 6, 1), date(2021, 2, 1)) == ["2019", "2020", "202101", "202102"]
    today = date(2026, 11, 21)
    assert closed_period("2020", today) and closed_period("202510", today)
    assert not closed_period("202511", today) and not closed_period("202611", today)


def quote_table(series: dict[tuple[str, str | None], dict[date, str]]) -> pa.Table:
    rows = sorted(
        ((int(cnpj), subclass, day, quota) for (cnpj, subclass), days in series.items() for day, quota in days.items()),
        key=lambda row: (row[0], row[1] or "", row[2]),
    )
    return pa.table(
        {
            "cnpj": [r[0] for r in rows],
            "subclass": [r[1] for r in rows],
            "date": [r[2] for r in rows],
            "quota": [r[3] for r in rows],
        },
        schema=QUOTE_SCHEMA,
    )


def write_quotes(data: FundData, series: dict[tuple[str, str | None], dict[date, str]]) -> None:
    """One cached file per month, built after it closed (no download)."""
    months: dict[str, dict] = {}
    for key, days in series.items():
        for day, quota in days.items():
            months.setdefault(f"{day:%Y%m}", {}).setdefault(key, {})[day] = quota
    data.directory.mkdir(parents=True, exist_ok=True)
    for period, part in months.items():
        table = quote_table(part).replace_schema_metadata(
            {"format": "1", "period": period, "built_at": datetime(2026, 11, 21).isoformat(), "through": "", "etag": ""}
        )
        FundData._write(table, data.quotes_path(period))


def test_quotes_of_a_series_with_or_without_subclass(tmp_path):
    data = FundData(tmp_path)
    write_quotes(
        data,
        {
            (FUND, None): {date(2024, 10, 1): "1.1", date(2024, 11, 1): "1.2"},
            (FUND, "ABCDE1734469682"): {date(2024, 10, 1): "3.2"},
        },
    )
    assert data.quotes(FUND, None, date(2024, 9, 1), date(2024, 11, 30), download=False) == [
        (date(2024, 10, 1), Decimal("1.1")),
        (date(2024, 11, 1), Decimal("1.2")),
    ]
    assert data.quotes(FUND, "ABCDE1734469682", date(2024, 10, 1), date(2024, 10, 31), download=False) == [
        (date(2024, 10, 1), Decimal("3.2"))
    ]
    assert data.quote_on(FUND, None, date(2024, 10, 3), download=False) == (date(2024, 10, 1), Decimal("1.1"))


def test_a_subclass_carries_the_quotas_of_the_class_it_split_from(tmp_path):
    data = FundData(tmp_path, now=lambda: datetime(2026, 11, 25))
    write_quotes(
        data,
        {
            (FUND, None): {date(2026, 9, 30): "1.20", date(2026, 11, 16): "1.25", date(2026, 11, 17): "1.26"},
            (FUND, "A"): {date(2026, 11, 19): "1.24", date(2026, 11, 20): "1.25"},
            (FUND, "B"): {date(2026, 11, 19): "1.249"},
        },
    )
    assert data.quotes(FUND, "A", date(2026, 11, 16), date(2026, 11, 20), download=False) == [
        (date(2026, 11, 16), Decimal("1.25")),
        (date(2026, 11, 17), Decimal("1.26")),
        (date(2026, 11, 19), Decimal("1.24")),
        (date(2026, 11, 20), Decimal("1.25")),
    ]
    assert data.quotes(FUND, "B", date(2026, 11, 17), date(2026, 11, 19), download=False) == [
        (date(2026, 11, 17), Decimal("1.26")),
        (date(2026, 11, 19), Decimal("1.249")),
    ]
    # Before the split, with none of the subclass's own quotas in the period.
    assert data.quote_on(FUND, "A", date(2026, 10, 2), download=False) == (date(2026, 9, 30), Decimal("1.20"))
    # The class does not take its subclasses' quotas.
    assert data.quote_on(FUND, None, date(2026, 11, 20), download=False) == (date(2026, 11, 17), Decimal("1.26"))


# Lots, come-cotas and tax -----------------------------------------------------


def movement(id_, kind, day, quantity, quota, regime=None, plan=None, account=1):
    return Movement(
        id=id_,
        user_id=1,
        instrument_id=1,
        portfolio_id=1,
        investment_account_id=account,
        submission_id=str(id_),
        movement_date=day,
        movement_type=kind,
        quantity=Decimal(quantity),
        unit_price=Decimal(quota),
        tax_regime=regime,
        pension_plan=plan,
    )


def test_come_cotas_takes_quotas_on_the_last_quota_of_may_and_november():
    quotes = {
        date(2024, 5, 30): Decimal("1.05"),
        date(2024, 5, 31): Decimal("1.10"),
        date(2024, 6, 3): Decimal("1.11"),
        date(2024, 11, 29): Decimal("1.05"),
        date(2024, 12, 2): Decimal("1.06"),
        date(2026, 6, 1): Decimal("1.20"),
    }
    state = replay(
        [movement(1, "subscription", date(2024, 1, 2), "100", "1", "long_term")],
        quotes,
        date(2026, 6, 1),
        product="fund",
    )
    (lot,) = state.open_lots()
    # 15% of the gain of 10: R$ 1,50 in quotas of 1,10; November below the base pays nothing.
    assert [(e.day, e.amount, e.quantity.quantize(Decimal("0.000001"))) for e in lot.come_cotas] == [
        (date(2024, 5, 31), Decimal("1.5"), Decimal("1.363636"))
    ]
    assert lot.quantity.quantize(Decimal("0.0001")) == Decimal("98.6364")
    assert lot.cost == Decimal("100")
    # Missing months (no quotas) wait for CVM.
    assert date(2025, 5, 31) in state.pending_come_cotas
    figures = estimate(lot, lot.quantity, lot.cost, Decimal("1.20"), date(2026, 6, 1), "fund")
    # 15% on the gain since the application, less what come-cotas withheld, per quota.
    assert (figures.rate, figures.bracket) == (Decimal("0.15"), "acima de 720 dias")
    assert figures.tax.quantize(Decimal("0.0001")) == (Decimal("0.015") * lot.quantity).quantize(Decimal("0.0001"))


def test_a_redemption_beyond_the_quotas_left_does_not_count_come_cotas_twice():
    quotes = {date(2024, 5, 31): Decimal("1.10"), date(2024, 6, 3): Decimal("1.10")}
    bought = movement(1, "subscription", date(2024, 1, 2), "100", "1", "long_term")

    def redeem(quantity):
        sale = movement(2, "redemption", date(2024, 6, 3), quantity, "1.10", "long_term")
        return replay([bought, sale], quotes, date(2024, 6, 3), product="fund")

    # Saved before CVM's quotas arrived: all 100 quotas, 1,36 of them cancelled on paper.
    state = redeem("100")
    assert state.quantity == 0 and state.clamped
    (redemption,) = state.redemptions
    assert redemption.gross == 110
    assert abs(redemption.withheld) < Decimal("1e-12") and abs(state.come_cotas_paid) < Decimal("1e-12")
    assert abs(state.realized - 10) < Decimal("1e-12")  # What came in less what was applied, once.
    # Half of those quotas: half of the come-cotas (R$ 1,50) was not taken.
    left = 100 - Decimal("1.5") / Decimal("1.10")
    half = redeem(str((left + 100) / 2))
    assert abs(half.come_cotas_paid - Decimal("0.75")) < Decimal("1e-12")
    # A redemption of exactly what was left counts it whole.
    exact = redeem(str(left))
    assert not exact.clamped and exact.come_cotas_paid == Decimal("1.5")
    assert abs(exact.realized - 10) < Decimal("0.01")


def test_come_cotas_waits_for_the_month_to_end():
    # Every quota is known, but the ledger is read in the middle of the month.
    quotes = {
        date(2024, 5, 15): Decimal("1.05"),
        date(2024, 5, 16): Decimal("1.06"),
        date(2024, 5, 31): Decimal("1.10"),
        date(2024, 6, 3): Decimal("1.11"),
    }
    applied = movement(1, "subscription", date(2024, 1, 2), "100", "1", "long_term")
    for day in (date(2024, 5, 15), date(2024, 5, 16), date(2024, 5, 30)):
        state = replay([applied], quotes, day, product="fund")
        assert (state.come_cotas, state.pending_come_cotas, state.quantity) == ([], [], Decimal("100"))
    state = replay([applied], quotes, date(2024, 5, 31), product="fund")
    assert [event.day for _, event in state.come_cotas] == [date(2024, 5, 31)]


def test_equity_funds_and_short_term_tables():
    quotes = {date(2024, 5, 31): Decimal("1.10"), date(2024, 6, 3): Decimal("1.10")}
    state = replay(
        [movement(1, "subscription", date(2024, 1, 2), "100", "1", "equity")], quotes, date(2024, 6, 3), product="fund"
    )
    assert state.come_cotas == [] and state.quantity == Decimal("100")
    state = replay(
        [movement(1, "subscription", date(2024, 1, 2), "100", "1", "short_term")],
        quotes,
        date(2024, 6, 3),
        product="fund",
    )
    assert state.come_cotas[0][1].amount == Decimal("2.0")
    assert tax_rate("short_term", date(2024, 1, 1), date(2024, 6, 29)) == (Decimal("0.225"), "até 180 dias")
    assert tax_rate("long_term", date(2024, 1, 1), date(2024, 12, 1)) == (Decimal("0.20"), "de 181 a 360 dias")
    # Ten days in: IOF takes 66% of the gain, the IR comes after it.
    lot = state.open_lots()[0]
    early = replay(
        [movement(2, "subscription", date(2024, 6, 3), "100", "1", "long_term")], {}, date(2024, 6, 13), product="fund"
    )
    figures = estimate(early.open_lots()[0], Decimal("100"), Decimal("100"), Decimal("1.01"), date(2024, 6, 13), "fund")
    assert figures.iof == Decimal("0.66")
    assert figures.tax == Decimal("0.225") * (Decimal("1") - Decimal("0.66"))
    assert lot.regime == "short_term"


def test_redemptions_take_the_oldest_applications_of_the_same_platform():
    items = [
        movement(1, "subscription", date(2024, 1, 2), "100", "1", "long_term"),
        movement(2, "subscription", date(2024, 2, 1), "50", "2", "long_term"),
        movement(3, "subscription", date(2024, 2, 1), "10", "2", "long_term", account=2),
        movement(4, "redemption", date(2024, 3, 1), "120", "3"),
    ]
    state = replay(items, {}, date(2024, 3, 1), product="fund")
    (redemption,) = state.redemptions
    assert (redemption.gross, redemption.cost) == (Decimal("360"), Decimal("140"))
    assert [(lot.movement.id, lot.quantity, lot.cost) for lot in state.open_lots()] == [
        (2, Decimal("30"), Decimal("60")),
        (3, Decimal("10"), Decimal("20")),
    ]
    with pytest.raises(FundLedgerError, match="excede as 30 cotas"):
        replay(
            [*items, movement(5, "redemption", date(2024, 3, 2), "41", "3")],
            {},
            date(2024, 3, 2),
            product="fund",
            strict=True,
        )


def test_pension_tables_and_plans():
    items = [
        movement(1, "subscription", date(2015, 1, 2), "100", "1", "regressive", "PGBL"),
        movement(2, "subscription", date(2024, 1, 2), "100", "1", "progressive", "VGBL"),
    ]
    state = replay(items, {}, date(2026, 1, 2), product="pension")
    pgbl, vgbl = state.open_lots()
    old = estimate(pgbl, pgbl.quantity, pgbl.cost, Decimal("2"), date(2026, 1, 2), "pension")
    # PGBL: the whole amount, ten years and more at 10%.
    assert (old.rate, old.bracket, old.tax) == (Decimal("0.10"), "acima de 10 anos", Decimal("20.0"))
    new = estimate(vgbl, vgbl.quantity, vgbl.cost, Decimal("2"), date(2026, 1, 2), "pension")
    # VGBL: the gain only, 15% at source in the progressive table.
    assert (new.rate, new.tax) == (Decimal("0.15"), Decimal("15.00"))
    assert tax_rate("regressive", date(2024, 1, 2), date(2026, 1, 2)) == (Decimal("0.35"), "até 2 anos")
    assert tax_rate("regressive", date(2024, 1, 2), date(2026, 1, 3))[0] == Decimal("0.30")
    with pytest.raises(FundLedgerError, match="do plano PGBL Regressiva"):
        replay(
            [*items, movement(3, "redemption", date(2026, 1, 2), "150", "2", "regressive", "PGBL")],
            {},
            date(2026, 1, 2),
            product="pension",
            strict=True,
        )


def test_a_pension_plan_is_its_plan_and_table():
    items = [
        movement(1, "subscription", date(2015, 1, 2), "100", "1", "regressive", "PGBL"),
        movement(2, "subscription", date(2024, 1, 2), "100", "1", "progressive", "PGBL"),
    ]
    day = date(2026, 1, 2)
    state = replay(items, {}, day, product="pension")
    assert (
        available(state, 1, 1, "PGBL", "regressive") == available(state, 1, 1, "PGBL", "progressive") == Decimal("100")
    )
    # PGBL: the whole amount, at the plan's own table.
    assert redemption_estimate(state, 1, 1, "PGBL", "progressive", Decimal("50"), Decimal("2"), day, "pension") == (
        Decimal("15.00"),
        Decimal("0"),
    )
    assert redemption_estimate(state, 1, 1, "PGBL", "regressive", Decimal("50"), Decimal("2"), day, "pension")[
        0
    ] == Decimal("10.00")
    # Redeeming the progressive plan leaves the regressive one whole.
    state = replay(
        [*items, movement(3, "redemption", day, "100", "2", "progressive", "PGBL")],
        {},
        day,
        product="pension",
        strict=True,
    )
    assert available(state, 1, 1, "PGBL", "regressive") == Decimal("100")
    assert available(state, 1, 1, "PGBL", "progressive") == 0


# API ----------------------------------------------------------------------------


def headers(client, base):
    return {**base, "X-CSRF-Token": client.cookies.get(CSRF_COOKIE_NAME)}


def business_days(start: date, end: date):
    day = start
    while day <= end:
        if day.weekday() < 5:
            yield day
        day += timedelta(days=1)


def test_tax_regime_is_equity_or_long_term_from_class_anbima_or_name():
    base = FundEntry(
        cnpj=FUND,
        subclass=None,
        name="X FIF",
        fund_name=None,
        fund_type="FIF",
        classification=None,
        anbima_classification=None,
        long_term=None,
        condominium="Aberto",
        exclusive=False,
        target_public=None,
        pension=False,
        status=None,
        started_on=None,
        cancelled_on=None,
        source="rcvm175",
    )

    def regime(**values):
        return replace(base, **values).tax_regime

    assert regime(classification="Ações") == "equity"
    assert regime(anbima_classification="Ações Livre") == "equity"
    assert regime(classification="Multimercado", anbima_classification="Multimercados Livre") == "long_term"
    # The registry said short term: handled as long term.
    assert regime(classification="Renda Fixa", long_term="N") == "long_term"
    # Without a classification, the name.
    assert regime(name="GUEPARDO C FIC FIA") == "equity"
    assert regime(name="DELTA FUNDO DE INVESTIMENTO EM AÇÕES") == "equity"
    assert regime(name="OMEGA FIF", fund_name="OMEGA FIA") == "equity"
    assert regime(name="FIAT CREDITO PRIVADO FIF") == "long_term"
    # A classification wins over the name.
    assert regime(name="ACOES E JUROS FIF", classification="Multimercado") == "long_term"


@pytest.fixture
def funds(app):
    data: FundData = app.state.runtime.fund_data
    entry = dict(
        fund_name=None,
        fund_type="FIF",
        anbima_classification=None,
        long_term=None,
        condominium="Aberto",
        exclusive=False,
        target_public="Público Geral",
        status="Em Funcionamento Normal",
        started_on=date(2020, 1, 2),
        cancelled_on=None,
        source="rcvm175",
        subclass=None,
    )
    data.store_registry(
        [
            FundEntry(
                cnpj=FUND,
                name="ALFA FUNDO DE INVESTIMENTO FINANCEIRO RENDA FIXA RESPONSABILIDADE LIMITADA",
                classification="Renda Fixa",
                pension=False,
                **entry,
            ),
            FundEntry(
                cnpj=PENSION,
                name="BETA PREVIDÊNCIA FIF MULTIMERCADO",
                classification="Multimercado",
                pension=True,
                **entry,
            ),
            FundEntry(cnpj=EQUITY, name="GAMA FIF AÇÕES", classification="Ações", pension=False, **entry),
        ]
    )
    days = list(business_days(date(2024, 1, 2), date(2025, 1, 31)))
    # 0,04% a business day, exact decimals.
    growth = {
        day: format((Decimal("1.0004") ** index).quantize(Decimal("0.00000001")), "f") for index, day in enumerate(days)
    }
    write_quotes(data, {(FUND, None): growth, (PENSION, None): growth, (EQUITY, None): growth})
    return SimpleNamespace(data=data, growth=growth)


def payload(portfolio, account, **values):
    base = {
        "portfolio_id": portfolio,
        "investment_account_id": account,
        "product": "fund",
        "fund_key": FUND,
        "movement_type": "subscription",
        "movement_date": "2024-01-02",
        "quota": "1",
        "amount": "1000.00",
        "tax_regime": "long_term",
        "submission_id": "11111111-1111-4111-8111-111111111111",
    }
    return base | values


def test_fund_movements_positions_details_and_closing(client, app, post_headers, funds):
    portfolio = register(client).json()["portfolio"]["id"]
    account = client.get("/api/portfolio").json()["accounts"][0]["id"]
    send = headers(client, post_headers)

    found = client.get("/api/funds/search", params={"q": "alfa"}).json()
    assert found["ready"] and [item["key"] for item in found["items"]] == [FUND]
    assert found["items"][0] | {} == found["items"][0]
    assert found["items"][0]["name"] == "Alfa FIF RF RL" and found["items"][0]["come_cotas"]
    assert client.get("/api/funds/search", params={"q": "beta"}).json()["items"] == []
    assert [
        i["key"] for i in client.get("/api/funds/search", params={"q": "beta", "product": "pension"}).json()["items"]
    ] == [PENSION]
    quote = client.get("/api/funds/quote", params={"key": FUND, "date": "2024-06-01"}).json()
    assert (quote["quote_date"], quote["suggested_quota"]) == ("2024-05-31", funds.growth[date(2024, 5, 31)])

    created = client.post("/api/funds/movements", headers=send, json=payload(portfolio, account))
    assert created.status_code == 201, created.text
    body = created.json()
    assert (body["quantity"], body["amount"], body["product"]) == ("1000", "1000.00", "fund")
    # The same submission is not registered twice.
    assert client.post("/api/funds/movements", headers=send, json=payload(portfolio, account)).status_code == 200
    # A pension fund cannot be a fund application, nor a fund a pension contribution.
    wrong = client.post(
        "/api/funds/movements",
        headers=send,
        json=payload(portfolio, account, fund_key=PENSION, submission_id="22222222-2222-4222-8222-222222222222"),
    )
    assert wrong.status_code == 422 and "Previdência" in wrong.json()["detail"]
    wrong = client.post(
        "/api/funds/movements",
        headers=send,
        json=payload(
            portfolio,
            account,
            product="pension",
            pension_plan="VGBL",
            tax_regime="regressive",
            submission_id="33333333-3333-4333-8333-333333333333",
        ),
    )
    assert wrong.status_code == 422 and "não é de previdência" in wrong.json()["detail"]

    # Before CVM's quotas arrive, the list values it at the quota typed.
    (fresh,) = [item for item in client.get("/api/positions").json() if item["asset_class"] == "fund"]
    assert fresh["sync"]["status"] in ("pending", "syncing")
    assert (fresh["last_trading_date"], Decimal(fresh["last_close"])) == ("2024-01-02", Decimal("1"))
    assert Decimal(fresh["market_value"]) == Decimal("1000")

    with Session(app.state.database.engine) as db:
        instrument = db.exec(select(Instrument).where(Instrument.market == "CVM")).one()
        assert (instrument.ticker, instrument.asset_class, instrument.instrument_type) == (FUND, "fund", "FUND")
    assert synchronize_fund(app.state.database, instrument.id, funds.data, download=False)

    position = next(item for item in client.get("/api/positions").json() if item["asset_class"] == "fund")
    last = max(funds.growth)
    # The quotas stop long before today: the form still learns the last one
    # from the stored history, where the quota of a day finds none.
    latest = client.get("/api/funds/last-quote", params={"key": FUND}).json()
    assert (latest["quote_date"], latest["suggested_quota"]) == (last.isoformat(), funds.growth[last])
    assert client.get("/api/funds/quote", params={"key": FUND, "date": date.today().isoformat()}).status_code == 404
    assert (position["ticker"], position["product"], position["last_trading_date"]) == (
        "Alfa FIF RF RL",
        "fund",
        last.isoformat(),
    )
    # The update line names the fund as the list does, never by its key.
    (status,) = (
        item
        for item in client.get("/api/market-data/activity").json()["instruments"]
        if item["instrument_id"] == instrument.id
    )
    assert status["ticker"] == "Alfa FIF RF RL"
    details = client.get(f"/api/funds/{instrument.id}").json()
    (lot,) = details["lots"]
    # Come-cotas of May and November 2024 took quotas; cost stays.
    assert [item["date"] for item in lot["come_cotas"]] == ["2024-05-31", "2024-11-29"]
    assert Decimal(lot["quantity"]) < Decimal("1000") and Decimal(lot["cost"]) == Decimal("1000")
    assert (lot["tax_regime_label"], lot["rate_bracket"]) == ("Longo prazo", "acima de 720 dias")
    assert details["come_cotas"] and details["product"] == "fund"
    assert {event["type"] for event in details["history"]["events"]} == {"subscription", "come_cotas"}
    assert details["history"]["points"][-1]["price"] == funds.growth[last]
    assert client.get(f"/api/listed/{instrument.id}").status_code == 404
    # Before income tax: the lot's result counts back the come-cotas it paid.
    assert Decimal(lot["gain"]) == Decimal(lot["market_value"]) + Decimal(lot["come_cotas_amount"]) - Decimal(
        lot["cost"]
    )

    # The portfolio's quota follows the fund's: come-cotas is tax withheld, not a loss.
    points = {point["day"]: point for point in client.get("/api/portfolio/evolution").json()["points"]}
    # 30/05/2024 was Corpus Christi: no B3 session, so the day before.
    may, before = points["2024-05-31"], points["2024-05-29"]
    assert Decimal(may["taxes"]) > 0
    fund_change = Decimal(funds.growth[date(2024, 5, 31)]) / Decimal(funds.growth[date(2024, 5, 29)])
    assert abs(Decimal(may["quota"]) / Decimal(before["quota"]) - fund_change) < Decimal("1e-9")
    # One result everywhere: the list, the detail and the evolution.
    last_point = points[max(points)]
    assert abs(Decimal(position["economic_result"]) - Decimal(last_point["result"])) < Decimal("0.000001")
    assert abs(Decimal(details["summary"]["result"]) - Decimal(position["economic_result"])) < Decimal("0.000001")
    # Its % is the time-weighted one, the Resumo's quota: the fund's own
    # quota since the application, come-cotas being tax withheld.
    applied_quota = Decimal(funds.growth.get(date(2024, 1, 2), "1"))
    fund_return = Decimal(funds.growth[last]) / applied_quota - 1
    assert abs(Decimal(details["summary"]["result_percentage"]) - (Decimal(last_point["quota"]) - 1)) < Decimal("1e-9")
    assert abs(Decimal(details["summary"]["result_percentage"]) - fund_return) < Decimal("1e-6")

    # A redemption lists only the funds held, before anything is typed.
    held = client.get("/api/funds/search", params={"held": True}).json()
    assert [item["key"] for item in held["items"]] == [FUND]
    # With where its quotas are: one platform, no plan or table in a fund.
    assert held["items"][0]["holdings"] == [
        {"portfolio_id": portfolio, "investment_account_id": account, "pension_plan": None, "tax_regime": None}
    ]
    assert client.get("/api/funds/search", params={"held": True, "q": "beta"}).json()["items"] == []
    assert client.get("/api/funds/search", params={"held": True, "product": "pension"}).json()["items"] == []
    assert client.get("/api/funds/search", params={"q": "a"}).status_code == 422

    available = client.get(
        "/api/funds/available",
        params={"key": FUND, "portfolio_id": portfolio, "investment_account_id": account, "date": "2025-01-10"},
    ).json()
    assert Decimal(available["quantity"]) == Decimal(lot["quantity"])
    too_much = client.post(
        "/api/funds/movements",
        headers=send,
        json=payload(
            portfolio,
            account,
            movement_type="redemption",
            movement_date="2025-01-10",
            quota=funds.growth[date(2025, 1, 10)],
            amount=None,
            quantity="1000",
            tax_regime=None,
            submission_id="44444444-4444-4444-8444-444444444444",
        ),
    )
    assert too_much.status_code == 422 and "excede" in too_much.json()["detail"]
    redeemed = client.post(
        "/api/funds/movements",
        headers=send,
        json=payload(
            portfolio,
            account,
            movement_type="redemption",
            movement_date="2025-01-10",
            quota=funds.growth[date(2025, 1, 10)],
            amount=None,
            redeem_all=True,
            tax_regime=None,
            withholding_tax="12.34",
            submission_id="55555555-5555-4555-8555-555555555555",
        ),
    )
    assert redeemed.status_code == 201, redeemed.text
    assert Decimal(redeemed.json()["quantity"]) == Decimal(lot["quantity"]).quantize(
        Decimal("1e-12"), rounding="ROUND_DOWN"
    )
    assert not any(item["asset_class"] == "fund" for item in client.get("/api/positions").json())
    (closed,) = client.get("/api/positions/closed").json()
    assert (closed["asset_class"], closed["ticker"]) == ("fund", "Alfa FIF RF RL")
    # Closed, the result is after the IR withheld and the come-cotas, with no average price.
    come_cotas = sum(Decimal(item["amount"]) for item in lot["come_cotas"])
    assert Decimal(closed["taxes"]) == Decimal("12.34") + come_cotas
    before = Decimal(closed["sales"]) - Decimal(closed["purchases"]) + come_cotas
    assert abs(Decimal(closed["result"]) - (before - Decimal(closed["taxes"]))) < Decimal("0.000001")
    assert closed["average_purchase_price"] is closed["average_sale_price"] is None
    # Its % is after the IR and come-cotas, the same as the closed page's.
    closed_page = client.get(f"/api/funds/{instrument.id}").json()["summary"]
    assert abs(Decimal(closed["result_percentage"]) - Decimal(closed_page["net_result_percentage"])) < Decimal("1e-9")
    assert Decimal(closed_page["net_result_percentage"]) < Decimal(closed_page["result_percentage"])
    assert client.get("/api/positions/closed/exists").json() == {"exists": True}
    assert client.get("/api/funds/search", params={"held": True}).json()["items"] == []
    evolution = client.get("/api/portfolio/evolution").json()["points"]
    assert Decimal(evolution[0]["purchases"]) == Decimal("1000") and Decimal(evolution[-1]["market_value"]) == 0
    # The evolution's result adds up with Encerrados: the tax the redemption
    # made final comes off the result that day, not off the quota.
    by_day = {point["day"]: point for point in evolution}
    redemption_day, day_before = by_day["2025-01-10"], by_day["2025-01-09"]
    assert abs(Decimal(redemption_day["redemption_taxes"]) - Decimal(closed["taxes"])) < Decimal("0.000001")
    assert abs(Decimal(evolution[-1]["result"]) - Decimal(closed["result"])) < Decimal("0.000001")
    fund_change = Decimal(funds.growth[date(2025, 1, 10)]) / Decimal(funds.growth[date(2025, 1, 9)])
    # The redemption amount is in cents: a hair off the quotas times the quota.
    assert abs(Decimal(redemption_day["quota"]) / Decimal(day_before["quota"]) - fund_change) < Decimal("1e-6")
    assert abs(
        Decimal(redemption_day["market_value"]) - Decimal(redemption_day["applied"]) - Decimal(redemption_day["result"])
    ) < Decimal("0.000001")
    # Fund movements are no B3 trades: "Resumo" in the menu, no stock tax menu.
    assert client.get("/api/movements/exists").json() == {"exists": True}
    assert client.get("/api/movements/exists", params={"listed": True}).json() == {"exists": False}
    assert client.get("/api/taxes").status_code == 200

    # Deleting the application would leave the redemption without quotas.
    deleting = client.request("DELETE", f"/api/funds/movements/{body['id']}", headers=send, json={"version": 1})
    assert deleting.status_code == 422
    removed = client.request(
        "DELETE", f"/api/funds/movements/{redeemed.json()['id']}", headers=send, json={"version": 1}
    )
    assert removed.status_code == 200
    edited = client.patch(
        f"/api/funds/movements/{body['id']}",
        headers=send,
        json=payload(portfolio, account, amount="2000.00", version=1) | {"submission_id": None},
    )
    assert edited.status_code == 200, edited.text
    assert (edited.json()["amount"], edited.json()["version"]) == ("2000.00", 2)


def test_pension_contributions_need_plan_and_table(client, app, post_headers, funds):
    portfolio = register(client).json()["portfolio"]["id"]
    account = client.get("/api/portfolio").json()["accounts"][0]["id"]
    send = headers(client, post_headers)
    base = payload(portfolio, account, product="pension", fund_key=PENSION, tax_regime="regressive")
    missing = client.post("/api/funds/movements", headers=send, json=base)
    assert missing.status_code == 422 and "PGBL ou VGBL" in missing.json()["detail"]
    fund_table = client.post(
        "/api/funds/movements", headers=send, json=base | {"pension_plan": "VGBL", "tax_regime": "long_term"}
    )
    assert fund_table.status_code == 422 and "regressiva ou progressiva" in fund_table.json()["detail"]
    created = client.post("/api/funds/movements", headers=send, json=base | {"pension_plan": "VGBL"})
    assert created.status_code == 201, created.text
    instrument_id = created.json()["instrument_id"]
    assert synchronize_fund(app.state.database, instrument_id, funds.data, download=False)
    details = client.get(f"/api/funds/{instrument_id}").json()
    (lot,) = details["lots"]
    assert (details["product"], details["come_cotas"], lot["pension_plan"], lot["tax_regime_label"]) == (
        "pension",
        False,
        "VGBL",
        "Regressiva",
    )
    assert lot["come_cotas"] == [] and lot["rate"] == "0.3"
    assert {event["type"] for event in details["history"]["events"]} == {"contribution"}
    # A redemption names its plan's table.
    redemption = base | {
        "movement_type": "redemption",
        "movement_date": "2024-06-03",
        "submission_id": "66666666-6666-4666-8666-666666666666",
    }
    untabled = client.post(
        "/api/funds/movements", headers=send, json=redemption | {"pension_plan": "VGBL", "tax_regime": None}
    )
    assert untabled.status_code == 422 and "regressiva ou progressiva" in untabled.json()["detail"]
    # A PGBL redemption cannot take from the VGBL plan, nor a progressive one from the regressive plan.
    wrong = client.post("/api/funds/movements", headers=send, json=redemption | {"pension_plan": "PGBL"})
    assert wrong.status_code == 422 and "do plano PGBL Regressiva" in wrong.json()["detail"]
    wrong = client.post(
        "/api/funds/movements", headers=send, json=redemption | {"pension_plan": "VGBL", "tax_regime": "progressive"}
    )
    assert wrong.status_code == 422 and "do plano VGBL Progressiva" in wrong.json()["detail"]
    # The form gets the plan's quotas and the tax a redemption of them withholds.
    query = {
        "key": PENSION,
        "date": "2024-06-03",
        "portfolio_id": portfolio,
        "investment_account_id": account,
        "plan": "VGBL",
        "regime": "regressive",
    }
    held = client.get("/api/funds/available", params=query).json()
    assert Decimal(held["quantity"]) > 0 and held["tax"] is None
    quota = Decimal(held["quota"])
    estimated = client.get("/api/funds/available", params=query | {"quota": str(quota), "redeem_all": "true"}).json()
    gain = Decimal(held["quantity"]) * quota - Decimal(created.json()["amount"])
    assert Decimal(estimated["tax"]) == (max(gain, Decimal(0)) * Decimal("0.35")).quantize(Decimal("0.01"))
    other = client.get("/api/funds/available", params=query | {"regime": "progressive"}).json()
    assert Decimal(other["quantity"]) == 0
    # A redemption from the menu lists the plan that holds the quotas, with its PGBL or VGBL and table.
    (held_fund,) = client.get("/api/funds/search", params={"held": True, "product": "pension"}).json()["items"]
    assert held_fund["holdings"] == [
        {
            "portfolio_id": portfolio,
            "investment_account_id": account,
            "pension_plan": "VGBL",
            "tax_regime": "regressive",
        }
    ]


def test_a_fund_is_listed_next_to_stocks(client, post_headers, funds):
    # The stocks' loop must not narrow the funds to its last instrument.
    portfolio = register(client).json()["portfolio"]["id"]
    account = client.get("/api/portfolio").json()["accounts"][0]["id"]
    send = headers(client, post_headers)
    stock = client.post(
        "/api/listed/movements",
        headers=send,
        json={
            "portfolio_id": portfolio,
            "investment_account_id": account,
            "ticker": "petr4",
            "trade_date": "2024-01-02",
            "quantity": "10",
            "unit_price": "30.00",
            "fees": "0",
            "submission_id": "66666666-6666-4666-8666-666666666666",
        },
    )
    assert stock.status_code == 201, stock.text
    assert client.post("/api/funds/movements", headers=send, json=payload(portfolio, account)).status_code == 201
    listed = client.get("/api/positions").json()
    assert sorted(item["asset_class"] for item in listed) == ["equity", "fund"]
    assert {
        item["asset_class"] for item in client.get("/api/positions", params={"portfolio_id": portfolio}).json()
    } == {"equity", "fund"}


def test_fund_tax_table_comes_from_the_registry_not_the_request(client, post_headers, funds):
    portfolio = register(client).json()["portfolio"]["id"]
    account = client.get("/api/portfolio").json()["accounts"][0]["id"]
    send = headers(client, post_headers)
    # No table sent, or a wrong one: the fund's own.
    created = client.post(
        "/api/funds/movements", headers=send, json=payload(portfolio, account, fund_key=EQUITY, tax_regime=None)
    )
    assert created.status_code == 201, created.text
    assert created.json()["tax_regime"] == "equity"
    second = client.post(
        "/api/funds/movements",
        headers=send,
        json=payload(
            portfolio,
            account,
            fund_key=EQUITY,
            tax_regime="long_term",
            submission_id="22222222-2222-4222-8222-222222222222",
        ),
    )
    assert second.json()["tax_regime"] == "equity"
    instrument = created.json()["instrument_id"]
    details = client.get(f"/api/funds/{instrument}").json()
    assert {lot["tax_regime"] for lot in details["lots"]} == {"equity"} and not details["come_cotas"]


# Redemption terms ---------------------------------------------------------------


def test_statement_terms_count_from_the_request_and_keep_the_latest_statement():
    header = (
        "CNPJ_FUNDO_CLASSE",
        "DT_COMPTC",
        "QT_DIA_CONVERSAO_COTA",
        "QT_DIA_PAGTO_COTA",
        "QT_DIA_PAGTO_RESGATE",
        "TP_DIA_PAGTO_RESGATE",
    )
    rows = [
        dict(zip(header, values, strict=False))
        for values in (
            ("11.111.111/0001-11", "2025-03-01", "30", "2", "32", "DIAS ÚTEIS"),
            # A later statement of the same fund prevails.
            ("11.111.111/0001-11", "2026-03-01", "15", "1", "16", "DIAS CORRIDOS"),
            ("11.111.111/0001-11", "2024-03-01", "60", "2", "62", "DIAS ÚTEIS"),
            # Payment below the conversion: the payment after the conversion is added.
            ("22.222.222/0001-22", "2026-01-10", "30", "2", "0", "DIAS ÚTEIS"),
            ("33.333.333/0001-33", "2026-01-10", "0", "1", "1", "DIAS ÚTEIS"),
            # Nothing to count on.
            ("44.444.444/0001-44", "2026-01-10", "", "", "", ""),
        )
    ]
    terms = statement_terms(rows)
    assert set(terms) == {"11111111000111", "22222222000122", "33333333000133"}
    assert terms["11111111000111"] == RedemptionTerms(15, 16, False, date(2026, 3, 1))
    assert (terms["22222222000122"].conversion_days, terms["22222222000122"].payment_days) == (30, 32)
    assert terms["33333333000133"] == RedemptionTerms(0, 1, True, date(2026, 1, 10))


def test_redemption_terms_from_cvm_or_typed_by_the_investor(client, app, post_headers, funds):
    funds.data.store_redemption_terms({FUND: RedemptionTerms(0, 1, True, date(2026, 3, 1))})
    assert funds.data.redemption_terms(FUND) == RedemptionTerms(0, 1, True, date(2026, 3, 1))
    assert funds.data.redemption_terms(EQUITY) is None
    portfolio = register(client).json()["portfolio"]["id"]
    account = client.get("/api/portfolio").json()["accounts"][0]["id"]
    send = headers(client, post_headers)
    equity = client.post("/api/funds/movements", headers=send, json=payload(portfolio, account, fund_key=EQUITY)).json()
    fixed = client.post(
        "/api/funds/movements",
        headers=send,
        json=payload(portfolio, account, submission_id="22222222-2222-4222-8222-222222222222"),
    ).json()
    for movement in (equity, fixed):
        assert synchronize_fund(app.state.database, movement["instrument_id"], funds.data, download=False)

    details = client.get(f"/api/funds/{fixed['instrument_id']}").json()
    cvm = {
        "conversion_days": 0,
        "payment_days": 1,
        "business_days": True,
        "closed": False,
        "closes_on": None,
        "source": "cvm",
        "reported_on": "2026-03-01",
    }
    assert details["redemption_terms"] == details["cvm_redemption_terms"] == cvm
    # Not in CVM's statements: the investor types them.
    url = f"/api/funds/{equity['instrument_id']}/redemption-terms"
    assert client.get(f"/api/funds/{equity['instrument_id']}").json()["redemption_terms"] is None
    assert (
        client.put(
            url, headers=send, json={"conversion_days": 30, "payment_days": 2, "business_days": True}
        ).status_code
        == 422
    )
    saved = client.put(url, headers=send, json={"conversion_days": 30, "payment_days": 32, "business_days": False})
    assert saved.status_code == 200, saved.text
    details = client.get(f"/api/funds/{equity['instrument_id']}").json()
    assert details["redemption_terms"] == {
        "conversion_days": 30,
        "payment_days": 32,
        "business_days": False,
        "closed": False,
        "closes_on": None,
        "source": "user",
        "reported_on": None,
    }
    assert details["cvm_redemption_terms"] is None
    # A closed fund has no days; only it has an end, still to come.
    end = (date.today() + timedelta(days=400)).isoformat()
    for wrong in (
        {"business_days": True},
        {"closed": True, "conversion_days": 0, "payment_days": 1},
        {"closed": True, "closes_on": date.today().isoformat()},
        {"conversion_days": 0, "payment_days": 1, "closes_on": end},
    ):
        assert client.put(url, headers=send, json=wrong).status_code == 422, wrong
    closed = client.put(url, headers=send, json={"closed": True, "closes_on": end}).json()
    assert (closed["closed"], closed["closes_on"], closed["payment_days"]) == (True, end, None)
    # Days typed again take the fund out of it.
    again = client.put(url, headers=send, json={"conversion_days": 0, "payment_days": 1}).json()
    assert (again["closed"], again["closes_on"], again["payment_days"]) == (False, None, 1)
    # The investor's prevail over CVM's, until removed.
    fixed_url = f"/api/funds/{fixed['instrument_id']}/redemption-terms"
    client.put(fixed_url, headers=send, json={"conversion_days": 1, "payment_days": 2, "business_days": True})
    assert client.get(f"/api/funds/{fixed['instrument_id']}").json()["redemption_terms"]["source"] == "user"
    assert client.request("DELETE", fixed_url, headers=send).status_code == 200
    assert client.get(f"/api/funds/{fixed['instrument_id']}").json()["redemption_terms"] == cvm
    # Only funds the investor holds.
    assert (
        client.put(
            "/api/funds/999/redemption-terms",
            headers=send,
            json={"conversion_days": 0, "payment_days": 1, "business_days": True},
        ).status_code
        == 404
    )


def test_tax_regime_typed_by_the_investor_prevails_over_the_registry(client, app, post_headers, funds):
    portfolio = register(client).json()["portfolio"]["id"]
    account = client.get("/api/portfolio").json()["accounts"][0]["id"]
    send = headers(client, post_headers)
    created = client.post("/api/funds/movements", headers=send, json=payload(portfolio, account)).json()
    assert synchronize_fund(app.state.database, created["instrument_id"], funds.data, download=False)
    url = f"/api/funds/{created['instrument_id']}"
    details = client.get(url).json()
    assert (details["tax_regime"], details["registry_tax_regime"]) == ("long_term", "long_term")
    with_come_cotas = client.get("/api/portfolio/evolution").json()["points"][-1]["market_value"]
    assert details["come_cotas"] and details["lots"][0]["tax_regime"] == "long_term"

    # An equity fund the registry took for fixed income: no come-cotas, 15%.
    saved = client.put(f"{url}/tax-regime", headers=send, json={"tax_regime": "equity"})
    assert saved.status_code == 200, saved.text
    details = client.get(url).json()
    assert (details["tax_regime"], details["registry_tax_regime"]) == ("equity", "long_term")
    assert not details["come_cotas"]
    assert details["lots"][0]["tax_regime"] == "equity" and details["lots"][0]["rate"] == "0.15"
    assert details["movements"][0]["tax_regime"] == "equity"
    # The evolution follows at once: without come-cotas more quotas are left.
    without = client.get("/api/portfolio/evolution").json()["points"][-1]["market_value"]
    assert Decimal(without) > Decimal(with_come_cotas)

    # Picking the registry's table again drops the investor's.
    assert client.put(f"{url}/tax-regime", headers=send, json={"tax_regime": "long_term"}).status_code == 200
    assert client.get(url).json()["come_cotas"]
    assert client.put(f"{url}/tax-regime", headers=send, json={"tax_regime": "regressive"}).status_code == 422
    assert client.put("/api/funds/999/tax-regime", headers=send, json={"tax_regime": "equity"}).status_code == 404


def test_a_sync_downloads_only_the_new_months_and_the_round_revises_the_older(tmp_path, monkeypatch):
    # Copies from 21/11: October was copied after it ended, so it only
    # waits for the revision with May; November may lack days.
    data = FundData(tmp_path, now=lambda: datetime(2026, 11, 28, 12))
    # Every month cached but August, which a new fund still lacks.
    write_quotes(data, {(FUND, None): {date(2026, month, 3): f"1.{month}" for month in range(5, 12) if month != 8}})
    built: list[str] = []

    def build(period):
        built.append(period)
        if not data.cached(period):
            write_quotes(data, {(FUND, None): {date(2026, 8, 3): "1.8"}})
        return period == "202605"  # CVM corrected May.

    monkeypatch.setattr(data, "_build_period", build)
    quotes = data.quotes(FUND, None, date(2026, 5, 1), date(2026, 11, 30), revise=False)
    # Only the months that may lack days: August (missing) and November.
    assert built == ["202608", "202611"] and len(quotes) == 7
    built.clear()
    # After the round's new prices: the older months, and which ones changed.
    assert data.revise_open_months() == ["202605"]
    assert built == ["202605", "202606", "202607", "202608", "202609", "202610"]
    # The round's first step: only what may lack days.
    built.clear()
    data.ensure_recent()
    assert built == ["202611"]


def test_at_the_turn_of_the_month_the_round_checks_the_new_month_and_the_previous(tmp_path, monkeypatch):
    clock = {"now": datetime(2026, 12, 1, 18, 35)}
    data = FundData(tmp_path, now=lambda: clock["now"])
    built: list[str] = []
    december: dict[date, str] | None = None  # CVM has no file for it yet.

    def store(period, days):
        through = f"{max(days)}" if days else ""
        table = quote_table({(FUND, None): days} if days else {}).replace_schema_metadata(
            {"format": "1", "period": period, "built_at": clock["now"].isoformat(), "through": through}
        )
        FundData._write(table, data.quotes_path(period))

    def build(period):
        built.append(period)
        if period == "202612" and december is None:
            raise httpx.HTTPStatusError("404", request=httpx.Request("GET", "x"), response=httpx.Response(404))
        store(period, {date(2026, 11, 30): "1.0"} if period == "202611" else december)
        return True

    store("202611", {date(2026, 11, 30): "1.0"})  # Copied at noon, after November ended.
    monkeypatch.setattr(data, "_build_period", build)
    # The round of 01/12: December (no file) and November (its last days).
    data.ensure_recent(date(2026, 12, 1))
    assert built == ["202612", "202611"] and not data.has_quotes("202612")
    built.clear()
    # A screen does not ask for the missing month again; the next round does.
    data.quotes(FUND, None, date(2026, 12, 1), date(2026, 12, 1))
    assert "202612" not in built
    # CVM publishes December empty: still the turn of the month.
    december = {}
    clock["now"] = datetime(2026, 12, 2, 18, 35)
    data.ensure_recent(date(2026, 12, 2))
    assert built == ["202612", "202611"] and not data.has_quotes("202612")
    built.clear()
    # December's first quotas: November is left to the revision.
    december = {date(2026, 12, 1): "1.1"}
    clock["now"] = datetime(2026, 12, 3, 18, 35)
    data.ensure_recent(date(2026, 12, 3))
    assert built == ["202612"] and data.through("202612") == date(2026, 12, 1)


# FIP ---------------------------------------------------------------------------

FIP = "12345678000190"
FIP_NAME = "ALFA MASTER FUNDO DE INVESTIMENTO EM PARTICIPAÇÕES MULTIESTRATÉGIA"


def test_a_fip_takes_any_day_and_quota_and_repeats_its_report_on_the_cdi_days(client, app, post_headers, tmp_path):
    data: FundData = app.state.runtime.fund_data
    offline = httpx.Client(transport=httpx.MockTransport(lambda request: httpx.Response(404)))
    data.fip = FipData(tmp_path / "fip", client=offline)
    header = "TP_FUNDO_CLASSE;CNPJ_FUNDO_CLASSE;DENOM_SOCIAL;DT_COMPTC;PUBLICO_ALVO;CLASSE_COTA;VL_QUOTA_CLASSE"
    rows = [
        f"CLASSES - FIP;12.345.678/0001-90;{FIP_NAME};2026-04-30;Investidores qualificados;1;1000.00000000",
        f"CLASSES - FIP;12.345.678/0001-90;{FIP_NAME};2026-08-31;Investidores qualificados;1;969.58616770",
        f"CLASSES - FIP;12.345.678/0001-90;{FIP_NAME};2026-08-31;Investidores qualificados;2;977.59986140",
    ]
    data.fip.store_year(2026, read_fip_report(io.BytesIO(csv_bytes(header, *rows))))
    portfolio = register(client).json()["portfolio"]["id"]
    account = client.get("/api/portfolio").json()["accounts"][0]["id"]
    send = headers(client, post_headers)

    found = client.get("/api/funds/search", params={"q": "alfa master"}).json()["items"]
    assert [(item["key"], item["fund_type"], item["come_cotas"]) for item in found] == [
        (f"{FIP}-1", "FIP", False),
        (f"{FIP}-2", "FIP", False),
    ]
    # Months after the report, the form suggests the report's quota, dated by it.
    quote = client.get("/api/funds/quote", params={"key": f"{FIP}-1", "date": "2026-07-18"}).json()
    assert (quote["quote_date"], quote["suggested_quota"]) == ("2026-04-30", "1000")

    # A Saturday, without a quota of its own, at a quota other than the marking.
    created = client.post(
        "/api/funds/movements",
        headers=send,
        json=payload(portfolio, account, fund_key=f"{FIP}-1", movement_date="2026-07-18", quota="1010", amount="10100"),
    )
    assert created.status_code == 201, created.text
    assert (created.json()["quantity"], created.json()["quota"]) == ("10", "1010")

    with Session(app.state.database.engine) as db:
        instrument = db.exec(select(Instrument).where(Instrument.ticker == f"{FIP}-1")).one()
        instrument_id = instrument.id
        # The CDI of July and August; B3's sessions after its last day.
        for day in business_days(date(2026, 7, 1), date(2026, 8, 31)):
            db.add(BenchmarkQuote(benchmark="cdi", day=day, value=Decimal("0.05"), source="test"))
        # A quota of a day the CDI does not have goes on the next sync.
        db.add(
            DailyPrice(
                instrument_id=instrument_id, trading_date=date(2026, 7, 19), close=1, currency="BRL", source=FIP_SOURCE
            )
        )
        db.commit()
    assert synchronize_fund(app.state.database, instrument_id, data, download=False)

    with Session(app.state.database.engine) as db:
        prices = {
            row.trading_date: row.close
            for row in db.exec(select(DailyPrice).where(DailyPrice.instrument_id == instrument_id)).all()
        }
    assert date(2026, 7, 18) not in prices and date(2026, 7, 19) not in prices
    assert prices[date(2026, 7, 8)] == prices[date(2026, 8, 28)] == Decimal("1000")
    assert prices[date(2026, 8, 31)] == prices[date(2026, 9, 1)] == Decimal("969.5861677")
    assert all(B3.is_session(day) for day in prices)
    position = next(item for item in client.get("/api/positions").json() if item["asset_class"] == "fund")
    assert Decimal(position["market_value"]) == Decimal("9695.861677")
    assert Decimal(position["acquisition_cost"]) == Decimal("10100")
    details = client.get(f"/api/funds/{instrument_id}").json()
    assert (details["fund_type"], details["come_cotas"]) == ("FIP", False)
    assert details["name"] == "Alfa Master FIP Multiestratégia · Classe de cotas 1"


def test_a_fip_bought_before_its_first_report_repeats_the_quota_typed_until_the_report(
    client, app, post_headers, tmp_path
):
    data: FundData = app.state.runtime.fund_data
    data.fip = FipData(
        tmp_path / "fip", client=httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(404)))
    )
    header = "TP_FUNDO_CLASSE;CNPJ_FUNDO_CLASSE;DENOM_SOCIAL;DT_COMPTC;PUBLICO_ALVO;CLASSE_COTA;VL_QUOTA_CLASSE"
    row = f"FIP;12.345.678/0001-90;{FIP_NAME};2026-04-30;Investidores qualificados;1;1020"
    data.fip.store_year(2026, read_fip_report(io.BytesIO(csv_bytes(header, row))))
    portfolio = register(client).json()["portfolio"]["id"]
    account = client.get("/api/portfolio").json()["accounts"][0]["id"]
    send = headers(client, post_headers)
    # Capital called on a Saturday, then again, before CVM has any quota.
    assert client.get("/api/funds/quote", params={"key": FIP, "date": "2026-02-14"}).status_code == 404
    for day, quota, submission in (
        ("2026-02-14", "1000", "44444444-4444-4444-8444-444444444444"),
        ("2026-03-10", "1005", "55555555-5555-4555-8555-555555555555"),
    ):
        created = client.post(
            "/api/funds/movements",
            headers=send,
            json=payload(
                portfolio,
                account,
                fund_key=FIP,
                movement_date=day,
                quota=quota,
                amount="1000",
                submission_id=submission,
            ),
        )
        assert created.status_code == 201, created.text
    with Session(app.state.database.engine) as db:
        instrument_id = db.exec(select(Instrument).where(Instrument.ticker == FIP)).one().id
        for day in business_days(date(2026, 2, 1), date(2026, 5, 29)):
            db.add(BenchmarkQuote(benchmark="cdi", day=day, value=Decimal("0.05"), source="test"))
        db.commit()
    assert synchronize_fund(app.state.database, instrument_id, data, download=False)

    def prices():
        with Session(app.state.database.engine) as db:
            rows = db.exec(select(DailyPrice).where(DailyPrice.instrument_id == instrument_id)).all()
            return {row.trading_date: (row.close, row.source) for row in rows}

    stored = prices()
    # Nothing before the first movement; from it, the quota typed, on the CDI's days.
    assert min(stored) == date(2026, 2, 16)
    assert stored[date(2026, 3, 9)] == (Decimal("1000"), FIP_MOVEMENT_SOURCE)
    assert stored[date(2026, 4, 29)] == (Decimal("1005"), FIP_MOVEMENT_SOURCE)
    # From the first report, CVM's.
    assert stored[date(2026, 4, 30)] == stored[date(2026, 5, 29)] == (Decimal("1020"), FIP_SOURCE)
    # The quotas typed value the position, but the form never takes them for CVM's.
    assert client.get("/api/funds/quote", params={"key": FIP, "date": "2026-03-20"}).status_code == 404

    # A movement deleted takes its quota with it on the next sync.
    movements = client.get(f"/api/funds/{instrument_id}").json()["movements"]
    second = next(m for m in movements if m["movement_date"] == "2026-03-10")
    deleted = client.request(
        "DELETE", f"/api/funds/movements/{second['id']}", headers=send, json={"version": second["version"]}
    )
    assert deleted.status_code == 200, deleted.text
    assert synchronize_fund(app.state.database, instrument_id, data, download=False)
    assert prices()[date(2026, 4, 29)] == (Decimal("1000"), FIP_MOVEMENT_SOURCE)
