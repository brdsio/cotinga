"""Whose portfolio the server answers about: one investor per process."""

from __future__ import annotations

from sqlmodel import select

from ..database import Database
from ..models import User
from ..security import normalize_email

EMAIL_VARIABLE = "COTINGA_MCP_EMAIL"


class InvestorNotFound(RuntimeError):
    pass


def investor_id(database: Database, email: str | None) -> int:
    """The account with ``email``; without one, the only account of the database."""
    with database.session() as db:
        if email:
            user = db.exec(select(User).where(User.email == normalize_email(email))).one_or_none()
            if user is None:
                raise InvestorNotFound(f"Nenhuma conta do Cotinga usa o e-mail {email.strip()}.")
            assert user.id is not None
            return user.id
        users = db.exec(select(User.id).limit(2)).all()
    if not users:
        raise InvestorNotFound("O banco ainda não tem conta: crie a sua no app antes de usar o MCP.")
    if len(users) > 1:
        raise InvestorNotFound(f"O banco tem mais de uma conta: diga qual com --email ou {EMAIL_VARIABLE}.")
    return users[0]
