"""Portfolios, institutions and the investment accounts of an investor."""

from __future__ import annotations

from uuid import uuid4

from sqlalchemy.exc import IntegrityError
from sqlmodel import Session, select

from ..models import (
    Institution,
    InvestmentAccount,
    Portfolio,
)
from ..schemas import (
    CreateAccountRequest,
    UpdateAccountRequest,
)
from .catalog import aliases_list, normalize_name
from .errors import ResourceNotFoundError


class DuplicatePortfolioNameError(Exception):
    pass


def portfolios_for_user(db: Session, user_id: int) -> list[Portfolio]:
    return list(
        db.exec(
            select(Portfolio).where(Portfolio.user_id == user_id).order_by(Portfolio.created_at, Portfolio.id)
        ).all()
    )


def create_portfolio(db: Session, user_id: int, name: str) -> Portfolio:
    item = Portfolio(user_id=user_id, name=name, normalized_name=normalize_name(name))
    try:
        db.add(item)
        db.commit()
        db.refresh(item)
        return item
    except IntegrityError as exc:
        db.rollback()
        raise DuplicatePortfolioNameError from exc


def rename_portfolio(db: Session, user_id: int, portfolio_id: int, name: str) -> Portfolio:
    item = db.get(Portfolio, portfolio_id)
    if item is None or item.user_id != user_id:
        raise ResourceNotFoundError("Portfólio não encontrado.")
    item.name, item.normalized_name = name, normalize_name(name)
    try:
        db.add(item)
        db.commit()
        db.refresh(item)
        return item
    except IntegrityError as exc:
        db.rollback()
        raise DuplicatePortfolioNameError from exc


def visible_institutions(db: Session, user_id: int) -> list[Institution]:
    """The catalog and the investor's own institutions. One they created takes
    the place of the catalog's with the same name or CNPJ, which may have
    entered the catalog later."""
    items = db.exec(
        select(Institution).where((Institution.owner_user_id.is_(None)) | (Institution.owner_user_id == user_id))
    ).all()
    own = [x for x in items if x.owner_user_id is not None]
    names, tax_ids = {x.normalized_name for x in own}, {x.tax_id for x in own if x.tax_id}
    items = [
        x for x in items if x.owner_user_id is not None or (x.normalized_name not in names and x.tax_id not in tax_ids)
    ]
    order = {"btg-pactual": 0, "xp": 1}
    return sorted(items, key=lambda x: (x.owner_user_id is not None, order.get(x.id, 99), normalize_name(x.name)))


def resolve_institution(
    db: Session, user_id: int, institution_id: str | None, institution_name: str | None
) -> Institution:
    visible = visible_institutions(db, user_id)
    if institution_id:
        found = next((x for x in visible if x.id == institution_id), None)
        if not found:
            raise ResourceNotFoundError("Instituição não encontrada.")
        return found
    assert institution_name
    sought = normalize_name(institution_name)
    found = next(
        (x for x in visible if sought in {normalize_name(v) for v in [x.name, *aliases_list(x.search_aliases)]}), None
    )
    if found:
        return found
    item = Institution(
        id=f"custom-{uuid4().hex}",
        owner_user_id=user_id,
        name=institution_name,
        normalized_name=sought,
        search_aliases="",
        default_currency="BRL",
    )
    db.add(item)
    db.flush()
    return item


def accounts_for_user(db: Session, user_id: int) -> list[InvestmentAccount]:
    return list(
        db.exec(
            select(InvestmentAccount)
            .where(InvestmentAccount.user_id == user_id)
            .order_by(InvestmentAccount.created_at, InvestmentAccount.id)
        ).all()
    )


def set_institution_tax_id(db: Session, user_id: int, institution: Institution, tax_id: str | None) -> None:
    """Only the investor's own institutions take a CNPJ; catalog ones keep theirs."""
    if tax_id == institution.tax_id:
        return
    if institution.owner_user_id != user_id:
        raise ValueError(f"O CNPJ de {institution.name} vem do catálogo e não pode ser alterado.")
    if tax_id:
        taken = next(
            (x for x in visible_institutions(db, user_id) if x.tax_id == tax_id and x.id != institution.id), None
        )
        if taken:
            raise ValueError(f"Este CNPJ já pertence a {taken.name}.")
    institution.tax_id = tax_id
    db.add(institution)


def add_account(db: Session, user_id: int, payload: CreateAccountRequest) -> InvestmentAccount:
    institution = resolve_institution(db, user_id, payload.institution_id, payload.institution_name)
    if payload.institution_tax_id:
        set_institution_tax_id(db, user_id, institution, payload.institution_tax_id)
    item = InvestmentAccount(
        user_id=user_id,
        institution_id=institution.id,
        default_currency=payload.default_currency,
        nickname=payload.nickname,
    )
    db.add(item)
    db.commit()
    db.refresh(item)
    return item


def edit_account(db: Session, user_id: int, account_id: int, payload: UpdateAccountRequest) -> InvestmentAccount:
    item = db.exec(
        select(InvestmentAccount).where(InvestmentAccount.id == account_id, InvestmentAccount.user_id == user_id)
    ).one_or_none()
    if not item:
        raise ResourceNotFoundError("Conta não encontrada.")
    if payload.institution_id or payload.institution_name:
        item.institution_id = resolve_institution(db, user_id, payload.institution_id, payload.institution_name).id
    if "institution_tax_id" in payload.model_fields_set and item.institution_id:
        institution = db.get(Institution, item.institution_id)
        assert institution
        set_institution_tax_id(db, user_id, institution, payload.institution_tax_id)
    if payload.default_currency is not None:
        item.default_currency = payload.default_currency
    if "nickname" in payload.model_fields_set:
        item.nickname = payload.nickname
    db.add(item)
    db.commit()
    db.refresh(item)
    return item
