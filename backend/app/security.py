from __future__ import annotations

import hashlib
import secrets

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError
from argon2.low_level import Type

SESSION_COOKIE_NAME = "cotinga_session"
CSRF_COOKIE_NAME = "cotinga_csrf"

_password_hasher = PasswordHasher(
    time_cost=3,
    memory_cost=64 * 1024,
    parallelism=4,
    hash_len=32,
    salt_len=16,
    type=Type.ID,
)
_dummy_password_hash = _password_hasher.hash("cotinga-dummy-password")


def normalize_email(email: str) -> str:
    return email.strip().casefold()


def hash_password(password: str) -> str:
    return _password_hasher.hash(password)


def verify_password(password_hash: str | None, password: str) -> bool:
    candidate_hash = password_hash or _dummy_password_hash
    try:
        valid = _password_hasher.verify(candidate_hash, password)
    except (VerificationError, InvalidHashError):
        return False
    return bool(valid and password_hash is not None)


def new_opaque_token() -> str:
    return secrets.token_urlsafe(32)


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def tokens_match(left: str, right: str) -> bool:
    return secrets.compare_digest(left, right)
