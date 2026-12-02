"""Login, token va sessiyalar sxemalari."""
from datetime import datetime
from typing import Literal

from pydantic import Field

from app.models.enums import Rol
from app.schemas.base import UtcVaqt, OrmSxema, Sxema, Telefon


class KirishSorov(Sxema):
    """POST /auth/kirish"""

    telefon: Telefon
    parol: str = Field(min_length=1, max_length=128)
    qurilma: str | None = Field(default=None, max_length=100)  # "Samsung A52", "Windows PC"


class YangilashSorov(Sxema):
    """POST /auth/yangilash"""

    refresh_token: str = Field(min_length=20, max_length=512)


class TokenJavob(OrmSxema):
    access_token: str
    refresh_token: str
    token_type: Literal["bearer"] = "bearer"
    access_muddat_soniya: int   # access token necha soniyadan keyin eskiradi
    rol: Rol                    # Flutter qaysi bosh sahifani ochishni shundan biladi


class SessiyaOut(OrmSxema):
    """Foydalanuvchi o'z sessiyalarini (qurilmalarini) ko'radi. token_hash berilmaydi."""

    id: int
    foydalanuvchi_id: int
    qurilma: str | None
    ip_manzil: str | None
    tugash_vaqti: UtcVaqt
    bekor_qilingan: UtcVaqt | None
    yaratilgan: UtcVaqt
