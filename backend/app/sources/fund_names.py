"""Readable names for CVM's funds, which the registry writes in capitals.

``display_name`` turns "BTG PACTUAL NTN-B 2055 YIELD PREVIDÊNCIA FUNDO DE
INVESTIMENTO FINANCEIRO RENDA FIXA" into "BTG Pactual NTN-B 2055 Yield Prev
FIF RF" in two steps:

1. The legal structure becomes the market's abbreviations (FIF, FIFC, FIC,
   FIA, FIM, CIC, CIA, CIM, RF, CP, LP, Prev...) and "Responsabilidade
   Limitada", which RCVM 175 requires in every class with limited
   liability, becomes RL at the end.
2. Each word gets its case: acronyms and codes stay in capitals (a word
   without vowels, with digits, a roman numeral or a known acronym), names
   of managers keep their spelling (``MANAGERS``), connectives go to lower
   case and every other word is capitalized.

``subclass_name`` names a subclass after its class: "Arion FIF FIM CP RL ·
Subclasse I", whether CVM wrote "ARION ... SUB I", "SUBCLASSE I" or
"SUBCLASSE I DO ARION ...".

The lists come from the registry itself (nov/2026): the most common first
words of the 26 thousand classes running and the words without vowels.
"""

from __future__ import annotations

import re
import unicodedata

_ACCENTS = {"A": "AÁÀÂÃ", "E": "EÉÊ", "I": "IÍ", "O": "OÓÔÕ", "U": "UÚÜ", "C": "CÇ"}


def _phrase(pattern: str, literal: bool = False) -> str:
    """A regex for capital words with or without their accents, any
    spacing; the rest of ``pattern`` is regex syntax unless ``literal``."""
    parts = []
    for char in pattern:
        if char == " ":
            parts.append(r"\s+")
        elif char in _ACCENTS:
            parts.append(f"[{_ACCENTS[char]}]")
        else:
            parts.append(re.escape(char) if literal else char)
    return "".join(parts)


def _rule(pattern: str, replacement: str) -> tuple[re.Pattern[str], str]:
    return re.compile(rf"(?<![\w-]){pattern}(?![\w-])"), replacement


_FUNDS = r"FUNDOS? DE INVESTIMENTO"
# In order: the longer structures first, then what they leave behind.
_STRUCTURE = [
    _rule(_phrase(f"{_FUNDS} FINANCEIRO"), "FIF"),
    _rule(_phrase("FI FINANCEIRO"), "FIF"),
    _rule(_phrase(f"{_FUNDS} ESPECIALMENTE CONSTITUIDO"), "FIE"),
    # "FIF em cotas de fundos de investimento em ações": FIFC FIA.
    _rule(_phrase(f"FIF EM COTAS DE {_FUNDS}"), "FIFC FI"),
    _rule(_phrase("FIF EM COTAS DE"), "FIFC"),
    _rule(_phrase(f"{_FUNDS} EM COTAS DE {_FUNDS}"), "FIC FI"),
    _rule(_phrase(f"{_FUNDS} EM COTAS DE"), "FIC"),
    _rule(_phrase(f"{_FUNDS} EM COTAS"), "FIC"),
    _rule(_phrase("COTAS DE " + _FUNDS), "FIC FI"),
    _rule(_phrase(_FUNDS), "FI"),
    _rule(_phrase("CLASSE DE INVESTIMENTO EM COTAS"), "CIC"),
    # The class's type joins the acronym, as FIA and FIM do for a fund.
    _rule(_phrase("CLASSE DE INV(?:ESTIMENTO)?(?: FINANCEIRO)? (?:EM |DE )?ACOES"), "CIA"),
    _rule(_phrase("CLASSE DE INV(?:ESTIMENTO)?(?: FINANCEIRO)? (?:DE )?MULT(?:IMERCADO)?"), "CIM"),
    _rule(_phrase("CLASSE DE INV(?:ESTIMENTO)?"), "CI"),
    _rule(_phrase("FIC DE CLASSE DE FIF"), "FIC FIF"),
    _rule(_phrase("FIC DE"), "FIC"),
    # Debentures of Law 12,431 ("incentivado em infraestrutura"): tax exempt.
    _rule(
        _phrase(
            "(?:FUNDO )?INC(?:ENTIVADO)? (?:EM|DE) INVESTIMENTO(?: FINANCEIRO)? EM "
            "(?:DEB(?:ENTURES)? (?:DE )?)?INFRA(?:ESTRUTURA)?"
        ),
        "INCENTIVADO INFRA",
    ),
    _rule(_phrase("(?:FUNDO )?INCENTIVADO (?:EM|DE) INFRA(?:ESTRUTURA)?"), "INCENTIVADO INFRA"),
    _rule(r"FICFIM", "FIC FIM"),
    _rule(_phrase("FI (?:EM |DE )?ACOES"), "FIA"),
    _rule(_phrase("FI (?:DE )?MULT(?:IMERCADO)?"), "FIM"),
    _rule(_phrase("FI (?:EM |DE )?PARTICIPACOES"), "FIP"),
    # A FIF of shares is a FIFA; a multimarket FIF reads FIM.
    _rule(_phrase("FIF (?:EM |DE )?ACOES"), "FIFA"),
    _rule(_phrase("FIF (?:DE )?MULT(?:IMERCADO)?"), "FIM"),
    # After FIF, CIC or CI the class type reads without "em" or "de".
    _rule(_phrase("(FIFC?|CIC|CI) (?:EM|DE)(?= )"), r"\1"),
    _rule(_phrase("PREVIDENCI(?:A|ARIO|ARIA)"), "PREV"),
    _rule(_phrase("RENDA FIXA"), "RF"),
    _rule(_phrase("RENDA VARIAVEL"), "RV"),
    _rule(_phrase("MULTIMERCADO"), "FIM"),
    _rule(_phrase("MULT"), "FIM"),
    _rule(_phrase("CRED(?:ITO)? PRIV(?:ADO)?"), "CP"),
    _rule(_phrase("LONGO PRAZO"), "LP"),
    _rule(_phrase("REFERENCIAD(?:O|A) DI"), "REF DI"),
    _rule(_phrase("INVESTIMENTO NO EXTERIOR"), "IE"),
]
# "Responsabilidade Limitada" becomes RL: CVM writes "RESP LIMITADA", "RESP.
# LTDA", even "LIIMITADA", or cuts it at the 100 characters of the field
# ("RESPONSABILIDADE LIMI", "RESP LIMITAD").
_LIMITED = re.compile(
    r"(?:DE\s+)?(?:RESPONSABILIDADE|RESPE?\.?)\s+(?:LI+MITADA|LTDA)\.?(?!\w)"
    r"|(?:DE\s+)?(?:RESPONSABILIDADE|RESPE?\.?)(?:\s+L\w*)?\.?$"
)
_UNIQUE_CLASS = re.compile(rf"^{_phrase('CLASSE UNICA')}\s+(?:DO|DA|DE)\s+")
# Abbreviations that say the same thing once are enough ("FIF Prev CIC RF Prev").
_ONCE = {"PREV", "RF", "CP", "LP", "FIM", "RV", "IE", "INFRA", "RL"}

# Spelled as the market writes them; keys without accents, in capitals.
_ACRONYMS = {
    "FIF",
    "FIFA",
    "FIFC",
    "FIC",
    "FI",
    "FIA",
    "FIM",
    "FIE",
    "FIFE",
    "CIC",
    "CIA",
    "CIM",
    "CI",
    "RF",
    "RV",
    "CP",
    "LP",
    "MM",
    "IE",
    "DI",
    "RL",
    # EOS: "EOS Investimentos" on the manager's own site (eosinvestimentos.com.br);
    # WPA (fund family) and AES (AES Brasil, a plan's sponsor) by the user's choice.
    "EOS",
    "WPA",
    "AES",
    "FII",
    "FIDC",
    "FIP",
    "FIAGRO",
    "FIC-FIM",
    "ETF",
    "BDR",
    "REIT",
    "ESG",
    "IPCA",
    "CDI",
    "SELIC",
    "IGP-M",
    "IMA",
    "IRF-M",
    "IDKA",
    "IHFA",
    "IBOV",
    "IBX",
    "SMLL",
    "IDIV",
    "MSCI",
    "USD",
    "EUR",
    "BRL",
    "PGBL",
    "VGBL",
    "FGTS",
    "UBS",
    "AZ",
    "ARX",
    "ACE",
    "MAG",
    "HIX",
    "BRAM",
    "IP",
    "AM",
    "ASA",
    "OAWM",
    "PIMCO",
    "AXA",
    "JPM",
    "INR",
    "TNA",
    "GCA",
    "ICBC",
    "EQI",
    "AQR",
    "IFC",
    "IA",
    "ADR",
}
MANAGERS = {
    "SULAMERICA": "SulAmérica",
    "BLACKROCK": "BlackRock",
    "JPMORGAN": "JPMorgan",
    "ITAU": "Itaú",
    "IBRX": "IBrX",
    "IMA-B": "IMA-B",
    "IMA-B5": "IMA-B5",
    "IMA-S": "IMA-S",
    "REF": "Ref",
    "PREV": "Prev",
    "MONGERAL": "Mongeral",
    "BTGPACTUAL": "BTG Pactual",
    "BRASILPREV": "Brasilprev",
    "FLEXPREV": "Flexprev",
    "MAPFRE": "MAPFRE",
    "PATRIA": "Pátria",
    "GAVEA": "Gávea",
    "MAUA": "Mauá",
    "ORAMA": "Órama",
    "TRIGONO": "Trígono",
    "KINITRO": "Kínitro",
    "ISHARES": "iShares",
    "NUINVEST": "NuInvest",
}
_LOWER = {
    "DE",
    "DA",
    "DO",
    "DAS",
    "DOS",
    "E",
    "EM",
    "NO",
    "NA",
    "NOS",
    "NAS",
    "PARA",
    "COM",
    "POR",
    "A",
    "O",
    "AO",
    "À",
}
# A designator after these words is a code: "Subclasse A", "Classe I", "Série 2".
_DESIGNATED = {"CLASSE", "SUBCLASSE", "SERIE", "COTA", "COTAS", "SUB"}
_ROMAN = re.compile(r"^(?=[IVXL])L?X{0,3}(?:IX|IV|V?I{0,3})$")
_VOWELS = re.compile(r"[AEIOUYÁÀÂÃÉÊÍÓÔÕÚÜ]")


def _plain(word: str) -> str:
    text = unicodedata.normalize("NFKD", word)
    return "".join(char for char in text if not unicodedata.combining(char)).upper()


def _case(word: str, previous: str | None, first: bool, last: bool = False) -> str:
    """One word (no spaces), with hyphens or slashes cased part by part."""
    if any(char.islower() for char in word) and any(char.isupper() for char in word[1:]):
        return word  # CVM already wrote it in mixed case ("IBrX").
    key = _plain(word)
    if key in MANAGERS:
        return MANAGERS[key]
    if key in _ACRONYMS:
        return word.upper()
    parts = re.split(r"([\-/.&+])", word)
    if len(parts) > 1:
        return "".join(
            part if index % 2 else _case(part, previous, first and index == 0, last and index == len(parts) - 1)
            for index, part in enumerate(parts)
        )
    if not word:
        return word
    if previous in _DESIGNATED and len(word) <= 4 and key not in _LOWER:
        return word.upper()
    if key in _LOWER and not first and not last:
        return word.lower()
    if len(word) == 1 or any(char.isdigit() for char in word) or _ROMAN.match(key) or not _VOWELS.search(key):
        return word.upper()
    return word[:1].upper() + word[1:].lower()


def _abbreviate(name: str) -> str:
    text = " ".join((name or "").upper().split())
    text = _LIMITED.sub(" RL ", text)
    # Dashes between the parts go ("FIF - CIA - RL", "FIF- FUNDO"); a hyphen
    # inside a word stays ("NTN-B").
    text = re.sub(r"\s*(?<!\w)[-–]+|[-–]+(?!\w)\s*", " ", text)
    text = _UNIQUE_CLASS.sub("", text)
    for pattern, replacement in _STRUCTURE:
        text = pattern.sub(replacement, text)
    seen: set[str] = set()
    words = []
    for word in text.split():
        if word in _ONCE:
            if word in seen:
                continue
            seen.add(word)
        words.append(word)
    # RL closes the name, wherever CVM wrote it.
    if "RL" in words:
        words = [word for word in words if word != "RL"] + ["RL"]
    return " ".join(words).strip(" -–")


# "CLASSE I DO MAG INVEST ..." names the class before its fund.
_CLASS_FIRST = re.compile(rf"^{_phrase('CLASSE')}\s+(?!DE\s|DO\s|DA\s)(\S{{1,4}})\s+(?:(?:DO|DA|DE)\s+)?(.+)$")


def display_name(name: str) -> str:
    """The name to show: abbreviated structure, words in their case; a class
    named first goes after its fund ("MAG Invest Cotas FIF RL · Classe I")."""
    plain = " ".join((name or "").upper().split())
    first = _CLASS_FIRST.match(plain)
    if first:
        return f"{display_name(first.group(2))} · Classe {first.group(1)}"
    text = _abbreviate(name)
    if not text:
        return (name or "").strip()
    words = text.split()
    cased = []
    for index, word in enumerate(words):
        previous = _plain(words[index - 1]) if index else None
        cased.append(_case(word, previous, index == 0, index == len(words) - 1))
    return " ".join(cased)


_SUBCLASS = re.compile(r"^(?:COTAS\s+)?SUB?CLASSE\s+(.+?)(?:\s+(?:DA|DO|DE)\s+.*|\s+[\-–]\s+.*)?$")


def subclass_name(name: str, class_name: str) -> str:
    """ "Class · Subclasse X" when the subclass is only a designator of its
    class; its own name when it has one ("Ibiuna Hedge ST Plus")."""
    parent = display_name(class_name)
    own = " ".join(_plain(name).split())
    designator = None
    match = _SUBCLASS.match(own)
    if match:
        designator = match.group(1)
        # "SUBCLASSE A SAFRA PREV BUILDING..." repeats the class after its
        # code: the code is enough.
        words = designator.split()
        parent_words = set(_plain(_abbreviate(class_name)).split())
        if len(words) > 1 and len(words[0]) <= 4 and len(set(words[1:3]) & parent_words) >= 2:
            designator = words[0]
    else:
        # "HEDGE II S FIF SUB A" next to "HEDGE II S FIF": what is left after
        # the words they share, without "SUB" or "SUBCLASSE".
        words = own.split()
        shared = 0
        for left, right in zip(words, _plain(_abbreviate(class_name)).split(), strict=False):
            if left != right:
                break
            shared += 1
        # The structure is the class's, not the subclass's ("... FIF SUB A").
        rest = [
            word
            for word in words[shared:]
            if word not in {"SUB", "SUBCLASSE", "-", "–", "FIF", "FIFC", "FIC", "FI", "FIA", "FIM", "CIC", "CI"}
        ]
        if shared >= 2 and 0 < len(rest) <= 2:
            designator = " ".join(rest)
    if designator is None:
        return display_name(name)
    # The designator keeps the original accents: find it back in the name.
    original = re.search(_phrase(designator, literal=True), " ".join(name.upper().split()))
    shown = display_name(original.group(0) if original else designator)
    if len(designator) <= 4:
        shown = shown.upper()
    return f"{parent} · Subclasse {shown}"
