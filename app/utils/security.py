"""Parollar va tokenlar.

- Parol argon2 bilan hash qilinadi (hozirgi eng kuchli standart).
- Access token: JWT, 30 daqiqa. Ichida foydalanuvchi id, rol va sessiya id (sid).
- Refresh token: tasodifiy satr (JWT emas). Bazada faqat SHA-256 hash'i saqlanadi,
  shuning uchun uni istalgan payt bekor qilish mumkin.
"""
import hashlib
import secrets
import uuid
from datetime import UTC, date, datetime, timedelta, timezone

import jwt
from pwdlib import PasswordHash
from pwdlib.hashers.argon2 import Argon2Hasher

from app.database.config import settings

_parol_hasher = PasswordHash((Argon2Hasher(),))

# Telefon topilmasa ham parol tekshirgandek vaqt sarflaymiz.
# Aks holda javob tezligidan "bu raqam bazada bor-yo'qligini" bilib olish mumkin bo'ladi.
_SOXTA_HASH = _parol_hasher.hash(secrets.token_urlsafe(16))


def hozir() -> datetime:
    """Hozirgi vaqt UTC'da (bazaga shu ko'rinishda yoziladi)."""
    return datetime.now(UTC).replace(tzinfo=None)


# /sync/push ichki so'rovlarini belgilash uchun maxfiy kalit. Har ishga tushganda yangi, tashqariga hech qachon
# chiqmaydi: shuning uchun klient o'zini "offline sinxron" deb soxtalashtira olmaydi.
ICHKI_SYNC_KALITI = secrets.token_hex(32)

# O'zbekiston: UTC+5, yozgi vaqt yo'q
TOSHKENT = timezone(timedelta(hours=5))


def bugun() -> date:
    """Toshkent bo'yicha bugungi sana. "Faqat bugungi yozuvni tuzatish" kabi qoidalar shu bilan tekshiriladi."""
    return datetime.now(TOSHKENT).date()


# ---------- Parollar ----------

def parol_hash(parol: str) -> str:
    return _parol_hasher.hash(parol)


def parol_tekshir(parol: str, hash_: str | None) -> tuple[bool, str | None]:
    """(to'g'rimi, yangi_hash). Hash sozlamalari eskirgan bo'lsa yangi_hash qaytadi, uni bazaga yozish kerak."""
    if hash_ is None:
        _parol_hasher.verify(parol, _SOXTA_HASH)
        return False, None
    try:
        return _parol_hasher.verify_and_update(parol, hash_)
    except Exception:
        return False, None


# ---------- Access token (JWT) ----------

class TokenXato(Exception):
    pass


def access_token_yarat(foydalanuvchi_id: int, rol: str, sessiya_id: int) -> str:
    vaqt = datetime.now(UTC)
    payload = {
        "sub": str(foydalanuvchi_id),
        "rol": rol,
        "sid": sessiya_id,
        "type": "access",
        "iat": vaqt,
        "exp": vaqt + timedelta(minutes=settings.ACCESS_MUDDAT_DAQIQA),
        "jti": uuid.uuid4().hex,
    }
    return jwt.encode(payload, settings.SECRET_KEY, algorithm=settings.JWT_ALGORITM)


def access_token_och(token: str) -> dict:
    """Imzo va muddat tekshiriladi. Xato bo'lsa TokenXato."""
    try:
        payload = jwt.decode(
            token,
            settings.SECRET_KEY,
            algorithms=[settings.JWT_ALGORITM],  # faqat shu algoritm: "alg=none" hujumidan himoya
            options={"require": ["exp", "iat", "sub", "sid", "type"]},
        )
    except jwt.PyJWTError as e:
        raise TokenXato(str(e)) from e
    if payload.get("type") != "access":
        raise TokenXato("Token turi noto'g'ri")
    return payload


# ---------- Refresh token ----------

def refresh_token_yarat() -> str:
    return secrets.token_urlsafe(48)


def token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()
