"""The services' failures as the tool's error, with their own message."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager

from mcp.server.mcpserver.exceptions import ToolError

from ..bank_securities.services import BankConflict
from ..core.errors import ResourceNotFoundError
from ..core.portfolio import DuplicatePortfolioNameError
from ..corporate_debt.services import CorporateConflict
from ..funds.services import FundConflict
from ..government_bonds.services import BondConflict
from ..listed.ledger import ShortSaleRequired
from ..listed.services import TradeConflictError

NOT_FOUND = (LookupError, ResourceNotFoundError)
CONFLICTS = (TradeConflictError, FundConflict, BondConflict, BankConflict, CorporateConflict)


@contextmanager
def tool_errors() -> Iterator[None]:
    try:
        yield
    except NOT_FOUND as exc:
        raise ToolError(str(exc) or "Não encontrado.") from exc
    except DuplicatePortfolioNameError as exc:
        raise ToolError("Já existe um portfólio com este nome.") from exc
    except ShortSaleRequired as exc:
        raise ToolError(f"{exc} Se for mesmo uma venda a descoberto, prepare de novo com `short_sale`.") from exc
    except (*CONFLICTS, ValueError) as exc:
        raise ToolError(str(exc)) from exc
