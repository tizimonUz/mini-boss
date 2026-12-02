from datetime import datetime

from pydantic import Field

from app.schemas.base import UtcVaqt, OrmSxema, Sxema, Telefon


class YetkazibBeruvchiCreate(Sxema):
    nomi: str = Field(min_length=2, max_length=150)
    telefon: Telefon | None = None
    izoh: str | None = Field(default=None, max_length=255)


class YetkazibBeruvchiUpdate(Sxema):
    nomi: str | None = Field(default=None, min_length=2, max_length=150)
    telefon: Telefon | None = None
    izoh: str | None = Field(default=None, max_length=255)
    faol: bool | None = None


class YetkazibBeruvchiOut(OrmSxema):
    id: int
    nomi: str
    telefon: str | None
    izoh: str | None
    faol: bool
    yangilangan: UtcVaqt
