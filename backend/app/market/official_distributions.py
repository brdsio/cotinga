"""Distributions confirmed by official documents.

Yahoo gives the ex-date and one amount per ex-date, in today's units: it sums
the distributions of a day and may round or adjust them. Official documents
describe each distribution: B3's ex-date notices (type, gross, payment; kept
by B3 for about a year), CVM's "Relatório de Proventos" (gross, data-com and
payment; October 2022 on) and Fundos.NET's structured notices for real estate
funds (income per unit, data-base and payment).

Each official item becomes its own event. On an ex-date with official events,
the Yahoo events of that day are superseded: the official value wins, and the
Yahoo value stays recorded for comparison. A copy of every document is kept
in the (encrypted) database: B3 notices expire, links move.
"""

from __future__ import annotations

import hashlib
import json
import logging
from collections import defaultdict
from collections.abc import Callable, Iterable
from dataclasses import replace
from datetime import date
from decimal import Decimal

import httpx
from sqlalchemy import or_
from sqlmodel import Session, delete, select

from ..models import (
    CorporateAction,
    CorporateActionCredit,
    CorporateActionEvidence,
    CorporateActionRevision,
    Instrument,
    ListedSecurity,
    SourceDocument,
    utc_now,
)
from ..sources.b3_cash_dividends import company_items, page_url
from ..sources.b3_distributions import BASE_URL as B3_NOTICES_URL
from ..sources.b3_distributions import B3DistributionClient, notice_items
from ..sources.official_items import JCP_RATE_CHANGE, OfficialItem

OFFICIAL_SOURCES = ("cvm_report", "fnet_notice", "b3_notice", "b3_cash")
# The filed document states the value; the exchange repeats it.
VALUE_PRECEDENCE = {"cvm_report": 3, "fnet_notice": 3, "b3_notice": 2, "b3_cash": 2}
SOURCE_LABELS = {
    "yahoo": "Yahoo Finance",
    "b3_notice": "Plantão de Notícias (B3)",
    "cvm_report": "Relatório de Proventos (CVM)",
    "fnet_notice": "Aviso aos Cotistas (Fundos.NET)",
    "b3_cash": "Proventos em dinheiro (B3)",
}
# Two official values are the same distribution when they agree to the
# precision documents print (8 to 11 decimals).
SAME_VALUE = Decimal("0.000001")


def store_document(
    db: Session,
    *,
    key: str,
    source: str,
    url: str,
    content: bytes | None,
    content_type: str,
    items: Iterable[OfficialItem] = (),
    issuer: str | None = None,
    reference_date: date | None = None,
    status: str = "parsed",
    error: str | None = None,
) -> SourceDocument:
    """Insert or refresh a document copy with the items read from it."""
    items = list(items)
    document = db.exec(select(SourceDocument).where(SourceDocument.document_key == key)).one_or_none()
    if document is None:
        document = SourceDocument(document_key=key, source=source, url=url, content_type=content_type)
    document.url, document.content_type, document.content = url, content_type, content
    document.sha256 = hashlib.sha256(content).hexdigest() if content is not None else None
    document.issuer, document.reference_date, document.status, document.error = issuer, reference_date, status, error
    document.parsed_json = json.dumps([item.to_json() for item in items], ensure_ascii=False, separators=(",", ":"))
    document.isins = (
        ";"
        + ";".join(
            sorted({item.isin for item in items if item.isin} | {f"@{item.ticker}" for item in items if item.ticker})
        )
        + ";"
    )
    document.fetched_at = utc_now()
    document.parsers_version = PARSERS_VERSION
    db.add(document)
    db.flush()
    return document


def instrument_isins(db: Session, instrument: Instrument) -> set[str]:
    """ISINs of the security under its current and former codes, plus those
    codes as "@TICKER" (documents that name the code match it too)."""
    from .listed_securities import ticker_chain

    chain = ticker_chain(db, instrument.ticker)
    isins = {row.isin for row in chain} | {f"@{row.ticker}" for row in chain} | {f"@{instrument.ticker}"}
    if not chain:
        isins |= {
            row.isin for row in db.exec(select(ListedSecurity).where(ListedSecurity.ticker == instrument.ticker)).all()
        }
    try:
        isin = json.loads(instrument.metadata_json or "{}").get("isin")
    except (TypeError, ValueError):
        isin = None
    if isinstance(isin, str) and isin:
        isins.add(isin)
    return {value for value in isins if value}


def _documents_condition(isins: set[str]):
    condition = None
    for isin in sorted(isins):
        clause = SourceDocument.isins.contains(f";{isin};")
        condition = clause if condition is None else condition | clause
    return condition


def documents_for(db: Session, isins: set[str]) -> list[SourceDocument]:
    if not isins:
        return []
    return list(
        db.exec(
            select(SourceDocument)
            .where(_documents_condition(isins), SourceDocument.status == "parsed")
            .order_by(SourceDocument.id)
        ).all()
    )


def documents_mark(db: Session, isins: set[str]) -> str:
    """What identifies the documents ``apply_documents`` would read for the
    ISINs: which they are, when each was fetched and the readers that read
    them. Same mark, same events: nothing to apply again."""
    rows = (
        []
        if not isins
        else db.exec(
            select(SourceDocument.id, SourceDocument.fetched_at, SourceDocument.parsers_version)
            .where(_documents_condition(isins), SourceDocument.status == "parsed")
            .order_by(SourceDocument.id)
        ).all()
    )
    text = json.dumps([sorted(isins), PARSERS_VERSION, [[row[0], row[1].isoformat(), row[2]] for row in rows]])
    return hashlib.sha256(text.encode()).hexdigest()


def next_session(day: date, sessions: Callable[[int], list[date]] | None) -> date:
    """The ex-date: first session after the last day with the right."""
    if sessions is not None:
        for year in (day.year, day.year + 1):
            following = [session for session in sessions(year) if session > day]
            if following:
                return min(following)
    # No official sessions yet (future dates, years not fetched): B3's rules.
    from .calendar import B3

    return B3.next_session(day)


def _snapshot(action: CorporateAction) -> str:
    return action.model_dump_json(exclude={"created_at", "updated_at"})


def _revise(db: Session, action: CorporateAction, before: str | None) -> bool:
    db.add(action)
    db.flush()
    after = _snapshot(action)
    if before == after:
        return False
    action.updated_at = utc_now()
    db.add(CorporateActionRevision(corporate_action_id=action.id, before_snapshot=before, after_snapshot=after))
    return True


# IRRF on JCP: 15% until 2025, 17.5% from 2026 (LC 224/2025).


def _spans_rate_change(items: list[OfficialItem]) -> bool:
    approved = min((item.approved for item in items if item.approved), default=None)
    payment = max((item.payment for item in items if item.payment), default=None)
    return approved is not None and payment is not None and approved < JCP_RATE_CHANGE <= payment


def _official_fields(evidence: list[tuple[OfficialItem, int]]) -> dict:
    """Event fields from every item that backs it (best value source first)."""
    ordered = sorted(evidence, key=lambda pair: -VALUE_PRECEDENCE.get(pair[0].source, 0))
    items = [item for item, _ in ordered]
    first = lambda field: next((getattr(item, field) for item in items if getattr(item, field) is not None), None)  # noqa: E731
    kind = first("kind")
    withholding = next((item.withholding for item in items if item.withholding is not None and item.kind == kind), None)
    return {
        "amount_per_share": items[0].gross,
        "distribution_type": kind,
        "eligibility_date": first("com_date"),
        "ex_date": next((item.ex_date for item in items if item.source == "b3_notice" and item.ex_date), None)
        or first("ex_date"),
        "payment_date": first("payment"),
        "reported_date": first("approved"),
        "withholding_per_share": withholding,
        "withholding_basis": "jcp_rate" if withholding is not None and kind == "jcp" else None,
        # Approved in 2025 and paid in 2026: estimated at 15% (credited when
        # declared), but some read the 2026 rate of 17.5%. Asks for a check.
        "rate_transition": kind == "jcp" and withholding is not None and _spans_rate_change(items),
    }


def apply_documents(db: Session, instrument: Instrument, sessions: Callable[[int], list[date]] | None = None) -> bool:
    """Create or refresh the instrument's official events from stored documents,
    then supersede the Yahoo events they replace. True when anything changed."""
    isins = instrument_isins(db, instrument)
    latest: dict[str, tuple[OfficialItem, int]] = {}
    for document in documents_for(db, isins):
        for data in json.loads(document.parsed_json):
            item = OfficialItem.from_json(data)
            if (item.isin not in isins and f"@{item.ticker}" not in isins) or item.gross is None or item.gross < 0:
                continue
            if item.ex_date is None and item.com_date is not None:
                item = replace(item, ex_date=next_session(item.com_date, sessions))
            if item.ex_date is None:
                continue
            current = latest.get(item.reference)
            if current is None or (item.version, document.id) >= (current[0].version, current[1]):
                latest[item.reference] = (item, document.id)
    # A distribution filed again under a new protocol (instead of a new
    # version): same security, data-com and value; the latest filing stays.
    # Rows may come in another order or rounded differently: a row of an
    # older filing that a newer filing repeats (same value, to the precision
    # documents print) goes, one for one.
    filings: dict[tuple, dict[str, list[str]]] = defaultdict(lambda: defaultdict(list))
    rank: dict[str, tuple[int, int]] = {}
    for reference, (item, document_id) in latest.items():
        if item.source == "cvm_report":
            protocol = reference.split(":")[1]
            filings[(item.isin, item.com_date)][protocol].append(reference)
            rank[protocol] = max(rank.get(protocol, (0, 0)), (item.version, document_id))
    for protocols in filings.values():
        if len(protocols) < 2:
            continue
        kept: list[Decimal] = []
        for protocol in sorted(protocols, key=lambda value: rank[value], reverse=True):
            values = list(kept)
            for reference in protocols[protocol]:
                gross = latest[reference][0].gross
                repeated = next((value for value in values if abs(value - gross) <= SAME_VALUE), None)
                if repeated is not None:
                    values.remove(repeated)
                    del latest[reference]
                else:
                    kept.append(gross)
    changed = False
    actions = list(db.exec(select(CorporateAction).where(CorporateAction.instrument_id == instrument.id)).all())
    by_id = {action.id: action for action in actions}
    links = list(
        db.exec(
            select(CorporateActionEvidence).where(CorporateActionEvidence.corporate_action_id.in_(list(by_id) or [-1]))
        ).all()
    )
    # Links to items no document states anymore (a reader that changed) go;
    # their events can then take the new items.
    for link in [link for link in links if link.reference not in latest]:
        db.delete(link)
        links.remove(link)
        changed = True
    linked: dict[str, int] = {link.reference: link.corporate_action_id for link in links}
    backing: dict[int, set[str]] = defaultdict(set)  # action -> sources already backing it
    for link in links:
        backing[link.corporate_action_id].add(link.reference.split(":", 1)[0])
    prefix = {"cvm_report": "cvm", "fnet_notice": "fnet", "b3_notice": "b3", "b3_cash": "b3cash"}
    evidence_items: dict[int, list[tuple[OfficialItem, int]]] = defaultdict(list)
    # Filed documents first, so an exchange notice joins the filed event.
    for reference, (item, document_id) in sorted(
        latest.items(), key=lambda pair: (-VALUE_PRECEDENCE[pair[1][0].source], pair[0])
    ):
        action = by_id.get(linked.get(reference, -1))
        if action is None:
            # The same distribution from another source: same day and value,
            # not yet backed by this source; the payment date breaks ties.
            candidates = [
                a
                for a in actions
                if a.source in OFFICIAL_SOURCES
                and a.event_type == "cash_distribution"
                and a.ex_date == item.ex_date
                and a.amount_per_share is not None
                and abs(a.amount_per_share - item.gross) <= SAME_VALUE
                and prefix[item.source] not in backing[a.id]
            ]
            candidates.sort(key=lambda a: (a.payment_date != item.payment, a.id))
            action = candidates[0] if candidates else None
        if action is None:
            action = CorporateAction(
                instrument_id=instrument.id,
                event_type="cash_distribution",
                source=item.source,
                source_event_id=reference,
                amount_per_share=item.gross,
                currency="BRL",
                raw_data="{}",
                ex_date=item.ex_date,
                payment_date=item.payment,
            )
            db.add(action)
            db.flush()
            actions.append(action)
            by_id[action.id] = action
        backing[action.id].add(prefix[item.source])
        evidence_items[action.id].append((item, document_id))
        link = db.exec(
            select(CorporateActionEvidence).where(
                CorporateActionEvidence.corporate_action_id == action.id,
                CorporateActionEvidence.source_document_id == document_id,
                CorporateActionEvidence.reference == reference,
            )
        ).one_or_none()
        if link is None:
            # A newer version replaces the link to the older document.
            for old in db.exec(
                select(CorporateActionEvidence).where(
                    CorporateActionEvidence.reference == reference,
                    CorporateActionEvidence.corporate_action_id == action.id,
                )
            ).all():
                db.delete(old)
            db.add(
                CorporateActionEvidence(
                    corporate_action_id=action.id,
                    source_document_id=document_id,
                    reference=reference,
                    values_json=json.dumps(item.to_json(), ensure_ascii=False, separators=(",", ":")),
                )
            )
            changed = True
    # The same distribution reached as two events (a report and a notice
    # that arrived in another order): the older event takes both.
    for action_id in sorted(evidence_items):
        if action_id not in evidence_items:
            continue
        mine = evidence_items[action_id]
        sources = {item.source for item, _ in mine}
        best = max(mine, key=lambda pair: VALUE_PRECEDENCE[pair[0].source])[0]
        for other_id in sorted(evidence_items):
            if other_id <= action_id or other_id not in evidence_items:
                continue
            theirs = evidence_items[other_id]
            other = max(theirs, key=lambda pair: VALUE_PRECEDENCE[pair[0].source])[0]
            if (
                {item.source for item, _ in theirs} & sources
                or other.ex_date != best.ex_date
                or abs(other.gross - best.gross) > SAME_VALUE
                or (other.payment and best.payment and other.payment != best.payment)
            ):
                continue
            for link in db.exec(
                select(CorporateActionEvidence).where(CorporateActionEvidence.corporate_action_id == other_id)
            ).all():
                link.corporate_action_id = action_id
                db.add(link)
            mine += evidence_items.pop(other_id)
            sources |= {item.source for item, _ in theirs}
            changed = True
    # Official events no document backs anymore (a reading of the same
    # documents that changed) are retired, never silently kept.
    for action in actions:
        if (
            action.source not in OFFICIAL_SOURCES
            or action.status != "active"
            or action.id in evidence_items
            or action.event_type != "cash_distribution"
        ):
            continue
        before = _snapshot(action)
        action.status = "retired"
        _retire_credits(db, action)
        changed |= _revise(db, action, before)
    for action_id, evidence in evidence_items.items():
        action = by_id[action_id]
        before = _snapshot(action)
        fields = _official_fields(evidence)
        basis = fields.pop("withholding_basis")
        transition = fields.pop("rate_transition")
        for key, value in fields.items():
            setattr(action, key, value)
        action.currency, action.status = "BRL", "active"
        raw = json.loads(action.raw_data or "{}")
        raw["withholding_basis"] = basis
        raw["rate_transition"] = transition
        action.raw_data = json.dumps(raw, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
        changed |= _revise(db, action, before)
    changed |= reconcile(db, instrument.id)
    from .quantity_events import apply_company_stock_events

    changed |= apply_company_stock_events(db, instrument, isins, sessions)
    db.flush()
    return changed


def reconcile(db: Session, instrument_id: int) -> bool:
    """Supersede the Yahoo distributions of ex-dates covered by official events.

    Automatic credits of a superseded event are removed (the official events
    get their own); a manual correction stays and is marked for review.
    """
    actions = list(
        db.exec(
            select(CorporateAction).where(
                CorporateAction.instrument_id == instrument_id, CorporateAction.event_type == "cash_distribution"
            )
        ).all()
    )
    official = [a for a in actions if a.source in OFFICIAL_SOURCES and a.status == "active" and a.ex_date]
    official_total: dict[date, Decimal] = defaultdict(Decimal)
    for action in official:
        official_total[action.ex_date] += action.amount_per_share
    changed = False
    for action in actions:
        if action.source in OFFICIAL_SOURCES or not action.ex_date:
            continue
        covered = action.ex_date in official_total or any(
            # A day apart (a holiday-shifted date) with the same total.
            abs((day - action.ex_date).days) <= 3
            and action.amount_per_share is not None
            and abs(total - action.amount_per_share) <= max(SAME_VALUE, total * Decimal("0.001"))
            for day, total in official_total.items()
        )
        status = "superseded" if covered else "active"
        if action.status != status:
            before = _snapshot(action)
            action.status = status
            changed |= _revise(db, action, before)
        if status == "superseded":
            changed |= _retire_credits(db, action)
    return changed


def _retire_credits(db: Session, action: CorporateAction) -> bool:
    """Automatic credits go with the event; manual ones stay, for review."""
    changed = False
    for credit in db.exec(
        select(CorporateActionCredit).where(CorporateActionCredit.corporate_action_id == action.id)
    ).all():
        if credit.reconciliation_status in {"automatic", "automatic_pending"}:
            db.exec(delete(CorporateActionCredit).where(CorporateActionCredit.id == credit.id))
            changed = True
        elif credit.reconciliation_status != "needs_review":
            credit.reconciliation_status = "needs_review"
            db.add(credit)
            changed = True
    return changed


def _money(value: Decimal | None) -> str | None:
    return None if value is None else format(value.normalize(), "f")


def origin(db: Session, action: CorporateAction, amount_in_units: Callable[[CorporateAction], Decimal | None]) -> dict:
    """Where an event's data came from, for the "Consultar origem" dialog.

    An event backed by official documents shows those documents alone: they
    replace Yahoo's value, which is not shown. Yahoo is named only where it
    is the source (an event no official source has).
    """
    sources = []
    if action.source == "yahoo":
        sources.append(
            {
                "source": "yahoo",
                "label": SOURCE_LABELS["yahoo"],
                "retrieved_at": action.updated_at,
                "detail": "Data ex e valor por ação",
                "amount_per_share": _money(amount_in_units(action)),
            }
        )
    if action.source in OFFICIAL_SOURCES:
        links = list(
            db.exec(
                select(CorporateActionEvidence)
                .where(CorporateActionEvidence.corporate_action_id == action.id)
                .order_by(CorporateActionEvidence.id)
            ).all()
        )
        documents = {
            d.id: d
            for d in db.exec(
                select(SourceDocument).where(SourceDocument.id.in_([link.source_document_id for link in links] or [-1]))
            ).all()
        }
        for link in sorted(links, key=lambda item: -VALUE_PRECEDENCE.get(documents[item.source_document_id].source, 0)):
            document = documents[link.source_document_id]
            item = OfficialItem.from_json(json.loads(link.values_json))
            provided = {
                "b3_notice": "Tipo, valor bruto, aprovação e pagamento",
                "cvm_report": "Valor bruto, data-com e pagamento"
                + (f" (versão {item.version})" if item.version > 1 else ""),
                "fnet_notice": "Rendimento por cota, data-base e pagamento",
                "b3_cash": "Tipo, valor bruto, aprovação e data-com" + (" e pagamento" if item.payment else ""),
            }[document.source]
            sources.append(
                {
                    "source": document.source,
                    "label": SOURCE_LABELS[document.source],
                    "document_id": document.id,
                    "url": document.url,
                    "reference_date": document.reference_date,
                    "retrieved_at": document.fetched_at,
                    "detail": provided,
                    "amount_per_share": _money(item.gross),
                }
            )
    return {"sources": sources, "type_confirmed": action.distribution_type is not None}


PARSERS_VERSION = 3  # Raise when a reader changes: stored copies are read again.


def reparse_documents(db: Session) -> set[str]:
    """Read again, with the current readers, the stored copies read by
    older ones (``parsers_version``); returns the ISINs whose items changed.
    Copies the current readers already read are left alone: hundreds of
    PDFs took seconds of CPU at every start for nothing."""
    from ..sources.b3_cash_dividends import company_items
    from ..sources.b3_distributions import notice_items
    from ..sources.cvm_distributions import parse_report
    from ..sources.fnet_distributions import FundNotice, parse_notice

    changed: set[str] = set()
    stale = select(SourceDocument).where(
        SourceDocument.content.is_not(None),
        or_(SourceDocument.parsers_version.is_(None), SourceDocument.parsers_version != PARSERS_VERSION),
    )
    for document in db.exec(stale).all():
        try:
            if document.source == "cvm_report":
                items = parse_report(document.content)
            elif document.source == "b3_notice" and document.reference_date:
                items = notice_items(document.content.decode("utf-8"), document.reference_date, document.url)
            elif document.source == "b3_cash":
                items = company_items(document.content)
            elif document.source == "fnet_notice":
                previous = [OfficialItem.from_json(data) for data in json.loads(document.parsed_json)]
                version = previous[0].version if previous else 0
                from datetime import datetime

                delivered = datetime.strptime(str(version), "%Y%m%d%H%M") if version else document.fetched_at
                notice_id = int(document.document_key.split(":")[1])
                items = parse_notice(document.content, FundNotice(notice_id, "AC", delivered, document.url))
            else:
                continue
            status, error = "parsed", None
        except Exception as exc:
            items, status, error = [], "unreadable", str(exc)[:500]
        text = json.dumps([item.to_json() for item in items], ensure_ascii=False, separators=(",", ":"))
        if text != document.parsed_json or status != document.status:
            changed |= {item["isin"] for item in json.loads(document.parsed_json)} | {item.isin for item in items}
            store_document(
                db,
                key=document.document_key,
                source=document.source,
                url=document.url,
                content=document.content,
                content_type=document.content_type,
                items=items,
                issuer=document.issuer,
                reference_date=document.reference_date,
                status=status,
                error=error,
            )
        else:
            document.parsers_version = PARSERS_VERSION
            db.add(document)
    return changed


def store_company(db, issuer: str, content: bytes, today: date):
    """Keep the company's document with the items read from it; one that
    cannot be read is kept for consultation, marked so."""
    try:
        items, status, error = company_items(content), "parsed", None
    except Exception as exc:
        items, status, error = [], "unreadable", str(exc)[:500]
    return store_document(
        db,
        key=f"b3_cash:{issuer}",
        source="b3_cash",
        url=page_url(issuer),
        content=content,
        content_type="application/json",
        items=items,
        issuer=issuer,
        reference_date=today,
        status=status,
        error=error,
    )


def collect_notices(db, client: B3DistributionClient, days) -> None:
    """Fetch and keep the notices of the given ex-dates not stored yet."""
    today = date.today()
    for day in days:
        if day > today:
            continue  # Published on the ex-date itself.
        key = f"b3_notice:{day.isoformat()}"
        if db.exec(select(SourceDocument.id).where(SourceDocument.document_key == key)).first() is not None:
            continue
        try:
            found = client.notice(day)
        except (httpx.HTTPError, ValueError) as error:
            logging.getLogger(__name__).warning("Plantão de Notícias indisponível para %s: %s", day, error)
            if isinstance(error, httpx.TransportError):
                break
            continue
        if found is None:
            if day < today:  # No notice that day: do not ask again.
                store_document(
                    db,
                    key=key,
                    source="b3_notice",
                    url=f"{B3_NOTICES_URL}/ListarTitulosNoticias",
                    content=None,
                    content_type="text/html",
                    reference_date=day,
                    status="empty",
                )
                db.commit()
            continue
        url, html = found
        store_document(
            db,
            key=key,
            source="b3_notice",
            url=url,
            content=html.encode("utf-8"),
            content_type="text/html; charset=utf-8",
            items=notice_items(html, day, url),
            reference_date=day,
        )
        # Each copy is committed at once: the write lock is never held while
        # the next notice is downloaded, and a failure keeps what was fetched.
        db.commit()
