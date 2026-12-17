"""The public data the app downloaded, for the searches and the checks of
what is recorded. Read only: the app's process does the downloads."""

from __future__ import annotations

from dataclasses import dataclass

from ..config import Settings
from ..sources.b3_history import B3History
from ..sources.bank_issuers import BankIssuers
from ..sources.corporate_data import CorporateData
from ..sources.cvm_fip import FipData
from ..sources.cvm_funds import FundData
from ..sources.tesouro_direto import TesouroData


@dataclass(frozen=True, slots=True)
class Sources:
    funds: FundData | None = None
    bonds: TesouroData | None = None
    corporate: CorporateData | None = None
    issuers: BankIssuers | None = None
    b3: B3History | None = None
    # Whether the app fetches prices: what is recorded then waits for it.
    sync_enabled: bool = False

    @classmethod
    def from_settings(cls, settings: Settings) -> Sources:
        directory = settings.database_path.parent
        return cls(
            funds=FundData(directory / "cvm_funds", fip=FipData(directory / "cvm_fip")),
            bonds=TesouroData(directory / "tesouro_direto"),
            corporate=CorporateData(directory / "corporate_debt"),
            issuers=BankIssuers(directory / "bcb_ifdata"),
            b3=B3History(directory / "b3_history") if settings.market_data_sync_enabled else None,
            sync_enabled=settings.market_data_sync_enabled,
        )
