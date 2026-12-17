"""Brokerage notes (SINACOR PDFs): preview and import."""

from __future__ import annotations

import base64
import binascii
import re
from datetime import date

from fastapi import APIRouter, BackgroundTasks, HTTPException, Response
from sqlmodel import Session, select

from ..brokerage_notes.importer import (
    apply_ticker_choices,
    import_notes,
    known_tickers,
    note_key,
    remember_tickers,
    unnamed_days,
    unresolved_securities,
)
from ..brokerage_notes.importer import (
    preview as preview_notes,
)
from ..brokerage_notes.parser import SUPPORTED_MARKETS, NotePasswordRequired, NoteReadError, parse_pdf
from ..dependencies import AppRuntime, CsrfProtected, DatabaseSession, TrustedOrigin
from ..listed.positions import closed_instruments
from ..models import ListedSecurity
from ..runtime import Runtime
from ..schemas import (
    BrokerageFilePreviewResponse,
    BrokerageImportPreviewResponse,
    BrokerageImportResponse,
    BrokerageNotePreviewResponse,
    BrokerageNotesRequest,
    ImportBrokerageNotesRequest,
    PlannedMovementResponse,
    TickerCheckResponse,
    TickerSuggestionResponse,
    UnresolvedSecurityResponse,
)
from .common import unprocessable

router = APIRouter(tags=["brokerage-notes"])

# Each registry suggestion is a lookup at B3; past the cap the investor types the ticker.
MAX_TICKER_LOOKUPS = 40


def _read_file(item):
    """Parse one uploaded note; failures are reported per file."""
    try:
        document = base64.b64decode(item.document, validate=True)
    except (binascii.Error, ValueError):
        return None, BrokerageFilePreviewResponse(name=item.name, error="Arquivo inválido.")
    if not document.startswith(b"%PDF"):
        return None, BrokerageFilePreviewResponse(name=item.name, error="O arquivo não é um PDF.")
    try:
        return parse_pdf(document, item.password), None
    except NotePasswordRequired as exc:
        return None, BrokerageFilePreviewResponse(name=item.name, error=str(exc), password_required=True)
    except NoteReadError as exc:
        return None, BrokerageFilePreviewResponse(name=item.name, error=str(exc))


def _note_preview(plan) -> BrokerageNotePreviewResponse:
    note, match = plan.note, plan.account
    return BrokerageNotePreviewResponse(
        key=plan.key,
        note_number=note.note_number,
        trading_date=note.trading_date,
        settlement_date=note.settlement_date,
        broker_name=note.broker_name,
        broker_tax_id=note.broker_tax_id,
        institution_name=match.institution_name,
        investment_account_id=match.account_id,
        account_status=match.status,
        operations_value=note.operations_value,
        costs=plan.costs,
        withholding_tax=note.withholding_tax,
        net_amount=note.net_amount,
        already_imported=plan.already_imported,
        issues=plan.issues,
        movements=[PlannedMovementResponse(**vars(m)) for m in plan.movements],
    )


def _fill_tickers(
    runtime: Runtime, db: Session, user_id: int, notes, choices: dict[str, str], named: dict[str, set[date]]
) -> None:
    """The investor's choices first; then the tickers confirmed before,
    for the securities (``named``, from ``unnamed_days``) still without one."""
    apply_ticker_choices(notes, choices)
    pending = {key: days for key, days in named.items() if not choices.get(key)}
    apply_ticker_choices(
        notes,
        known_tickers(
            db,
            user_id,
            pending,
            runtime.check_listing,
            lambda key, days: [code for code, _ in runtime.official_suggestions(db, key, days)],
        ),
    )


@router.post("/api/brokerage-notes/preview", response_model=BrokerageImportPreviewResponse)
def preview_brokerage_notes(
    payload: BrokerageNotesRequest, db: DatabaseSession, runtime: AppRuntime, auth: CsrfProtected, _: TrustedOrigin
):
    assert auth.user.id is not None
    files = []
    excluded = set(payload.excluded_notes)
    parsed: list[tuple[int, object]] = []
    for index, item in enumerate(payload.files):
        notes, failure = _read_file(item)
        files.append(failure or BrokerageFilePreviewResponse(name=item.name))
        parsed += [(index, note) for note in notes or [] if note_key(note) not in excluded]
    notes = [note for _, note in parsed]
    # What the notes print, before any choice fills a ticker.
    named_days = unnamed_days(notes)
    printed = {
        (line.ticker, note.trading_date)
        for note in notes
        for line in note.lines
        if line.ticker is not None and line.market in SUPPORTED_MARKETS
    }
    _fill_tickers(runtime, db, auth.user.id, notes, payload.ticker_choices, named_days)
    # One preview across files, so a note sent twice is flagged once.
    for (index, _note), plan in zip(parsed, preview_notes(db, auth.user.id, notes), strict=False):
        files[index].notes.append(_note_preview(plan))

    def suggestions(key: str, position: int) -> list[TickerSuggestionResponse]:
        # The official quotes know codes no longer traded, as of the note day.
        found = runtime.official_suggestions(db, key, named_days.get(key, set()))
        if found:
            return [TickerSuggestionResponse(ticker=code, name=name) for code, name in found]
        return [
            TickerSuggestionResponse(ticker=item.ticker, name=item.name)
            for item in (runtime.suggest_tickers(key) if position < MAX_TICKER_LOOKUPS else [])
        ]

    securities = [
        UnresolvedSecurityResponse(specification=key, suggestions=suggestions(key, position))
        for position, key in enumerate(unresolved_securities(notes))
    ]

    def listing_problem(ticker: str, days: set[date]) -> str | None:
        # The advice is the screen's; the fact is B3's.
        for day in sorted(days):
            try:
                runtime.check_listing(db, ticker, day)
            except ValueError as error:
                return re.sub(r"\s*Confira [^.]*\.$", "", str(error))
        return None

    names = {
        row.ticker: row.name
        for row in db.exec(
            select(ListedSecurity).where(
                ListedSecurity.market == "B3", ListedSecurity.ticker.in_(list(payload.ticker_choices.values()))
            )
        ).all()
    }
    checks = [
        TickerCheckResponse(
            specification=key,
            ticker=ticker,
            name=names.get(ticker),
            problem=listing_problem(ticker, named_days[key]),
        )
        for key, ticker in payload.ticker_choices.items()
        if key in named_days
    ]
    problems = [problem for ticker, day in sorted(printed) if (problem := listing_problem(ticker, {day}))]
    return BrokerageImportPreviewResponse(
        files=files, securities=securities, ticker_checks=checks, listing_problems=list(dict.fromkeys(problems))
    )


@router.post("/api/brokerage-notes", response_model=BrokerageImportResponse)
def import_brokerage_notes(
    payload: ImportBrokerageNotesRequest,
    background: BackgroundTasks,
    db: DatabaseSession,
    runtime: AppRuntime,
    auth: CsrfProtected,
    _: TrustedOrigin,
    response: Response,
):
    assert auth.user.id is not None
    notes = []
    for item in payload.files:
        parsed, failure = _read_file(item)
        if failure:
            raise HTTPException(422, f"{item.name}: {failure.error}")
        notes += [note for note in parsed if note_key(note) not in set(payload.excluded_notes)]
    needed = unresolved_securities(notes)
    _fill_tickers(runtime, db, auth.user.id, notes, payload.ticker_choices, unnamed_days(notes))
    try:
        imported, instrument_ids, created = import_notes(
            db,
            auth.user.id,
            notes,
            payload.portfolio_id,
            payload.account_choices,
            payload.allow_short_sales,
            runtime.quantity_events,
            runtime.check_listing,
        )
    except LookupError as exc:
        raise HTTPException(404, str(exc)) from exc
    except ValueError as exc:
        raise unprocessable(exc) from exc
    numbers = [plan.note.note_number for plan in imported]
    # Confirmed once, assumed on later imports.
    remember_tickers(
        db, auth.user.id, {key: payload.ticker_choices[key] for key in needed if key in payload.ticker_choices}
    )
    db.commit()
    response.status_code = 201 if numbers else 200
    if runtime.sync_enabled:
        for instrument_id in instrument_ids:
            runtime.schedule_sync(background, db, instrument_id)
    skipped = [note.note_number for note in notes if note.note_number not in set(numbers)]
    ended = (
        {instrument_id for instrument_id, *_ in closed_instruments(db, auth.user.id, payload.portfolio_id)}
        if numbers
        else set()
    )
    return BrokerageImportResponse(
        imported=sorted(numbers),
        skipped=sorted(set(skipped)),
        created_accounts=created,
        closed_positions=len(ended & set(instrument_ids)),
    )
