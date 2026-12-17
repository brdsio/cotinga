"""Registration, login, sessions and the profile of the person signed in."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import timedelta

from sqlalchemy import update
from sqlalchemy.exc import IntegrityError
from sqlmodel import Session, select

from ..config import Settings
from ..models import (
    InvestmentAccount,
    Portfolio,
    User,
    UserSession,
    utc_now,
)
from ..schemas import (
    RegisterRequest,
    UpdateProfileRequest,
)
from ..security import hash_password, hash_token, new_opaque_token, normalize_email, verify_password
from .catalog import normalize_name
from .portfolio import visible_institutions


class EmailAlreadyRegisteredError(Exception):
    pass


@dataclass(frozen=True, slots=True)
class IssuedSession:
    token: str
    csrf_token: str
    expires_in: int


@dataclass(frozen=True, slots=True)
class RegistrationResult:
    user: User
    portfolio: Portfolio
    issued_session: IssuedSession


def create_initial_portfolio(user_id: int) -> Portfolio:
    return Portfolio(user_id=user_id, name="Pessoal", normalized_name=normalize_name("Pessoal"))


def _new_session(user_id: int, settings: Settings) -> tuple[UserSession, IssuedSession]:
    token, csrf = new_opaque_token(), new_opaque_token()
    issued = IssuedSession(token, csrf, settings.session_ttl_seconds)
    return UserSession(
        user_id=user_id,
        token_hash=hash_token(token),
        csrf_token_hash=hash_token(csrf),
        expires_at=utc_now() + timedelta(seconds=settings.session_ttl_seconds),
    ), issued


def register_user(db: Session, payload: RegisterRequest, settings: Settings) -> RegistrationResult:
    user = User(
        name=payload.name, email=normalize_email(str(payload.email)), password_hash=hash_password(payload.password)
    )
    try:
        db.add(user)
        db.flush()
        assert user.id is not None
        portfolio = create_initial_portfolio(user.id)
        db.add(portfolio)
        db.flush()
        # One account in each institution of the catalog, in the order it is shown.
        for institution in visible_institutions(db, user.id):
            db.add(
                InvestmentAccount(
                    user_id=user.id,
                    institution_id=institution.id,
                    default_currency=institution.default_currency,
                )
            )
        session, issued = _new_session(user.id, settings)
        db.add(session)
        db.commit()
        db.refresh(user)
        db.refresh(portfolio)
        return RegistrationResult(user, portfolio, issued)
    except IntegrityError as exc:
        db.rollback()
        raise EmailAlreadyRegisteredError from exc
    except Exception:
        db.rollback()
        raise


def authenticate_user(db: Session, email: str, password: str, settings: Settings):
    user = db.exec(select(User).where(User.email == normalize_email(email))).one_or_none()
    if not verify_password(user.password_hash if user else None, password):
        return None, None
    assert user and user.id is not None
    session, issued = _new_session(user.id, settings)
    db.add(session)
    db.commit()
    return user, issued


def update_profile(db: Session, user: User, payload: UpdateProfileRequest) -> User:
    user.name = payload.name
    user.email = normalize_email(str(payload.email))
    try:
        db.add(user)
        db.commit()
        db.refresh(user)
        return user
    except IntegrityError as exc:
        db.rollback()
        raise EmailAlreadyRegisteredError from exc


def update_password(
    db: Session, user: User, current_password: str, new_password: str, keep_session_id: int | None = None
) -> bool:
    """Changes the password and signs out every other session of the user."""
    if not verify_password(user.password_hash, current_password):
        return False
    user.password_hash = hash_password(new_password)
    db.exec(
        update(UserSession)
        .where(UserSession.user_id == user.id, UserSession.id != keep_session_id, UserSession.revoked_at.is_(None))
        .values(revoked_at=utc_now())
    )
    db.add(user)
    db.commit()
    return True
