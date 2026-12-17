from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass
from typing import Annotated

from fastapi import Cookie, Depends, Header, HTTPException, Request, status
from sqlmodel import Session, select

from .config import Settings
from .models import User, UserSession, utc_now
from .runtime import Runtime
from .security import (
    CSRF_COOKIE_NAME,
    SESSION_COOKIE_NAME,
    hash_token,
    tokens_match,
)


def get_db(request: Request) -> Iterator[Session]:
    with request.app.state.database.session() as session:
        yield session


def get_settings(request: Request) -> Settings:
    return request.app.state.settings


def get_runtime(request: Request) -> Runtime:
    return request.app.state.runtime


DatabaseSession = Annotated[Session, Depends(get_db)]
AppSettings = Annotated[Settings, Depends(get_settings)]
AppRuntime = Annotated[Runtime, Depends(get_runtime)]


@dataclass(frozen=True, slots=True)
class AuthContext:
    user: User
    session: UserSession


def require_auth(
    db: DatabaseSession,
    session_token: Annotated[str | None, Cookie(alias=SESSION_COOKIE_NAME)] = None,
) -> AuthContext:
    unauthorized = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Sessão inválida ou expirada.",
    )
    if not session_token:
        raise unauthorized

    session_model = db.exec(
        select(UserSession).where(UserSession.token_hash == hash_token(session_token))
    ).one_or_none()
    if session_model is None or session_model.revoked_at is not None or session_model.expires_at <= utc_now():
        raise unauthorized

    user = db.get(User, session_model.user_id)
    if user is None:
        raise unauthorized
    return AuthContext(user=user, session=session_model)


Authenticated = Annotated[AuthContext, Depends(require_auth)]


def require_csrf(
    auth: Authenticated,
    csrf_cookie: Annotated[str | None, Cookie(alias=CSRF_COOKIE_NAME)] = None,
    csrf_header: Annotated[str | None, Header(alias="X-CSRF-Token")] = None,
) -> AuthContext:
    if (
        not csrf_cookie
        or not csrf_header
        or not tokens_match(csrf_cookie, csrf_header)
        or not tokens_match(hash_token(csrf_header), auth.session.csrf_token_hash)
    ):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Token CSRF ausente ou inválido.",
        )
    return auth


CsrfProtected = Annotated[AuthContext, Depends(require_csrf)]


def require_trusted_origin(request: Request) -> None:
    origin = request.headers.get("origin", "").rstrip("/")
    allowed_origins = request.app.state.settings.allowed_origins
    if not origin or origin not in allowed_origins:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Origem da requisição não autorizada.",
        )
    content_type = request.headers.get("content-type", "").split(";", 1)[0]
    if content_type.strip().lower() != "application/json":
        raise HTTPException(
            status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
            detail="Use Content-Type application/json.",
        )


TrustedOrigin = Annotated[None, Depends(require_trusted_origin)]
