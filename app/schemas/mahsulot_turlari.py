from datetime import datetime

from pydantic import Field

from app.schemas.base import UtcVaqt, OrmSxema, Sxema


class MahsulotTuriCreate(Sxema):
    nomi: str = Field(min_length=1, max_length=50)


class MahsulotTuriUpdate(Sxema):
    nomi: str | None = Field(default=None, min_length=1, max_length=50)
    faol: bool | None = None


class MahsulotTuriOut(OrmSxema):
    id: int
    nomi: str
    faol: bool
    yangilangan: UtcVaqt
