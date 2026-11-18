"""Password hashing (argon2 via pwdlib) and JWT access tokens (PyJWT)."""

import logging
import secrets
import uuid
from datetime import UTC, datetime, timedelta
from functools import lru_cache

import jwt
from pwdlib import PasswordHash

from app.config import get_settings

logger = logging.getLogger(__name__)
_hasher = PasswordHash.recommended()


class InvalidTokenError(Exception):
    pass


def hash_password(password: str) -> str:
    return _hasher.hash(password)


def verify_password(password: str, hashed: str) -> bool:
    try:
        return _hasher.verify(password, hashed)
    except Exception:  # noqa: BLE001 - malformed hash == wrong password
        return False


@lru_cache
def _dev_secret() -> str:
    logger.warning("JWT_SECRET not set: using a per-process key (tokens die on restart)")
    return secrets.token_urlsafe(48)


def jwt_secret() -> str:
    s = get_settings()
    if s.jwt_secret is not None:
        return s.jwt_secret.get_secret_value()
    if s.environment in ("staging", "prod"):
        raise RuntimeError("JWT_SECRET must be set in staging/prod")
    return _dev_secret()


def create_access_token(user_id: uuid.UUID, email: str) -> tuple[str, datetime]:
    s = get_settings()
    exp = datetime.now(UTC) + timedelta(minutes=s.jwt_expire_minutes)
    token = jwt.encode(
        {"sub": str(user_id), "email": email, "exp": exp, "iat": datetime.now(UTC)},
        jwt_secret(),
        algorithm=s.jwt_algorithm,
    )
    return token, exp


def decode_token(token: str) -> uuid.UUID:
    try:
        payload = jwt.decode(token, jwt_secret(), algorithms=[get_settings().jwt_algorithm])
        return uuid.UUID(payload["sub"])
    except (jwt.PyJWTError, KeyError, ValueError) as exc:
        raise InvalidTokenError(str(exc)) from exc
