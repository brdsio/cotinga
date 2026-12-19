"""The portfolio by what each investment is for the investor: renda
variável, renda fixa and alternativos.

- Renda variável: B3 by kind (stocks, FII, ETF, BDR; Fiagro, FI-Infra and
  FIP-IE in "other") and equity funds. A fixed income ETF (B3's "ETF-RF"
  list) is renda fixa, by the index its name follows (``indexer_by_name``).
- Renda fixa by indexer: Selic and CDI are post-fixed, prefixado is pre, IPCA
  and IGP-M are inflation. Tesouro by the bond's family, bank titles by their
  terms, debentures by the SND's index, CRI and CRA by the rate typed or
  CVM's. Fixed income funds say nothing about the indexer: the index or
  bond the name says, as for the ETFs (``indexer_by_name``), else ANBIMA's
  "Indexados" inflation (presumed), else post-fixed (presumed). A title
  whose indexer can't be told is post-fixed too (presumed).
- Alternativos: multimarket funds (balanced and target date too) and
  currency funds.

Funds and pension plans go by CVM's or ANBIMA's class, as their income tax
table does; without either, by the name ("FIA", "Ações"). Gross values, as
in Liquidez.
"""

from __future__ import annotations

import re
from datetime import date
from decimal import Decimal

from sqlalchemy.dialects.sqlite import insert
from sqlmodel import Session, select, update

from ..bank_securities.ledger import BankTerms, short_issuer
from ..bank_securities.services import group_of as bank_group_of
from ..bank_securities.services import terms_of as bank_terms_of
from ..core.decimals import financial_precision
from ..corporate_debt.services import debenture_of, kind_of, securitized_of
from ..corporate_debt.services import terms_of as securitized_terms_of
from ..funds.services import entry_of as fund_entry_of
from ..government_bonds.services import entry_of as bond_entry_of
from ..investments.positions import positions_for_user
from ..market.listed_funds import FIXED_INCOME_ETF, listed_fund
from ..models import AllocationPreference, Instrument, Movement
from ..schemas import (
    AllocationClass,
    AllocationClassResponse,
    AllocationGroup,
    AllocationGroupResponse,
    AllocationItemResponse,
    AllocationResponse,
    PositionResponse,
)
from ..sources.corporate_data import parse_rate
from ..sources.cvm_funds import normalize
from .liquidity import value_of

ZERO = Decimal("0")
CLASSES: dict[AllocationGroup, tuple[AllocationClass, ...]] = {
    "equity": ("stocks", "fii", "etf", "bdr", "equity_funds", "other_listed"),
    "fixed_income": ("post", "pre", "inflation"),
    "alternative": ("multimarket", "currency"),
}
GROUP_OF: dict[AllocationClass, AllocationGroup] = {key: group for group, keys in CLASSES.items() for key in keys}
LISTED: dict[str, tuple[AllocationClass, str]] = {
    "STOCK": ("stocks", "Ação"),
    "FII": ("fii", "Fundo Imobiliário"),
    "ETF": ("etf", "ETF"),
    "BDR": ("bdr", "BDR"),
    "BDR_ETF": ("bdr", "BDR de ETF"),
    "FIAGRO": ("other_listed", "Fiagro"),
    "FI_INFRA": ("other_listed", "FI-Infra"),
    "FIP_IE": ("other_listed", "FIP-IE"),
}
# The indexers of bank titles and CRI/CRA (``Indexer``) and Tesouro's families.
INDEXERS: dict[str, AllocationClass] = {
    "selic": "post",
    "cdi": "post",
    "cdi_spread": "post",
    "prefixado": "pre",
    "ipca": "inflation",
    "igpm": "inflation",
}
# The SND's index of a debenture.
DEBENTURE_INDEXES: dict[str, AllocationClass] = {"DI": "post", "PRE": "pre", "IPCA": "inflation", "IGP-M": "inflation"}
_EQUITY_NAME = re.compile(r"\b(?:acoes|fia)\b")


def fund_class(classification: str | None, anbima: str | None, name: str) -> tuple[AllocationClass, bool]:
    """(class, presumed) of a fund or pension plan."""
    cvm = normalize(classification or "")
    strategy = normalize(anbima or "").removeprefix("previdencia").strip()
    plain = normalize(name)
    if cvm.startswith("acoes") or strategy.startswith("acoes"):
        return "equity_funds", False
    if cvm.startswith("multimercado") or strategy.startswith(("multimercado", "balanceado", "data alvo")):
        return "multimarket", False
    if cvm.startswith("cambial") or strategy.startswith("cambial"):
        return "currency", False
    if not (cvm or strategy) and _EQUITY_NAME.search(plain):
        return "equity_funds", False
    # Renda fixa, or nothing said: by the name. ANBIMA's "Indexados" follow an
    # index, IMA-B most of them, but IRF-M and IMA-S too: the name first.
    key, presumed = indexer_by_name(name)
    if presumed and "indexado" in strategy:
        return "inflation", True
    return key, presumed


_POST_NAME = re.compile(r"\b(?:selic|lft\w*|di|cdi|pos fixad[oa]s?|ima s|imas)\b")
_PRE_NAME = re.compile(r"\b(?:pre|prefixad[oa]s?|pre fixad[oa]s?|irf ?m\d*|ntn ?f|ltn)\b")
_INFLATION_NAME = re.compile(
    r"\b(?:ima ?b\d*|ib5m|ipca|ntn ?b|dap\d*|b5|inflacao|inflation|igp ?m|juros? rea(?:l|is)|indices? de precos?)"
)


def indexer_by_name(name: str) -> tuple[AllocationClass, bool]:
    """(class, presumed) of a fixed income fund, pension plan or ETF by the
    index or bond its name says: IMA-B (and IMA-B 5), IPCA, IGP-M, NTN-B,
    "juro real", "índice de preços", IDkA and DAP (IPCA futures) are
    inflation; IRF-M, "pré",
    "prefixado", NTN-F, LTN and IDkA Pré pre; Selic, LFT, DI, CDI, IMA-S and
    "pós-fixado" post. Nothing said: post, presumed."""
    plain = normalize(name).replace("-", " ")
    pre = _PRE_NAME.search(plain)
    # IDkA is IPCA unless the name says IDkA Pré.
    if _INFLATION_NAME.search(plain) or ("idka" in plain and not pre):
        return "inflation", False
    if pre:
        return "pre", False
    if _POST_NAME.search(plain):
        return "post", False
    return "post", True


def _fund(instrument: Instrument, position: PositionResponse) -> tuple[AllocationClass, str, bool]:
    entry = fund_entry_of(instrument)
    names = " ".join(filter(None, (entry.name, entry.fund_name, position.name, position.ticker)))
    key, presumed = fund_class(entry.classification, entry.anbima_classification, names)
    kind = "Previdência" if position.product == "pension" else "Fundo"
    described = entry.anbima_classification or entry.classification
    return key, f"{kind} · {described}" if described else kind, presumed


def _securitized_indexer(instrument: Instrument) -> AllocationClass | None:
    entry = securitized_of(instrument)
    terms = securitized_terms_of(instrument) or parse_rate(entry.rate_text)
    if terms is not None:
        return INDEXERS.get(terms[0])
    # IGP-M has no curve, so parse_rate leaves it out.
    return "inflation" if "igp" in normalize(entry.rate_text or "") else None


def classify(db: Session, position: PositionResponse, terms: BankTerms | None) -> tuple[AllocationClass, str, bool]:
    """(class, detail, presumed) of an open position."""
    if terms is not None:
        key = INDEXERS.get(terms.indexer)
        return key or "post", terms.product, key is None
    instrument = db.get(Instrument, position.instrument_id)
    if position.asset_class == "equity":
        if instrument.instrument_type == "ETF":
            fund = listed_fund(db, instrument.ticker)
            if fund is not None and fund.fund_type == FIXED_INCOME_ETF:
                key, presumed = indexer_by_name(f"{fund.fund_name} {fund.trading_name or ''}")
                return key, "ETF de renda fixa", presumed
        return (*LISTED.get(instrument.instrument_type or "", ("other_listed", "Outro ativo da bolsa")), False)
    if position.asset_class == "fund":
        return _fund(instrument, position)
    if position.asset_class == "government_bond":
        family = bond_entry_of(instrument).family
        return INDEXERS.get(family.indexer, "post"), f"Tesouro {family.label}", False
    if kind_of(instrument) == "debenture":
        key = DEBENTURE_INDEXES.get((debenture_of(instrument).index or "").upper())
        return key or "post", "Debênture", key is None
    key = _securitized_indexer(instrument)
    return key or "post", instrument.instrument_type or "Certificado de recebíveis", key is None


def set_allocation_class(
    db: Session,
    user_id: int,
    instrument_id: int,
    key: AllocationClass | None,
    version: int,
    additional_versions: dict[int, int] | None = None,
) -> None:
    versions = {**(additional_versions or {}), instrument_id: version}
    owned = select(Movement.instrument_id).where(Movement.user_id == user_id)
    instruments = db.exec(select(Instrument).where(Instrument.id.in_(versions.keys()), Instrument.id.in_(owned))).all()
    if len(instruments) != len(versions):
        raise LookupError("Investimento não encontrado.")
    if additional_versions and (instrument_id in additional_versions or len({_cdb_group(i) for i in instruments}) != 1):
        raise ValueError("Escolha CDBs do mesmo emissor e indexador.")
    for target, expected in versions.items():
        _write_preference(db, user_id, target, key, expected)
    db.commit()


def _cdb_group(instrument: Instrument) -> str:
    if instrument.asset_class != "private_credit":
        raise LookupError("CDB não encontrado.")
    terms = bank_terms_of(instrument)
    if terms.product != "CDB":
        raise LookupError("CDB não encontrado.")
    return bank_group_of(terms)[0]


def _write_preference(db: Session, user_id: int, instrument_id: int, key: AllocationClass | None, version: int) -> None:
    model = AllocationPreference
    if version == 0:
        statement = (
            insert(model)
            .values(user_id=user_id, instrument_id=instrument_id, allocation_class=key, version=1)
            .on_conflict_do_nothing()
        )
    else:
        statement = (
            update(model)
            .where(model.user_id == user_id, model.instrument_id == instrument_id, model.version == version)
            .values(allocation_class=key, version=version + 1)
        )
    if db.execute(statement).rowcount != 1:
        db.rollback()
        raise ValueError("A classe mudou. Atualize a página e tente novamente.")


def _combine_cdbs(entries: list[tuple[AllocationItemResponse, BankTerms]]) -> AllocationItemResponse:
    first, terms = entries[0]
    if len(entries) == 1:
        return first.model_copy(update={"name": f"CDB {short_issuer(terms.issuer_name)} · {terms.maturity:%m/%Y}"})
    multiple = len({bank.maturity for _, bank in entries}) > 1
    maturity = "Múltiplos Vencimentos" if multiple else f"Vencimento em {terms.maturity:%d/%m/%Y}"
    return first.model_copy(
        update={
            "name": f"CDB {short_issuer(terms.issuer_name)} · {maturity}",
            "multiple_maturities": multiple,
            "value": sum((item.value for item, _ in entries), ZERO),
            "additional_versions": {item.instrument_id: item.version for item, _ in entries[1:]},
            "manual": any(item.manual for item, _ in entries),
            "presumed": any(item.presumed for item, _ in entries),
            "mixed_automatic_classes": len({item.automatic_class for item, _ in entries}) > 1,
        }
    )


@financial_precision()
def allocation_report(
    db: Session, user_id: int, portfolio_id: int | None, today: date | None = None
) -> AllocationResponse:
    today = today or date.today()
    preferences = {
        row.instrument_id: row
        for row in db.exec(select(AllocationPreference).where(AllocationPreference.user_id == user_id))
    }
    items: list[AllocationItemResponse] = []
    cdbs: dict[tuple[AllocationClass, str], list[tuple[AllocationItemResponse, BankTerms]]] = {}
    for position in positions_for_user(db, user_id, portfolio_id):
        value = value_of(position)
        # A short sale is a debt, not an allocation.
        if position.quantity <= 0 or value <= 0:
            continue
        terms = (
            bank_terms_of(db.get(Instrument, position.instrument_id))
            if position.asset_class == "private_credit"
            else None
        )
        automatic, detail, presumed = classify(db, position, terms)
        preference = preferences.get(position.instrument_id)
        override = preference.allocation_class if preference else None
        key = override or automatic
        item = AllocationItemResponse(
            instrument_id=position.instrument_id,
            # As the investments list names it.
            name=position.ticker,
            asset_class=position.asset_class,
            product=position.product,
            group=GROUP_OF[key],
            allocation_class=key,
            detail=detail,
            automatic_class=automatic,
            manual=override is not None,
            version=preference.version if preference else 0,
            presumed=presumed and override is None,
            value=value,
        )
        if terms is not None and terms.product == "CDB":
            cdbs.setdefault((key, bank_group_of(terms)[0]), []).append((item, terms))
        else:
            items.append(item)
    items.extend(_combine_cdbs(entries) for entries in cdbs.values())
    items.sort(key=lambda item: (-item.value, item.name))
    totals = {key: sum((item.value for item in items if item.allocation_class == key), ZERO) for key in GROUP_OF}
    groups = [
        AllocationGroupResponse(
            key=group,
            value=sum((totals[key] for key in keys), ZERO),
            classes=[AllocationClassResponse(key=key, value=totals[key]) for key in keys],
        )
        for group, keys in CLASSES.items()
    ]
    return AllocationResponse(
        portfolio_id=portfolio_id,
        as_of=today,
        total=sum((item.value for item in items), ZERO),
        groups=groups,
        items=items,
    )
