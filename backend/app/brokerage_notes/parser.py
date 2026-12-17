"""Read SINACOR brokerage notes (notas de corretagem) without guessing.

Most Brazilian brokers print the SINACOR layout. The parser works on
positioned words: trade rows are split by the column headers' x position, so
the "Obs." column (D = day trade) never mixes with the security name. Every
number comes from the document; checks against the note's own totals live in
``importer``.
"""

from __future__ import annotations

import io
import re
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal, InvalidOperation

from ..sources.b3_names import ascii_upper

ZERO = Decimal("0")
# The suffix never starts with 0: "SP500" in "ISHARE SP500 CI" is part of a name.
TICKER = re.compile(r"^[A-Z0-9]{4}[1-9]\d?F?$")
SUPPORTED_MARKETS = {"VISTA", "FRACIONARIO"}
MAX_PAGES = 200


class NoteReadError(ValueError):
    """The document cannot be read as a brokerage note."""


class NotePasswordRequired(NoteReadError):
    pass


@dataclass(frozen=True)
class Word:
    text: str
    x0: float
    top: float
    x1: float | None = None


@dataclass
class NoteLine:
    side: str  # "C" (compra) or "V" (venda)
    market: str
    specification: str
    ticker: str | None
    observations: str
    quantity: Decimal
    unit_price: Decimal
    value: Decimal


@dataclass
class ParsedNote:
    note_number: str
    trading_date: date
    broker_name: str | None = None
    broker_tax_id: str | None = None
    settlement_date: date | None = None
    lines: list[NoteLine] = field(default_factory=list)
    sales: Decimal | None = None
    purchases: Decimal | None = None
    operations_value: Decimal | None = None
    operations_net: Decimal | None = None  # credit positive
    clearing_total: Decimal | None = None  # "Total CBLC", credit positive
    exchange_fees: Decimal | None = None  # "Total Bovespa / Soma", debit positive
    brokerage_fees: Decimal | None = None  # "Total corretagem / Despesas", debit positive
    withholding_tax: Decimal = ZERO
    net_amount: Decimal | None = None  # "Líquido para", credit positive
    issues: list[str] = field(default_factory=list)


def parse_number(text: str) -> Decimal:
    try:
        return Decimal(text.replace(".", "").replace(",", "."))
    except InvalidOperation as exc:
        raise NoteReadError(f"Número inválido na nota: {text}") from exc


def _signed(amount: str, side: str | None) -> Decimal:
    value = parse_number(amount)
    return -value if side == "D" else value


def _date(text: str) -> date:
    return datetime.strptime(text, "%d/%m/%Y").date()


def _rows(words: list[Word]) -> list[list[Word]]:
    """Group words into visual rows; SINACOR rows are at least 8pt apart."""
    rows: list[list[Word]] = []
    for word in sorted(words, key=lambda w: (w.top, w.x0)):
        if rows and abs(rows[-1][0].top - word.top) <= 2:
            rows[-1].append(word)
        else:
            rows.append([word])
    return [sorted(row, key=lambda w: w.x0) for row in rows]


_COLUMN_HEADERS = (
    ("negotiation", "NEGOCIACAO"),
    ("side", "C/V"),
    ("market", "TIPO"),
    ("term", "PRAZO"),
    ("specification", "ESPECIFICACAO"),
    ("observations", "OBS."),
    ("quantity", "QUANTIDADE"),
    ("price", "PRECO"),
    ("value", "VALOR"),
    ("dc", "D/C"),
)


def _split_glued(row: list[Word]) -> list[Word]:
    """Split header words printed without a gap, e.g. "C/VTipo" or "QNegociação".

    The x position of the second part is estimated from the character count,
    which is enough to tell the columns apart.
    """
    result = []
    for word in row:
        text = ascii_upper(word.text)
        cut = next((text.index(h) for h in ("NEGOCIACAO", "TIPO") if text.find(h) > 0), None)
        if cut is None or word.x1 is None or len(word.text) != len(text):
            result.append(word)
            continue
        split_x = word.x0 + (word.x1 - word.x0) * cut / len(text)
        result += [Word(word.text[:cut], word.x0, word.top, split_x), Word(word.text[cut:], split_x, word.top, word.x1)]
    return result


def _columns(row: list[Word]) -> list[tuple[float, str]] | None:
    row = _split_glued(row)
    texts = [ascii_upper(w.text) for w in row]
    if "C/V" not in texts or "QUANTIDADE" not in texts:
        return None
    columns = []
    for name, header in _COLUMN_HEADERS:
        x0 = next((w.x0 for w, t in zip(row, texts, strict=False) if t.startswith(header)), None)
        if x0 is None:
            return None
        columns.append((x0, name))
    return sorted(columns)


def _trade_line(row: list[Word], columns: list[tuple[float, str]]) -> NoteLine | None:
    cells: dict[str, list[str]] = {}
    for word in row:
        name = next((n for x0, n in reversed(columns) if word.x0 >= x0 - 3), None)
        if name:
            cells.setdefault(name, []).append(word.text)
    side = " ".join(cells.get("side", []))
    negotiation = ascii_upper(" ".join(cells.get("negotiation", [])))
    # "1-BOVESPA" in classic SINACOR; "B3 RV LISTADO" in notes printed after the B3 merger (e.g. Ágora).
    if side not in {"C", "V"} or ("BOVESPA" not in negotiation and "B3 RV LISTADO" not in negotiation):
        return None
    if not all(cells.get(name) for name in ("quantity", "price", "value")):
        raise NoteReadError("Linha de negócio sem quantidade, preço ou valor.")
    market = ascii_upper(" ".join(cells.get("market", [])))
    specification = " ".join(cells.get("specification", []))
    ticker = next((t for t in ascii_upper(specification).split() if TICKER.match(t)), None)
    # "ITSA4F" is the odd-lot code of ITSA4. Some brokers print it with
    # market "VISTA", so the suffix goes whatever the market column says.
    if ticker and ticker.endswith("F"):
        ticker = ticker[:-1]
    return NoteLine(
        side=side,
        market=market,
        specification=specification,
        ticker=ticker,
        observations="".join(cells.get("observations", [])),
        quantity=parse_number(cells["quantity"][0]),
        unit_price=parse_number(cells["price"][0]),
        value=parse_number(cells["value"][0]),
    )


_AMOUNT = r"([\d.]+,\d{2})"
_SIDE = r"(?:\s+([CD])\b)?"
_SUMMARY = {
    "sales": rf"VENDAS A VISTA\s+{_AMOUNT}",
    "purchases": rf"COMPRAS A VISTA\s+{_AMOUNT}",
    "operations_value": rf"VALOR DAS OPERACOES\s+{_AMOUNT}",
    "operations_net": rf"VALOR LIQUIDO DAS OPERACOES\s+{_AMOUNT}{_SIDE}",
    "clearing_total": rf"TOTAL CBLC\s+{_AMOUNT}{_SIDE}",
    "exchange_fees": rf"TOTAL BOVESPA / SOMA\s+{_AMOUNT}{_SIDE}",
    # Older notes (XP until 2018) print "Total Custos / Despesas".
    "brokerage_fees": rf"TOTAL (?:CORRETAGEM|CUSTOS) / DESPESAS\s+{_AMOUNT}{_SIDE}",
}
# Notes printed after the B3 merger (e.g. Ágora) close each section of the
# financial summary with a bare "Total" instead of the labels above.
_SECTION_TOTALS = {
    "clearing_total": r"\bCLEARING\s*\n",
    "exchange_fees": r"\bBOLSA\s*\n",
    "brokerage_fees": r"\bCORRETAGEM / DESPESAS\s*\n",
}
_SIGNED = {"operations_net", "clearing_total"}
_DEBITS = {"exchange_fees", "brokerage_fees"}


def _read_summary(note: ParsedNote, text: str) -> None:
    for name, pattern in _SUMMARY.items():
        matches = re.findall(pattern, text)
        if not matches:
            continue
        match = matches[-1]
        amount, side = (match, None) if isinstance(match, str) else match
        if name in _SIGNED:
            setattr(note, name, _signed(amount, side or "C"))
        elif name in _DEBITS:
            setattr(note, name, -_signed(amount, side or "D"))
        else:
            setattr(note, name, parse_number(amount))
    for name, header in _SECTION_TOTALS.items():
        found = re.findall(rf"{header}(?:(?!\bTOTAL\b).)*\bTOTAL\s+{_AMOUNT}{_SIDE}", text, re.DOTALL)
        if getattr(note, name) is None and found:
            amount, side = found[-1]
            setattr(note, name, _signed(amount, side or "C") if name in _SIGNED else -_signed(amount, side or "D"))
    # Older XP notes print "Total Bovespa / Soma" as zero even when the
    # exchange fees above it are charged; the itemized fees are the total then.
    exchange_items = [
        -_signed(amount, side or "D")
        for label in (r"TAXA DE TERMO/OPCOES", r"TAXA A\.N\.A\.", r"EMOLUMENTOS", r"TAXA DE TRANSF\. DE ATIVOS")
        for amount, side in re.findall(rf"{label}\s+{_AMOUNT}{_SIDE}", text)[-1:]
    ]
    if note.exchange_fees == 0 and sum(exchange_items, ZERO) != 0:
        note.exchange_fees = sum(exchange_items, ZERO)
    irrf = re.findall(rf"I\.R\.R\.F\. S/ OPERACOES, BASE (?:R\$)?\s*{_AMOUNT}\s+{_AMOUNT}", text)
    if irrf:
        note.withholding_tax = parse_number(irrf[-1][1])
    net = re.findall(rf"LIQUIDO PARA\s+(\d{{2}}/\d{{2}}/\d{{4}})\s+{_AMOUNT}{_SIDE}", text)
    if net:
        day, amount, side = net[-1]
        note.settlement_date, note.net_amount = _date(day), _signed(amount, side or "C")


def parse_pages(pages: list[list[Word]]) -> list[ParsedNote]:
    """Parse notes from pages of positioned words, in document order."""
    notes: dict[str, ParsedNote] = {}
    texts: dict[str, list[str]] = {}
    for words in pages:
        rows = _rows(words)
        lines = [" ".join(w.text for w in row) for row in rows]
        upper = [ascii_upper(line) for line in lines]
        header = next((i for i, line in enumerate(upper) if line.startswith("NR. NOTA")), None)
        found = (
            re.match(r"^(\d+)\s+\d+\s+(\d{2}/\d{2}/\d{4})", lines[header + 1])
            if header is not None and header + 1 < len(lines)
            else None
        )
        if not found:
            raise NoteReadError(
                "Não encontramos o número e a data do pregão. "
                "O arquivo não parece uma nota de corretagem no padrão SINACOR."
            )
        number = found.group(1)
        note = notes.setdefault(number, ParsedNote(note_number=number, trading_date=_date(found.group(2))))
        if note.broker_name is None and header + 2 < len(lines):
            note.broker_name = lines[header + 2].strip()
        if note.broker_tax_id is None:
            tax_id = re.search(r"C\.N\.P\.J[.:\s]*(\d{2}\.\d{3}\.\d{3}/\d{4}-\d{2})", "\n".join(upper))
            if tax_id:
                note.broker_tax_id = re.sub(r"\D", "", tax_id.group(1))
        columns = None
        for row, text in zip(rows, upper, strict=False):
            if columns is None:
                columns = _columns(row)
                continue
            if text.startswith("RESUMO DOS NEGOCIOS"):
                break
            line = _trade_line(row, columns)
            if line:
                note.lines.append(line)
        texts.setdefault(number, []).extend(upper)
    for number, note in notes.items():
        _read_summary(note, "\n".join(texts[number]))
    return list(notes.values())


def parse_pdf(document: bytes, password: str | None = None) -> list[ParsedNote]:
    import pdfplumber
    from pdfminer.pdfdocument import PDFPasswordIncorrect

    try:
        with pdfplumber.open(io.BytesIO(document), password=password or "") as pdf:
            if len(pdf.pages) > MAX_PAGES:
                raise NoteReadError(f"O PDF tem mais de {MAX_PAGES} páginas. Divida o arquivo e envie em partes.")
            pages = [[Word(w["text"], w["x0"], w["top"], w["x1"]) for w in page.extract_words()] for page in pdf.pages]
    except PDFPasswordIncorrect as exc:
        raise NotePasswordRequired(
            "Esta nota está protegida por senha. Informe a senha do PDF (em geral, os dígitos do CPF)."
        ) from exc
    except NoteReadError:
        raise
    except Exception as exc:
        cause = exc.__cause__ or exc.__context__
        if isinstance(cause, PDFPasswordIncorrect):
            raise NotePasswordRequired(
                "Esta nota está protegida por senha. Informe a senha do PDF (em geral, os dígitos do CPF)."
            ) from exc
        raise NoteReadError(
            "Não foi possível ler o PDF. Envie a nota de corretagem original, sem digitalização."
        ) from exc
    if not any(pages):
        raise NoteReadError("O PDF não tem texto. Notas digitalizadas como imagem não são suportadas.")
    return parse_pages(pages)
