import hashlib
import secrets
from datetime import datetime, timedelta, timezone

import bcrypt
import jwt

from app.config import settings
from app.errors import unauthorized

ALGO = "HS256"


def hash_password(password: str) -> str:
    return bcrypt.hashpw(password.encode("utf-8"), bcrypt.gensalt(rounds=settings.bcrypt_rounds)).decode()


def verify_password(password: str, password_hash: str) -> bool:
    try:
        return bcrypt.checkpw(password.encode("utf-8"), password_hash.encode())
    except ValueError:
        return False


# Login topilmaganda ham bcrypt ishlasin (vaqt bo'yicha login borligini bilib bo'lmasin).
DUMMY_HASH = hash_password(secrets.token_hex(8))


def create_access(user_id: int, role: str, filial_id: int | None, token_version: int) -> tuple[str, int]:
    exp_seconds = settings.access_minutes * 60
    payload = {
        "sub": str(user_id), "role": role, "filial_id": filial_id, "tv": token_version, "type": "access",
        "exp": datetime.now(timezone.utc) + timedelta(seconds=exp_seconds),
        "iat": datetime.now(timezone.utc),
    }
    return jwt.encode(payload, settings.secret_key, algorithm=ALGO), exp_seconds


def decode_access(token: str) -> dict:
    try:
        payload = jwt.decode(token, settings.secret_key, algorithms=[ALGO], options={"require": ["exp", "sub"]})
    except jwt.ExpiredSignatureError:
        raise unauthorized("Token muddati tugagan") from None
    except jwt.PyJWTError:
        raise unauthorized("Token noto'g'ri") from None
    if payload.get("type") != "access":
        raise unauthorized("Token noto'g'ri")
    return payload


def peek_user_id(token: str) -> int | None:
    """Idempotency uchun: imzosi to'g'ri tokendan user id (muddati tugagan bo'lsa ham)."""
    try:
        payload = jwt.decode(token, settings.secret_key, algorithms=[ALGO], options={"verify_exp": False})
        return int(payload["sub"]) if payload.get("type") == "access" else None
    except (jwt.PyJWTError, KeyError, ValueError):
        return None


def new_refresh() -> tuple[str, str]:
    token = secrets.token_urlsafe(48)
    return token, hash_refresh(token)


def hash_refresh(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()
