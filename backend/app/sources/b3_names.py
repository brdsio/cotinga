"""How B3 names a security in words: the trading name and the share class
("ITAUSA PN N1" is ITAUSA, class PN), and the ticker digit of each class.

Brokerage notes, B3's company pages and the official quotes all print names
this way; reading them is the same wherever they come from.
"""

from __future__ import annotations

import re
import unicodedata


def ascii_upper(text: str) -> str:
    return unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode().upper()


CLASS_SUFFIX = {"ON": "3", "PN": "4", "PNA": "5", "PNB": "6", "PNC": "7", "PND": "8", "UNT": "11"}
# Exchange-traded funds and real estate funds ("CI") always end in 11.
FUND_CLASS = "CI"
TICKER = re.compile(r"^[A-Z0-9]{4}(?:[1-9]\d?|11B)$")


def _is_class(token: str) -> bool:
    return token in CLASS_SUFFIX or token == FUND_CLASS


def security_key(specification: str) -> str:
    """How a note names a security: trading name and class, nothing after.

    What follows the class changes from note to note for the same security:
    listing segment (N1, N2, NM, MA), ex-rights markers (ED, EJ, EB, ER...)
    and symbols such as "#". "AES TIETE E UNT N2" and "AES TIETE E UNT ED N2"
    are both "AES TIETE E UNT", so the investor confirms the ticker once.
    The company type goes too: "TECNISA S.A. ON" is "TECNISA ON".
    """
    tokens = [token for token in ascii_upper(specification).split() if re.search(r"[A-Z0-9]", token)]
    tokens = [token for index, token in enumerate(tokens) if not index or not re.fullmatch(r"S\.?A\.?", token)]
    for index, token in enumerate(tokens):
        if index and _is_class(token):
            return " ".join(tokens[: index + 1])
    return " ".join(tokens)


def split_specification(specification: str) -> tuple[str, str | None]:
    """The trading name and share class, e.g. "ITAUSA PN N1" -> ("ITAUSA", "PN")."""
    tokens = security_key(specification).split()
    if len(tokens) > 1 and _is_class(tokens[-1]):
        return " ".join(tokens[:-1]), tokens[-1]
    return " ".join(tokens), None
