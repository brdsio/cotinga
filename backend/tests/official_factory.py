"""Synthetic official documents: CVM open data files, "Relatório de Proventos"
PDFs and Fundos.NET notices. Companies, funds, codes and values are invented;
only the layouts follow the real documents."""

from __future__ import annotations

import io
import zipfile
from dataclasses import dataclass, field
from datetime import date

import httpx

from tests.sinacor_factory import _escape

PAGE_HEIGHT = 842


def _table(top: float, widths: list[float], rows: list[list[str]], left: float = 30, height: float = 16) -> bytes:
    """Cells drawn as stroked rectangles (the ruling a PDF table reader needs)."""
    out = b""
    for row_index, row in enumerate(rows):
        y = PAGE_HEIGHT - top - (row_index + 1) * height
        x = left
        for width, text in zip(widths, row, strict=True):
            out += b"%.2f %.2f %.2f %.2f re S\n" % (x, y, width, height)
            if text:
                out += b"BT /F1 6 Tf %.2f %.2f Td (" % (x + 2, y + 5) + _escape(text) + b") Tj ET\n"
            x += width
    return out


def _pdf(stream: bytes) -> bytes:
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [4 0 R] /Count 1 >>",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 %d] /Resources << /Font << /F1 3 0 R >> >> /Contents 5 0 R >>"
        % PAGE_HEIGHT,
        b"<< /Length %d >>\nstream\n" % len(stream) + stream + b"endstream",
    ]
    out = bytearray(b"%PDF-1.4\n")
    offsets = []
    for number, body in enumerate(objects, start=1):
        offsets.append(len(out))
        out += b"%d 0 obj\n" % number + body + b"\nendobj\n"
    xref = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objects) + 1)
    out += b"".join(b"%010d 00000 n \n" % offset for offset in offsets)
    out += b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(objects) + 1, xref)
    return bytes(out)


@dataclass(frozen=True)
class Report:
    protocol: str
    com_date: str  # as printed: "18/12/2025" or "12/18/2025 12:00:00 AM"
    rows: list[tuple[str, str, str]]  # (ISIN, gross as printed, payment as printed)
    approved: str = "10/12/2025"
    version: int = 1


def report_pdf(report: Report) -> bytes:
    stream = _table(
        40,
        [250, 250],
        [["Data Aprovação", "Ultimo dia de negociação com Direitos"], [report.approved, report.com_date]],
    )
    stream += _table(
        110,
        [170, 160, 170],
        [["Protocolo Provento", "Versão", "Data Envio"], [report.protocol, str(report.version), "11/12/2025"]],
    )
    header = ["Código ISIN", "Valor Bruto", "Período", "Exercício", "Atualização", "Forma", "Data Pagamento"]
    rows = [[isin, gross, "Anual", "2025", "Não", "A Vista", payment] for isin, gross, payment in report.rows]
    stream += _table(180, [80, 80, 60, 60, 70, 60, 90], [header, *rows])
    return _pdf(stream)


def _zip(name: str, header: list[str], rows: list[list[str]]) -> bytes:
    text = ";".join(header) + "\n" + "".join(";".join(row) + "\n" for row in rows)
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr(name, text.encode("latin-1"))
    return buffer.getvalue()


IPE_HEADER = [
    "CNPJ_Companhia",
    "Nome_Companhia",
    "Codigo_CVM",
    "Data_Referencia",
    "Categoria",
    "Tipo",
    "Especie",
    "Assunto",
    "Data_Entrega",
    "Tipo_Apresentacao",
    "Protocolo_Entrega",
    "Versao",
    "Link_Download",
]
RAD = "https://www.rad.cvm.gov.br/ENET/frmDownloadDocumento.aspx"


def rad_link(protocol: str, version: int = 1) -> str:
    return f"{RAD}?Tela=ext&descTipo=IPE&CodigoInstituicao=1&numProtocolo={protocol}&numSequencia=1&numVersao={version}"


@dataclass
class FakeCvm:
    """dados.cvm.gov.br, RAD and Fundos.NET with synthetic content."""

    cnpj: str = "11.111.111/0001-11"
    ticker: str = "FICT4"
    reports: dict[str, tuple[str, bytes]] = field(default_factory=dict)  # link protocol -> (reference date, pdf)
    funds: dict[str, str] = field(default_factory=dict)  # ISIN -> fund CNPJ
    fund_notices: list[dict] = field(default_factory=list)  # Fundos.NET listing rows
    fund_documents: dict[int, bytes] = field(default_factory=dict)
    blocked: bool = False
    requests: list[str] = field(default_factory=list)

    def handler(self, request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        self.requests.append(url)
        path = request.url.path
        if "ipe_cia_aberta_" in path:
            year = int(path.rsplit("_", 1)[1][:4])
            rows = [
                [
                    self.cnpj,
                    "FICTICIA S.A.",
                    "9999",
                    reference,
                    "Relatório Proventos",
                    "",
                    "",
                    "",
                    f"{reference} 10:00:00",
                    "AP - Apresentação",
                    "",
                    "1",
                    rad_link(protocol),
                ]
                for protocol, (reference, _) in self.reports.items()
                if reference.startswith(str(year))
            ]
            return httpx.Response(200, content=_zip(f"ipe_cia_aberta_{year}.csv", IPE_HEADER, rows))
        if "fca_cia_aberta_" in path:
            year = int(path.rsplit("_", 1)[1][:4])
            return httpx.Response(
                200,
                content=_zip(
                    f"fca_cia_aberta_valor_mobiliario_{year}.csv",
                    ["CNPJ_Companhia", "Codigo_Negociacao"],
                    [[self.cnpj, self.ticker]],
                ),
            )
        if "inf_mensal_fii_" in path:
            year = int(path.rsplit("_", 1)[1][:4])
            return httpx.Response(
                200,
                content=_zip(
                    f"inf_mensal_fii_geral_{year}.csv",
                    ["CNPJ_Fundo_Classe", "Codigo_ISIN"],
                    [[cnpj, isin] for isin, cnpj in self.funds.items()],
                ),
            )
        if path.endswith("frmDownloadDocumento.aspx"):
            if self.blocked:
                return httpx.Response(200, text="<html>Request Rejected</html>")
            return httpx.Response(200, content=self.reports[request.url.params["numProtocolo"]][1])
        if path.endswith("pesquisarGerenciadorDocumentosDados"):
            return httpx.Response(200, json={"data": self.fund_notices, "recordsTotal": len(self.fund_notices)})
        if path.endswith("downloadDocumento"):
            return httpx.Response(200, content=self.fund_documents[int(request.url.params["id"])])
        return httpx.Response(404)

    def client(self) -> httpx.Client:
        return httpx.Client(transport=httpx.MockTransport(self.handler))


def fund_notice_xml(
    isin: str, code: str, data_base: date, value: str, payment: date, old_schema: bool = False
) -> bytes:
    if old_schema:
        return (
            f'<?xml version="1.0" encoding="UTF-8"?><DadosEconomicoFinanceiros><DadosGerais><CodISINCota>{isin}</CodISINCota>'
            f"<CodNegociacaoCota>{code}</CodNegociacaoCota></DadosGerais><InformeRendimentos><Rendimento>"
            f"<DataAprovacao>{data_base}</DataAprovacao><DataBase>{data_base}</DataBase><DataPagamento>{payment}</DataPagamento>"
            f"<ValorProventoCota>{value}</ValorProventoCota><RendimentoIsentoIR>true</RendimentoIsentoIR></Rendimento>"
            "</InformeRendimentos></DadosEconomicoFinanceiros>"
        ).encode()
    return (
        f'<?xml version="1.0" encoding="UTF-8"?><DadosEconomicoFinanceiros><DadosGerais/><InformeRendimentos><Provento>'
        f"<CodISIN>{isin}</CodISIN><CodNegociacao>{code}</CodNegociacao><Rendimento><DataBase>{data_base}</DataBase>"
        f"<ValorProvento>{value}</ValorProvento><DataPagamento>{payment}</DataPagamento><RendimentoIsentoIR>Sim</RendimentoIsentoIR>"
        "</Rendimento></Provento></InformeRendimentos></DadosEconomicoFinanceiros>"
    ).encode()
