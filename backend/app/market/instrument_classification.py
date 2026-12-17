"""What kind of security a B3 code is, from B3's own data.

B3's daily quotes (COTAHIST, in the ``listed_securities`` catalog) carry, for
every code ever traded, the market (BDI), the specification (ON, PN, UNT, CI,
DRN...) and the ISIN, whose characters 7 to 9 name the category (ACN, CDA,
CTF, BDR). Together they settle shares, units, BDRs, BDRs of ETFs and real
estate funds (BDI 12). Funds under BDI 13 and 14 share the "CI"
specification: the trading name tells Fiagro ("FIAGRO"), FIP-IE ("FIP") and
FI-Infra ("INFRA", "FI", "FIC"); the rest of BDI 14 is presumed an ETF, as
most of it is (``b3_name``: a correction stands above it).

B3's company registry still classifies a code too new for the cached quotes.
Yahoo's metadata is kept as evidence (name, quote type) but classifies
nothing. A manual confirmation stands above every source.
"""

from __future__ import annotations

import json
from datetime import timedelta

import httpx
from sqlalchemy.dialects.sqlite import insert
from sqlmodel import Session, select

from ..models import Instrument, ListedSecurity, utc_now
from ..sources.b3 import B3Client
from ..sources.yahoo import YahooError, YahooFinanceClient, YahooSymbolNotFound

FUND_TYPES = {"FII", "ETF", "FIAGRO", "FI_INFRA", "FIP_IE"}
BDR_TYPES = {"BDR", "BDR_ETF"}
SUPPORTED_TYPES = {"STOCK"} | FUND_TYPES | BDR_TYPES
# Automatic sources, the stronger first: B3's codes and registry, CVM's fund
# reports, then the trading name alone (presumed). Older Yahoo-based labels
# rank lowest: B3's data replaces them.
SOURCE_RANK = {"b3_quotes": 3, "b3": 3, "cvm": 2, "b3_name": 1}
SHARE_CATEGORIES = {"ACN", "CDA", "UNT"}  # shares; units (certificates of deposit)
BDR_MARKETS = {"34", "35", "36"}  # BDI of BDRs (36: BDRs of ETFs)


def classify_listed(bdi: str, specification: str, isin: str, name: str) -> tuple[str, str] | None:
    """(class, source) of a code as B3's quotes describe it; None for rights,
    receipts, warrants and anything else outside these classes."""
    tokens = (specification or "").split()
    kind = tokens[0] if tokens else ""
    category = isin[6:9] if len(isin or "") == 12 else ""
    if category == "BDR" or kind.startswith("DR") or bdi in BDR_MARKETS:
        return ("BDR_ETF" if kind == "DRE" else "BDR"), "b3_quotes"
    if category in SHARE_CATEGORIES and (kind in {"ON", "UNT"} or kind.startswith("PN")):
        return "STOCK", "b3_quotes"
    if kind != "CI":
        return None
    if bdi == "12":
        return "FII", "b3_quotes"
    if bdi == "13":
        return "FIAGRO", "b3_quotes"
    words = (name or "").upper().split()
    first = words[0] if words else ""
    text = " ".join(words)
    if first == "FIAGRO" or (first in {"FI", "FIC"} and "AGRO" in text):
        return "FIAGRO", "b3_name"
    if first == "FII":
        return "FII", "b3_name"
    if first == "FIP":
        return "FIP_IE", "b3_name"
    if first in {"FI", "FIC"} or "INFR" in text:
        return "FI_INFRA", "b3_name"
    if bdi == "14":
        return "ETF", "b3_name"
    return None


def _set_type(instrument: Instrument, evidence: dict, candidate: str, source: str) -> None:
    """Apply an automatic class unless a manual one (or a stronger source) holds."""
    protected = instrument.classification_source == "manual" or instrument.instrument_type not in (
        None,
        "UNKNOWN",
        *SUPPORTED_TYPES,
    )
    if protected:
        if instrument.instrument_type != candidate:
            evidence["conflicts"] = list(
                dict.fromkeys(
                    [
                        *evidence.get("conflicts", []),
                        f"Fonte {source}: {candidate}; classificação preservada: {instrument.instrument_type}.",
                    ]
                )
            )
        return
    if SOURCE_RANK.get(source, 0) < SOURCE_RANK.get(instrument.classification_source or "", 0):
        return
    if instrument.instrument_type != candidate or instrument.classification_source != source:
        instrument.classification_updated_at = utc_now()
    instrument.instrument_type, instrument.classification_source = candidate, source


def classify_from_catalog(db: Session, instrument: Instrument) -> bool:
    """Classify from the catalog of B3's quotes (no network). True when the
    catalog knows the code."""
    listed = db.exec(
        select(ListedSecurity)
        .where(ListedSecurity.market == "B3", ListedSecurity.ticker == instrument.ticker)
        .order_by(ListedSecurity.last_trade_date.desc())
    ).first()
    if listed is None:
        return False
    evidence = json.loads(instrument.metadata_json or "{}")
    evidence["b3_history"] = {
        "isin": listed.isin,
        "name": listed.name,
        "specification": listed.specification,
        "bdi": listed.bdi,
        "first_trade_date": listed.first_trade_date.isoformat(),
        "last_trade_date": listed.last_trade_date.isoformat(),
    }
    result = classify_listed(listed.bdi, listed.specification, listed.isin, listed.name)
    if result is not None:
        _set_type(instrument, evidence, *result)
    instrument.metadata_json = json.dumps(evidence, ensure_ascii=False, default=str, sort_keys=True)
    return True


def classification_response(instrument: Instrument):
    evidence = json.loads(instrument.metadata_json)
    return {
        "instrument_id": instrument.id,
        "ticker": instrument.ticker,
        "currency": instrument.currency,
        "instrument_type": instrument.instrument_type,
        "classification_source": instrument.classification_source,
        "name": instrument.name,
        "isin": instrument.isin,
        "yahoo_quote_type": instrument.yahoo_quote_type,
        "validation_status": evidence.get("validation_status", "pending"),
        "limitations": evidence.get("limitations", []),
        "conflicts": evidence.get("conflicts", []),
    }


def apply_evidence(instrument: Instrument, metadata: dict, official=None):
    """Keep Yahoo's metadata as evidence (name, quote type); classify only
    from B3's registry entry (``official``)."""
    evidence = json.loads(instrument.metadata_json)
    if metadata:
        evidence["yahoo"] = metadata
        instrument.yahoo_quote_type = metadata.get("quoteType") or metadata.get("instrumentType")
        instrument.name = metadata.get("longName") or metadata.get("shortName") or instrument.name
        instrument.external_id = instrument.external_id or metadata.get("symbol")
    if official:
        evidence["b3"] = official.raw
        if instrument.isin and instrument.isin != official.isin:
            evidence["conflicts"] = list(
                dict.fromkeys([*evidence.get("conflicts", []), "O ISIN cadastrado diverge do cadastro atual da B3."])
            )
        else:
            instrument.isin, instrument.external_id = official.isin, f"b3:{official.external_id}"
            instrument.name = official.name or instrument.name
            _set_type(instrument, evidence, official.instrument_type, "b3")
    instrument.metadata_json = json.dumps(evidence, ensure_ascii=False, default=str, sort_keys=True)


def confirm_type(instrument: Instrument, kind: str, user_id: int):
    if kind not in SUPPORTED_TYPES:
        raise ValueError("Escolha ação, FII, Fiagro, FI-Infra, FIP-IE, ETF, BDR ou BDR de ETF.")
    if instrument.classification_source == "manual" and instrument.instrument_type != kind:
        raise ValueError(
            "Este instrumento já tem uma classificação confirmada. A confirmação existente foi preservada."
        )
    if instrument.classification_source == "manual" and instrument.instrument_type == kind:
        return
    if instrument.instrument_type not in (None, "UNKNOWN", *SUPPORTED_TYPES):
        raise ValueError("A classe existente deste instrumento foi preservada.")
    instrument.instrument_type, instrument.classification_source = kind, "manual"
    instrument.classification_confirmed_by = user_id
    instrument.classification_updated_at = utc_now()


def identify_instrument(
    db: Session, ticker: str, *, yahoo=None, b3=None, force=False, metadata=None, unverified_ok=False
):
    instrument = db.exec(select(Instrument).where(Instrument.market == "B3", Instrument.ticker == ticker)).one_or_none()
    if (
        instrument
        and not force
        and instrument.classification_checked_at
        and instrument.classification_checked_at.date()
        >= (utc_now() - timedelta(days=7 if instrument.instrument_type else 1)).date()
    ):
        classify_from_catalog(db, instrument)  # The catalog may have learned the code since.
        db.add(instrument)
        return instrument
    evidence = json.loads(instrument.metadata_json) if instrument else {}
    limitations, official, not_found = [], None, False
    if metadata is None:
        try:
            metadata = (yahoo or YahooFinanceClient(attempts=1)).fetch_metadata("B3", ticker)
        except YahooSymbolNotFound:
            metadata, not_found = {}, True
        except YahooError:
            metadata = {}
            limitations.append("Metadados do Yahoo indisponíveis.")
    # Do not use a returned security's metadata for a different ticker.
    if metadata.get("symbol") and metadata["symbol"] != f"{ticker}.SA":
        raise ValueError("A fonte retornou um instrumento diferente do ticker informado.")
    # Codes no longer traded stay in the official daily quotes.
    listed = db.exec(
        select(ListedSecurity)
        .where(ListedSecurity.market == "B3", ListedSecurity.ticker == ticker)
        .order_by(ListedSecurity.last_trade_date.desc())
    ).first()
    known = (
        listed is not None and classify_listed(listed.bdi, listed.specification, listed.isin, listed.name) is not None
    )
    if not known:
        # A code too new for the cached quotes: B3's registry of companies.
        try:
            official = (b3 or B3Client()).lookup(ticker)
        except (httpx.HTTPError, ValueError, KeyError):
            limitations.append("Cadastro da B3 temporariamente indisponível.")
    # A code unknown to every source is refused, unless B3's year of the
    # trade is still being fetched: then it is checked right after.
    if not_found and not official and instrument is None and listed is None and not unverified_ok:
        raise YahooSymbolNotFound("Ticker não encontrado. Confira o código do instrumento.")
    if instrument is None:
        db.exec(
            insert(Instrument)
            .values(market="B3", ticker=ticker, currency="BRL", created_at=utc_now())
            .on_conflict_do_nothing(index_elements=["market", "ticker"])
        )
        instrument = db.exec(select(Instrument).where(Instrument.market == "B3", Instrument.ticker == ticker)).one()
    evidence["limitations"] = limitations
    evidence["validation_status"] = (
        "verified"
        if official or listed or metadata.get("symbol") == f"{ticker}.SA"
        else evidence.get("validation_status", "pending")
    )
    instrument.metadata_json = json.dumps(evidence)
    apply_evidence(instrument, metadata, official)
    classify_from_catalog(db, instrument)
    instrument.classification_checked_at = utc_now()
    db.add(instrument)
    return instrument


def backfill_classifications(database, *, yahoo=None, b3=None, force=False):
    with database.session() as db:
        tickers = list(db.exec(select(Instrument.ticker).where(Instrument.market == "B3")).all())
    results = []
    for ticker in tickers:
        try:
            with database.session() as db:
                instrument = identify_instrument(db, ticker, yahoo=yahoo, b3=b3, force=force)
                db.commit()
                results.append(classification_response(instrument))
        except (YahooError, ValueError) as exc:
            results.append({"ticker": ticker, "error": str(exc)})
    return results


if __name__ == "__main__":
    from ..config import Settings
    from ..database import Database

    database = Database(Settings.from_environment())
    database.initialize()
    for result in backfill_classifications(database):
        reason = result.get("classification_source") or result.get("error") or "no conclusive evidence"
        print(f"{result['ticker']}: {result.get('instrument_type') or 'pending'} ({reason})")
