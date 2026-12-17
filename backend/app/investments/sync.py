"""The sync of any instrument, routed to its class: funds take CVM's quotas,
Tesouro Direto the Treasury's prices, debentures, CRI and CRA their public
data; bank titles are marked to the curve and need none. Listed instruments
go through ``market.data.synchronize_instrument``.

The runtime hands each class its data source once (``configure_*``);
``download`` stays off in tests."""

from __future__ import annotations

from ..corporate_debt.sync import synchronize_corporate
from ..database import Database
from ..funds.sync import synchronize_fund
from ..government_bonds.sync import synchronize_bond
from ..models import BANK_MARKET, BOND_MARKET, DEBENTURE_MARKET, FUND_MARKET, SECURITIZED_MARKET, Instrument

_fund_data = None
_fund_download = False
_bond_data = None
_bond_download = False
_corporate_data = None
_corporate_download = False


def configure_fund_data(data, download: bool) -> None:
    """CVM's quotas for the syncs of funds."""
    global _fund_data, _fund_download
    _fund_data, _fund_download = data, download


def configure_bond_data(data, download: bool) -> None:
    """Tesouro Direto's prices for the syncs of bonds."""
    global _bond_data, _bond_download
    _bond_data, _bond_download = data, download


def configure_corporate_data(data, download: bool) -> None:
    """Debentures' and CRI/CRA's public data for their syncs."""
    global _corporate_data, _corporate_download
    _corporate_data, _corporate_download = data, download


def synchronize_own_source(database: Database, instrument_id: int) -> bool:
    """Sync an instrument whose prices come from its own public files."""
    with database.session() as db:
        instrument = db.get(Instrument, instrument_id)
        market = instrument.market if instrument is not None else None
    if market == FUND_MARKET:
        return synchronize_fund(database, instrument_id, _fund_data, download=_fund_download)
    if market == BOND_MARKET:
        return synchronize_bond(database, instrument_id, _bond_data, download=_bond_download)
    if market in (DEBENTURE_MARKET, SECURITIZED_MARKET):
        return synchronize_corporate(database, instrument_id, _corporate_data, download=_corporate_download)
    # Bank titles are marked to the curve: CDI and IPCA come with the benchmarks.
    return market == BANK_MARKET
