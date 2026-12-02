from datetime import datetime
from uuid import UUID

from pydantic import Field

from app.schemas.base import UtcVaqt, OrmSxema, Sxema, Telefon


class MijozCreate(Sxema):
    """"Кимга берилди?" — yangi do'kon yoki xaridor.
    `uuid` ixtiyoriy: offline ishlaganda ilova o'zi yaratib yuboradi (takror yuborilsa ikki marta tushmaydi)."""

    uuid: UUID | None = None
    nomi: str = Field(min_length=2, max_length=150)
    telefon: Telefon | None = None
    manzil: str | None = Field(default=None, max_length=255)
    izoh: str | None = Field(default=None, max_length=255)


class MijozUpdate(Sxema):
    nomi: str | None = Field(default=None, min_length=2, max_length=150)
    telefon: Telefon | None = None
    manzil: str | None = Field(default=None, max_length=255)
    izoh: str | None = Field(default=None, max_length=255)
    faol: bool | None = None


class MijozOut(OrmSxema):
    id: int
    uuid: str
    nomi: str
    telefon: str | None
    manzil: str | None
    izoh: str | None
    faol: bool
    yangilangan: UtcVaqt
