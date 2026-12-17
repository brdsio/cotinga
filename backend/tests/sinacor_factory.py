"""Synthetic SINACOR brokerage notes for tests.

Everything here is invented: broker, client, CPF, note numbers and values.
Only the layout (column positions and summary labels) follows the SINACOR
standard, so the parser is exercised end to end through a real PDF.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal

PAGE_HEIGHT = 852
COLUMNS = {
    "negotiation": 38,
    "side": 88,
    "market": 106,
    "term": 188,
    "specification": 214,
    "observations": 308,
    "quantity": 342,
    "price": 391,
    "value": 452,
    "dc": 552,
}
HEADER = [
    ("Q", 28),
    ("Negociação", 38),
    ("C/V", 88),
    ("Tipo", 106),
    ("Mercado", 123),
    ("Prazo", 188),
    ("Especificação", 214),
    ("do", 263),
    ("título", 273),
    ("Obs.", 308),
    ("(*)", 326),
    ("Quantidade", 342),
    ("Preço", 391),
    ("/", 412),
    ("Ajuste", 416),
    ("Valor", 452),
    ("Operação", 471),
    ("/", 506),
    ("Ajuste", 510),
    ("D/C", 552),
]


def brl(value: Decimal) -> str:
    return f"{value:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")


@dataclass
class Deal:
    side: str
    specification: str
    quantity: int
    price: str
    market: str = "VISTA"
    observations: str = ""

    @property
    def value(self) -> Decimal:
        return Decimal(self.quantity) * Decimal(self.price)


@dataclass
class Note:
    deals: list[Deal]
    number: str = "900001"
    day: str = "10/03/2025"
    settlement: str = "12/03/2025"
    broker_tax_id: str = "11.222.333/0001-81"
    settlement_fee: Decimal = Decimal("2.30")
    custody_fee: Decimal = Decimal("0.25")
    exchange_fee: Decimal = Decimal("0.50")
    brokerage: Decimal = Decimal("4.50")
    service_tax: Decimal = Decimal("0.46")
    withholding: Decimal = Decimal("0")
    withholding_in_net: bool = False
    # Older layout (XP until 2018): glued headers ("C/VTipo"), "Total Custos /
    # Despesas", and "Total Bovespa / Soma" printed as zero despite emolumentos.
    legacy: bool = False
    # Layout printed after the B3 merger (e.g. Ágora): "B3 RV LISTADO" deals and
    # a bare "Total" closing each section of the financial summary.
    b3: bool = False
    overrides: dict[str, Decimal] = field(default_factory=dict)

    def totals(self) -> dict[str, Decimal]:
        sales = sum((d.value for d in self.deals if d.side == "V"), Decimal("0"))
        purchases = sum((d.value for d in self.deals if d.side == "C"), Decimal("0"))
        net_ops = sales - purchases
        clearing = net_ops - self.settlement_fee - self.custody_fee
        fees = self.brokerage + self.service_tax
        net = clearing - self.exchange_fee - fees - (self.withholding if self.withholding_in_net else 0)
        totals = {
            "sales": sales,
            "purchases": purchases,
            "operations": sales + purchases,
            "net_ops": net_ops,
            "clearing": clearing,
            "fees": fees,
            "net": net,
        }
        totals.update(self.overrides)
        return totals


def _signed(value: Decimal) -> str:
    return f"{brl(abs(value))} {'D' if value < 0 else 'C'}"


def _words(text: str, x: float, top: float) -> list[tuple[float, float, str]]:
    words = []
    for word in text.split():
        words.append((x, top, word))
        x += len(word) * 6.5 + 6
    return words


def rows(note: Note) -> list[tuple[float, float, str]]:
    t = note.totals()
    out = _words("NOTA DE CORRETAGEM", 200, 30)
    out += _words("Nr. nota", 404, 55) + _words("Folha", 459, 55) + _words("Data pregão", 514, 55)
    out += [(404, 66, note.number), (459, 66, "1"), (514, 66, note.day)]
    out += _words("CORRETORA FICTICIA DE VALORES S.A.", 28, 77)
    out += _words(f"C.N.P.J: {note.broker_tax_id} Carta Patente:", 28, 99)
    out += _words("Cliente C.P.F./C.N.P.J/C.V.M./C.O.B.", 28, 120)
    out += _words("000123 CLIENTE DE TESTE 000.000.000-00", 28, 131)
    out += _words("Negócios realizados", 28, 232)
    header = HEADER
    if note.legacy:
        glued = {"Q": "QNegociação", "C/V": "C/VTipo"}
        header = [(glued.get(text, text), x) for text, x in HEADER if text not in {"Negociação", "Tipo"}]
    # The B3 layout prints a wider "Negociação" column ("B3 RV LISTADO").
    shift = (lambda x: x + 30 if x >= COLUMNS["side"] else x) if note.b3 else (lambda x: x)
    columns = {name: shift(x) for name, x in COLUMNS.items()}
    out += [(shift(x), 243, text) for text, x in header]
    top = 254
    for deal in note.deals:
        out += _words("B3 RV LISTADO" if note.b3 else "1-BOVESPA", columns["negotiation"], top)
        out += [(columns["side"], top, deal.side)]
        out += _words(deal.market, columns["market"], top) + _words(deal.specification, columns["specification"], top)
        if deal.observations:
            out.append((columns["observations"], top, deal.observations))
        out += [
            (columns["quantity"], top, str(deal.quantity)),
            (columns["price"], top, brl(Decimal(deal.price))),
            (columns["value"], top, brl(deal.value)),
            (columns["dc"], top, "D" if deal.side == "C" else "C"),
        ]
        top += 11
    summary = [
        ("Resumo dos Negócios", "Resumo Financeiro"),
        ("Debêntures 0,00", "Clearing"),
        (f"Vendas à vista {brl(t['sales'])}", f"Valor líquido das operações {_signed(t['net_ops'])}"),
        (f"Compras à vista {brl(t['purchases'])}", f"Taxa de liquidação/CCP {brl(note.settlement_fee)} D"),
        ("Opções - compras 0,00", "Taxa de registro 0,00"),
        ("Opções - vendas 0,00", f"Total{'' if note.b3 else ' CBLC'} {_signed(t['clearing'])}"),
        ("Operações à termo 0,00", "Bolsa"),
        ("Valor das oper. c/ títulos públ. (v. nom.) 0,00", "Taxa de termo/opções 0,00"),
        (f"Valor das operações {brl(t['operations'])}", "Taxa A.N.A. 0,00"),
        ("", f"Emolumentos {brl(note.exchange_fee)} D"),
        (
            "",
            "Total Bovespa / Soma 0,00"
            if note.legacy
            else f"Total{'' if note.b3 else ' Bovespa / Soma'} {brl(note.exchange_fee)} D",
        ),
        (f"Taxa de Transferencia de Ativos {brl(note.custody_fee)} D", "Corretagem / Despesas"),
        ("", f"Clearing {brl(note.brokerage)} D"),
        ("", f"ISS* (SÃO PAULO - SP) {brl(note.service_tax)} D"),
        ("", f"I.R.R.F. s/ operações, base{'' if note.b3 else ' R$'} {brl(t['sales'])} {brl(note.withholding)}"),
        (
            "",
            f"Total{'' if note.b3 else (' Custos' if note.legacy else ' corretagem') + ' / Despesas'} {brl(t['fees'])} D",
        ),
        ("(*) Observações", f"Líquido para {note.settlement} {_signed(t['net'])}"),
    ]
    top = 500
    for left, right in summary:
        out += _words(left, 28, top) + _words(right, 300, top)
        top += 11
    return out


def _escape(text: str) -> bytes:
    return text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)").encode("cp1252")


def pdf(*pages: list[tuple[float, float, str]]) -> bytes:
    """A minimal PDF with one Helvetica text object per word."""
    objects: list[bytes] = []
    page_ids = [4 + 2 * i for i in range(len(pages))]
    objects.append(b"<< /Type /Catalog /Pages 2 0 R >>")
    objects.append(
        b"<< /Type /Pages /Kids [" + b" ".join(b"%d 0 R" % i for i in page_ids) + b"] /Count %d >>" % len(pages)
    )
    objects.append(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>")
    for page in pages:
        stream = b"".join(
            b"BT /F1 7 Tf %.2f %.2f Td (" % (x, PAGE_HEIGHT - top - 7) + _escape(text) + b") Tj ET\n"
            for x, top, text in page
        )
        objects.append(
            b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 %d] /Resources << /Font << /F1 3 0 R >> >> /Contents %d 0 R >>"
            % (PAGE_HEIGHT, len(objects) + 2)
        )
        objects.append(b"<< /Length %d >>\nstream\n" % len(stream) + stream + b"endstream")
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


def note_pdf(*notes: Note) -> bytes:
    return pdf(*(rows(note) for note in notes))
