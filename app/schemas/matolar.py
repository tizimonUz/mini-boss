from datetime import datetime
from decimal import Decimal

from pydantic import BaseModel, Field

from app.models.enums import Olchov
from app.schemas.base import UtcVaqt, OrmSxema, RasmliSxema, Sxema


class MatoCreate(Sxema):
    nomi: str = Field(min_length=1, max_length=100)
    olchov: Olchov = Olchov.kg
    rang_id: int | None = None


class MatoUpdate(Sxema):
    nomi: str | None = Field(default=None, min_length=1, max_length=100)
    olchov: Olchov | None = None
    rang_id: int | None = None
    faol: bool | None = None


class MatoOut(RasmliSxema):
    id: int
    nomi: str
    olchov: Olchov
    rang_id: int | None
    faol: bool
    yangilangan: UtcVaqt


class MatoQoldiqOut(BaseModel):
    """"Омборда бор: Футер 3-ип 340 кг"."""

    mato_id: int
    nomi: str
    olchov: Olchov
    rang_id: int | None
    kirim: Decimal
    bichuvga: Decimal
    brak: Decimal
    tuzatish: Decimal
    qoldiq: Decimal
