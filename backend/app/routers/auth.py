"""Registration, login and the account of the person signed in."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, Request, Response, status
from sqlmodel import select

from ..core.auth import (
    EmailAlreadyRegisteredError,
    IssuedSession,
    authenticate_user,
    register_user,
    update_password,
    update_profile,
)
from ..dependencies import AppRuntime, AppSettings, Authenticated, CsrfProtected, DatabaseSession, TrustedOrigin
from ..models import User, utc_now
from ..schemas import (
    LoginRequest,
    MessageResponse,
    RegisterRequest,
    RegisterResponse,
    UpdatePasswordRequest,
    UpdateProfileRequest,
    UserResponse,
)
from ..security import CSRF_COOKIE_NAME, SESSION_COOKIE_NAME, normalize_email

router = APIRouter(tags=["auth"])


def _set_cookies(response: Response, request: Request, issued: IssuedSession) -> None:
    configured = request.app.state.settings.cookie_secure
    secure = (
        (request.url.scheme == "https" or request.headers.get("x-forwarded-proto", "").split(",")[0] == "https")
        if configured is None
        else configured
    )
    common = {"max_age": issued.expires_in, "path": "/", "secure": secure, "samesite": "lax"}
    response.set_cookie(SESSION_COOKIE_NAME, issued.token, httponly=True, **common)
    response.set_cookie(CSRF_COOKIE_NAME, issued.csrf_token, httponly=False, **common)


@router.post("/api/auth/register", response_model=RegisterResponse, status_code=201)
def register(
    payload: RegisterRequest,
    request: Request,
    response: Response,
    db: DatabaseSession,
    settings: AppSettings,
    _: TrustedOrigin,
):
    if not settings.open_registration and db.exec(select(User.id).limit(1)).first() is not None:
        raise HTTPException(
            403,
            "O cadastro está fechado: este Cotinga já tem uma conta. "
            "Entre com ela ou defina COTINGA_OPEN_REGISTRATION=true no backend.",
        )
    try:
        result = register_user(db, payload, settings)
    except EmailAlreadyRegisteredError as exc:
        raise HTTPException(409, "Já existe uma conta com este e-mail.") from exc
    _set_cookies(response, request, result.issued_session)
    return RegisterResponse(user=result.user, portfolio=result.portfolio)


@router.post("/api/auth/login", response_model=UserResponse)
def login(
    payload: LoginRequest,
    request: Request,
    response: Response,
    db: DatabaseSession,
    runtime: AppRuntime,
    _: TrustedOrigin,
):
    email_key, client_key = normalize_email(str(payload.email)), request.client.host if request.client else ""
    if runtime.login_by_email.blocked(email_key) or runtime.login_by_client.blocked(client_key):
        raise HTTPException(429, "Muitas tentativas de login. Aguarde alguns minutos e tente novamente.")
    user, issued = authenticate_user(db, str(payload.email), payload.password, runtime.settings)
    if not user or not issued:
        runtime.login_by_email.failure(email_key)
        runtime.login_by_client.failure(client_key)
        raise HTTPException(401, "E-mail ou senha inválidos.")
    runtime.login_by_email.reset(email_key)
    _set_cookies(response, request, issued)
    return user


@router.post("/api/auth/logout", response_model=MessageResponse)
def logout(response: Response, db: DatabaseSession, auth: CsrfProtected, _: TrustedOrigin):
    auth.session.revoked_at = utc_now()
    db.add(auth.session)
    db.commit()
    response.delete_cookie(SESSION_COOKIE_NAME, path="/", samesite="lax")
    response.delete_cookie(CSRF_COOKIE_NAME, path="/", samesite="lax")
    return MessageResponse(message="Sessão encerrada.")


@router.get("/api/auth/me", response_model=UserResponse)
def me(auth: Authenticated):
    return auth.user


@router.patch("/api/auth/me", response_model=UserResponse)
def edit_profile(payload: UpdateProfileRequest, db: DatabaseSession, auth: CsrfProtected, _: TrustedOrigin):
    try:
        return update_profile(db, auth.user, payload)
    except EmailAlreadyRegisteredError as exc:
        raise HTTPException(409, "Já existe uma conta com este e-mail.") from exc


@router.patch("/api/auth/password", response_model=MessageResponse)
def edit_password(payload: UpdatePasswordRequest, db: DatabaseSession, auth: CsrfProtected, _: TrustedOrigin):
    if not update_password(db, auth.user, payload.current_password, payload.new_password, auth.session.id):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "A senha atual está incorreta.")
    return MessageResponse(message="Senha atualizada.")
