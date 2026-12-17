"""The tools that change the portfolio. Each one prepares a change and
shows it; only ``confirm_changes`` saves (``changes.py``)."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Annotated, Any

from mcp.server.mcpserver import MCPServer
from mcp.types import ToolAnnotations
from pydantic import BaseModel, Field
from sqlmodel import Session, select

from ..bank_securities import services as bank
from ..core import portfolio as registry
from ..core.errors import ResourceNotFoundError
from ..corporate_debt import services as corporate
from ..database import Database
from ..funds import services as funds
from ..government_bonds import services as bonds
from ..investments.movements import SEGMENTS, movement_name
from ..investments.positions import positions_for_user
from ..listed import services as listed
from ..market.listed_securities import check_traded
from ..models import CorporateAction, Instrument, InvestmentAccount, Movement, Portfolio
from ..schemas import (
    BankMovementInput,
    BondMovementInput,
    ConfirmDistributionRequest,
    CorporateMovementInput,
    CreateAccountRequest,
    CreateBankMovementRequest,
    CreateBondMovementRequest,
    CreateCorporateMovementRequest,
    CreateFundMovementRequest,
    CreateTradeRequest,
    FundMovementInput,
    FundTaxRegimeRequest,
    McpChange,
    McpConfirmation,
    PortfolioNameRequest,
    RedemptionTermsRequest,
    TradeInput,
    UpdateAccountRequest,
    UpdateBankMovementRequest,
    UpdateBondMovementRequest,
    UpdateCorporateMovementRequest,
    UpdateFundMovementRequest,
    UpdateTradeRequest,
)
from .changes import Apply, Changes, Outcome
from .sources import Sources

PREPARES = ToolAnnotations(read_only_hint=True, destructive_hint=False, idempotent_hint=True, open_world_hint=False)
SAVES = ToolAnnotations(read_only_hint=False, destructive_hint=True, idempotent_hint=True, open_world_hint=False)
NOT_SAVED = " Nada é gravado até `confirm_changes`."

MovementId = Annotated[int, Field(description="O `id` da operação (de `movements` ou `investment_details`).")]
Version = Annotated[
    int, Field(ge=1, description="A `version` da operação em `investment_details`: recusa se mudou desde então.")
]


@dataclass(frozen=True, slots=True)
class Segment:
    """How one asset class creates, corrects and shows its movements."""

    create: Callable[[Session, BaseModel, str], Any]
    # With the new values, or None to delete.
    correct: Callable[[Session, int, int, BaseModel | None], Any]
    show: Callable[[Movement, Instrument], BaseModel]


def as_json(model: BaseModel | None) -> dict[str, Any] | None:
    return model.model_dump(mode="json") if model is not None else None


def segments(user_id: int, sources: Sources) -> dict[str, Segment]:
    def check_listing(db: Session, payload: TradeInput) -> str | None:
        """B3's quotes already downloaded refuse a code that did not trade
        that day; without them the app's sync checks it ("pending")."""
        if sources.b3 is None:
            return None
        return check_traded(db, sources.b3, payload.ticker, payload.trade_date, download=False)

    def mark(db: Session, result, checked: str | None):
        if checked is not None:
            trade = db.get(Movement, result.id)
            trade.market_check, trade.market_check_note = ("ok" if checked == "ok" else None), None
            db.add(trade)
            db.commit()
        return result

    def create_trade(db: Session, payload: BaseModel, change_id: str):
        assert isinstance(payload, TradeInput)
        checked = check_listing(db, payload)
        request = CreateTradeRequest(**payload.model_dump(), submission_id=change_id)
        return mark(db, listed.create_trade(db, user_id, request)[0], checked)

    def correct_trade(db: Session, movement_id: int, version: int, payload: BaseModel | None):
        if payload is None:
            return listed.correct_trade(db, user_id, movement_id, version)
        assert isinstance(payload, TradeInput)
        checked = check_listing(db, payload)
        request = UpdateTradeRequest(**payload.model_dump(), version=version)
        return mark(db, listed.correct_trade(db, user_id, movement_id, version, request), checked)

    def own_source(create, correct, request, update, data, show) -> Segment:
        """Funds, Tesouro, bank titles and corporate debt share the shape."""

        def correct_movement(db: Session, movement_id: int, version: int, payload: BaseModel | None):
            changed = update(**payload.model_dump(), version=version) if payload is not None else None
            return correct(db, user_id, movement_id, version, changed, data)

        return Segment(
            create=lambda db, payload, change_id: create(
                db, user_id, request(**payload.model_dump(), submission_id=change_id), data
            )[0],
            correct=correct_movement,
            show=show,
        )

    return {
        "listed": Segment(create_trade, correct_trade, listed.trade_response),
        "funds": own_source(
            funds.create_fund_movement,
            funds.correct_fund_movement,
            CreateFundMovementRequest,
            UpdateFundMovementRequest,
            sources.funds,
            funds.movement_response,
        ),
        "government-bonds": own_source(
            bonds.create_bond_movement,
            bonds.correct_bond_movement,
            CreateBondMovementRequest,
            UpdateBondMovementRequest,
            sources.bonds,
            bonds.movement_response,
        ),
        "bank-securities": own_source(
            bank.create_bank_movement,
            bank.correct_bank_movement,
            CreateBankMovementRequest,
            UpdateBankMovementRequest,
            sources.issuers,
            bank.movement_response,
        ),
        "corporate-debt": own_source(
            corporate.create_corporate_movement,
            corporate.correct_corporate_movement,
            CreateCorporateMovementRequest,
            UpdateCorporateMovementRequest,
            sources.corporate,
            corporate.movement_response,
        ),
    }


def stored_movement(db: Session, user_id: int, movement_id: int, segment: str | None = None):
    """The investor's live movement, its instrument and its class."""
    found = db.exec(
        select(Movement, Instrument)
        .join(Instrument, Instrument.id == Movement.instrument_id)
        .where(Movement.id == movement_id, Movement.user_id == user_id, Movement.deleted_at.is_(None))
    ).one_or_none()
    if found is None or found[1].asset_class not in SEGMENTS:
        raise ResourceNotFoundError("Operação não encontrada ou já excluída.")
    movement, instrument = found
    own = SEGMENTS[instrument.asset_class]
    if segment is not None and own != segment:
        raise ValueError(f"Esta operação é de {movement_name(instrument)}, de outra classe de ativo.")
    return movement, instrument, own


def position_left(db: Session, user_id: int, instrument_id: int) -> dict[str, Any] | None:
    found = positions_for_user(db, user_id, instrument_id=instrument_id)
    return as_json(found[0]) if found else None


def repeated(db: Session, user_id: int, movement_id: int) -> tuple[str, ...]:
    """The same operation already recorded: a conversation may record twice."""
    movement = db.get(Movement, movement_id)
    assert movement is not None
    twin = db.exec(
        select(Movement.id).where(
            Movement.user_id == user_id,
            Movement.id != movement.id,
            Movement.deleted_at.is_(None),
            Movement.instrument_id == movement.instrument_id,
            Movement.portfolio_id == movement.portfolio_id,
            Movement.investment_account_id == movement.investment_account_id,
            Movement.movement_type == movement.movement_type,
            Movement.movement_date == movement.movement_date,
            Movement.quantity == movement.quantity,
            Movement.unit_price == movement.unit_price,
        )
    ).first()
    if twin is None:
        return ()
    return (f"Já existe uma operação igual a esta (id {twin}): confirme com a pessoa que não é a mesma.",)


def add_writing_tools(server: MCPServer, database: Database, user_id: int, sources: Sources) -> None:
    changes = Changes(database, sync_enabled=sources.sync_enabled)
    classes = segments(user_id, sources)

    def prepares(description: str) -> Callable:
        return server.tool(description=description + NOT_SAVED, annotations=PREPARES)

    # --- Movements ----------------------------------------------------------------

    def record(segment: str, summary: str, payload: BaseModel) -> McpChange:
        def build(change_id: str) -> Apply:
            def apply(db: Session) -> Outcome:
                saved = classes[segment].create(db, payload, change_id)
                return Outcome(
                    after=as_json(saved),
                    position=position_left(db, user_id, saved.instrument_id),
                    warnings=repeated(db, user_id, saved.id),
                    instruments=(saved.instrument_id,),
                )

            return apply

        return changes.prepare(summary, build)

    def correct(segment: str | None, summary: str, movement_id: int, version: int, payload: BaseModel | None):
        """Edit (with a payload) or delete a movement."""

        def apply(db: Session) -> Outcome:
            movement, instrument, own = stored_movement(db, user_id, movement_id, segment)
            before, previous = as_json(classes[own].show(movement, instrument)), movement.instrument_id
            saved = classes[own].correct(db, movement_id, version, payload)
            current = saved.instrument_id if payload is not None else previous
            return Outcome(
                before=before,
                after=as_json(saved) if payload is not None else None,
                position=position_left(db, user_id, current),
                warnings=repeated(db, user_id, movement_id) if payload is not None else (),
                instruments=(current, previous),
            )

        return changes.prepare(summary, lambda _: apply)

    @prepares(
        "Prepara o registro de uma compra ou venda na bolsa (ações, FIIs, ETFs, BDRs). `fees` são os custos; vender "
        "mais do que se tem exige `short_sale`."
    )
    def record_listed_trade(movement: TradeInput) -> McpChange:
        return record("listed", "Registrar operação na bolsa", movement)

    @prepares(
        "Prepara o registro de uma aplicação ou resgate de fundo de investimento ou previdência. `fund_key` vem de "
        "`search_funds`; `movement_date` é o dia da cotização e `quota` a cota desse dia (`reference_price`). No "
        "resgate, `amount` é o valor bruto, `withholding_tax` e `iof` são os do extrato, e `redeem_all` resgata tudo."
    )
    def record_fund_movement(movement: FundMovementInput) -> McpChange:
        return record("funds", "Registrar movimentação de fundo", movement)

    @prepares(
        "Prepara o registro de uma compra, venda ou cupom do Tesouro Direto. `code` vem de `search_fixed_income`; "
        "numa venda, `fees` é a taxa de custódia e `sell_all` vende tudo."
    )
    def record_government_bond_movement(movement: BondMovementInput) -> McpChange:
        return record("government-bonds", "Registrar operação do Tesouro Direto", movement)

    @prepares(
        "Prepara o registro de uma aplicação ou resgate de CDB, RDB, LCI, LCA, LCD ou LC. A aplicação num título novo "
        "diz os termos em `terms` (`issuer_cnpj` de `search_fixed_income`); o resgate e a nova aplicação num título "
        "que já se tem dizem o `instrument_id`."
    )
    def record_bank_movement(movement: BankMovementInput) -> McpChange:
        return record("bank-securities", "Registrar operação de título bancário", movement)

    @prepares(
        "Prepara o registro de uma compra ou venda de debênture, CRI ou CRA, ou de juros e amortização de CRI e CRA. "
        "`code` vem de `search_fixed_income`."
    )
    def record_corporate_debt_movement(movement: CorporateMovementInput) -> McpChange:
        return record("corporate-debt", "Registrar operação de crédito privado", movement)

    whole = (
        " `movement` substitui a operação inteira: envie todos os campos, também os que não mudam (IR, IOF, custos)."
    )

    @prepares("Prepara a correção de uma operação da bolsa já registrada." + whole)
    def edit_listed_trade(movement_id: MovementId, version: Version, movement: TradeInput) -> McpChange:
        return correct("listed", "Corrigir operação na bolsa", movement_id, version, movement)

    @prepares("Prepara a correção de uma movimentação de fundo ou previdência já registrada." + whole)
    def edit_fund_movement(movement_id: MovementId, version: Version, movement: FundMovementInput) -> McpChange:
        return correct("funds", "Corrigir movimentação de fundo", movement_id, version, movement)

    @prepares("Prepara a correção de uma operação do Tesouro Direto já registrada." + whole)
    def edit_government_bond_movement(
        movement_id: MovementId, version: Version, movement: BondMovementInput
    ) -> McpChange:
        return correct("government-bonds", "Corrigir operação do Tesouro Direto", movement_id, version, movement)

    @prepares("Prepara a correção de uma operação de título bancário já registrada." + whole)
    def edit_bank_movement(movement_id: MovementId, version: Version, movement: BankMovementInput) -> McpChange:
        return correct("bank-securities", "Corrigir operação de título bancário", movement_id, version, movement)

    @prepares("Prepara a correção de uma operação de debênture, CRI ou CRA já registrada." + whole)
    def edit_corporate_debt_movement(
        movement_id: MovementId, version: Version, movement: CorporateMovementInput
    ) -> McpChange:
        return correct("corporate-debt", "Corrigir operação de crédito privado", movement_id, version, movement)

    @prepares("Prepara a exclusão de uma operação de qualquer classe; a posição é recalculada sem ela.")
    def delete_movement(movement_id: MovementId, version: Version) -> McpChange:
        return correct(None, "Excluir operação", movement_id, version, None)

    # --- What the investor tells about an investment ---------------------------------

    @prepares("Prepara a troca da tabela de IR de um fundo (não de previdência), que prevalece sobre a do cadastro.")
    def set_fund_tax_regime(instrument_id: int, terms: FundTaxRegimeRequest) -> McpChange:
        def apply(db: Session) -> Outcome:
            instrument = db.get(Instrument, instrument_id)
            owned = funds.is_fund(instrument) and funds.owns_fund(db, user_id, instrument_id)
            before = funds.regime_of(db, user_id, instrument) if owned else None
            funds.set_tax_regime(db, user_id, instrument_id, terms)
            return Outcome(
                before={"tax_regime": before},
                after=as_json(terms),
                position=position_left(db, user_id, instrument_id),
            )

        return changes.prepare("Trocar a tabela de IR do fundo", lambda _: apply)

    @prepares(
        "Prepara o prazo de resgate de um fundo (cotização e liquidação, em dias), ou "
        "que ele é fechado, sem resgate (`closed`, com `closes_on` se houver previsão de encerramento). "
        "Sem `terms`, volta ao da CVM."
    )
    def set_fund_redemption_terms(instrument_id: int, terms: RedemptionTermsRequest | None = None) -> McpChange:
        def apply(db: Session) -> Outcome:
            if terms is None:
                funds.clear_redemption_terms(db, user_id, instrument_id)
                return Outcome(after={"source": "cvm"})
            return Outcome(after=as_json(funds.set_redemption_terms(db, user_id, instrument_id, terms)))

        return changes.prepare("Mudar o prazo de resgate do fundo", lambda _: apply)

    @prepares(
        "Prepara a confirmação de um provento recebido (dividendo, JCP, rendimento), com os valores do extrato. "
        "`action_id` e `version` (o `receipt_version`, ou 0) vêm dos eventos em `investment_details`; "
        "`restore_automatic` volta ao cálculo do app."
    )
    def record_distribution_receipt(action_id: int, receipt: ConfirmDistributionRequest) -> McpChange:
        def apply(db: Session) -> Outcome:
            listed.confirm_distribution(db, user_id, action_id, receipt)
            action = db.get(CorporateAction, action_id)
            assert action is not None
            return Outcome(after=as_json(receipt), position=position_left(db, user_id, action.instrument_id))

        return changes.prepare("Confirmar provento recebido", lambda _: apply)

    # --- Portfolios and accounts -----------------------------------------------------

    def portfolio_json(item: Portfolio) -> dict[str, Any]:
        return {"id": item.id, "name": item.name}

    @prepares("Prepara um portfólio novo (um por CPF).")
    def create_portfolio(portfolio: PortfolioNameRequest) -> McpChange:
        return changes.prepare(
            f"Criar o portfólio {portfolio.name}",
            lambda _: lambda db: Outcome(after=portfolio_json(registry.create_portfolio(db, user_id, portfolio.name))),
        )

    @prepares("Prepara a troca do nome de um portfólio.")
    def rename_portfolio(portfolio_id: int, portfolio: PortfolioNameRequest) -> McpChange:
        def apply(db: Session) -> Outcome:
            item = db.get(Portfolio, portfolio_id)
            before = portfolio_json(item) if item is not None and item.user_id == user_id else None
            return Outcome(
                before=before,
                after=portfolio_json(registry.rename_portfolio(db, user_id, portfolio_id, portfolio.name)),
            )

        return changes.prepare(f"Renomear o portfólio para {portfolio.name}", lambda _: apply)

    def account_json(db: Session, item: InvestmentAccount) -> dict[str, Any]:
        institution = next((x for x in registry.visible_institutions(db, user_id) if x.id == item.institution_id), None)
        return {
            "id": item.id,
            "institution": institution.name if institution else None,
            "institution_tax_id": institution.tax_id if institution else None,
            "nickname": item.nickname,
            "currency": item.default_currency,
        }

    @prepares(
        "Prepara uma conta nova em corretora ou banco. Com `institution_name`, usa a instituição do catálogo de mesmo "
        "nome ou cria uma."
    )
    def create_account(account: CreateAccountRequest) -> McpChange:
        return changes.prepare(
            "Criar conta",
            lambda _: lambda db: Outcome(after=account_json(db, registry.add_account(db, user_id, account))),
        )

    @prepares("Prepara a correção de uma conta: só os campos enviados mudam.")
    def edit_account(account_id: int, account: UpdateAccountRequest) -> McpChange:
        def apply(db: Session) -> Outcome:
            item = db.get(InvestmentAccount, account_id)
            before = account_json(db, item) if item is not None and item.user_id == user_id else None
            return Outcome(
                before=before, after=account_json(db, registry.edit_account(db, user_id, account_id, account))
            )

        return changes.prepare("Corrigir conta", lambda _: apply)

    # --- Saving -------------------------------------------------------------------

    @server.tool(
        description=(
            "Grava mudanças preparadas, na ordem dada. Só chame depois de mostrar à pessoa o que cada uma grava (os "
            "valores, o antes e depois e os avisos) e de ela aceitar. A primeira que falhar interrompe as seguintes; "
            "as anteriores ficam gravadas. Repetir um `change_id` não grava de novo."
        ),
        annotations=SAVES,
    )
    def confirm_changes(
        change_ids: Annotated[list[str], Field(min_length=1, max_length=100)],
    ) -> list[McpConfirmation]:
        return changes.confirm(change_ids)
