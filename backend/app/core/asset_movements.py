"""The skeleton every asset class shares: one investor's movements of one
instrument, the ownership checks, the idempotent create and the versioned
edit or delete.

Funds, Tesouro Direto, bank titles and corporate debt each build an
``AssetClass`` with their movement types, errors and ledger, and keep only
what is theirs: how a payload is resolved into an instrument and the
movement's values, and how the ledger replays the movements.
"""

from __future__ import annotations

import json
from collections import defaultdict
from collections.abc import Callable, Sequence
from datetime import date
from decimal import Decimal

from sqlalchemy import update
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.exc import IntegrityError
from sqlmodel import Session, select

from ..models import Instrument, InvestmentAccount, MarketDataSync, Movement, MovementRevision, Portfolio, utc_now
from ..schemas import SyncStateResponse

# Twelve decimal places at most in responses: come-cotas divides quotas to
# fifty digits, which no statement shows. Calculations keep them all.
TIDY_PLACES = Decimal("1e-12")

# How a payload becomes the movement's instrument and column values; the
# movement being edited, if any, is left out of the quantities available.
Resolver = Callable[[int | None], tuple[Instrument, dict]]
# The response of one movement.
Responder = Callable[[Movement, Instrument], object]


def metadata_of(instrument: Instrument) -> dict:
    return json.loads(instrument.metadata_json or "{}")


def tidy(value):
    """``value`` with its decimals cut to ``TIDY_PLACES``, recursively."""
    if isinstance(value, Decimal):
        text = format(value.quantize(TIDY_PLACES), "f")
        return Decimal(text.rstrip("0").rstrip(".") if "." in text else text)
    if isinstance(value, list):
        return [tidy(item) for item in value]
    if isinstance(value, dict):
        return {key: tidy(item) for key, item in value.items()}
    if hasattr(value, "model_fields_set"):
        # Only what the builder set: the rest holds defaults, and touching it
        # would make a sparse model serialize them.
        for name in value.model_fields_set:
            setattr(value, name, tidy(getattr(value, name)))
    return value


def sync_state(db: Session, instrument_id: int) -> SyncStateResponse:
    sync = db.exec(select(MarketDataSync).where(MarketDataSync.instrument_id == instrument_id)).one_or_none()
    if sync is None:
        return SyncStateResponse(status="pending")
    return SyncStateResponse(
        status=sync.status,
        covered_from=sync.covered_from,
        covered_through=sync.covered_through,
        last_error=sync.last_error,
        last_success_at=sync.last_success_at,
        stage=sync.stage,
        stage_detail=sync.stage_detail,
        progress_done=sync.progress_done,
        progress_total=sync.progress_total,
    )


def upsert_instrument(db: Session, market: str, code: str, asset_class: str) -> Instrument:
    """The instrument of ``code`` in ``market``, created on first use."""
    db.exec(
        sqlite_insert(Instrument)
        .values(
            market=market,
            ticker=code,
            currency="BRL",
            asset_class=asset_class,
            metadata_json="{}",
            created_at=utc_now(),
        )
        .on_conflict_do_nothing(index_elements=["market", "ticker"])
    )
    return db.exec(select(Instrument).where(Instrument.market == market, Instrument.ticker == code)).one()


class AssetClass:
    """What one asset class needs to read and write its movements."""

    def __init__(
        self,
        *,
        movement_types: Sequence[str],
        not_found: type[Exception],
        conflict: type[Exception],
        ledger: Callable,
        currency_message: str,
        noun: str = "operação",
    ) -> None:
        self.movement_types = tuple(movement_types)
        self.not_found, self.conflict = not_found, conflict
        # ``ledger(db, instrument, movements, **checks)`` replays the movements.
        self.ledger = ledger
        self.currency_message = currency_message
        # How the messages name a movement: "operação", or "movimentação" for funds.
        self.noun = noun

    # --- Reading -----------------------------------------------------------------

    def user_movements(
        self,
        db: Session,
        user_id: int,
        instrument_id: int,
        portfolio_id: int | None = None,
        investment_account_id: int | None = None,
        *,
        deleted: bool = False,
    ) -> list[Movement]:
        query = select(Movement).where(
            Movement.user_id == user_id,
            Movement.instrument_id == instrument_id,
            Movement.movement_type.in_(self.movement_types),
        )
        if not deleted:
            query = query.where(Movement.deleted_at.is_(None))
        if portfolio_id is not None:
            query = query.where(Movement.portfolio_id == portfolio_id)
        if investment_account_id is not None:
            query = query.where(Movement.investment_account_id == investment_account_id)
        return list(db.exec(query.order_by(Movement.movement_date, Movement.id)).all())

    def instruments(
        self,
        db: Session,
        user_id: int,
        portfolio_id: int | None = None,
        investment_account_id: int | None = None,
        market: str | None = None,
    ) -> dict[int, list[Movement]]:
        """The investor's movements of this class, by instrument, in order."""
        query = select(Movement).where(
            Movement.user_id == user_id,
            Movement.deleted_at.is_(None),
            Movement.movement_type.in_(self.movement_types),
        )
        if portfolio_id is not None:
            query = query.where(Movement.portfolio_id == portfolio_id)
        if investment_account_id is not None:
            query = query.where(Movement.investment_account_id == investment_account_id)
        if market is not None:
            query = query.join(Instrument, Instrument.id == Movement.instrument_id).where(Instrument.market == market)
        grouped: dict[int, list[Movement]] = defaultdict(list)
        for movement in db.exec(query.order_by(Movement.movement_date, Movement.id)).all():
            grouped[movement.instrument_id].append(movement)
        return grouped

    def owns(self, db: Session, user_id: int, instrument_id: int) -> bool:
        """Whether the investor ever moved this instrument (deleted movements count)."""
        return (
            db.exec(
                select(Movement.id)
                .where(
                    Movement.user_id == user_id,
                    Movement.instrument_id == instrument_id,
                    Movement.movement_type.in_(self.movement_types),
                )
                .limit(1)
            ).first()
            is not None
        )

    def positions(
        self,
        db: Session,
        user_id: int,
        position: Callable[[Instrument, list[Movement]], object | None],
        portfolio_id: int | None = None,
        investment_account_id: int | None = None,
        instrument_id: int | None = None,
    ) -> list:
        """``position`` of each instrument held, in the scope asked."""
        result = []
        for target, movements in self.instruments(db, user_id, portfolio_id, investment_account_id).items():
            if instrument_id is not None and target != instrument_id:
                continue
            found = position(db.get(Instrument, target), movements)
            if found is not None:
                result.append(found)
        return result

    # --- Writing ------------------------------------------------------------------

    def owned(
        self, db: Session, user_id: int, portfolio_id: int, account_id: int
    ) -> tuple[Portfolio, InvestmentAccount]:
        """The investor's portfolio and platform, in reais."""
        portfolio = db.exec(
            select(Portfolio).where(Portfolio.id == portfolio_id, Portfolio.user_id == user_id)
        ).one_or_none()
        account = db.exec(
            select(InvestmentAccount).where(InvestmentAccount.id == account_id, InvestmentAccount.user_id == user_id)
        ).one_or_none()
        if portfolio is None:
            raise self.not_found("Portfólio não encontrado.")
        if account is None:
            raise self.not_found("Plataforma não encontrada.")
        if account.default_currency != "BRL":
            raise ValueError(self.currency_message)
        return portfolio, account

    def validate(
        self, db: Session, user_id: int, instrument: Instrument, since: date, movement_id: int | None = None
    ) -> None:
        """The movement saved fits what was held, and so do the ones after it."""
        self.ledger(
            db,
            instrument,
            self.user_movements(db, user_id, instrument.id),
            exact={movement_id} if movement_id else (),
            checked_from=since,
        )

    def stored(self, db: Session, user_id: int, movement_id: int, version: int) -> tuple[Movement, Instrument]:
        """A live movement of the investor at the version the screen saw."""
        movement = db.exec(
            select(Movement).where(
                Movement.id == movement_id,
                Movement.user_id == user_id,
                Movement.deleted_at.is_(None),
                Movement.movement_type.in_(self.movement_types),
            )
        ).one_or_none()
        if movement is None:
            raise self.not_found(f"{self.noun.capitalize()} não encontrada ou já excluída.")
        if movement.version != version:
            raise self.conflict(self._changed_elsewhere())
        instrument = db.get(Instrument, movement.instrument_id)
        assert instrument is not None
        return movement, instrument

    def _changed_elsewhere(self) -> str:
        return f"Esta {self.noun} foi alterada em outra sessão. Recarregue o histórico antes de tentar novamente."

    def _by_submission(self, db: Session, user_id: int, submission_id: str) -> Movement | None:
        return db.exec(
            select(Movement).where(Movement.user_id == user_id, Movement.submission_id == submission_id)
        ).one_or_none()

    def create(
        self,
        db: Session,
        user_id: int,
        payload,
        resolve: Resolver,
        respond: Responder,
    ) -> tuple[object, bool]:
        """Save the movement once: the same ``submission_id`` sent again gets
        the one saved, and False. ``payload`` carries the submission id, the
        portfolio and the platform; ``resolve`` does the rest."""
        submission_id = str(payload.submission_id)
        existing = self._by_submission(db, user_id, submission_id)
        if existing is not None:
            if existing.deleted_at is not None:
                raise self.conflict(f"Esta {self.noun} já foi excluída. Abra um novo registro para cadastrar outra.")
            return respond(existing, db.get(Instrument, existing.instrument_id)), False
        self.owned(db, user_id, payload.portfolio_id, payload.investment_account_id)
        try:
            instrument, values = resolve(None)
            movement = Movement(user_id=user_id, submission_id=submission_id, **values)
            db.add(movement)
            db.flush()
            self.validate(db, user_id, instrument, movement.movement_date, movement.id)
            db.commit()
            db.refresh(movement)
            return respond(movement, instrument), True
        except IntegrityError:
            db.rollback()
            existing = self._by_submission(db, user_id, submission_id)
            if existing is not None and existing.deleted_at is None:
                return respond(existing, db.get(Instrument, existing.instrument_id)), False
            raise
        except Exception:
            db.rollback()
            raise

    def correct(
        self,
        db: Session,
        user_id: int,
        movement_id: int,
        version: int,
        payload,
        resolve: Resolver | None,
        respond: Responder,
    ):
        """Edit (with a payload and its ``resolve``) or delete (without) a
        movement; the history must still add up. Returns the response of the
        edited movement, or None for a deletion."""
        movement, original = self.stored(db, user_id, movement_id, version)
        before = movement.model_dump_json()
        since = movement.movement_date
        try:
            if payload is None or resolve is None:
                values = {"deleted_at": utc_now()}
                instrument = original
            else:
                self.owned(db, user_id, payload.portfolio_id, payload.investment_account_id)
                instrument, values = resolve(movement.id)
            changed = db.exec(
                update(Movement)
                .where(Movement.id == movement.id, Movement.version == version, Movement.deleted_at.is_(None))
                .values(**values, version=version + 1)
                .execution_options(synchronize_session=False)
            )
            if changed.rowcount != 1:
                raise self.conflict(self._changed_elsewhere())
            db.expire(movement)
            db.refresh(movement)
            since = min(since, movement.movement_date)
            self.validate(db, user_id, original, since, movement.id if payload is not None else None)
            if instrument.id != original.id:
                self.validate(db, user_id, instrument, since, movement.id)
            db.add(
                MovementRevision(
                    movement_id=movement.id,
                    user_id=user_id,
                    action="update" if payload else "delete",
                    before_snapshot=before,
                    after_snapshot=movement.model_dump_json(),
                )
            )
            result = respond(movement, instrument) if payload is not None else None
            db.commit()
            return result
        except Exception:
            db.rollback()
            raise
