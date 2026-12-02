from datetime import datetime

from pydantic import Field

from app.schemas.base import UtcVaqt, OrmSxema, Sxema


class RazmerCreate(Sxema):
    nomi: str = Field(min_length=1, max_length=20)
    tartib: int = Field(default=0, ge=0, le=1000)


class RazmerUpdate(Sxema):
    nomi: str | None = Field(default=None, min_length=1, max_length=20)
    tartib: int | None = Field(default=None, ge=0, le=1000)
    faol: bool | None = None


class RazmerOut(OrmSxema):
    id: int
    nomi: str
    tartib: int
    faol: bool
    yangilangan: UtcVaqt
