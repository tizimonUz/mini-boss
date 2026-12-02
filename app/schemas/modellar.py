from datetime import datetime

from pydantic import Field

from app.schemas.base import UtcVaqt, OrmSxema, RasmliSxema, Sxema


class ModelCreate(Sxema):
    nomi: str = Field(min_length=1, max_length=100)
    tavsif: str | None = Field(default=None, max_length=255)


class ModelUpdate(Sxema):
    nomi: str | None = Field(default=None, min_length=1, max_length=100)
    tavsif: str | None = Field(default=None, max_length=255)
    faol: bool | None = None


class ModelOut(RasmliSxema):
    id: int
    nomi: str
    tavsif: str | None
    faol: bool
    yangilangan: UtcVaqt
